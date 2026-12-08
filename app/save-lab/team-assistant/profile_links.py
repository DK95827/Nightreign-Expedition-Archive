"""Desktop profile routing; web-page anchors remain ordinary HTTPS links."""
import ctypes,os,re,webbrowser
from ctypes import wintypes as W

class PROCESSENTRY32(ctypes.Structure):
 _fields_=[('dwSize',W.DWORD),('cntUsage',W.DWORD),('th32ProcessID',W.DWORD),('th32DefaultHeapID',ctypes.c_size_t),('th32ModuleID',W.DWORD),('cntThreads',W.DWORD),('th32ParentProcessID',W.DWORD),('pcPriClassBase',W.LONG),('dwFlags',W.DWORD),('szExeFile',W.WCHAR*260)]

def steam_running():
 kernel=ctypes.windll.kernel32
 kernel.CreateToolhelp32Snapshot.argtypes=[W.DWORD,W.DWORD];kernel.CreateToolhelp32Snapshot.restype=W.HANDLE
 kernel.Process32FirstW.argtypes=[W.HANDLE,ctypes.POINTER(PROCESSENTRY32)];kernel.Process32FirstW.restype=W.BOOL
 kernel.Process32NextW.argtypes=[W.HANDLE,ctypes.POINTER(PROCESSENTRY32)];kernel.Process32NextW.restype=W.BOOL
 kernel.CloseHandle.argtypes=[W.HANDLE]
 handle=kernel.CreateToolhelp32Snapshot(2,0)
 if not handle or handle==ctypes.c_void_p(-1).value:return False
 try:
  row=PROCESSENTRY32();row.dwSize=ctypes.sizeof(row)
  found=kernel.Process32FirstW(handle,ctypes.byref(row))
  while found:
   if row.szExeFile.lower()=='steam.exe':return True
   found=kernel.Process32NextW(handle,ctypes.byref(row))
  return False
 finally:kernel.CloseHandle(handle)

def open_external(sid):
 sid=str(sid)
 if not re.fullmatch(r'7656119\d{10}',sid):raise ValueError('SteamID格式无效')
 if steam_running():
  try:os.startfile('steam://url/SteamIDPage/'+sid);return 'steam'
  except OSError:pass
 try:return 'browser' if webbrowser.open('https://steamcommunity.com/profiles/'+sid+'/') else 'failed'
 except OSError:return 'failed'
