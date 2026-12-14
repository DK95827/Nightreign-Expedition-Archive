"""Read only opening slot evidence from Steam's existing game IPC diagnostics."""
import hashlib
import re
import struct
import subprocess
import time
import zlib
from pathlib import Path

BASE = 76561197960265728
DECODER_SHA = 'd8ba90d2b1c477474c45f0f96e10b3f589c70f89a8049f607c5b4de56240bd87'
METHODS = ('ReadP2PPacket', 'SendP2PPacket')
PACKET = re.compile(r'\[U:1:(\d+)\].*?(\d+) bytes \[([0-9a-fA-F. ]+)\]')
LOBBY = re.compile(r'(?:GetLobbyOwner|GetLobbyMemberByIndex)\( \[L:1:(\d+)\]')


def decode_batch(exe, requests):
    # Only 10/16-byte checked bodies, never entire gameplay packets.
    if not requests:
        return []
    if hashlib.sha256(exe.read_bytes()).hexdigest() != DECODER_SHA:
        raise ValueError('本地编号解码组件版本不匹配')
    payload = b''.join(struct.pack('<4sB16sI', b'OD95', 0, iv, len(body)) + body
                       for iv, body in requests)
    data = subprocess.run([str(exe)], input=payload, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=2, check=True,
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout
    out = []
    for _, body in requests:
        n = len(body)
        if len(data) < n+5 or data[:5] != struct.pack('<BI', 0, n):
            raise ValueError('本地编号解码响应异常')
        out.append(data[5:5+n])
        data = data[5+n:]
    return out


def slot(body, inbound):
    if len(body) == 12 and body[0] & 1 and body[5] & 15 == 3:
        message = body[7:]
    elif len(body) == 6 and not body[0] & 1:
        message = body[1:]
    else:
        return
    kind, number = struct.unpack('<BI', message)
    if kind in (7, 39) and number in (1, 2, 3):
        return ('peer' if (kind == 39) == inbound else 'self', number)


def fragments(raw, size):
    parts = raw.split('...')
    head = bytes.fromhex(parts[0])
    if len(parts) == 1 and len(head) != size:
        return
    remaining = head
    while len(remaining) >= 2:
        n = int.from_bytes(remaining[:2], 'little') & 2047
        if n < 2 or n > len(remaining):
            break
        yield remaining[:n]
        remaining = remaining[n:]
    if len(parts) != 2 or len(head) != 16 or head[1] & 192 != 128:
        return
    tail = bytes.fromhex(parts[1])
    if len(tail) != 16:
        return
    # Steam abbreviates aggregates. A final 20-byte frame still exposes all
    # 16 bytes of its checked body. Never accept a counter without the CRC.
    rest = size - (int.from_bytes(head[:2], 'little') & 2047)
    counter = int.from_bytes(head[2:4], 'big')
    if rest >= 14 and tail[2:4] == b'\x0e\x80':
        yield tail[2:]
    if counter <= 64 and rest >= 20:
        for delta in range(1, min(15, 1+(rest-20)//8)+1):
            yield b'\x14\x80' + (counter+delta).to_bytes(2, 'big') + tail


class Opening:
    def __init__(self):
        self.lobby = None
        self.nonces = {}
        self.pending = set()
        self.hits = set()
        self.started = 0
        self.opened = None
        self.invalid = False

    def feed(self, line):
        if 'nightreign.exe:' not in line:
            return
        if 'LeaveLobby(' in line:
            self.__init__()
            return
        match = LOBBY.search(line)
        if match:
            lobby = int(match[1])
            if self.lobby not in (None, lobby):
                self.__init__()
            self.lobby = lobby
            return
        if 'EndAuthSession(' in line:
            m = re.search(r'\[U:1:(\d+)\]', line)
            if m and str(BASE + int(m[1])) in self.nonces:
                self.__init__()
            return
        inbound = 'ReadP2PPacket( 1201, 30,' in line
        if not inbound and not ('SendP2PPacket(' in line and ', 30, )' in line):
            return
        if '= 1,' not in line or self.invalid:
            return
        match = PACKET.search(line)
        if not match or not 0 < int(match[1]) < 2**32 or not 14 <= int(match[2]) <= 1200:
            return
        peer = str(BASE + int(match[1]))
        for b in fragments(match[3], int(match[2])):
            if len(b) == 14 and b[1] & 64:
                nonce = int.from_bytes(b[2:6], 'big')
                if not nonce:
                    continue
                if not self.started:
                    self.started = time.monotonic()
                    self.opened = time.time()
                pair = self.nonces.setdefault(peer, {})
                if pair.get(inbound, nonce) != nonce or len(self.nonces) > 2:
                    self.invalid = True
                    return
                pair[inbound] = nonce
            elif (peer in self.nonces and len(b) in (14, 20) and b[1] & 192 == 128
                  and int.from_bytes(b[2:4], 'big') <= 80):
                self.pending.add((peer, inbound, b))

    def resolve(self, exe):
        if len(self.pending) > 1024:
            self.invalid = True
        if self.invalid or not self.lobby or not self.started or time.monotonic()-self.started > 240:
            return
        batch, keys = [], []
        for peer, inbound, b in sorted(self.pending):
            pair = self.nonces[peer]
            if len(set(pair.values())) != 2:
                continue
            hi, lo = sorted(pair.values(), reverse=True)
            iv = struct.pack('>IIQ', hi, lo, int.from_bytes(b[2:4], 'big') << 16)
            batch.append((iv, b[4:]))
            keys.append((peer, inbound, b))
        for i in range(0, len(batch), 96):
            for key, plain in zip(keys[i:i+96], decode_batch(exe, batch[i:i+96])):
                self.pending.discard(key)
                if zlib.crc32(plain[4:]) != int.from_bytes(plain[:4], 'little'):
                    continue
                hit = slot(plain[4:], key[1])
                if hit:
                    self.hits.add((key[0], *hit))
        if len(self.nonces) != 2 or any(len(set(p.values())) != 2 for p in self.nonces.values()):
            return
        if not self.hits:
            return
        token = hashlib.sha256(repr(sorted((k, sorted(v.items())) for k,v in self.nonces.items())).encode()).hexdigest()
        return dict(opened=self.opened, lobby=self.lobby, peers=sorted(self.nonces), hits=sorted(self.hits), token=token)


class SlotReader:
    """Called on the existing bridge worker, never on the Tk event loop."""
    def __init__(self):
        self.exe = Path(__file__).resolve().parent/'bin/Omnitreign.Decoder.exe'
        self.original = self.added = self.steam = None
        self.pid = None
        self.reset()

    def reset(self):
        self.opening = Opening()
        self.offset = 0
        self.partial = b''
        self.anchor = b''

    def change(self, value):
        from native_paths import native_path
        bridge = Path(__file__).resolve().parent/'bin/PeerBridge-overlay-r4.exe'
        subprocess.Popen([native_path(bridge,config=True), '--set-logging', value],
                         creationflags=subprocess.CREATE_NO_WINDOW)

    def close(self):
        if self.added:
            try:
                with (self.steam/'logs/console_log.txt').open('rb') as f:
                    f.seek(max(0, f.seek(0, 2)-4194304))
                    for line in reversed(f.read().splitlines()):
                        if b'IPC logging has been stopped' in line:
                            break
                        m = re.search(rb'Started IPC logging for ([A-Za-z0-9_,]+)\.', line)
                        if m:
                            if m[1].decode() == self.added:
                                self.change(self.original)
                            break
            except OSError:
                pass
        self.__init__()

    def poll(self, item, locked):
        import winreg
        if self.pid != item['gamePid']:
            self.close()
            self.pid = item['gamePid']
        if locked:
            if self.added:
                self.close()
            return
        if not self.exe.is_file():
            return
        active = item.get('activeFilter') or ''
        if not active or not re.fullmatch('[A-Za-z0-9_,]+', active):
            return
        if self.steam is None:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                self.steam = Path(winreg.QueryValueEx(key, 'SteamPath')[0])
        path = self.steam/'logs/ipc_SteamClient.log'
        if not set(METHODS).issubset(active.split(',')):
            if not self.added or (active == self.original and time.monotonic()-self.changed > 12):
                self.changed = time.monotonic()
                self.original = active
                self.added = ','.join(dict.fromkeys([*active.split(','), *METHODS]))
                self.change(self.added)
                self.reset()
            return
        if self.added and active != self.added:
            self.added = None
        with path.open('rb') as f:
            end = f.seek(0, 2)
            if not self.added and self.offset == 0:
                self.offset = end  # never replay old sessions at startup
            f.seek(max(0,self.offset-len(self.anchor)))
            if end < self.offset or f.read(len(self.anchor)) != self.anchor:
                self.reset()
            if end-self.offset > 4194304:
                self.reset()
                self.offset = end
                return
            f.seek(self.offset)
            chunk = f.read(end-self.offset)
            self.offset = f.tell()
            self.anchor = (self.anchor+chunk)[-48:]
        lines = (self.partial+chunk).split(b'\n')
        self.partial = lines.pop()[-8192:]
        for raw in lines:
            if b'nightreign.exe:' in raw:
                self.opening.feed(raw.decode('ascii','ignore'))
        return self.opening.resolve(self.exe)
