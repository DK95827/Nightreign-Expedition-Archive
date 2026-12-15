"""IPC-only bridge to the standalone SteamP2PInfo-style WPF text renderer."""
import json,os,subprocess,threading,time
from pathlib import Path
from native_paths import native_path

class WpfOverlay:
 def __init__(self,on_details,on_move,x,y,on_error=None,state_dir=None,on_action=None):
  self.on_action=on_action or (lambda action:None);self.on_details=on_details;self.on_move=on_move;self.on_error=on_error or (lambda message:None)
  self.x=x;self.y=y;self.right_margin=32;self.left_margin=None;self.anchor_right=True;self._dragged=False;self.width=1;self.height=1;self.visible=True;self.last_render=None;self.ready=threading.Event();self.lock=threading.RLock();self.closed=False
  self.state_dir=state_dir;self.process=None;self.failed=False;self._start()
 def _start(self):
  executable=Path(__file__).parent/'bin/OverlayHost-columns-r6.exe'
  if not executable.is_file():executable=Path(__file__).parent/'bin/OverlayHost-columns-r5.exe'
  if not executable.is_file():executable=Path(__file__).parent/'bin/OverlayHost-columns-r4.exe'
  if not executable.is_file():executable=Path(__file__).parent/'bin/OverlayHost-columns-r3.exe'
  if not executable.is_file():executable=Path(__file__).parent/'bin/OverlayHost-columns-r2.exe'
  if not executable.is_file():executable=Path(__file__).parent/'bin/OverlayHost-columns.exe'
  if not executable.is_file():executable=Path(__file__).parent/'bin/OverlayHost.exe'
  if not executable.is_file():raise FileNotFoundError('WPF浮窗组件缺失：'+str(executable))
  launch_path=native_path(executable,config=True)
  state=Path(self.state_dir or os.environ.get('NIGHTREIGN_ASSISTANT_STATE',str(Path(os.environ['LOCALAPPDATA'])/'NightreignTeamAssistant')));state.mkdir(parents=True,exist_ok=True)
  self.error_log=(state/'wpf-renderer.log').open('a',encoding='utf8')
  self.process=subprocess.Popen([launch_path,'--parent-pid',str(os.getpid())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.error_log,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
  threading.Thread(target=self._read,args=(self.process,),daemon=True,name='wpf-overlay-read').start()
 def _read(self,process):
  try:
   for line in process.stdout:
    try:message=json.loads(line)
    except ValueError:continue
    if message.get('type')=='details':self.on_details()
    elif message.get('type')=='action':self.on_action(message)
    elif message.get('type')=='moved':
     self.x=int(message['x']);self.y=int(message['y'])
     self.right_margin=int(message.get('rightMargin',self.right_margin))
     self.left_margin=int(message.get('leftMargin',self.x));self.anchor_right=bool(message.get('anchorRight',True));self._dragged=True
     if self.last_render:self.last_render['settings'].update(overlayRightMargin=self.right_margin,overlayLeftMargin=self.left_margin,overlayAnchorRight=self.anchor_right)
     if self.last_render:self.last_render.update(x=self.x,y=self.y)
     self.on_move(self.x,self.y)
    elif message.get('type')=='rendered':
     self.width=message['width'];self.height=message['height'];self.x=int(message.get('x',self.x));self.y=int(message.get('y',self.y));self.ready.set()
    elif message.get('type')=='sync-ready' and getattr(self,'on_rendered',None):
     self.on_rendered(float(message['sent']),float(message['eventAt']))
    elif message.get('type')=='error':self.on_error(message.get('error','浮窗绘制失败'))
  finally:
   process.stdout.close()
   if not self.closed:self.on_error('WPF浮窗渲染进程已退出，详情见 wpf-renderer.log')
 def _send(self,message):
  with self.lock:
   if self.closed:return
   if self.process.poll() is not None:
    if not self.failed:self.failed=True;self.on_error('浮窗组件已退出，已停止自动重启以避免反复弹窗；请关闭并重新启动工具。')
    return
   self.process.stdin.write(json.dumps(message,ensure_ascii=False)+'\n');self.process.stdin.flush()
 def position(self):return self.x,self.y
 def render(self,title,rows,max_width,settings,scale=1,show_details=True,event_at=None):
  settings={k:v for k,v in settings.items() if k.startswith('overlay')}
  if self._dragged:settings.update(overlayAnchorRight=self.anchor_right,overlayLeftMargin=self.left_margin,overlayRightMargin=self.right_margin)
  else:
   settings.setdefault('overlayRightMargin',32)
   self.anchor_right=settings.get('overlayAnchorRight',True);self.right_margin=settings['overlayRightMargin'];self.left_margin=settings.get('overlayLeftMargin')
  self.last_render={'command':'render','title':title,'rows':rows,'maxWidth':max_width,'settings':settings,'x':self.x,'y':self.y,'visible':self.visible,'showDetails':show_details}
  if event_at is not None:self.last_render.update(sent=str(time.time()),eventAt=str(event_at))
  self._send(self.last_render)
 def show(self,visible=True):
  if self.visible==visible:return
  self.visible=visible;self._send({'command':'visibility','visible':visible})
 def close(self):
  if self.closed:return
  try:
   self._send({'command':'close'});self.process.stdin.close();self.process.wait(timeout=3)
  except (OSError,subprocess.TimeoutExpired):self.process.kill();self.process.wait(timeout=3)
  finally:
   self.closed=True;self.error_log.close()
