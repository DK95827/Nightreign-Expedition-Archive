"""Windows taskbar identity, relaunch metadata and shortcut identity; stdlib only."""
import ctypes,subprocess,sys,uuid
from ctypes import wintypes as W

ASSISTANT_ID='Nightreign.ExpeditionArchive.Assistant'
PORTABLE_ID='Nightreign.ExpeditionArchive.Portable'
class GUID(ctypes.Structure):
 _fields_=[('bytes',ctypes.c_ubyte*16)]
 def __init__(self,value):super().__init__();ctypes.memmove(ctypes.byref(self),uuid.UUID(value).bytes_le,16)
class KEY(ctypes.Structure):_fields_=[('fmtid',GUID),('pid',W.DWORD)]
class VALUE_UNION(ctypes.Union):_fields_=[('text',W.LPWSTR),('raw',ctypes.c_ubyte*16)]
class VALUE(ctypes.Structure):_fields_=[('vt',W.USHORT),('r1',W.USHORT),('r2',W.USHORT),('r3',W.USHORT),('value',VALUE_UNION)]
IID='886d8eeb-8cf2-4446-8d02-cdba1dbdcf99'
FMT='9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3'
def set_process_identity(app_id=ASSISTANT_ID):
 fn=ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID;fn.argtypes=[W.LPCWSTR];fn.restype=ctypes.c_long
 hr=fn(app_id)
 if hr<0:raise OSError(hr,'Unable to set taskbar application identity')

def _method(store,index,restype,*args):
 table=ctypes.cast(store,ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
 return ctypes.WINFUNCTYPE(restype,ctypes.c_void_p,*args)(table[index])

def _properties(target,values=None,window=False):
 ole=ctypes.windll.ole32;initialized=ole.CoInitializeEx(None,2) in (0,1);store=ctypes.c_void_p();iid=GUID(IID)
 try:
  if window:
   fn=ctypes.windll.shell32.SHGetPropertyStoreForWindow;fn.argtypes=[W.HWND,ctypes.POINTER(GUID),ctypes.POINTER(ctypes.c_void_p)];hr=fn(target,ctypes.byref(iid),ctypes.byref(store))
  else:
   fn=ctypes.windll.shell32.SHGetPropertyStoreFromParsingName;fn.argtypes=[W.LPCWSTR,ctypes.c_void_p,W.DWORD,ctypes.POINTER(GUID),ctypes.POINTER(ctypes.c_void_p)];hr=fn(str(target),None,2 if values is not None else 0,ctypes.byref(iid),ctypes.byref(store))
  if hr<0:raise OSError(hr,'Unable to access application identity properties')
  if values is None:
   value=VALUE();key=KEY(GUID(FMT),5);hr=_method(store,5,ctypes.c_long,ctypes.POINTER(KEY),ctypes.POINTER(VALUE))(store,ctypes.byref(key),ctypes.byref(value))
   try:return value.value.text if hr>=0 and value.vt==31 else None
   finally:ole.PropVariantClear(ctypes.byref(value))
  for pid,text in values:
   key=KEY(GUID(FMT),pid);buffer=ctypes.create_unicode_buffer(text);value=VALUE();value.vt=31;value.value.text=ctypes.cast(buffer,W.LPWSTR)
   hr=_method(store,6,ctypes.c_long,ctypes.POINTER(KEY),ctypes.POINTER(VALUE))(store,ctypes.byref(key),ctypes.byref(value))
   if hr<0:raise OSError(hr,'Unable to save application identity')
  hr=_method(store,7,ctypes.c_long)(store)
  if hr<0:raise OSError(hr,'Unable to commit application identity')
  return True
 finally:
  if store:_method(store,2,W.ULONG)(store)
  if initialized:ole.CoUninitialize()

def window_handle(root):
 fn=ctypes.windll.user32.GetAncestor;fn.argtypes=[W.HWND,W.UINT];fn.restype=W.HWND
 return fn(root.winfo_id(),2) or root.winfo_id()

def apply_window_identity(root,icon,app_id=ASSISTANT_ID,command=None):
 root.iconbitmap(default=str(icon));root.iconbitmap(str(icon))
 values=[]
 if command:values.append((2,command))
 values.extend([(3,str(icon)+',0'),(5,app_id)])
 return _properties(window_handle(root),values,True)

def read_window_identity(root):return _properties(window_handle(root),window=True)
def set_shortcut_identity(path,app_id=ASSISTANT_ID):return _properties(path,[(5,app_id)])
def read_shortcut_identity(path):return _properties(path)
