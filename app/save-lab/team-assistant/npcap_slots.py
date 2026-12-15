"""Optional local Npcap input. Only match game datagrams to Steam's own IPC records."""
import ctypes as C
import os, struct, time
from pathlib import Path
from collections import deque
P=C.c_void_p
MARK=b'\x01\x1e\0\0\0'


def ports_for(game,steam):
    # IPv4/IPv6 MIB_UDPTABLE_OWNER_PID
    api=C.WinDLL('iphlpapi').GetExtendedUdpTable
    ports=set()
    for family,stride in ((2,12),(23,28)):
        n=C.c_ulong()
        api(None,C.byref(n),0,family,1,0)
        if not 4<=n.value<=16777216:continue
        data=C.create_string_buffer(n.value)
        if api(data,C.byref(n),0,family,1,0):continue
        for i in range(min(struct.unpack_from('<I',data)[0],(len(data)-4)//stride)):
            off=4+(i+1)*stride-8
            pid=struct.unpack_from('<I',data,off+4)[0]
            port=struct.unpack_from('>H',data,off)[0]
            if pid and pid in (game,steam) and port and port!=27036:ports.add(port)
    return ports

def udp(data,link):
    off={1:14,0:4,108:4,12:0,101:0}.get(link)
    if off is None or len(data)<off+20:return
    version=data[off]>>4
    if version==4 and data[off+9]==17 and not (data[off+6]&63 or data[off+7]):
        h=(data[off]&15)*4
        if h<20:return
        off+=h
    elif version==6 and data[off+6]==17:off+=40
    else:return
    if len(data)<off+8:return
    size=struct.unpack_from('>H',data,off+4)[0]
    if size>=8 and off+size<=len(data):return data[off+8:off+size]

def segment(body):
    # Only unambiguous intact frame chains.
    if not body:return
    options=[]
    at=body.find(MARK)
    while at>=0:
        start=at+5
        pos=start
        while pos+2<=len(body):
            size=int.from_bytes(body[pos:pos+2],'little')&2047
            if size<2 or pos+size>len(body):break
            pos+=size
        if pos==len(body) and 14<=pos-start<=1200:options.append(body[start:])
        at=body.find(MARK,at+1)
    if len(options)==1:return options[0]

def library():
    base=Path(os.environ['SystemRoot'])/'System32/Npcap'
    w=C.CDLL(str(base/'wpcap.dll'))
    for name,ret,args in [
        ('open_live',P,[C.c_char_p,C.c_int,C.c_int,C.c_int,P]),
        ('findalldevs',C.c_int,[P,P]),('freealldevs',None,[P]),
        ('compile',C.c_int,[P,P,C.c_char_p,C.c_int,C.c_uint]),
        ('setfilter',C.c_int,[P,P]),('freecode',None,[P]),
        ('setnonblock',C.c_int,[P,C.c_int,P]),('datalink',C.c_int,[P]),
        ('next_ex',C.c_int,[P,P,P]),('close',None,[P])]:
        fn=getattr(w,'pcap_'+name);fn.restype=ret;fn.argtypes=args
    return w

def devices(w):
    class Device(C.Structure):pass
    Device._fields_=[('next',C.POINTER(Device)),('name',C.c_char_p),('desc',C.c_char_p),('addresses',P),('flags',C.c_uint)]
    head=C.POINTER(Device)()
    if w.pcap_findalldevs(C.byref(head),C.create_string_buffer(256)):return []
    names=[]
    try:
        cur=head
        while cur:
            dev=cur.contents
            if dev.name and (dev.addresses or dev.flags&1) and dev.flags&2 and dev.flags&48!=32:
                names.append(dev.name)
            cur=dev.next
    finally:w.pcap_freealldevs(head)
    loop=br'\Device\NPF_Loopback'
    return [loop]+[name for name in names if name!=loop][:12]

class Source:
    def __init__(self,w,name,ports):
        self.w=w
        err=C.create_string_buffer(256)
        h=w.pcap_open_live(name,4096,0,30,err)
        if not h:raise OSError('Npcap open failed')
        self.h=h
        try:
            self.filter(ports)
            self.link=w.pcap_datalink(h)
            if w.pcap_setnonblock(h,1,err):raise OSError('Npcap nonblock failed')
        except Exception:
            self.close();raise
    def filter(self,ports):
        # Relays change the outer ports. Only while matching a game session,
        # allow UDP datagrams large enough to contain a clipped game frame.
        if ports is None:
            filt='udp and greater 65 and less 1601'
        else:
            if not ports or len(ports)>128:raise ValueError('invalid port set')
            filt='udp and ('+' or '.join('port '+str(int(p)) for p in sorted(ports))+')'
        prog=(P*2)()
        if self.w.pcap_compile(self.h,prog,filt.encode(),1,0xffffffff):raise OSError('Npcap filter failed')
        try:
            if self.w.pcap_setfilter(self.h,prog):raise OSError('Npcap filter failed')
        finally:self.w.pcap_freecode(prog)
    def read(self):
        header=C.POINTER(C.c_uint32)();buf=P()
        for _ in range(2048):
            status=self.w.pcap_next_ex(self.h,C.byref(header),C.byref(buf))
            if status<0:raise OSError('Npcap read failed')
            if not status:break
            if header[2]!=header[3] or not 0<header[2]<=4096:continue
            part=segment(udp(C.string_at(buf,header[2]),self.link))
            if part:yield part
    def close(self):
        if self.h:self.w.pcap_close(self.h);self.h=None

class Join:
    def __init__(self):
        self.cache={}
        self.lines=deque(maxlen=512)
        self.matched=0
    def add_frame(self,data):
        if not 32<len(data)<=1200:return
        # The identical payload may be seen at loopback, VPN and NIC.
        self.cache.pop(data,None)
        self.cache[data]=time.monotonic()
        if len(self.cache)>1024:self.cache.pop(next(iter(self.cache)))
    def add_line(self,line,pattern):
        if '...' not in line or 'nightreign.exe:' not in line:return
        m=pattern.search(line)
        if not m:return
        pieces=m[3].split('...')
        if len(pieces)!=2:return
        try:left,right=map(bytes.fromhex,pieces)
        except ValueError:return
        if len(left)==len(right)==16:
            self.lines.append((time.monotonic(),(int(m[2]),left,right),line,m.span(3)))
    def flush(self,op):
        now=time.monotonic()
        index={}
        for data,t in list(self.cache.items()):
            if now-t<=6:index.setdefault((len(data),data[:16],data[-16:]),set()).add(data)
            else:del self.cache[data]
        for _ in range(len(self.lines)):
            row=self.lines.popleft()
            t,key,line,(a,b)=row
            if now-t>6:continue
            options=index.get(key)
            if not options:self.lines.append(row)
            elif len(options)==1:
                op.feed(line[:a]+next(iter(options)).hex()+line[b:])
                self.matched+=1

class Capture:
    def __init__(self):
        self.sources=[]
        self.join=Join()
        self.next=0
        self.w=None
        self.state='idle'
        self.frames=0
        self.ports=set()
        self.warm_until=0
    def close(self):
        for s in self.sources:s.close()
        self.sources.clear()
        self.join=Join()
    def poll(self,pid,connected=False):
        try:
            now=time.monotonic()
            if not pid:
                self.close();self.state='idle';return
            if now>=self.next or (connected and self.state=='waiting_ports'):
                self.next=now+0.5
                if not connected:
                    import winreg
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam\ActiveProcess') as k:
                        steam=int(winreg.QueryValueEx(k,'pid')[0])
                    # The socket table is a wake signal only, never an account binding.
                    ports=ports_for(pid,steam)
                    if ports-self.ports:self.warm_until=now+15
                    self.ports=ports
                    if not ports or now>=self.warm_until:
                        self.close();self.state='waiting_ports';return
                if not self.sources:
                    if not self.w:self.w=library()
                    for name in devices(self.w):
                        try:self.sources.append(Source(self.w,name,None))
                        except OSError:continue
                    if not self.sources:raise OSError('no device')
                self.state='active'
            for s in self.sources:
                for data in s.read():
                    self.frames+=1
                    self.join.add_frame(data)
        except (OSError,ValueError,AttributeError):
            self.close();self.state='unavailable';self.next=time.monotonic()+30
