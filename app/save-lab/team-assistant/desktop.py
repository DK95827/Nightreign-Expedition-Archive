"""One native window. Only local WebView messages can reach assistant controls."""
import json, os, queue, subprocess, sys, threading
from pathlib import Path
from shortcut_config import ACTIONS, MODIFIERS, KEYS, PAD_KEYS, keyboard_settings, gamepad_settings
from steam_info import FIELDS
from control_panel import app_info

def save_directory(preferred='',auto=False):
    from save_locator import discover
    base=Path(os.environ['APPDATA'])/'Nightreign'
    detected=discover(preferred).get('path')
    for value in ((detected,preferred) if auto else (preferred,detected)):
        if value:
            path=Path(value)
            if path.is_absolute() and path.drive and not path.drive.startswith('\\\\'):
                folder=path if path.is_dir() else path.parent
                if folder.is_dir():return str(folder)
    return str(base if base.is_dir() else base.parent)


def save_mtime(path):
    try:return path.stat().st_mtime
    except OSError:return 0

ROOT=Path(__file__).resolve().parent
VARS=('width_limit','font_size','text_percent','bar_percent','background_percent','outline_var','outline_width','colored_ping_var','auto_save_account','auto','archive_auto')
STATUS=('status','capture_status','audit_status','archive_status','steam_account_label','save_account_label','path_var','library_var')

def runtime_installed():
    import ctypes
    loader=ctypes.WinDLL(str(ROOT/'bin/WebView2Loader.dll'))
    probe=loader.GetAvailableCoreWebView2BrowserVersionString
    probe.argtypes=[ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_void_p)]
    probe.restype=ctypes.c_long
    ptr=ctypes.c_void_p()
    try:
        result=probe(None,ctypes.byref(ptr))
        return result==0 and bool(ptr.value)
    finally:
        if ptr.value:ctypes.windll.ole32.CoTaskMemFree(ptr)


def require_runtime():
    import ctypes
    dialog=ctypes.windll.user32.MessageBoxW
    try:
        if runtime_installed():return True
    except (OSError,AttributeError):
        dialog(None,'WebView2 加载组件缺失或损坏，请重新完整解压出击档案。','黑夜君临 · 出击档案',0x10010)
        return False
    if dialog(None,'需要安装 Microsoft Edge WebView2 Runtime 才能打开出击档案。\n\n是否打开微软官方下载页？请选择 Evergreen Bootstrapper（常青引导程序），安装后重新启动出击档案。','缺少 WebView2 Runtime',0x10034)==6:
        os.startfile('https://developer.microsoft.com/microsoft-edge/webview2/#download')
    return False


