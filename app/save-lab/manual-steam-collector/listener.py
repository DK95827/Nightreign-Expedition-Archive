"""Explicitly started ETW listener. Never sends game input or writes game saves."""
import argparse
import ctypes
from ctypes import wintypes as W
import hashlib
import json
import shutil
from pathlib import Path
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from model import atomic,read,calibrated,process
from result_response_parser import parse_parts
from winhttp_result_trace import ResultTrace,stop_named_session
from realtime_response import CaptureSignal,Reader,Assembler,READER,FLUSH_SECONDS,POLL_SECONDS,latency_log

ROOT=Path(__file__).resolve().parent


def game():
    found=subprocess.run(['tasklist','/FI','IMAGENAME eq nightreign.exe','/FO','CSV','/NH'],capture_output=True,encoding='utf8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW,check=True)
    import csv
    rows=[r for r in csv.reader(found.stdout.splitlines()) if len(r)>1 and r[0].lower()=='nightreign.exe']
    if len(rows)!=1:raise ValueError('请先启动游戏；需要唯一的 Nightreign 游戏进程')
    pid=int(rows[0][1]);kernel=ctypes.windll.kernel32
    kernel.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];kernel.OpenProcess.restype=W.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,ctypes.POINTER(W.DWORD)]
    kernel.CloseHandle.argtypes=[W.HANDLE]
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:raise ctypes.WinError()
    try:
        buf=ctypes.create_unicode_buffer(32768);size=W.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(handle,0,buf,ctypes.byref(size)):raise ctypes.WinError()
        return pid,Path(buf.value)
    finally:kernel.CloseHandle(handle)


def alive(pid):
    kernel=ctypes.windll.kernel32
    kernel.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];kernel.OpenProcess.restype=W.HANDLE
    kernel.GetExitCodeProcess.argtypes=[W.HANDLE,ctypes.POINTER(W.DWORD)];kernel.CloseHandle.argtypes=[W.HANDLE]
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:return kernel.GetLastError()==5
    try:
        code=W.DWORD()
        if not kernel.GetExitCodeProcess(handle,ctypes.byref(code)):return True
        return code.value==259
    finally:kernel.CloseHandle(handle)


@contextmanager
def lock(path):
    import msvcrt
    with path.open('a+b') as handle:
        if handle.tell()==0:handle.write(b'0');handle.flush()
        handle.seek(0)
        try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:raise ValueError('已有手动战果采集器正在监听') from exc
        try:yield
        finally:handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)


def decode(path,pid):
    output=path.with_suffix('.jsonl')
    script=(ROOT/'decode_result_trace.ps1').read_text('utf8')
    import os
    env=dict(os.environ,NR_RESULT_TRACE=str(path),NR_RESULT_OUTPUT=str(output),NR_RESULT_PROCESS=str(pid))
    command='& {\n'+script+'\n} -TracePath $env:NR_RESULT_TRACE -OutputPath $env:NR_RESULT_OUTPUT -GameProcessId ([int]$env:NR_RESULT_PROCESS)'
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],env=env,capture_output=True,encoding='utf8',errors='replace',timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:raise ValueError('响应解析失败：'+result.stderr[-500:])
    return [item['result'] for item in parse_parts([json.loads(line) for line in output.read_text('utf8').splitlines() if line.strip()])]


def preview(trace,job):
    statistics=trace.flush()
    path=job/'segment-preview.etl'
    shutil.copyfile(trace.path,path)
    return path,statistics


def response_key(result):
    return json.dumps([result.get('multi_game_id'),result.get('player_info_list')],sort_keys=True,separators=(',',':'))


