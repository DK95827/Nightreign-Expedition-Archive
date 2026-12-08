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

 folder.mkdir(parents=True,exist_ok=True);context=folder/('elevation-context-'+uuid.uuid4().hex+'.json')

 context.write_text(json.dumps({'environment':{k:v for k,v in os.environ.items() if k.startswith('NIGHTREIGN_')}},ensure_ascii=False),'utf8')

 args+=['--context',native_path(context)]

 shell=ctypes.windll.shell32.ShellExecuteW

 shell.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_int];shell.restype=ctypes.c_void_p

 try:result=shell(None,'runas',native_path(EXE,config=True),subprocess.list2cmdline(args),str(EXE.parent),0)

 except BaseException:context.unlink(missing_ok=True);raise

 if not result or result<=32:context.unlink(missing_ok=True)

 return bool(result and result>32)