class Desktop:
    def __init__(self, app, folder):
        self.app=app
        sync_dir=Path(os.environ.get('NIGHTREIGN_MANUAL_STEAM_STATE',str(folder.parent/'manual-steam')))
        self.focus_flag=sync_dir/('desktop-active-'+str(os.getpid()))
        self.ready=False
        self.last=None
        self.pending=None
        self.out=queue.Queue()
        folder.mkdir(exist_ok=True,parents=True)
        with (folder/'desktop.log').open('ab') as log:
            self.proc=subprocess.Popen([str(ROOT/'bin/ArchiveHost.exe'),app.backend.url+'/',os.getenv('NEA_WAKE_EVENT',r'Local\NEA.MainWindow')],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,encoding='utf8',errors='replace',
                env=dict(os.environ,NEA_HOST_PARENT=str(os.getpid())),creationflags=subprocess.CREATE_NO_WINDOW)
        for f in (self.read,self.write):
            threading.Thread(target=f,daemon=True,name='desktop-'+f.__name__).start()
        app.root.after(20000,self.watchdog)

    def watchdog(self):
        if not self.ready and self.app.desktop is self and not self.app.stop.is_set():
            self.stop()
            self.fallback()

    def overlay_focus(self,active):
        try:
            if active and self.app.settings.get('hideOverlayOnFocus',True):
                self.focus_flag.parent.mkdir(parents=True,exist_ok=True)
                self.focus_flag.touch()
            else:self.focus_flag.unlink(missing_ok=True)
        except OSError:pass

    def fallback(self):
        self.overlay_focus(False)
        if not self.app.stop.is_set() and self.app.desktop is self:
            self.app.desktop=None
            self.app.desktop_active=False
            from tkinter import messagebox
            if require_runtime():
                messagebox.showerror('出击档案','主窗口未能正常运行，请重启出击档案。详见 desktop.log。')
            self.app.close()

    def stop(self):
        self.overlay_focus(False)
        self.out.put('exit')
        try:self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:self.proc.terminate()

    def write(self):
        try:
            while True:
                line=self.out.get()
                self.proc.stdin.write(line+'\n')
                self.proc.stdin.flush()
                if line=='exit':break
        except (BrokenPipeError,OSError):pass
        finally:self.proc.stdin.close()

    def read(self):
        for line in self.proc.stdout:
            try:msg=json.loads(line)
            except ValueError:continue
            if isinstance(msg,dict):self.app.events.put(('callback',lambda m=msg:self.handle(m)))
        self.app.events.put(('callback',self.fallback))

    def send(self,**payload):
        self.out.put(json.dumps(payload,ensure_ascii=False))

    def show(self,path):
        self.out.put('show')
        if self.ready:self.send(path=path)
        else:self.pending=path

    def candidates(self):
        a=self.app
        audit=a.audit or {}
        result=audit.get('result') or {}
        preview=a.pending_accounts_for_review()
        if preview:
            return dict(match=a.rounds.identity(audit),tentative=True,
                        seats=[dict(id=i,name=preview[i]['name'],steamId=preview[i]['steamId']) for i in (2,3)],
                        accounts={p['steamId']:p['steamName'] for p in preview.values()})
        if a.mapping or not result.get('isCurrentSession') or result.get('scope')!='pending_expedition_snapshot':return None
        people=[p for p in result.get('players',[]) if p.get('identity')=='队友']
        if len(people)!=2:return None
        accounts={str(p['steamId']):p.get('steamName') or '' for p in a.peers if p.get('steamId')}
        if len(accounts)!=2:return None
        return dict(match=a.rounds.identity(audit),seats=[dict(id=p['seat'],name=p.get('name',''),color={1:'蓝',2:'绿',3:'红'}.get(p.get('rosterId'),'')) for p in people],accounts=accounts)

    def sync(self):
        a=self.app
        if not self.ready or a.stop.is_set():return
        v={k:getattr(a,k).get() for k in VARS+STATUS}
        v.update(profileTarget=a.settings.get('profileTarget','auto'),hideOverlayOnFocus=a.settings.get('hideOverlayOnFocus',True),candidates=self.candidates(),visible=a.visible,allFields=bool(a.settings.get('showAllFields',False)),
                 connection=str(a.connect_button['text']),busy=a.connect_button.instate(['disabled']),
                 fields=[k for k,x in a.display_fields_vars.items() if x.get()],
                 libraries=list(a.library_select['values'] or []),hasKey=bool(a.settings.get('steamWebApiKey')),apiKey=str(a.settings.get('steamWebApiKey','')),
                 theme=a.settings.get('desktopTheme','dark'),tray=a.settings.get('closeToTray',True),
                 keyboard=keyboard_settings(a.settings),pads=gamepad_settings(a.settings))
        if self.last!=v:
            self.last=v
            self.out.put('tray' if v['tray'] else 'quitOnClose')
            self.send(status=v)

    def _dispatch_selected_saves(self,paths,empty_message=''):
        import uuid
        if not paths:
            self.selected_saves={}
            self.send(saveScanStatus='',saveFiles=[],saveFilesMessage=empty_message)
            return
        if len(paths)<=1:
            self.selected_saves={uuid.uuid4().hex:p for p in paths}
            self.send(saveScanStatus='',saveFiles=[dict(nativeToken=t,name=p.name) for t,p in self.selected_saves.items()],saveFilesMessage='',saveCoverStats={'total':len(paths),'selected':len(paths),'duplicateFiles':0,'coveredFiles':0})
            return
        self.send(saveScanStatus=f'已识别 {len(paths)} 个存档，正在筛选覆盖全部对局的最少存档…')
        def worker():
            try:
                reviewer_dir=str(ROOT.parent/'reviewer')
                if reviewer_dir not in sys.path:sys.path.insert(0,reviewer_dir)
                from save_cover import select_minimal_saves
                picked,stats=select_minimal_saves(paths)
            except Exception:
                picked,stats=paths,{'total':len(paths),'selected':len(paths),'duplicateFiles':0,'coveredFiles':0}
            self.selected_saves={uuid.uuid4().hex:p for p in picked}
            self.send(saveScanStatus='',saveFiles=[dict(nativeToken=t,name=p.name) for t,p in self.selected_saves.items()],saveFilesMessage='',saveCoverStats=stats)
        threading.Thread(target=worker,daemon=True).start()

    def choose_saves(self,preferred):
        import tkinter as tk
        from tkinter import filedialog
        parent=tk.Toplevel(self.app.root)
        try:
            parent.geometry('1x1');parent.attributes('-alpha',0.01)
            parent.attributes('-topmost',True);parent.update();parent.lift();parent.focus_force()
            files=filedialog.askopenfilenames(parent=parent,title='选择存档文件（可多选）',
                initialdir=save_directory(preferred or self.app.path_var.get(),self.app.auto_switch_save),
                filetypes=[('存档及备份','*.sl2 *.sl2.bak')])
        finally:parent.destroy()
        paths=[Path(p) for p in files];paths.sort(key=lambda p:(-save_mtime(p),str(p).lower()))
        self._dispatch_selected_saves(paths)

    def choose_saves_folder(self,preferred):
        import tkinter as tk
        from tkinter import filedialog
        parent=tk.Toplevel(self.app.root)
        folder=None
        try:
            parent.geometry('1x1');parent.attributes('-alpha',0.01)
            parent.attributes('-topmost',True);parent.update();parent.lift();parent.focus_force()
            base_dir=save_directory(preferred or self.app.path_var.get(),self.app.auto_switch_save)
            parent_dir=str(Path(base_dir).resolve().parent) if base_dir and Path(base_dir).exists() else base_dir
            folder=filedialog.askdirectory(parent=parent,title='选择存档文件夹（扫描其中的 .sl2 和 .sl2.bak 文件）',
                initialdir=parent_dir)
        finally:parent.destroy()
        if not folder:return
        self.send(saveScanStatus='正在扫描文件夹中的存档…')
        def scan():
            files=[]
            for root,dirs,names in os.walk(folder):
                dirs[:] = [d for d in dirs if d not in ('System Volume Information','$RECYCLE.BIN')]
                for name in names:
                    if name.lower().endswith(('.sl2','.sl2.bak')):
                        path=Path(root)/name
                        try:
                            if path.is_file():files.append(path)
                        except OSError:pass
            files.sort(key=lambda path:(-save_mtime(path),str(path).lower()))
            self._dispatch_selected_saves(files,'所选文件夹及其子文件夹中没有找到 .sl2 或 .sl2.bak 存档')
        threading.Thread(target=scan,daemon=True).start()

    def choose_player_library_files(self):
        import tkinter as tk
        from tkinter import filedialog
        parent=tk.Toplevel(self.app.root)
        try:
            parent.geometry('1x1');parent.attributes('-alpha',0.01)
            parent.attributes('-topmost',True);parent.update();parent.lift();parent.focus_force()
            files=filedialog.askopenfilenames(parent=parent,title='选择玩家标记 JSON 文件（可多选）',
                filetypes=[('JSON 文件','*.json'),('所有文件','*.*')])
        finally:parent.destroy()
        if not files:return
        if len(files)>100:
            self.send(playerLibraryFilesError='一次最多选择100个文件');return
        items=[]
        try:
            for raw in files:
                p=Path(raw)
                if p.stat().st_size>20_000_000:raise ValueError(f'{p.name}：文件超过20MB')
                items.append({'name':p.name,'text':p.read_text(encoding='utf-8-sig')})
        except Exception as exc:
            self.send(playerLibraryFilesError=str(exc));return
        self.send(playerLibraryFiles=items)

    def choose_json_file(self,title='选择 JSON 文件'):
        import tkinter as tk
        from tkinter import filedialog
        parent=tk.Toplevel(self.app.root)
        try:
            parent.geometry('1x1');parent.attributes('-alpha',0.01)
            parent.attributes('-topmost',True);parent.update();parent.lift();parent.focus_force()
            raw=filedialog.askopenfilename(parent=parent,title=str(title or '选择 JSON 文件'),
                filetypes=[('JSON 文件','*.json'),('所有文件','*.*')])
        finally:parent.destroy()
        if not raw:
            self.send(jsonFileCancelled=True);return
        try:
            p=Path(raw)
            if p.stat().st_size>20_000_000:raise ValueError(f'{p.name}：文件超过20MB')
            self.send(jsonFile={'name':p.name,'text':p.read_text(encoding='utf-8-sig')})
        except Exception as exc:
            self.send(jsonFileError=str(exc))

    def preview_save(self,token,path,target,session=''):
        import urllib.request, urllib.parse, urllib.error, re
        try:
            if not path or not re.fullmatch(r'[a-zA-Z0-9_-]+',target):raise ValueError('请重新选择存档和目标库')
            if not 0<path.stat().st_size<=64000000:raise ValueError('存档大小不正确（上限64MB）')
            backend=self.app.backend
            headers={'Content-Type':'application/octet-stream','X-Save-Name':urllib.parse.quote(path.name),
                     'X-Save-Path':urllib.parse.quote(str(path)),'X-Target-Library':target,'Origin':backend.url}
            if isinstance(session,str) and re.fullmatch(r'[A-Za-z0-9_-]{16,64}',session):headers['X-Import-Session']=session
            request=urllib.request.Request(backend.url+'/api/import-preview',data=path.read_bytes(),headers=headers)
            try:
                with backend.opener.open(request,timeout=180) as response:preview=json.load(response)
            except urllib.error.HTTPError as exc:
                raise ValueError(json.load(exc).get('error','预览失败')) from exc
            self.send(savePreview=preview,token=token)
        except Exception as exc:self.send(saveError=str(exc),token=token)

    def handle(self,m):
        a=self.app
        if a.stop.is_set() or a.desktop is not self:return
        action=m.get('action')
        try:
            if action=='ready':
                self.ready=True
                self.send(config=dict(actions=ACTIONS,keys=['禁用',*KEYS],mods=list(MODIFIERS),pads=PAD_KEYS,fields=FIELDS,info=app_info()))
                self.last=None
                if self.pending:self.show(self.pending);self.pending=None
            elif action=='quit':
                if self.ready:self.send(quit=True)
                else:a.close()
            elif action=='exit':a.close();return
            elif action=='chooseSaves':self.choose_saves(m.get('preferred',''))
            elif action=='chooseSavesFolder':self.choose_saves_folder(m.get('preferred',''))
            elif action=='choosePlayerLibraryFiles':self.choose_player_library_files()
            elif action=='chooseJsonFile':self.choose_json_file(m.get('title','选择 JSON 文件'))
            elif action=='previewSave':
                token=m.get('token','')
                path=getattr(self,'selected_saves',{}).pop(token,None)
                threading.Thread(target=self.preview_save,args=(token,path,m.get('target','current'),m.get('session','')),daemon=True).start()
            elif action=='steamSync':
                if getattr(self,'sync_starting',False):return
                self.sync_starting=True
                def start():
                    error=''
                    try:a.start_steam_listener()
                    except Exception as exc:error=str(exc)
                    finally:
                        self.sync_starting=False
                        self.send(steamStart={'error':error})
                threading.Thread(target=start,daemon=True).start()
                return
            elif action=='steam':a.overlay_action(m)
            elif action=='focus':
                a.desktop_active=bool(m.get('active'))
                self.overlay_focus(a.desktop_active)
                a.update_overlay_visibility()
                return
            elif action=='toggle':a.toggle()
            elif action=='mode':a.toggle_display_mode()
            elif action=='connect':a.reconnect_game()
            elif action=='swap':
                a.swap_teammates();self.send(message=a.status.get())
            elif action=='bind':
                c=self.candidates()
                if not c or m.get('match')!=c['match'] or sorted(m['ids'])!=sorted(c['accounts']):
                    raise ValueError('本场队伍已变化，请重新核对。')
                if c.get('tentative') and m.get('original')!=[p['steamId'] for p in c['seats']]:
                    raise ValueError('账号预览已变化，请重新核对。')
                a.rounds.manual(a.audit,{row['id']:sid for row,sid in zip(c['seats'],m['ids'])},c['accounts'])
                a.update_mapping();a.render_key=None;a.render()
                self.send(message='已保存本场队友对应')
            elif action=='browse':a.browse()
            elif action=='logs':os.startfile(str(Path(a.network_log.handler.baseFilename).parent))
            elif action=='licenses':os.startfile(str(ROOT.parents[1]/'THIRD_PARTY_NOTICES.txt'))
            elif action=='keys':
                a.apply_shortcut_settings(m['keyboard'],m['pads'])
                self.send(message='已应用快捷键')
            elif action=='key':
                key=m['value'].strip()
                a.settings['steamWebApiKey']=key;a.steam_api_key.set(key)
                a.steam_info.issued.clear();a.persist();a.render_key=None;a.render()
                self.send(message='已保存 Steam 设置' if key else '已清除 API Key')
            elif action=='change':
                k,v=m['name'],m['value']
                if k in ('closeToTray','desktopTheme','profileTarget','hideOverlayOnFocus'):
                    if k=='profileTarget' and v not in ('auto','steam','browser'):return
                    if k=='hideOverlayOnFocus' and not isinstance(v,bool):return
                    if k=='desktopTheme' and v not in ('light','dark'):return
                    a.settings[k]=v;a.persist()
                    if k=='hideOverlayOnFocus':
                        self.overlay_focus(getattr(a,'desktop_active',False));a.update_overlay_visibility()
                elif k=='library_var' and v in list(a.library_select['values'] or []):
                    a.library_var.set(v);a.change_library()
                elif k in VARS:
                    getattr(a,k).set(v)
                    if k=='colored_ping_var':
                        a.settings['coloredPing']=bool(v);a.persist();a.render_key=None;a.render()
                    else:
                        dict(auto_save_account=a.change_auto_save,auto=a.change_auto,archive_auto=a.change_archive,width_limit=a.change_width).get(k,a.change_opacity)()
                elif k in a.display_fields_vars:
                    a.display_fields_vars[k].set(v)
                    a.settings['displayFields']=[key for key,x in a.display_fields_vars.items() if x.get()]
                    a.persist();a.render_key=None;a.render()
            self.sync()
        except Exception as e:self.send(message=str(e))
