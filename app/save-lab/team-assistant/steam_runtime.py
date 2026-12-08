"""Obtain the API runtime from the user's installed game; never modify game files."""
import ctypes,os,uuid
from ctypes import wintypes as W
from pathlib import Path
from save_locator import _registry,parse_vdf

def process_executable(pid):
 if not pid:return None
 kernel=ctypes.windll.kernel32
 kernel.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];kernel.OpenProcess.restype=W.HANDLE
 kernel.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,ctypes.POINTER(W.DWORD)]
 kernel.CloseHandle.argtypes=[W.HANDLE]
 handle=kernel.OpenProcess(0x1000,False,pid)
 if not handle:return None
 try:
  size=W.DWORD(32768);value=ctypes.create_unicode_buffer(size.value)
  return Path(value.value) if kernel.QueryFullProcessImageNameW(handle,0,value,ctypes.byref(size)) else None
 finally:kernel.CloseHandle(handle)

def installed_candidates():
 value=_registry('HKEY_CURRENT_USER\\Software\\Valve\\Steam','SteamPath')
 if not value:return []
 steam=Path(str(value));libraries=[steam]
 try:
  vdf=parse_vdf((steam/'steamapps/libraryfolders.vdf').read_text('utf-8-sig'))
  folders=next((v for k,v in vdf.items() if k.lower()=='libraryfolders'),{})
  for key,value in folders.items():
   path=value.get('path') if isinstance(value,dict) else value if key.isdigit() else None
   if path and Path(path) not in libraries:libraries.append(Path(path))
 except (OSError,ValueError,UnicodeError,AttributeError):pass
 results=[]
 for library in libraries:
  try:
   data=parse_vdf((library/'steamapps/appmanifest_2622380.acf').read_text('utf-8-sig'))
   app=next((v for k,v in data.items() if k.lower()=='appstate'),{});directory=app.get('installdir','')
   if not directory or Path(directory).name!=directory:continue
   results.append(library/'steamapps/common'/directory/'Game/steam_api64.dll')
  except (OSError,ValueError,UnicodeError,AttributeError):pass
 return results

def ensure(binary_dir,pid=0):
 dest=Path(binary_dir)/'steam_api64.dll'
 if dest.is_file():return dest
 executable=process_executable(pid);sources=[]
 if executable and executable.name.lower()=='nightreign.exe':sources.append(executable.parent/'steam_api64.dll')
 sources.extend(installed_candidates())
 for source in dict.fromkeys(sources):
  try:
   before=source.stat();raw=source.read_bytes();after=source.stat()
   if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or not 1024<=len(raw)<=16*1024*1024 or raw[:2]!=b'MZ':continue
  except OSError:continue
  dest.parent.mkdir(parents=True,exist_ok=True);temp=dest.with_name(dest.name+'.'+uuid.uuid4().hex+'.tmp')
  try:temp.write_bytes(raw);os.replace(temp,dest)
  finally:temp.unlink(missing_ok=True)
  return dest
 raise ValueError('未找到游戏自带的Steam连接组件，请先安装并启动黑夜君临后重连')
