"""Bounded WebIO response-body tracing, filtered by game PID and event ID.

Uses documented ETW interfaces. No proxy, certificates, process memory or hooks.
"""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import struct
import uuid

WEBIO='50b3e73c-9370-461d-bb9f-26f32d68887d'
RESPONSE_EVENT=129
SESSION_PREFIX='NRSteamResult-'


class GUID(C.Structure):
    _fields_=[('data',C.c_ubyte*16)]
    @classmethod
    def from_text(cls,value):return cls((C.c_ubyte*16).from_buffer_copy(uuid.UUID(value).bytes_le))


class WNODE(C.Structure):
    _fields_=[('BufferSize',W.ULONG),('ProviderId',W.ULONG),('HistoricalContext',C.c_uint64),
        ('TimeStamp',C.c_uint64),('Guid',GUID),('ClientContext',W.ULONG),('Flags',W.ULONG)]


class PROPERTIES(C.Structure):
    _fields_=[('Wnode',WNODE)]+[(name,W.ULONG) for name in (
        'BufferSize','MinimumBuffers','MaximumBuffers','MaximumFileSize','LogFileMode','FlushTimer',
        'EnableFlags','AgeLimit','NumberOfBuffers','FreeBuffers','EventsLost','BuffersWritten',
        'LogBuffersLost','RealTimeBuffersLost')]+[('LoggerThreadId',W.HANDLE),
        ('LogFileNameOffset',W.ULONG),('LoggerNameOffset',W.ULONG)]


class FILTER(C.Structure):
    _fields_=[('Ptr',C.c_uint64),('Size',W.ULONG),('Type',W.ULONG)]


class ENABLE_PARAMS(C.Structure):
    _fields_=[('Version',W.ULONG),('EnableProperty',W.ULONG),('ControlFlags',W.ULONG),
              ('SourceId',GUID),('EnableFilterDesc',C.POINTER(FILTER)),('FilterDescCount',W.ULONG)]


def properties(session,path,realtime=False):
    name=(session+'\0').encode('utf-16le');file=(str(Path(path).resolve())+'\0').encode('utf-16le')
    size=C.sizeof(PROPERTIES)+len(name)+len(file);buffer=C.create_string_buffer(size)
    prop=PROPERTIES.from_buffer(buffer)
    prop.Wnode.BufferSize=size;prop.Wnode.Guid=GUID.from_text(str(uuid.uuid4()))
    prop.Wnode.ClientContext=1;prop.Wnode.Flags=0x20000
    prop.BufferSize=64;prop.MinimumBuffers=2;prop.MaximumBuffers=8
    prop.MaximumFileSize=0 if realtime else 32;prop.LogFileMode=0x100 if realtime else 1;prop.FlushTimer=1
    prop.LoggerNameOffset=C.sizeof(PROPERTIES);prop.LogFileNameOffset=0 if realtime else prop.LoggerNameOffset+len(name)
    C.memmove(C.addressof(buffer)+prop.LoggerNameOffset,name,len(name))
    if prop.LogFileNameOffset:C.memmove(C.addressof(buffer)+prop.LogFileNameOffset,file,len(file))
    return buffer,prop


def api():
    lib=C.WinDLL('advapi32',use_last_error=True)
    lib.StartTraceW.argtypes=[C.POINTER(C.c_uint64),W.LPCWSTR,C.POINTER(PROPERTIES)]
    lib.StartTraceW.restype=W.ULONG
    lib.EnableTraceEx2.argtypes=[C.c_uint64,C.POINTER(GUID),W.ULONG,C.c_ubyte,C.c_uint64,C.c_uint64,W.ULONG,C.POINTER(ENABLE_PARAMS)]
    lib.EnableTraceEx2.restype=W.ULONG
    lib.ControlTraceW.argtypes=[C.c_uint64,W.LPCWSTR,C.POINTER(PROPERTIES),W.ULONG]
    lib.ControlTraceW.restype=W.ULONG
    return lib


class ResultTrace:
    def __init__(self,path,game_pid,realtime=False):
        if not isinstance(game_pid,int) or game_pid<=0:raise ValueError('必须指定实际游戏PID')
        self.path=Path(path).resolve();self.name=SESSION_PREFIX+uuid.uuid4().hex
        self.buffer,self.prop=properties(self.name,self.path,realtime);self.handle=C.c_uint64(0)
        self.lib=api();self.pid=game_pid;self.running=False

    def start(self,enable=True):
        status=self.lib.StartTraceW(C.byref(self.handle),self.name,C.byref(self.prop))
        if status:
            if status==5:raise PermissionError('Windows拒绝启动ETW诊断会话（错误5）；需要以管理员身份运行此诊断脚本')
            raise C.WinError(status)
        self.running=True
        if enable:self.enable()
        return self

    def enable(self):
        if not self.running:raise RuntimeError('响应监听会话未运行')
        try:
            self.pid_data=(W.ULONG*1)(self.pid)
            packed=struct.pack('<BBHH',1,0,1,RESPONSE_EVENT)
            self.event_data=C.create_string_buffer(packed,len(packed))
            self.filters=(FILTER*2)(FILTER(C.addressof(self.pid_data),C.sizeof(self.pid_data),0x80000004),
                                    FILTER(C.addressof(self.event_data),len(packed),0x80000200))
            self.params=ENABLE_PARAMS();self.params.Version=2
            self.params.EnableFilterDesc=self.filters;self.params.FilterDescCount=2
            provider=GUID.from_text(WEBIO)
            status=self.lib.EnableTraceEx2(self.handle,C.byref(provider),1,5,
                0x0000020200000000,0,0,C.byref(self.params))
            if status:raise C.WinError(status)
        except BaseException:self.stop();raise
        return self

    def stop(self):
        if not self.running:return
        status=self.lib.ControlTraceW(self.handle,self.name,C.byref(self.prop),1)
        if status not in (0,4201):raise C.WinError(status)
        self.running=False
        return {'eventsLost':self.prop.EventsLost,'buffersWritten':self.prop.BuffersWritten,
                'bufferLoss':self.prop.LogBuffersLost+self.prop.RealTimeBuffersLost}

    def flush(self):
        if not self.running:raise RuntimeError('响应监听会话未运行')
        status=self.lib.ControlTraceW(self.handle,self.name,C.byref(self.prop),3)
        if status:raise C.WinError(status)
        return {'eventsLost':self.prop.EventsLost,'buffersWritten':self.prop.BuffersWritten,
                'bufferLoss':self.prop.LogBuffersLost+self.prop.RealTimeBuffersLost}


def stop_named_session(name):
    # A watchdog may only stop one of our own uniquely named diagnostic sessions.
    suffix=name.removeprefix(SESSION_PREFIX)
    if not name.startswith(SESSION_PREFIX) or len(suffix)!=32 or any(c not in '0123456789abcdef' for c in suffix):
        raise ValueError('拒绝停止非本工具的ETW会话')
    buffer,prop=properties(name,Path.cwd()/'unused.etl')
    status=api().ControlTraceW(0,name,C.byref(prop),1)
    if status not in (0,4201):raise C.WinError(status)


if __name__=='__main__':
    import argparse,time
    parser=argparse.ArgumentParser();parser.add_argument('--watchdog-session',required=True)
    parser.add_argument('--seconds',type=int,default=180)
    args=parser.parse_args()
    if not 1<=args.seconds<=300:raise ValueError('诊断最长300秒')
    time.sleep(args.seconds);stop_named_session(args.watchdog_session)