def run(request):
    job=Path(request).resolve().parent;config=read(request,{})
    if config.get('kind')=='import-steam-sync':
        from import_steam_sync_worker import run as run_import_sync
        return run_import_sync(config)
    state_dir=Path(config['stateDir']);capture_path=state_dir/'captures.json';proof_path=state_dir/'calibration.json'
    status={'state':'starting','pid':__import__('os').getpid(),'newLinks':0,'responses':0}
    signal=CaptureSignal(job)
    active=None;old=None;stream=None;received={};last_team_signature=None
    def save():atomic(job/'status.json',status)
    def sessions():atomic(job/'sessions.json',[trace.name for trace in (active,old) if trace and trace.running])
    def accept(results,team,statistics,timing=None):
        nonlocal proof,last_team_signature
        new=any(response_key(result) not in received for result in results)
        team_changed=bool(team and team[-1]['signature']!=last_team_signature)
        if not new and not team_changed:return
        if team and team[-1]['signature']!=last_team_signature:
            current=team[-1];last_team_signature=current['signature']
            atomic(state_dir/'current-team-session.json',{**current,'gamePid':pid,'observedAt':time.time()})
            status['currentTeamLobbyId']=current['lobbyId']
        for result in results:received[response_key(result)]=result
        report=process(list(received.values()),config['snapshot'],config['records'],captures,status['calibrated'])
        status.update(calibrated=report['calibrated'],responses=len(received),newLinks=status['newLinks']+report['added'],warnings=report['errors'],matchIssues=report['matchIssues'],unmatchedResponses=report['unmatchedResponses'])
        status.pop('previewError',None)
        captured=time.time();status.update(lastCaptureAt=captured,lastDecodedAt=captured,traceStatistics=statistics)
        if timing:
            status.update(eventToCaptureMs=round(max(0,captured-timing['eventAt'])*1000,2),readerToCaptureMs=round(max(0,captured-timing['readerAt'])*1000,2))
        status['waitingForResponse']=status['responses']==0 and status.get('decodeCycles',0)>=3
        if report['proof']:
            proof={**report['proof'],'exeSha':exe_sha};atomic(proof_path,proof)
        atomic(capture_path,captures);save();signal.notify()
        if timing:latency_log(job,{'stage':'capture','responses':len(received),**{k:status[k] for k in ('eventToCaptureMs','readerToCaptureMs')}})
    def consume(path,statistics):
        results=decode(path,pid)
        from team_sessions import extract
        parts_path=path.with_suffix('.jsonl')
        team=extract([json.loads(line) for line in parts_path.read_text('utf8').splitlines() if line.strip()])
        diagnostic_path=Path(str(path.with_suffix('.jsonl'))+'.diagnostic.json')
        diagnostic=read(diagnostic_path,{})
        status.update(decodeCycles=status.get('decodeCycles',0)+1,responseEvents=diagnostic.get('responseEvents',0),lastTraceEvents=diagnostic.get('totalEvents',0))
        accept(results,team,statistics);save()
        # Only delete our own successfully decoded temporary trace and JSONL.
        for item in (path,path.with_suffix('.jsonl'),diagnostic_path):
            if item.parent==job and item.name.startswith('segment-'):item.unlink(missing_ok=True)
    try:
        if not ctypes.windll.shell32.IsUserAnAdmin():raise PermissionError('需要管理员权限启动 Windows 响应监听')
        with lock(state_dir/'listener.lock'):
            pid,exe=game();exe_sha=hashlib.sha256(exe.read_bytes()).hexdigest()
            proof=read(proof_path,read(ROOT/'data/verified-calibration.json',{}))
            if not calibrated(proof,exe_sha,config['snapshot']['owner']):
                proof=read(ROOT/'data/protocol-calibration.json',proof)
            captures=read(capture_path,{})
            status.update(state='starting',captureMode='stable-session-snapshot',gamePid=pid,calibrated=calibrated(proof,exe_sha,config['snapshot']['owner']));save()
            active=ResultTrace(job/('segment-'+uuid.uuid4().hex[:12]+'.etl'),pid,realtime=READER.is_file()).start(enable=False);tick=time.monotonic();last_flush=0
            sessions()
            subprocess.Popen([sys.executable,str(__file__),'--watchdog',str(job),'--pid',str(status['pid'])],creationflags=subprocess.CREATE_NO_WINDOW)
            assembler=Assembler()
            def attach_stream():
                nonlocal stream,active
                if not READER.is_file():active.enable();return
                try:
                    stream=Reader(active.name,pid,job)
                    deadline=time.monotonic()+6
                    while not stream.ready and not stream.error and time.monotonic()<deadline:time.sleep(.02)
                    if not stream.ready:raise ValueError(stream.error or '实时读取进程未就绪')
                    status.update(captureMode='realtime-response-stream',targetRefreshSeconds=.05,flushSeconds=FLUSH_SECONDS);save()
                except (OSError,ValueError) as error:
                    if stream:stream.close();stream=None
                    active.stop();active=ResultTrace(job/('segment-'+uuid.uuid4().hex[:12]+'.etl'),pid).start(enable=False);sessions()
                    status.update(previewError='已回退到日志解析：'+str(error),captureMode='stable-session-snapshot');save()
                active.enable()
            attach_stream();status['state']='listening';save()
            def consume_stream():
                packets=stream.drain();results=[];teams=[];timing=None
                for part in packets:
                    try:
                        found,current=assembler.feed(part);results.extend(found);teams.extend(current)
                        if found or current:timing={'eventAt':part.get('eventAt',time.time()),'readerAt':part.get('readerAt',time.time())}
                    except (ValueError,KeyError,TypeError) as error:status['previewError']=str(error)
                if results or teams:accept(results,teams,{'realtime':True},timing)
            while not (job/'stop').exists() and alive(config['parentPid']) and alive(pid):
                if stream:
                    stream.available.wait(max(0,min(POLL_SECONDS,last_flush+FLUSH_SECONDS-time.monotonic())))
                else:time.sleep(.25)
                reload_path=job/'reload-input.json'
                if reload_path.exists():
                    update=read(reload_path,{})
                    if update and update.get('snapshot',{}).get('owner')==config['snapshot']['owner']:
                        config.update(snapshot=update['snapshot'],records=update['records'])
                        received.clear()
                        assembler=Assembler()
                        status.update(responses=0,reloadId=update['id'],warnings=[],matchIssues={},unmatchedResponses=0,waitingForResponse=False)
                        reload_path.unlink(missing_ok=True)
                        save()
                if stream:
                    consume_stream()
                    if time.monotonic()-last_flush>=FLUSH_SECONDS:
                        active.flush();last_flush=time.monotonic()
                        consume_stream()
                    if stream.error:
                        status.update(previewError='实时读取退出，已回退到日志解析：'+stream.error,captureMode='stable-session-snapshot');save();stream.close();stream=None;tick=now
                        active.stop();active=ResultTrace(job/('segment-'+uuid.uuid4().hex[:12]+'.etl'),pid).start();sessions()
                    elif not active.path.is_file() or active.path.stat().st_size<28*1024*1024:continue
                if time.monotonic()-tick<max(1,min(10,float(config.get('previewSeconds',4)))):continue
                if active.path.stat().st_size>=28*1024*1024:
                    # Rare size rotation: stop the old session before starting its replacement.
                    # Never keep two WebIO sessions enabled at once.
                    old=active;statistics=old.stop()
                    if stream:stream.close();stream=None
                    active=ResultTrace(job/('segment-'+uuid.uuid4().hex[:12]+'.etl'),pid,realtime=READER.is_file()).start(enable=False);sessions()
                    consume(old.path,statistics);old=None
                    attach_stream();assembler=Assembler();last_flush=0
                else:
                    path,statistics=preview(active,job)
                    try:consume(path,statistics)
                    except (OSError,ValueError,subprocess.SubprocessError) as exc:
                        status['previewError']='实时读取暂未成功；停止监听时会解析完整日志：'+str(exc);save()
                tick=time.monotonic()
            statistics=active.stop()
            if stream:
                try:stream.process.wait(timeout=1)
                except subprocess.TimeoutExpired:pass
                consume_stream();stream.close();stream=None
            if active.path.is_file():consume(active.path,statistics)
            active=None;status['state']='stopped';save()
    except Exception as exc:
        status.update(state='error',error=str(exc));save()
    finally:
        signal.close()
        if stream:stream.close()
        for trace in (active,old):
            if trace:
                try:trace.stop()
                except OSError:pass
        (job/'finished').touch()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--request',type=Path)
    parser.add_argument('--watchdog',type=Path);parser.add_argument('--pid',type=int)
    args=parser.parse_args()
    if args.watchdog and args.pid:
        while alive(args.pid) and not (args.watchdog/'finished').exists():time.sleep(1)
        if not (args.watchdog/'finished').exists():
            for name in read(args.watchdog/'sessions.json',[]):
                try:stop_named_session(name)
                except (OSError,ValueError):pass
    elif args.request:run(args.request)
    else:parser.error('需要指定 --request')
