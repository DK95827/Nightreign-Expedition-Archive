"""Read-only native process inventory, shared with the result listener's method."""
import csv,ctypes,json,subprocess,time
from ctypes import wintypes as W
from pathlib import Path

class _ProcessEntry32(ctypes.Structure):
    _fields_=[('dwSize',W.DWORD),('cntUsage',W.DWORD),('th32ProcessID',W.DWORD),('th32DefaultHeapID',ctypes.c_size_t),('th32ModuleID',W.DWORD),('cntThreads',W.DWORD),('th32ParentProcessID',W.DWORD),('pcPriClassBase',W.LONG),('dwFlags',W.DWORD),('szExeFile',W.WCHAR*260)]

def process_ids(name):
    """Return process IDs for an executable name using a Toolhelp snapshot."""
    kernel=ctypes.windll.kernel32
    kernel.CreateToolhelp32Snapshot.argtypes=[W.DWORD,W.DWORD];kernel.CreateToolhelp32Snapshot.restype=W.HANDLE
    kernel.Process32FirstW.argtypes=[W.HANDLE,ctypes.POINTER(_ProcessEntry32)];kernel.Process32FirstW.restype=W.BOOL
    kernel.Process32NextW.argtypes=[W.HANDLE,ctypes.POINTER(_ProcessEntry32)];kernel.Process32NextW.restype=W.BOOL
    kernel.CloseHandle.argtypes=[W.HANDLE]
    handle=kernel.CreateToolhelp32Snapshot(2,0)
    if not handle or handle==ctypes.c_void_p(-1).value:raise OSError('无法读取进程列表')
    wanted=name.lower();ids=set()
    try:
        row=_ProcessEntry32();row.dwSize=ctypes.sizeof(row)
        found=kernel.Process32FirstW(handle,ctypes.byref(row))
        while found:
            if row.szExeFile.lower()==wanted:ids.add(int(row.th32ProcessID))
            found=kernel.Process32NextW(handle,ctypes.byref(row))
    finally:
        kernel.CloseHandle(handle)
    return sorted(ids)

def _tasklist_game_ids():
    result=subprocess.run(['tasklist','/FI','IMAGENAME eq nightreign.exe','/FO','CSV','/NH'],capture_output=True,encoding='utf8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW,timeout=8,check=True)
    return sorted({int(row[1]) for row in csv.reader(result.stdout.splitlines()) if len(row)>1 and row[0].lower()=='nightreign.exe' and row[1].isdigit()})

def discover():
    try:
        ids=process_ids('nightreign.exe')
    except OSError:
        ids=_tasklist_game_ids()
    return {'gamePid':ids[0] if len(ids)==1 else 0,'gameProcessIds':ids,'observedAt':time.time()}

def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value),encoding='utf8');temp.replace(path)
