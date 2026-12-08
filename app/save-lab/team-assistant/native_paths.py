"""Use existing Windows short names before legacy CLR path buffers overflow."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path


def _short_existing(path):
 if os.name!='nt':return ''
 function=ctypes.WinDLL('kernel32',use_last_error=True).GetShortPathNameW
 function.argtypes=[wintypes.LPCWSTR,wintypes.LPWSTR,wintypes.DWORD]
 function.restype=wintypes.DWORD
 buffer=ctypes.create_unicode_buffer(32768)
 size=function(str(path),buffer,len(buffer))
 return buffer.value if 0<size<len(buffer) else ''


def native_path(path,*,config=False):
 value=os.path.abspath(str(path));reserve=7 if config else 0
 if len(value)+reserve<260:return value
 parent=Path(value);tail=[]
 while not parent.exists() and parent.parent!=parent:
  tail.insert(0,parent.name);parent=parent.parent
 short=_short_existing(parent)
 candidate=os.path.join(short,*tail) if short else ''
 if candidate and len(candidate)+reserve<260:return candidate
 raise ValueError('程序所在路径过长，Windows组件无法启动。请关闭工具，将整个程序文件夹放到较短路径（例如 D:\\出击档案）后重新打开；数据无需重新迁移。')
