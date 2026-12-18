"""Web controls for the small, input-free result-response listener."""
import ctypes,json,os,subprocess,sys,time,uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent/'manual-steam-collector'

def state_dir():
 session=os.environ.get('NIGHTREIGN_PORTABLE_SESSION')
 return Path(os.environ.get('NIGHTREIGN_MANUAL_STEAM_STATE',str(Path(session)/'extra/manual-steam' if session else Path(os.environ['LOCALAPPDATA'])/'NightreignManualSteam')))

def read(path,default):
 for attempt in range(3):
  try:return json.loads(path.read_text('utf8'))
  except FileNotFoundError:return default
  except (OSError,ValueError):
   if attempt==2:return default
   time.sleep(.005)

def alive(pid):
 if not pid:return False
 k=ctypes.windll.kernel32;k.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_bool,ctypes.c_ulong];k.OpenProcess.restype=ctypes.c_void_p
 k.GetExitCodeProcess.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)];k.CloseHandle.argtypes=[ctypes.c_void_p]
 handle=k.OpenProcess(0x1000,False,int(pid))
 if not handle:return k.GetLastError()==5
 try:
  code=ctypes.c_ulong();return bool(k.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
 finally:k.CloseHandle(handle)

def records(module):
 from libraries import contexts,qualify
 result=[]
 for instance in contexts(module):
  with instance.LOCK:
   result.extend({**{k:r.get(k,'') for k in ('name','role','identity','boss','steamId')},'id':qualify(instance.LIBRARY_KIND,r['id'])} for r in instance.DATA)
 return {'records':result}

def payload(module):
 from recent_sync import get_config
 folder=state_dir();active=read(folder/'web-active.json',{});job=Path(active['job']) if active.get('job') else None
 status=read(job/'web-status.json',{}) if job else {}
 if active and not alive(active.get('pid')) and status.get('state') in ('starting','listening','draining'):
  status={**status,'state':'stopped','error':'游戏连接组件已退出，可以重新连接'}
 return {**status,'state':status.get('state','stopped'),'defaultSavePath':get_config(module)['savePath']}

def post(module,action,port,options=None):
 folder=state_dir();folder.mkdir(parents=True,exist_ok=True)
 active=read(folder/'web-active.json',{});job=Path(active['job']) if active.get('job') else None
 if action=='prepare':
  if alive(active.get('pid')) and payload(module)['state'] in ('starting','listening','draining'):return payload(module)
  from recent_sync import get_config,validate_path
  validate_path(get_config(module)['savePath'])
  job=folder/'web-jobs'/uuid.uuid4().hex[:16];job.mkdir(parents=True)
  (job/'web-status.json').write_text(json.dumps({'state':'starting','created':time.time()}),encoding='utf8')
  (folder/'web-active.json').write_text(json.dumps({'pid':0,'job':str(job)}),encoding='utf8')
  return {'state':'starting','job':str(job),'stateDir':str(folder)}
 if action=='start':
  if alive(active.get('pid')) and payload(module)['state'] in ('starting','listening','draining'):return payload(module)
  from recent_sync import get_config,validate_path
  validate_path(get_config(module)['savePath'])
  job=folder/'web-jobs'/uuid.uuid4().hex[:16];job.mkdir(parents=True)
  (job/'web-status.json').write_text(json.dumps({'state':'starting','created':time.time()}),encoding='utf8')
  args=[str(Path(sys.executable).with_name('pythonw.exe')),str(ROOT/'web_listener.py'),'--url',f'http://127.0.0.1:{port}','--job',str(job),'--state',str(folder),'--parent',str(os.getpid())]
  if (options or {}).get('showOverlay') is False:args.append('--hidden')
  with (job/'worker.log').open('a',encoding='utf8') as log:
   process=subprocess.Popen(args,stdout=log,stderr=log,cwd=ROOT,creationflags=subprocess.CREATE_NO_WINDOW)
  (folder/'web-active.json').write_text(json.dumps({'pid':process.pid,'job':str(job)}),encoding='utf8')
  return {'state':'starting','defaultSavePath':get_config(module)['savePath']}
 if action not in ('stop','toggle','retry','reload'):raise ValueError('未知的连接操作')
 if job and alive(active.get('pid')):(job/action).touch()
 return payload(module)
