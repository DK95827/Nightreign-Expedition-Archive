"""Web-managed listener and pending overlay. No Tk settings, OCR or game input."""
import argparse,ctypes,json,os,subprocess,sys,time,traceback
from pathlib import Path
from model import api,atomic,read,load_save,pending
from listener import alive,lock
from realtime_response import CaptureSignal,latency_log

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'team-assistant'))
from wpf_overlay import WpfOverlay

def launch_listener(job,state,snapshot,records):
 request={'stateDir':str(state),'snapshot':snapshot,'records':[{'id':r['id'],'steamId':r.get('steamId','')} for r in records], 'parentPid':os.getpid(),'previewSeconds':1}
 atomic(job/'request.json',request);atomic(job/'status.json',{'state':'starting','created':time.time()})
 from game_connection import elevate,NAME
 if not elevate('listener',request=job/'request.json'):raise ValueError(NAME+'的管理员授权被取消；主窗口无需管理员权限')

def run(args):
 from sync_pipeline import SyncPipeline,progress
 job=args.job;state=args.state;surface=None;pipeline=None;status={'state':'starting'}
 settings=read(state/'settings.json',{});visible=getattr(args,'hidden',False) is not True;render_key=None;last_signature=None;captures={};last_child={};failure_message=None;last_ack=None;last_ack_ms=None
 reload_error='';reloading=False;refreshed=0
 focus_flag=state/('desktop-active-'+str(args.parent))
 signal=CaptureSignal(job)
 def rendered(sent,event):
  now=time.time()
  latency_log(job,{'stage':'render-ready','renderToReadyMs':round(max(0,now-sent)*1000,2),
                   'eventToReadyMs':round(max(0,now-event)*1000,2)})
 def moved(x,y):
  settings.update(x=x,y=y,overlayRightMargin=surface.right_margin,overlayLeftMargin=surface.left_margin,overlayAnchorRight=surface.anchor_right);atomic(state/'settings.json',settings)
 def refresh_view(override=None,force=False):
  nonlocal status,render_key,visible,last_signature,captures,last_child,last_ack,last_ack_ms
  capture_path=state/'captures.json';child_path=job/'status.json'
  def signature(path):
   try:return path.stat().st_mtime_ns
   except OSError:return 0
  surface.show(visible and not focus_flag.exists())
  current=pipeline.snapshot();toggle=(job/'toggle').exists();retry=(job/'retry').exists()
  sig=(signature(capture_path),signature(child_path),current['version'],override,toggle,retry)
  if sig==last_signature and not force:return
  last_signature=sig;captures=read(capture_path,captures)
  if retry:(job/'retry').unlink();pipeline.retry();current=pipeline.snapshot()
  report=progress(snapshot,current['records'],captures,current['failures']);pipeline.enqueue(report.pop('ready'))
  current=pipeline.snapshot();child=read(child_path,last_child);last_child=child
  if child.get('state')=='starting' and time.time()-child.get('created',time.time())>120:child.update(state='error',error='连接游戏超时，可以重新连接')
  if child.get('state')=='listening' and child.get('pid') and not alive(child['pid']):child.update(state='error',error='游戏连接组件已退出，可以重新连接')
  if toggle:(job/'toggle').unlink();visible=not visible;surface.show(visible and not focus_flag.exists())
  status={**child,**report,'state':override or child.get('state','starting'),'savePath':snapshot['path'],'written':current['written'],
          'syncingPlayers':current['active'],'syncQueuedPlayers':current['queued'],'syncFailures':list(current['failures'].values()),
          'syncErrors':list(dict.fromkeys(p['error'] for p in current['failures'].values())),'visible':visible}
  status.update(reloading=reloading,reloadError=reload_error,refreshedAt=refreshed)
  if failure_message:status['error']=failure_message
  phase='已连接' if status['state']=='listening' else '后台写入中' if status['state']=='draining' else '已断开' if status['state']=='stopped' else '正在连接'
  title=phase+' · 待录入 '+str(status['pendingMatches'])+' 场 · 后台写入 '+str(status['syncPendingPlayers'])+' 条'
  lines=[(0,'写入失败 '+str(status['syncFailedPlayers'])+' 条','',False)] if status['syncFailedPlayers'] else []
  lines.extend((0,r['date'][5:16]+' · '+r['boss']+' · '+('深夜'+str(r['depth']) if r.get('mode')==2 else '普通'),'、'.join(dict.fromkeys(p['name'] for p in r['missing'])),False) for r in report['pending'][:8])
  if len(report['pending'])>8:lines.append((0,'另有 '+str(len(report['pending'])-8)+' 场','完整列表见主窗口“半自动补全SteamID”',False))
  if not report['pending']:lines.append((0,'账号已全部读取','主窗口写入完成后会显示“全部完成”' if report['syncPendingPlayers'] else '有写入失败，请在主窗口重试' if report['syncFailedPlayers'] else '全部完成',False))
  if status.get('error'):lines.insert(0,(0,'连接已断开',status['error'],False))
  key=json.dumps([title,lines,visible],ensure_ascii=False)
  if key!=render_key:
   captured=child.get('lastCaptureAt')
   event_at=captured-child['eventToCaptureMs']/1000 if captured and captured!=last_ack and 'eventToCaptureMs' in child else None
   surface.render(title,lines,690,{'overlayFontSize':15,'overlayTextOpacity':1,'overlayBarOpacity':.6,'overlayBackgroundOpacity':.5,'overlayInitial':'x' not in settings,**({'overlayLeftMargin':settings['overlayLeftMargin']} if 'overlayLeftMargin' in settings else {}),'overlayRightMargin':settings.get('overlayRightMargin',32)},show_details=False,event_at=event_at);render_key=key
   if captured and captured!=last_ack:
    last_ack=captured;last_ack_ms=round(max(0,time.time()-captured)*1000,2)
    status.update(captureToRenderMs=last_ack_ms,eventToRenderMs=round(last_ack_ms+child.get('eventToCaptureMs',0),2))
    latency_log(job,{'stage':'render-sent','pendingMatches':status['pendingMatches'],'captureToRenderMs':last_ack_ms,'eventToRenderMs':status['eventToRenderMs']})
  atomic(job/'web-status.json',status)
 try:
  with lock(state/'web-controller.lock'):
   config=api(args.url,'/api/sync-config');snapshot=load_save(config['savePath']);records=api(args.url,'/api/steam-sync/records')['records']
   for request in (state/'jobs').glob('*/request.json'):
    old=read(request.parent/'status.json',{})
    if old.get('state') in ('starting','listening') and alive(old.get('pid',0)):(request.parent/'stop').touch()
   for attempt in range(30):
    if not any(read(p.parent/'status.json',{}).get('state') in ('starting','listening') and alive(read(p.parent/'status.json',{}).get('pid',0)) for p in (state/'jobs').glob('*/request.json')):break
    time.sleep(.5)
   launch_listener(job,state,snapshot,records)
   surface=WpfOverlay(lambda:None,moved,settings.get('x',0),settings.get('y',24),state_dir=state);surface.on_rendered=rendered;surface.show(visible and not focus_flag.exists())
   pipeline=SyncPipeline(args.url,records,request=api);refresh_view(force=True);pipeline.start()
   while alive(args.parent) and not (job/'stop').exists():
    if (job/'reload').exists():
     (job/'reload').unlink(missing_ok=True)
     reloading=True;reload_error='';refresh_view(force=True)
     try:
      fresh=load_save(api(args.url,'/api/sync-config')['savePath'])
      if fresh['owner']!=snapshot['owner']:raise ValueError('存档账号已变化，请核对游戏账号和默认存档。')
      rows=api(args.url,'/api/steam-sync/records')['records']
      token=str(time.time_ns())
      atomic(job/'reload-input.json',{'id':token,'snapshot':fresh,'records':[{'id':r['id'],'steamId':r.get('steamId','')} for r in rows]})
      deadline=time.monotonic()+15
      while read(job/'status.json',{}).get('reloadId')!=token:
       if (job/'stop').exists() or time.monotonic()>deadline:
        failure_message='录入组件未确认刷新，请重新打开半自动补全SteamID页。'
        (job/'stop').touch()
        raise TimeoutError(failure_message)
       time.sleep(.05)
      snapshot=fresh
      with pipeline.lock:
       # Keep writes acknowledged while the new record list was in flight.
       for row in rows:
        rid=row['id']
        if rid in pipeline.saved and not row.get('steamId'):
         row['steamId']=pipeline.records.get(rid,{}).get('steamId','')
       pipeline.records={r['id']:r for r in rows}
       pipeline.version+=1
      refreshed=time.time()
     except Exception as exc:
      reload_error=str(exc)
     finally:
      reloading=False;refresh_view(force=True)
    refresh_view()
    if status['state'] in ('error','stopped'):break
    signal.wait()
 except Exception as exc:
  failure_message=str(exc);status.update(state='error',error=failure_message);atomic(job/'web-status.json',status);traceback.print_exc()
 finally:
  (job/'stop').touch()
  try:
   if pipeline:
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
     refresh_view('draining')
     if read(job/'status.json',{}).get('state') not in ('starting','listening'):break
     time.sleep(.2)
    refresh_view('draining',force=True)
    while True:
     current=pipeline.snapshot()
     if not current['queued'] and not current['active']:break
     refresh_view('draining');time.sleep(.15)
    refresh_view('error' if failure_message else 'stopped',force=True);pipeline.close()
  except Exception:
   traceback.print_exc()
  signal.close()
  if surface:surface.close()

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--url',required=True);parser.add_argument('--job',type=Path,required=True);parser.add_argument('--state',type=Path,required=True);parser.add_argument('--parent',type=int,required=True);parser.add_argument('--hidden',action='store_true')
 run(parser.parse_args())
