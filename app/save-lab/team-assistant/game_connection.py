"""Request elevation through an explicitly named, fixed-purpose application."""

import ctypes,os,subprocess,sys,json,uuid

from pathlib import Path
from native_paths import native_path

NAME='黑夜君临 · 出击档案－游戏连接'

EXE=Path(__file__).resolve().parent/'bin'/('黑夜君临出击档案-游戏连接.exe')



def command(mode, *, request=None,parent_pid=None):

 if mode=='listener' and request is not None:args=['--request',native_path(Path(request).resolve())]

 elif mode=='assistant' and type(parent_pid) is int and parent_pid>0:args=['--parent-pid',str(parent_pid)]

 else:raise ValueError('游戏连接组件的启动参数无效')

 python=Path(sys.executable).with_name('pythonw.exe')

 return ['--python',native_path(python),'--mode',mode,*args]



def elevate(mode, **kwargs):

 args=command(mode,**kwargs)

 if not EXE.is_file():raise ValueError(NAME+'组件缺失，请更新完整程序文件夹')

 folder=Path(kwargs['request']).resolve().parent if mode=='listener' else Path(os.environ.get('NIGHTREIGN_ASSISTANT_STATE',Path(os.environ['LOCALAPPDATA'])/'NightreignTeamAssistant'))

 # Legacy .NET expands 8.3 aliases before enforcing MAX_PATH.
 if mode=='listener' and folder.parent.name=='web-jobs':
  folder=folder.parent.parent
 folder.mkdir(parents=True,exist_ok=True)
 name='elevation-context-'+uuid.uuid4().hex+'.json'
 if len(str(folder/name).encode('utf-16-le'))>=500:name='c-'+uuid.uuid4().hex[:20]+'.json'
 context=folder/name

 context.write_text(json.dumps({'environment':{k:v for k,v in os.environ.items() if k.startswith('NIGHTREIGN_')}},ensure_ascii=False),'utf8')

 try:args+=['--context',native_path(context)]
 except BaseException:context.unlink(missing_ok=True);raise

 shell=ctypes.windll.shell32.ShellExecuteW

 shell.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_int];shell.restype=ctypes.c_void_p

 verb='open' if mode=='listener' and getattr(ctypes.windll.shell32,'IsUserAnAdmin',lambda:False)() else 'runas'
 try:result=shell(None,verb,native_path(EXE,config=True),subprocess.list2cmdline(args),str(EXE.parent),0)

 except BaseException:context.unlink(missing_ok=True);raise

 if not result or result<=32:context.unlink(missing_ok=True)

 return bool(result and result>32)

