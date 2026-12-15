"""Independent pre-expedition account history + pending-save relic overlay."""

import argparse

from contextlib import closing

import ctypes

import hashlib

import importlib.util

import json

import os

from pathlib import Path

from urllib.parse import urlencode

import queue

import sqlite3

import subprocess

import sys

import threading

import time

import traceback

import webbrowser

import tkinter as tk

from tkinter import ttk, filedialog, messagebox

from tkinter import font as tkfont



from history import HistoryIndex, REVIEWER, ROOT, PRIORITY, LABELS
from native_paths import native_path
import ce_marking

from round_mapping import RoundMappings

from backend import Backend, APIError

from diagnostics import Journal

from gamepad_hotkeys import GamepadHotkeys

from steam_info import SteamInfo,FIELDS,DEFAULT_FIELDS,relationship

from network_log import NetworkLog

from shortcut_config import keyboard_bindings,gamepad_settings,validate

from control_panel import build_main,theme

from save_locator import discover,active_account,steam_accounts,manual_preference



APP = Path(__file__).resolve().parent

STATE = Path(os.environ.get('NIGHTREIGN_ASSISTANT_STATE', str(Path(os.environ['LOCALAPPDATA']) / 'NightreignTeamAssistant')))





def load_detector():

    spec = importlib.util.spec_from_file_location('team_assistant_detector', ROOT / 'save-lab/live-ce-monitor/detector.py')

    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)

    return module





def save_path():

    configured = os.environ.get('NIGHTREIGN_ASSISTANT_SAVE')

    if configured: return configured

    db = Path(os.environ.get('NIGHTREIGN_MAIN_DATA',REVIEWER/'data'))/'reviews.sqlite'

    if db.exists():

        try:

            with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as connection:

                row = connection.execute("SELECT value FROM app_settings WHERE key='default_sync_save'").fetchone()

                if row:return discover(row[0])['path']

        except sqlite3.Error: pass

    return discover()['path']





def merged_styles(tags):

    tags=list(dict.fromkeys(tags or []))

    aliases=set('蜗隐执追爵学修赖鹰眼')

    suffix=tags[0][-1:] if tags else ''

    if len(tags)>1 and suffix in aliases and all(tag.endswith(suffix) for tag in tags):

        return ''.join(tag[:-1] for tag in tags)+suffix

    return '、'.join(tags)





class Hotkeys(threading.Thread):

    def __init__(self, events, display_key=0x78,bindings=None):

        super().__init__(daemon=True,name='hotkeys'); self.events = events; self.ident_win = None; self.display_key=display_key;self.stopped=threading.Event();self.bindings=bindings if bindings is not None else [('toggle',3,0x79),('refresh',3,0x77),('display_mode',3,display_key)];self.actions={}

    def run(self):

        from ctypes import wintypes as W

        self.ident_win = ctypes.windll.kernel32.GetCurrentThreadId()

        user = ctypes.windll.user32

        try:

            for number,(event,modifiers,key) in enumerate(self.bindings,1):

                self.actions[number]=event

                if not user.RegisterHotKey(None,number,0x4000|modifiers,key):self.events.put(('hotkey_error','快捷键被系统占用：'+event+'；请在快捷键页修改'))

            message = W.MSG()

            while not self.stopped.is_set() and user.GetMessageW(ctypes.byref(message),None,0,0)>0:

                if message.message==0x0312 and message.wParam in self.actions:self.events.put((self.actions[message.wParam],None))

        finally:

            for number in self.actions:user.UnregisterHotKey(None,number)

    def close(self):

        self.stopped.set()

        if self.ident_win: ctypes.windll.user32.PostThreadMessageW(self.ident_win, 0x12, 0, 0)





class Assistant:

    def __init__(self, root, workers=True, startup_prompted=False):
        self.startup_prompted=startup_prompted

        self.workers_enabled=workers

        from slot_network import SlotReader
        self.slot_reader = SlotReader()
        self.root = root; self.surface = None; self.events = queue.Queue(); self.stop = threading.Event(); self.force = threading.Event(); self.bridge_restart=threading.Event()

        self.index = HistoryIndex(); self.index_lock = threading.RLock(); self.bridge = None

        self.game_pid=0;self.bridge_last_message=0

        self.capture_attempted_pid=0

        self.peers = []; self.lobby_peers = []; self.network_cache = {}; self.network_game_pid = None; self.audit = None; self.visible = True; self.last_event = 0; self.team_epoch = 0

        self.team_key = None; self.team_version = 0; self.manual_links = {}; self.last_game_pid = None

        self.save_version = 0; self.mapping = None; self.bridge_state = {}; self.last_diagnostic = 0

        self.journal = Journal(STATE)

        self.network_log=NetworkLog(STATE/'network-logs')

        self.rounds = RoundMappings(STATE / 'round-mappings.json')

        self.rounds.seed_verified(ROOT / 'save-lab/live-data-investigation/current-roster-response/lobby-roster-validation-case.json')

        self.render_key = None

        self.backend = Backend(STATE); self.backend_wake = threading.Event(); self.live_state = None

        self.review_windows = []; self.last_observation = None; self.backend_config = None

        self.drag = None; self.generation_lock = threading.RLock()

        try: self.settings = json.loads((STATE / 'settings.json').read_text('utf8'))

        except (OSError, ValueError): self.settings = {}

        try:defaults=json.loads((APP/'default-settings.json').read_text('utf8'))
        except (OSError,ValueError):defaults={}
        self.settings={**defaults,**self.settings}
        self.settings.setdefault('overlayOutline',False)

        self.steam_info=SteamInfo(self.events,enabled=workers)

        selected=self.settings.get('displayFields',DEFAULT_FIELDS)

        if self.settings.get('compactFieldsVersion',0)<1:

            if 'ce' in selected and 'historyCe' not in selected:selected=[*selected,'historyCe']

            self.settings['compactFieldsVersion']=1

        self.settings.pop('effectiveCountVersion',None)

        self.settings['displayFields']=[k for k in FIELDS if k in selected]



        self.auto_switch_save=bool(self.settings.get('autoSwitchSaveAccount',True))

        preferred=os.environ.get('NIGHTREIGN_ASSISTANT_SAVE') or (self.settings.get('savePath','') if self.auto_switch_save else manual_preference(self.settings,STATE,Path(os.environ.get('NIGHTREIGN_MAIN_DATA',REVIEWER/'data'))/'reviews.sqlite'))

        self.target_path=(discover(preferred)['path'] or save_path()) if self.auto_switch_save else preferred

        self._detected_steam_account=active_account()

        self._pending_auto_save_path=self.target_path if self.auto_switch_save and self.target_path and not Path(self.target_path).is_file() else ''

        self._manual_path_requested=''

        self.auto_enabled = self.settings.get('auto', True)

        self.archive_enabled = self.settings.get('autoArchive', True); self.target_library = self.settings.get('targetLibrary', '')

        self.desktop=None
        build_main(self)

        self.update_save_identity()

        self.overlay = tk.Toplevel(root); self.overlay.title('黑夜君临 · 队友信息'); self.overlay.overrideredirect(True); self.overlay.attributes('-topmost', True)

        self.overlay.configure(bg='#111b26')

        x = max(0, min(int(self.settings.get('x', root.winfo_screenwidth() - 512)), root.winfo_screenwidth() - 480))

        y = max(0, min(int(self.settings.get('y', 24)), root.winfo_screenheight() - 250))

        self.overlay.geometry('480x100+%s+%s' % (x, y))

        self.overlay.attributes('-alpha',self.alpha_percent.get()/100)

        self.overlay.bind('<ButtonPress-1>', self.drag_start)

        self.overlay.bind('<B1-Motion>', self.drag_move)

        self.overlay.bind('<ButtonRelease-1>', self.drag_end)

        self.account_frame = tk.Frame(self.overlay, bg='#111b26'); self.account_frame.pack(fill='x')

        self.equipment_frame = tk.Frame(self.overlay, bg='#111b26'); self.equipment_frame.pack(fill='x')

        root.protocol('WM_DELETE_WINDOW', self.close)

        if workers:

            try:

                from wpf_overlay import WpfOverlay

                self.surface=WpfOverlay(lambda:self.events.put(('callback',self.open_review)),lambda px,py:self.events.put(('callback',lambda:self.surface_moved(px,py))),self.settings.get('x',x),self.settings.get('y',y),on_error=lambda msg:self.events.put(('status',msg)),on_action=lambda action:self.events.put(('callback',lambda:self.overlay_action(action))));self.overlay.withdraw()

            except Exception as exc:

                self.status.set('WPF浮窗启动失败，暂用普通浮窗：'+str(exc))

                STATE.mkdir(parents=True,exist_ok=True);(STATE/'overlay-error.log').write_text(traceback.format_exc(),'utf8')

        self.render()

        self.keys = None; self.gamepad_keys = None

        if workers:

            self.keys = Hotkeys(self.events,bindings=keyboard_bindings(self.settings)); self.keys.start()

            self.gamepad_keys=GamepadHotkeys(self.events,bindings=gamepad_settings(self.settings));self.gamepad_keys.start()

            threading.Thread(target=self.game_inventory_loop, daemon=True, name='game-inventory').start()

            threading.Thread(target=self.bridge_loop, daemon=True, name='peer-bridge').start()

            threading.Thread(target=self.history_loop, daemon=True, name='history-index').start()

            threading.Thread(target=self.audit_loop, daemon=True, name='save-audit').start()

            threading.Thread(target=self.backend_loop, daemon=True, name='backend-sync').start()

        self.poll_job = root.after(120, self.poll)
        if workers: root.after(5000, self.write_thread_map)

    def write_thread_map(self):

        try:

            rows=[{'native_id':thread.native_id,'name':thread.name} for thread in threading.enumerate()]

            (STATE/'thread-map.json').write_text(json.dumps({'pid':os.getpid(),'updatedAt':time.time(),'threads':rows},ensure_ascii=False,indent=2),'utf8')

        except (OSError,RuntimeError):

            pass



    def change_panel_theme(self,mode):

        mode='dark' if mode=='dark' else 'light'

        self.settings['panelTheme']=mode;self.persist();theme(self.root,mode);self.root.update_idletasks()

        self.panel_theme_var.set('深色' if mode=='dark' else '浅色')



    def apply_shortcut_settings(self,keyboard,pads):

        validate(keyboard,pads)

        self.settings.update(keyboardHotkeys=keyboard,gamepadHotkeys=pads);self.persist()

        if self.keys:

            self.keys.close();self.keys.join(timeout=1);self.keys=Hotkeys(self.events,bindings=keyboard_bindings(self.settings));self.keys.start()

        if self.gamepad_keys:

            self.gamepad_keys.close();self.gamepad_keys.join(timeout=1);self.gamepad_keys=GamepadHotkeys(self.events,bindings=gamepad_settings(self.settings));self.gamepad_keys.start()



    def display_hotkey(self):

        value=self.settings.get('displayHotkey','F9')

        return 0x6F+int(value[1:]) if value in ['F'+str(i) for i in range(1,13) if i not in (8,10)] else 0x78

    def visible_fields(self):

        return set(FIELDS) if self.settings.get('showAllFields',False) else set(self.settings.get('displayFields',DEFAULT_FIELDS))&set(FIELDS)

    def toggle_display_mode(self):

        self.settings['showAllFields']=not self.settings.get('showAllFields',False);self.persist();self.render_key=None;self.render()

        from control_panel import update_display_state

        update_display_state(self)

    def open_display_settings(self):

        self.panel_notebook.select(self.panel_tabs['overlay'])



    def restart_admin(self):
        # ShellExecute(runas) can block while Windows scans the executable or
        # waits for UAC. Never run it on Tk's event thread or launch it twice.
        if getattr(self,'_admin_request_pending',False):return
        self._admin_request_pending=True
        self.status.set('正在请求管理员授权，请等待 Windows 权限窗口；无需重复点击')
        self.connect_button.configure(state='disabled')
        def completed(accepted,error=None):
            if self.stop.is_set():return
            self._admin_request_pending=False
            self.connect_button.configure(state='normal')
            if error:
                self.status.set('管理员连接未启动：'+str(error));return
            if accepted:
                (STATE/'restart-admin.json').write_text(json.dumps({'until':time.time()+8}),'utf8')
                self.close()
            else:self.status.set('游戏连接的管理员授权已取消；现有功能保持运行')
        def request():
            from game_connection import elevate
            try:accepted=elevate('assistant',parent_pid=os.getpid());error=None
            except Exception as exc:accepted=False;error=str(exc)
            self.events.put(('callback',lambda:completed(accepted,error)))
        threading.Thread(target=request,name='AdministratorAuthorization',daemon=True).start()

    def metric_cells(self,sid,peer):

        selected=self.visible_fields();info=self.steam_info.snapshot().get(str(sid),{});cells=[];cached=self.network_cache.get(str(sid),{})

        for key in ('playtime','etwPing','quality'):

            if key not in selected:continue

            if key=='playtime':raw=info.get('playtime')
            else:
                field='connectionQuality' if key=='quality' else key
                raw=peer.get(field) if peer.get(field) is not None else cached.get(field)

            color='#ffffff';value=''

            if key=='playtime':

                if raw and any(c.isdigit() for c in str(raw)):value=str(raw).replace('小时','h')

            elif isinstance(raw,(int,float)) and raw>=0:

                if key=='quality':

                    if raw<=1:

                        value=f'{raw:.2f}'



                else:

                    value=f'{raw:.1f}'.rstrip('0').rstrip('.')
                    if key=='etwPing' and self.settings.get('coloredPing',True):
                        color=next(c for lo,c in [(200,'#cd5c5c'),(100,'#ffff00'),(50,'#7cfc00'),(0,'#00bfff')] if raw>=lo)



            cells.append({'key':key,'text':value,'color':color,'label':FIELDS[key]})

        return cells

    def network_extra(self,peer):

        return [c['text'] for c in self.metric_cells('',peer) if c['key']=='etwPing' and c['text']]

    def public_extra(self,sid,peer,include_network=True):

        selected=self.visible_fields();accounts=self.steam_info.snapshot();parts=[]

        if include_network:parts.extend(c['text'] for c in self.metric_cells(sid,peer) if c['text'])

        if 'friends' in selected:

            other=next((str(p['steamId']) for p in self.peers if str(p['steamId'])!=str(sid)),'')

            found=relationship(str(sid),other,accounts) if other else ''

            if found:parts.append(found)

        return parts

    def overlay_row(self,roster,first,pieces,alert,sid,peer,badge="",note="",live_network=True):

        parts=[]

        for index,text in enumerate(pieces):

            part={'text':text}
            if note and index==len(pieces)-1:part.update(kind='note')

            if sid and index==0 and 'steam' in self.visible_fields():part.update(action='steam',steamId=str(sid))

            if sid and text.startswith('同场 ') and not part.get('kind') and not part.get('action'):part.update(action='encounters',steamId=str(sid))

            parts.append(part)

        metrics=self.metric_cells(sid,peer)
        if not live_network:metrics=[cell for cell in metrics if cell['key']=='playtime']

        return (roster,first,' · '.join([*pieces,*(c['text'] for c in metrics if c['text'])]),alert,{'parts':parts,'metrics':metrics,'badge':badge})

    def overlay_action(self,action):

        import re

        sid=str(action.get('steamId',''))

        if not re.fullmatch(r'7656119\d{10}',sid):return

        if action.get('action')=='steam':self.open_steam_overlay(sid)

        elif action.get('action')=='encounters':self.open_archive('/?library=all&playerSteam='+sid)



    def open_steam_overlay(self,sid):

        target=self.settings.get('profileTarget','auto')
        if target=='browser':
            import webbrowser
            webbrowser.open('https://steamcommunity.com/profiles/'+sid+'/')
            return
        process=self.bridge

        if target=='auto' and self.game_pid and process is not None and process.poll() is None and process.stdin and self.bridge_state.get('state')=='connected':

            try:

                process.stdin.write(json.dumps({'action':'profile','steamId':sid,'gamePid':self.game_pid})+'\n');process.stdin.flush()

                self.status.set('已请求在游戏内Steam浮窗打开主页');return

            except (OSError,ValueError):pass

        self.external_profile(sid)

    def external_profile(self,sid):
        from profile_links import open_external

        destination=open_external(sid)

        self.status.set({'steam':'已在Steam客户端打开玩家主页','browser':'已在浏览器打开玩家主页','failed':'未能打开玩家主页，请检查Steam或默认浏览器设置'}[destination])



    def persist(self):

        STATE.mkdir(parents=True, exist_ok=True)

        temp = STATE / 'settings.tmp'

        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding='utf8'); temp.replace(STATE / 'settings.json')

    def drag_start(self, event): self.drag = (event.x_root - self.overlay.winfo_x(), event.y_root - self.overlay.winfo_y())

    def drag_move(self, event):

        if self.drag: self.overlay.geometry('+%s+%s' % (max(0, event.x_root - self.drag[0]), max(0, event.y_root - self.drag[1])))

    def drag_end(self, _):

        width=self.overlay.winfo_width();x=max(0,min(self.overlay.winfo_x(),self.root.winfo_screenwidth()-width));right=max(0,self.root.winfo_screenwidth()-x-width)

        self.settings.update(x=x,y=self.overlay.winfo_y(),overlayRightMargin=right,overlayLeftMargin=x,overlayAnchorRight=False);self.persist();self.drag=None

        self.fit_overlay(len(self.overlay_cards))

    def path_changed(self, *_):

        with self.generation_lock:

            self.target_path = self.path_var.get(); self.save_version += 1

        self.audit=None;self.mapping=None;self.live_state=None;self.last_observation=None

        if self.target_path!=getattr(self,'_pending_auto_save_path',''):self._pending_auto_save_path=''

        self.settings['savePath'] = self.target_path; self.persist(); self.refresh()

        self.update_save_identity()

    def update_save_identity(self):

        current,accounts=steam_accounts();names={r['steamId']:r['name'] for r in accounts}

        def display(sid):

            name=names.get(sid,'')

            return (name+' · '+sid) if name and name!=sid else sid

        self.steam_account_label.set('Steam登录账号：'+(display(current) if current else '未检测到登录账号'))

        owner=(self.audit or {}).get('ownerSteamId');directory=Path(self.target_path).parent.name if self.target_path else ''

        if owner:self.save_account_label.set('当前存档账号：'+display(str(owner)))

        elif directory.isdigit() and len(directory)==17:self.save_account_label.set('当前存档账号：'+display(directory)+'（待读取确认）')

        else:self.save_account_label.set('当前存档账号：'+('待读取存档确认' if self.target_path else '尚未选择存档'))

    def change_auto_save(self):

        self.auto_switch_save=bool(self.auto_save_account.get())

        self.settings['autoSwitchSaveAccount']=self.auto_switch_save;self.persist()

        if self.auto_switch_save:self._detected_steam_account=''

        elif self.target_path and Path(self.target_path).is_file():

            self._manual_path_requested=self.target_path

            self.backend.outbox.put('save-path','/api/sync-config',{'savePath':self.target_path})

        self.backend_wake.set();self.update_save_identity()

    def change_auto(self):

        self.auto_enabled = self.auto.get(); self.settings['auto'] = self.auto_enabled; self.persist()

    def change_width(self,*_):

        try: value=max(320,min(1600,self.width_limit.get()))

        except (ValueError,tk.TclError): return

        self.width_limit.set(value);self.settings['overlayMaxWidth']=value;self.persist()

        self.render_key=None;self.render()

    def change_second_width(self,*_):

        try: value=max(0,min(1600,self.second_width.get()))

        except (ValueError,tk.TclError): return

        self.second_width.set(value);self.settings['overlaySecondLineWidth']=value;self.persist()

        self.render_key=None;self.render()

    def change_opacity(self,*_):

        try:

            values=[max(0,min(100,round(v.get()))) for v in (self.text_percent,self.bar_percent,self.background_percent)]

        except (ValueError,tk.TclError): return

        for variable,value in zip((self.text_percent,self.bar_percent,self.background_percent),values):variable.set(value)

        self.settings.update(overlayTextOpacity=values[0]/100,overlayBarOpacity=values[1]/100,overlayBackgroundOpacity=values[2]/100)

        try:self.settings['overlayFontSize']=max(10,min(32,float(self.font_size.get())))

        except (ValueError,tk.TclError):return

        if hasattr(self,'outline_var'):self.settings['overlayOutline']=self.outline_var.get()

        if hasattr(self,'outline_width'):

            try:self.settings['overlayOutlineWidth']=max(0,min(2,float(self.outline_width.get())))

            except (ValueError,tk.TclError):return

        self.settings.pop('overlayOpacity',None)

        if hasattr(self,'overlay'):self.overlay.attributes('-alpha',values[0]/100)

        self.persist();self.render_key=None;self.render()

    def surface_moved(self,x,y):

        self.settings.update(x=x,y=y,overlayRightMargin=self.surface.right_margin if self.surface else 32,overlayLeftMargin=self.surface.left_margin if self.surface else x,overlayAnchorRight=False);self.persist()

    def change_archive(self):

        self.archive_enabled = self.archive_auto.get(); self.settings['autoArchive'] = self.archive_enabled; self.persist()

        self.enqueue_observation(); self.backend_wake.set()

    def change_library(self, _=None):

        if not self.backend_config: return

        rows=self.backend_config['libraries'];at=self.library_select.current()

        self.target_library=rows[at]['id'] if 0<=at<len(rows) else next((r['id'] for r in rows if r['name']==self.library_var.get()),'')

        self.settings['targetLibrary'] = self.target_library; self.persist()

        self.backend.outbox.put('config', '/api/sync-config', {'targetLibrary': self.target_library})

        self.enqueue_observation(); self.backend_wake.set()

    def browse(self):

        from desktop import save_directory
        path = filedialog.askopenfilename(initialdir=save_directory(self.path_var.get()),filetypes=[('存档／备份', '*.sl2 *.bak'), ('全部文件', '*.*')])

        if path:

            self.auto_save_account.set(False);self.change_auto_save();self.path_var.set(path)

            self._manual_path_requested=path

            self.backend.outbox.put('save-path','/api/sync-config',{'savePath':path});self.backend_wake.set()

    def refresh(self): self.force.set(); self.audit_status.set('正在请求重新检测……')

    def keep_overlay_unfocused(self):

        if self.surface:return

        if getattr(self,'overlay_no_activate',False):return

        try:

            from ctypes import wintypes as W

            user=ctypes.windll.user32

            user.GetAncestor.argtypes=[W.HWND,W.UINT];user.GetAncestor.restype=W.HWND

            get_style=user.GetWindowLongPtrW;get_style.argtypes=[W.HWND,ctypes.c_int];get_style.restype=ctypes.c_ssize_t

            set_style=user.SetWindowLongPtrW;set_style.argtypes=[W.HWND,ctypes.c_int,ctypes.c_ssize_t];set_style.restype=ctypes.c_ssize_t

            hwnd=user.GetAncestor(self.overlay.winfo_id(),2)

            set_style(hwnd,-20,get_style(hwnd,-20)|0x08000000|0x00000080)

            self.overlay_no_activate=True

        except (AttributeError,OSError):pass

    def toggle(self):

        self.visible = not self.visible

        self.update_overlay_visibility()

        self.render_key = None; self.render()

        from control_panel import update_display_state

        update_display_state(self)

    def update_overlay_visibility(self):
        show=self.visible and not (getattr(self,'desktop_active',False) and self.settings.get('hideOverlayOnFocus',True))
        if self.surface:self.surface.show(show)
        elif show: self.overlay.deiconify(); self.overlay.lift()

        else: self.overlay.withdraw()



    def build_observation(self):

        if not self.audit or not self.audit.get('ownerSteamId') or not (self.audit['result'].get('record') or {}).get('id'): return None

        return {'snapshot': self.audit, 'mapping': self.mapping, 'savePath': self.target_path,

                'targetLibrary': self.target_library or None, 'autoArchive': self.archive_enabled}



    def enqueue_observation(self):

        item = self.build_observation()

        if item is None: return

        signature = hashlib.sha256(json.dumps(item, ensure_ascii=False).encode('utf8')).hexdigest()

        if signature == self.last_observation: return

        self.backend.observe(item); self.last_observation = signature; self.backend_wake.set()



    def auto_select_save(self,allow_missing=False):

        if not getattr(self,'auto_switch_save',True):return

        # Recheck once the game appears, including when Steam was opened after us.

        selected=discover(self.target_path)['path']

        if not selected:return

        exists=Path(selected).is_file()

        if not exists and not allow_missing:return

        if selected==self.target_path and not getattr(self,'_pending_auto_save_path',''):return

        config=self.backend.request('/api/sync-config',{'savePath':selected if exists else ''})

        self.events.put(('backend_config',{'config':config,'libraries':config['libraries'],'detectedSavePath':selected}))



    def check_steam_account(self):

        account=active_account()

        if account and account!=getattr(self,'_detected_steam_account',''):

            if getattr(self,'auto_switch_save',True):self.auto_select_save(allow_missing=True)

            self.events.put(('save_account_identity',None))

            self._detected_steam_account=account



    def start_steam_listener(self):
        # Only start the packaged controller. The web view supplies no paths or commands.
        if not ctypes.windll.shell32.IsUserAnAdmin():
            raise PermissionError('请先在主窗口点击连接游戏，允许管理员授权后再打开 SteamID 同步。')
        result=self.backend.request('/api/steam-sync/prepare',{})
        if not result.get('job'):return
        folder=Path(os.environ.get('NIGHTREIGN_MANUAL_STEAM_STATE',str(STATE.parent/'manual-steam'))).resolve()
        job=Path(result['job']).resolve()
        if job.parent!=folder/'web-jobs' or len(job.name) not in (16,32) or not all(c in '0123456789abcdef' for c in job.name):
            raise ValueError('同步任务目录与当前程序不一致')
        script=APP.parent/'manual-steam-collector/web_listener.py'
        if not script.is_file():raise FileNotFoundError('缺少 SteamID 同步组件')
        python=Path(sys.executable).with_name('pythonw.exe')
        with (job/'worker.log').open('a',encoding='utf8') as log:
            process=subprocess.Popen([str(python),str(script),'--url',self.backend.url,'--job',str(job),
                                      '--state',str(folder),'--parent',str(os.getpid())],
                                     cwd=script.parent,creationflags=subprocess.CREATE_NO_WINDOW,stdout=log,stderr=log)
        active=folder/'web-active.json'
        temp=job/'active.tmp'
        temp.write_text(json.dumps({'pid':process.pid,'job':str(job)}),'utf8')
        temp.replace(active)

    def backend_loop(self):

        connected = False; last_refresh = 0; last_account_check = 0

        while not self.stop.is_set():

            job = None

            try:

                if not connected:

                    config = self.backend.ensure(); connected = True

                    if self.target_path and Path(self.target_path).is_file() and config['config'].get('savePath')!=self.target_path:

                        config['config']=self.backend.request('/api/sync-config',{'savePath':self.target_path})

                    self.events.put(('backend_config', config))

                if time.monotonic()-last_account_check>5:

                    self.check_steam_account();last_account_check=time.monotonic()

                if self.game_pid and ctypes.windll.shell32.IsUserAnAdmin() and self.capture_attempted_pid!=self.game_pid:

                    self.auto_select_save()

                    self.capture_attempted_pid=self.game_pid

                    # The SteamID panel starts collection on demand.

                job = self.backend.outbox.next()

                if job:

                    body = json.loads(job['body']); result = self.backend.request(job['route'], body)

                    self.backend.outbox.finish(job, result)

                    if result.get('discardedRounds'):self.backend.outbox.discard_rounds(result['discardedRounds'],job['updated'])

                    self.journal.write('archive-result', {'job':job['key'],'round':result.get('round'),'reports':result.get('archiveReports'),'discardedRounds':result.get('discardedRounds')})

                    if 'round' in result:

                        self.events.put(('live_review' if job['route'].endswith('/review') else 'live',

                                         (body.get('requestId'), result) if job['route'].endswith('/review') else result))

                    continue

                if time.monotonic() - last_refresh > 5:

                    if self._pending_auto_save_path or not self.target_path or not Path(self.target_path).is_file():self.auto_select_save()

                    if self.game_pid:self.events.put(('capture_state',self.backend.request('/api/steam-sync')))

                    fresh_config=self.backend.request('/api/sync-config')

                    if not self.backend_config or fresh_config!=self.backend_config['config']:

                        self.events.put(('backend_config',{'config':fresh_config,'libraries':fresh_config['libraries']}))

                    observation = self.build_observation()

                    if observation:

                        snapshot = observation['snapshot']

                        result = self.backend.round(snapshot['ownerSteamId'], snapshot['result']['record']['id'])

                        if result.get('round'): self.events.put(('live', result))

                    last_refresh = time.monotonic()

                blocked = [j for j in self.backend.outbox.summary() if j['state'] == 'blocked']

                if blocked: self.events.put(('archive_status', '有暂存修改待核对：' + blocked[0]['error']))

            except APIError as exc:

                self.journal.write('backend-error', {'job':job['key'] if job else None,'error':str(exc)})

                if job and exc.status in (400, 403, 409) and job['route'].endswith('/review'):

                    self.backend.outbox.block(job, str(exc)); self.events.put(('archive_status', '审核已在本地保存，待核对：' + str(exc)))

                else:

                    connected = False; self.events.put(('archive_status', str(exc) + '；本地队列会重试'))

                self.stop.wait(3)

            except Exception as exc:

                self.events.put(('archive_status', '同步暂缓：' + str(exc))); self.stop.wait(3)

            self.backend_wake.wait(.5); self.backend_wake.clear()



    def accept_live(self, state):

        saved = state.get('round')

        if not saved: return

        current = self.build_observation()

        if current and saved['owner'] == current['snapshot']['ownerSteamId'] and saved['match_id'] == current['snapshot']['result']['record']['id']:

            self.live_state = state

            label = {'pending': '局内审核已暂存，等待战后完整记录', 'awaiting_final': '等待完整最终战果',

                     'archived': '已自动归档到网页统计', 'conflict': '归档有修改冲突，请打开审核核对',

                     'excluded': '该局已在网页排除，未重新导入',

                     'out_of_scope': '该局不符合当前导入模式／人数设置；局内修改仍保留'}.get(saved['state'], saved['state'])

            self.archive_status.set(label + ('：' + saved['error'] if saved.get('error') else ''))

            self.render()



    def encounter_count(self, history):

        result = (self.audit or {}).get('result') or {}

        current = (result.get('record') or {}).get('id')

        scope = result.get('scope')

        matches = {r.get('matchId') for r in (history.get('records') or []) if r.get('matchId')}

        if not matches:

            count = int(history.get('matchCount', 0) or 0)

            if current and scope == 'pending_expedition_snapshot':

                count += 1

            return count

        # During and immediately after an expedition that match is part of the
        # shared history. The caller hides the unavoidable "1 time" (this match)
        # and only prints two or more.
        if current and scope in ('pending_expedition_snapshot', 'latest_saved_record'):

            matches.add(current)

        return len(matches)

    def encounter_threshold(self):

        scope = ((self.audit or {}).get('result') or {}).get('scope')

        return 2 if scope in ('pending_expedition_snapshot', 'latest_saved_record') else 1



    def review_values(self, person):

        state = self.live_state
        if not state or not self.audit or not state.get('round') or state['round']['match_id'] != self.audit['result'].get('record', {}).get('id'): return {}

        row = next((p for p in state['players'] if p['person']['seat'] == person['seat']), None)

        if not row: return {}

        value = dict(row['draft']);value['automaticPerfectCe']=row['person'].get('automaticPerfectCe',False)

        if row.get('finalRecord') and state['round']['state'] != 'conflict':

            record = row['finalRecord'];value.update(tags=record['tags'], confirmedTags=record['confirmedTags'],

                              ceStatus=record.get('manualCeStatus', record['ceStatus']), perfectCe=record.get('perfectCe', False),ceManuallyEdited=record.get('ceManuallyEdited',False))

        queued = self.backend.outbox.get('review:%s:%s:%s' % (state['round']['owner'], state['round']['match_id'], person['seat']))

        if queued: value.update(json.loads(queued['body'])['patch'])

        return value



    def begin_data_migration(self):
        try:
            self.backend.request('/api/migrate-data',{})
            self.status.set('请在弹出的窗口中选择旧版程序目录；取消选择不会退出工具。')
        except Exception as error:self.status.set(str(error))

    def open_archive(self, path='/?library=all'):
        if self.desktop:
            self.desktop.show(path);return
        self.status.set('正在等待主窗口就绪')

    def open_review(self):

        if self.connection_view():

            displayed=self.visible_connections()[:2]
            query=urlencode({'connectedSteam':','.join(p['steamId'] for p in displayed),

                             'connectedNames':json.dumps([p.get('steamName','') for p in displayed],ensure_ascii=False)})

            self.open_archive('/?'+query);return

        observation=self.build_observation()

        if not observation:

            self.open_archive();return

        self.enqueue_observation()

        snapshot=observation['snapshot'];people=snapshot['result'].get('players',[])

        seat=next((p['seat'] for p in people if p.get('identity')=='队友'),1)

        query=urlencode({'liveOwner':snapshot['ownerSteamId'],'liveMatch':snapshot['result']['record']['id'],'liveSeat':seat})

        self.open_archive('/?'+query)



    def reconnect_game(self):

        if self.workers_enabled and not ctypes.windll.shell32.IsUserAnAdmin():

            self.restart_admin();return

        self.status.set('正在重新识别游戏并连接 Steam……');self.bridge_restart.set();self.force.set();self.capture_attempted_pid=0;self.backend_wake.set()

        process=self.bridge

        if process and process.poll() is None:process.terminate()



    def game_inventory_loop(self):

        from game_process import discover,save

        while not self.stop.is_set():

            try:payload=discover()

            except Exception as exc:payload={'gamePid':0,'gameProcessIds':[],'observedAt':time.time(),'error':str(exc)}

            self.accept_game_inventory(payload)

            try:save(STATE/'game-process.json',payload)

            except OSError as exc:self.events.put(('status','游戏进程状态暂时无法保存：'+str(exc)))

            self.stop.wait(2)



    def accept_game_inventory(self,payload):

        previous=self.game_pid;self.game_pid=int(payload.get('gamePid') or 0)
        if (self.game_pid and self.workers_enabled and not getattr(self,"startup_prompted",False)
            and not ctypes.windll.shell32.IsUserAnAdmin()
            and getattr(self,'_auto_admin_attempted_pid',0)!=self.game_pid):
            self._auto_admin_attempted_pid=self.game_pid
            target=self.game_pid
            def authorize():
                if not self.stop.is_set() and self.game_pid==target:self.restart_admin()
            self.events.put(('callback',authorize))


        process=self.bridge

        changed=previous!=self.game_pid

        stalled=bool(process and self.bridge_last_message and time.monotonic()-self.bridge_last_message>20)

        if process and process.poll() is None and (changed or not self.game_pid or stalled):

            # The native Steam API may be blocked. Its owning process must not

            # keep the Steam app alive after the real game has exited.

            self.stop_bridge(process);self.bridge_restart.set()

        if not self.game_pid:

            self.events.put(('peers',{'state':'waiting_game','peers':[],**({'error':payload['error']} if payload.get('error') else {})}))

        elif stalled:self.events.put(('peers',{'state':'error','gamePid':self.game_pid,'peers':[],'error':'Steam连接组件无响应，正在重新连接'}))



    def stop_bridge(self,process):

        process.terminate()

        pid=getattr(process,'pid',None);executable=APP/'bin/PeerBridge-overlay-r5.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-overlay-r4.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-overlay-r3.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-network-r2.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-network.exe'

        if isinstance(pid,int) and pid>0 and executable.exists():

            try:subprocess.Popen([native_path(executable,config=True),'--cleanup-etw',str(pid)],cwd=executable.parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

            except OSError:pass



    def bridge_loop(self):

        pending_since = pending_key = None
        executable = APP / 'bin/PeerBridge-overlay-r5.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-overlay-r4.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-overlay-r3.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-network-r2.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge-network.exe'

        if not executable.exists():executable=APP/'bin/PeerBridge.exe'

        if not executable.exists(): self.events.put(('status', '账号组件缺失，请运行构建脚本')); return

        STATE.mkdir(parents=True, exist_ok=True)

        error_path = STATE / 'bridge-error.log'

        if error_path.exists() and error_path.stat().st_size > 500000: error_path.write_text('', encoding='utf8')

        while not self.stop.is_set():

            if not self.game_pid:

                if self.slot_reader.pid: self.slot_reader.close()
                self.stop.wait(.5);continue

            self.bridge_restart.clear()

            try:

                with error_path.open('a', encoding='utf8') as error_file:

                    from steam_runtime import ensure as ensure_steam_runtime

                    ensure_steam_runtime(APP/'bin',self.game_pid)

                    session=os.environ.get('NIGHTREIGN_PORTABLE_SESSION')

                    capture_state=Path(os.environ.get('NIGHTREIGN_MANUAL_STEAM_STATE',str(Path(session)/'extra/manual-steam' if session else Path(os.environ['LOCALAPPDATA'])/'NightreignManualSteam')))

                    process = subprocess.Popen([native_path(executable,config=True),'--parent-pid',str(os.getpid()),'--game-pid-file',native_path(STATE/'game-process.json'),'--team-session-file',native_path(capture_state/'current-team-session.json')], cwd=executable.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,

                                               stderr=error_file, text=True, encoding='utf-8-sig', errors='replace',

                                               creationflags=subprocess.CREATE_NO_WINDOW)

                    self.bridge = process
                    audit_deadline=time.monotonic()+3

                    self.bridge_last_message=time.monotonic()

                    for line in process.stdout:

                        if self.stop.is_set(): break

                        try:

                            item = json.loads(line)

                            if isinstance(item,dict) and item.get('type')=='overlay-error' and item.get('steamId'):
                                self.events.put(('callback',lambda sid=item['steamId']:self.external_profile(sid)))
                                continue
                            if isinstance(item, dict) and 'state' in item:

                                self.bridge_last_message=time.monotonic()

                                if item.get('gamePid') and item['gamePid']!=self.game_pid:continue

                                if item.get('state') == 'connected' and item.get('gamePid'):
                                    try:
                                        audit = self.audit or {}
                                        pending = audit.get('result') or {}
                                        in_round = pending.get('scope') == 'pending_expedition_snapshot'
                                        current = in_round and pending.get('isCurrentSession')
                                        key = (item['gamePid'], self.rounds.identity(audit)) if current else None
                                        if key != pending_key:
                                            pending_key, pending_since = key, time.monotonic()
                                        locked = in_round and self.rounds.get(audit)
                                        # A previous pending snapshot may survive a switch to another team.
                                        if locked and not current:
                                            known={str(r['steamId']) for r in locked['rows']}
                                            locked=all(str(r['steamId']) in known for r in item.get('peers',[]) if r.get('connectionVerified'))
                                        expired = current and time.monotonic()-pending_since > 15
                                        if locked or expired:
                                            if self.slot_reader.pid:self.slot_reader.close()
                                        elif audit or time.monotonic()>=audit_deadline:
                                            proof=self.slot_reader.poll(item,False)
                                            if proof:item['slotProof']=proof
                                    except (OSError, ValueError, subprocess.SubprocessError) as exc:
                                        item['slotError'] = str(exc)
                                self.events.put(('peers', item))

                        except ValueError: pass

                    if not self.stop.is_set() and self.game_pid:self.events.put(('peers', {'state': 'error','gamePid':self.game_pid,'error': '账号组件退出，正在重试', 'peers': []}))

            except OSError as exc: self.events.put(('status', '账号组件启动失败：' + str(exc)))

            finally:

                if self.bridge and self.bridge.poll() is None:

                    self.stop_bridge(self.bridge)

                    try: self.bridge.wait(timeout=3)

                    except subprocess.TimeoutExpired: self.bridge.kill()

                self.bridge = None

            self.stop.wait(.1 if self.bridge_restart.is_set() else 5)



    def history_loop(self):

        while not self.stop.is_set():

            try:

                with self.index_lock: changed = self.index.refresh()

                if changed: self.events.put(('history', self.index.record_count))

            except Exception as exc: self.events.put(('status', '历史库读取失败：' + str(exc)))

            self.stop.wait(3)



    def audit_loop(self):

        try: detector = load_detector()

        except Exception as exc: self.events.put(('status', '遗物检测组件加载失败：' + str(exc))); return

        previous = None

        while not self.stop.is_set():

            forced = self.force.is_set()

            if forced: self.force.clear()

            with self.generation_lock: generation, path = self.save_version, self.target_path

            try:

                stat = Path(path).stat()

                signature = (path, stat.st_mtime_ns, stat.st_size, generation, detector.engine_signature())

                if not forced and (not self.auto_enabled or signature == previous): self.stop.wait(.5); continue

                payload = detector.scan_backup(path); previous = signature

                self.events.put(('audit', (generation, payload, '')))

            except Exception as exc:

                self.events.put(('audit', (generation, None, '等待可读取的存档：' + str(exc))))

                self.stop.wait(3)

            self.stop.wait(.6)



    def apply_peers(self, message):

        self.last_event = time.monotonic()

        self.network_log.write(message)

        self.bridge_state = message
        if message.get("slotProof") or self.rounds.candidates:self.rounds.observe(message)

        self.journal.write('connections', {k:v for k,v in message.items() if k not in ('observedAt','logPosition')})

        self.write_connection_diagnostic(message)

        peers = [r for r in message.get('peers', []) if r.get('connectionVerified')]

        if message.get('gamePid') != self.network_game_pid:
            if message.get('gamePid') and self.network_game_pid:self.retired_peers={}
            self.network_cache = {}; self.network_game_pid = message.get('gamePid')
        for peer in peers:
            sid = str(peer.get('steamId', '') or '')
            if not sid: continue
            snapshot = {k: peer.get(k) for k in ('etwPing', 'connectionQuality') if peer.get(k) is not None}
            if snapshot: self.network_cache[sid] = snapshot

        lobby_peers = [dict(r) for r in message.get('lobbyPeers', [])
                       if r.get('steamId') and str(r.get('steamId')) not in
                       {str(p.get('steamId')) for p in peers}]

        if message.get('state')=='connected':
            active={str(p['steamId']) for p in peers+lobby_peers}
            retired=getattr(self,'retired_peers',{})
            now=time.monotonic()
            for sid,last in list(retired.items()):
                if sid in active:retired[sid]=now
                elif now-last>=2:del retired[sid]
            self.network_cache={k:v for k,v in self.network_cache.items() if k in active and k not in retired}
        elif message.get('state')=='waiting_game':
            self.retired_peers={}
        order={p['steamId']:i for i,p in enumerate(self.peers)}

        peers.sort(key=lambda p:(order.get(p['steamId'],len(order)),p['steamId']))

        key = (message.get('gamePid'), tuple(sorted(p['steamId'] for p in peers)))

        with self.generation_lock:

            if key != self.team_key:

                self.team_key = key; self.team_version += 1; self.team_epoch = time.time()

            self.peers = peers

            self.lobby_peers = lobby_peers

        self.update_mapping()

        self.connect_button.configure(text='重新连接' if message.get('gamePid') else '连接游戏')

        self.status.set('等待游戏启动' if message['state'] == 'waiting_game' else

                        message.get('error', '账号组件异常') if message['state'] == 'error' else

                        '游戏已识别 · Steam接口可用，等待本场匹配响应' if message.get('gameIpcSeen') is False and message.get('matchedLobbyId','0')=='0' else

                        '游戏已识别 · Steam已连接 · %s 位队友%s' % (len(peers) or len(lobby_peers), '' if message.get('loggingEnabled') else '；Steam日志尚未确认开启'))

        self.render()



    def write_connection_diagnostic(self, message):

        # Independent of visual changes: an unchanged overlay must not freeze diagnostics.

        now = time.time()

        if now - self.last_diagnostic < 2: return

        self.last_diagnostic = now

        try:

            STATE.mkdir(parents=True, exist_ok=True)

            payload = {'updatedAt': now, 'assistantPid': os.getpid(),

                       'bridgeState': message, 'savePath': self.target_path,

                       'overlayRenderer':type(self.surface).__name__ if self.surface else 'Tk',

                       'overlayProcessExit':self.surface.process.poll() if self.surface else None,

                       'pendingRecord': (self.audit or {}).get('result', {}).get('record'),

                       'pendingScope': (self.audit or {}).get('result', {}).get('scope')}

            temp = STATE / 'connection-status.tmp'

            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf8')

            temp.replace(STATE / 'connection-status.json')

        except OSError: pass



    def pending_accounts_for_review(self):
        if self.mapping or not self.audit:return {}
        rows=self.rounds.proposal(self.audit)
        if not rows:return {}
        for p in rows:
            if p['seat']==1:continue
            review=self.review_values(p)
            saved=self.index.record(f"{self.audit['result']['record']['id']}:{p['seat']}") or {}
            if saved.get('steamId') or review.get('steamId') or 'steamId' in review.get('explicitFields',[]):return {}
        return {p['seat']:p for p in rows if p['seat']!=1}

    def update_mapping(self):

        saved=self.rounds.get(self.audit) if self.audit else None
        if saved and saved is self.mapping and self.manual_links=={r['seat']:r['steamId'] for r in saved['rows']}:return
        self.mapping = self.rounds.lock(self.audit) if self.audit else None
        if self.audit and not self.mapping:
            self.rounds.propose(self.audit,self.bridge_state)

        self.journal.write('round-mapping', {'record':(self.audit or {}).get('result',{}).get('record'),

                                          'mapping':self.mapping,'reason':self.rounds.reason})

        if self.audit and not self.mapping:
            result = self.audit.get('result') or {}
            if result.get('scope') == 'pending_expedition_snapshot':
                self.rounds.record_outcome(self.audit, method='unconfirmed')

        self.manual_links = {r['seat']: r['steamId'] for r in self.mapping['rows']} if self.mapping else {}



    def swap_teammates(self):

        if not self.audit or not self.mapping:

            self.status.set('开局后再交换：当前还没有两位队友的对应关系');return

        swapped=self.rounds.swap(self.audit)

        if not swapped:

            self.status.set('当前没有可交换的两位队友');return

        self.update_mapping();self.render_key=None;self.render()

        self.status.set('已交换两位队友的 Steam 顺序')



    def poll(self):

        if self.stop.is_set(): return
        package=os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE')
        migration_request=Path(package)/'data/migration-close.json' if package else STATE/'migration-close.json'
        if migration_request.is_file():
            try:recent=0<=time.time()-json.loads(migration_request.read_text('utf8')).get('at',0)<60
            except (OSError,ValueError,TypeError):recent=False
            if recent:self.close();return
        from control_panel import sync_ce_mark_controls
        sync_ce_mark_controls(self)
        if self.desktop:
            try:self.desktop.sync()
            except Exception:self.desktop.stop();self.desktop.fallback()

        if self.poll_job is not None:

            try: self.root.after_cancel(self.poll_job)

            except tk.TclError: pass

            self.poll_job = None

        try:

            while True:

                kind, value = self.events.get_nowait()

                if kind == 'peers': self.apply_peers(value)

                elif kind == 'status': self.status.set(value)

                elif kind == 'hotkey_error':self.shortcut_status.set(value);self.status.set(value)

                elif kind == 'capture_state':

                    label={'starting':'正在连接','listening':'已连接','stopped':'未连接','error':'连接失败'}.get(value.get('state'),'尚未启动')

                    self.capture_status.set('队伍账号：'+label+(' · 已取得本场大厅编号' if value.get('currentTeamLobbyId') else '')+(' · '+value['error'] if value.get('error') else ''))

                elif kind in ('history','steam_info'): self.render()

                elif kind == 'display_mode':self.toggle_display_mode()

                elif kind == 'refresh': self.refresh()

                elif kind == 'toggle': self.toggle()

                elif kind == 'callback': value()

                elif kind == 'archive_status': self.archive_status.set(value)

                elif kind == 'save_account_identity':self.update_save_identity()

                elif kind == 'backend_config':

                    if value.get('detectedSavePath') and not self.auto_switch_save:continue

                    self.backend_config = value

                    choices = {r['id']: r['name'] for r in value['libraries']}

                    self.target_library=value['config']['targetLibrary']

                    saved_path=value['config'].get('savePath','')

                    if saved_path:self._pending_auto_save_path=''

                    elif value.get('detectedSavePath'):self._pending_auto_save_path=value['detectedSavePath']

                    shown_path=saved_path or (self._pending_auto_save_path if self.auto_switch_save else self.target_path)

                    if not self.auto_switch_save and self._manual_path_requested:

                        if saved_path==self._manual_path_requested:self._manual_path_requested=''

                        else:shown_path=self.target_path

                    if shown_path!=self.target_path:self.path_var.set(shown_path)

                    self.last_observation=None

                    self.library_select['values'] = list(choices.values()); self.library_var.set(choices[self.target_library])

                    self.archive_status.set('共享后台已连接；审核与网页统计使用同一数据库')

                    self.enqueue_observation()

                elif kind == 'live': self.accept_live(value)

                elif kind == 'live_review':

                    request, state = value; self.accept_live(state)

                    for window in list(self.review_windows): window.accepted(request, state)

                elif kind == 'audit':

                    version, payload, error = value

                    if version != self.save_version: continue

                    # A transient file read failure does not discard the last successful save.

                    if payload is not None: self.accept_snapshot(payload); self.update_mapping();self.update_save_identity()

                    if error: self.audit_status.set(error)

                    else:

                        result = payload['result']; record = result.get('record') or {}

                        label = '显示进行中对局' if result.get('scope') == 'pending_expedition_snapshot' else '没有进行中记录，显示最近一局'

                        self.audit_status.set(label + ' #%s　%s' % (record.get('sequence', '—'), record.get('date', '')))

                    self.render()

        except queue.Empty: pass

        except Exception:

            # Tk otherwise silently stops this recurring callback after one bad event.

            STATE.mkdir(parents=True, exist_ok=True)

            with (STATE / 'poll-error.log').open('a', encoding='utf8') as log:

                log.write(time.strftime('%Y-%m-%d %H:%M:%S') + '\n' + traceback.format_exc() + '\n')

            self.status.set('显示更新出错，已记录日志并继续重试')

        if self.peers and self.last_event and time.monotonic() - self.last_event > 8:

            self.apply_peers({'state': 'error', 'error': '连接信息未更新，已清除旧队友显示', 'peers': []})

        self.poll_job = self.root.after(120, self.poll)



    def label(self, parent, text, color='#ffffff', bold=False, size=10, max_width=None):

        face=tkfont.Font(family='Microsoft YaHei UI',size=size,weight='bold' if bold else 'normal')

        text=str(text).replace('\n',' ')

        original=text

        if max_width and face.measure(text)>max_width:

            lo,hi=0,len(text)

            while lo<hi:

                mid=(lo+hi+1)//2

                if face.measure(text[:mid]+'…')<=max_width:lo=mid

                else:hi=mid-1

            text=text[:lo]+'…'

        label=tk.Label(parent,text=text,fg=color,bg='#111b26',anchor='w',justify='left',font=face,padx=10,pady=2,wraplength=0)

        label.face=face;label.full_text=original;label.pack(fill='x')

        label.bind('<ButtonPress-1>',self.drag_start);label.bind('<B1-Motion>',self.drag_move);label.bind('<ButtonRelease-1>',self.drag_end)

        return label



    def teammate_card(self,parent,roster):

        card=tk.Frame(parent,bg='#111b26');card.pack(fill='x',pady=1)

        color={1:'#62b8ef',2:'#8fbd71',3:'#e87973'}.get(roster,'#748497')

        tk.Frame(card,bg=color,width=2).pack(side='left',fill='y',padx=(6,0),pady=3)

        content=tk.Frame(card,bg='#111b26');content.pack(side='left',fill='x',expand=True)

        return content



    def fit_overlay(self,shown):

        def labels(widget):

            for child in widget.winfo_children():

                if not child.winfo_manager():continue

                if isinstance(child,tk.Label) and hasattr(child,'full_text'):yield child

                yield from labels(child)

        rows=list(labels(self.overlay))

        try:limit=self.width_limit.get()

        except tk.TclError:limit=self.settings.get('overlayMaxWidth',760)

        cap=max(160,min(limit,self.root.winfo_screenwidth()-30))

        width=min(cap,max(320 if shown else 160,max((r.face.measure(r.full_text)+42 for r in rows),default=160)))

        for row in rows:

            text=row.full_text;available=width-42

            if row.face.measure(text)>available:

                lo,hi=0,len(text)

                while lo<hi:

                    mid=(lo+hi+1)//2

                    if row.face.measure(text[:mid]+'…')<=available:lo=mid

                    else:hi=mid-1

                text=text[:lo]+'…'

            if row.cget('text')!=text:row.configure(text=text)

        self.overlay.update_idletasks()

        height=sum(w.winfo_reqheight() for w in self.overlay.pack_slaves())+4

        right='overlayLeftMargin' not in self.settings and 'x' not in self.settings;gap=max(0,self.settings.get('overlayRightMargin',32) if right else self.settings.get('overlayLeftMargin',self.settings.get('x',0)) or 0)

        if gap>self.root.winfo_screenwidth()-160:gap=32

        width=min(width,max(160,self.root.winfo_screenwidth()-gap));height=min(max(height,28),self.root.winfo_screenheight()-40)

        x=self.root.winfo_screenwidth()-gap-width if right else gap

        target=(width,height,max(0,min(x,self.root.winfo_screenwidth()-width)),max(0,min(self.overlay.winfo_y(),self.root.winfo_screenheight()-height)))

        current=(self.overlay.winfo_width(),self.overlay.winfo_height(),self.overlay.winfo_x(),self.overlay.winfo_y())

        if current!=target:self.overlay.geometry('%sx%s+%s+%s'%target)



    def accept_snapshot(self,payload):
        previous=(self.audit or {}).get('result',{})
        pending='pending_expedition_snapshot'
        if payload['result'].get('scope')==pending:
            self.retired_peers={}
        elif previous.get('scope')==pending:
            # Steam may keep reporting the last team for several ticks after settlement.
            ids={str(v) for v in self.manual_links.values() if v}
            connected={str(p['steamId']) for p in self.peers+self.lobby_peers}
            if not ids or previous.get('isCurrentSession'):ids.update(connected)
            self.retired_peers={sid:time.monotonic() for sid in ids}
            for sid in ids:self.network_cache.pop(sid,None)
        self.audit=payload

    def visible_connections(self):
        retired=getattr(self,'retired_peers',{})
        return [p for p in self.peers+self.lobby_peers if str(p['steamId']) not in retired]

    def connection_view(self):

        result=self.audit['result'] if self.audit else {}

        if not self.visible_connections():return False

        if result.get('scope')!='pending_expedition_snapshot':return True

        # The save already carries the current expedition's seats and colors.
        # Even when Steam account mapping is unavailable, show the authoritative
        # in-game colors/styles instead of falling back to the pre-game no-color view.
        if result.get('isCurrentSession'):return False

        mapped={str(r['steamId']) for r in (self.mapping or {}).get('rows',[]) if r.get('identity')=='队友' or r.get('seat') in (2,3)}

        connected={str(p['steamId']) for p in self.peers}

        # A pending save may still belong to the previous expedition during matchmaking.

        return not mapped or not connected.issubset(mapped)



    def steam_warning(self,history,current_tag):

        label=history.get('ceLabel','')

        result=self.audit['result'] if self.audit else {}

        if label!='非法CE' or current_tag!='非法CE' or result.get('scope')!='latest_saved_record':return label

        mid=result.get('record',{}).get('id')

        if not mid or history.get('ceManualKind')=='illegal':return label

        sources=history.get('warningSources',[])

        illegal=[r for r in sources if r.get('ceKind')=='illegal']

        # Unknown provenance is preserved; suppress only a warning proven to be this match alone.

        previous=[r.get('ceKind') for r in history.get('records',[])+sources if r.get('matchId')!=mid]

        if 'illegal' in previous:return label

        if illegal and all(r.get('matchId')==mid for r in illegal):

            candidates=previous+[history.get('ceManualKind')]

            return LABELS.get(max((k for k in candidates if k in PRIORITY),key=PRIORITY.get,default=''),'')

        return label



    def render(self):

        fields=self.visible_fields()

        ids={str(p['steamId']) for p in self.peers + self.lobby_peers}|{str(sid) for sid in self.manual_links.values() if sid}

        self.steam_info.request(ids,self.settings.get('steamWebApiKey',''),fields)

        result=self.audit['result'] if self.audit else {}

        people=[p for p in result.get('players',[]) if p.get('identity')=='队友']

        pending=result.get('scope')=='pending_expedition_snapshot'

        connection=self.connection_view()

        rows=[]

        # Before the save exists the current opening proof can still identify
        # the two connected teammates. This is display-only and never persists.
        early=self.rounds.provisional_colors() if connection else {}

        linked=set()
        preview=self.pending_accounts_for_review() if not connection else {}

        if not connection:

            for person in people[:2]:

                review=self.review_values(person)

                current_id=((self.audit or {}).get('result') or {}).get('record',{}).get('id')

                saved=self.index.record(f'{current_id}:{person["seat"]}') if current_id else {}

                tentative=preview.get(person['seat'])
                if tentative:
                    link=tentative['steamId']
                elif saved and saved.get('steamId') and not self.mapping:
                    link=saved.get('steamId','')

                elif 'steamId' in review.get('explicitFields',[]):

                    link=review.get('steamId','')

                else:

                    link=self.manual_links.get(person['seat'])

                mapped=next((r for r in (self.mapping or {}).get('rows',[]) if r['seat']==person['seat']),{})

                if link:linked.add(str(link))
                history=self.index.lookup(link) if link else {}

                peer=next((p for p in self.peers if p['steamId']==link),{})

                steam=peer.get('steamName') or (tentative or mapped).get('steamName') or history.get('steamName') or saved.get('steamName','') or ''

                from ce_labels import kind as ce_kind

                perfect=bool(review.get('automaticPerfectCe',person.get('automaticPerfectCe')) or review.get('perfectCe') and review.get('ceStatus')=='ce')

                marking=ce_marking.flags();marks=ce_marking.audit_flags({'visibleIllegalCe':person.get('illegalCe'),'darkModifiedCe':person.get('darkModifiedCe')},marking)
                explicit_ce=bool(set(review.get('explicitFields',[])) & {'ceStatus','perfectCe'}) or bool(review.get('ceManuallyEdited'))
                perfect=perfect and (explicit_ce or marking['perfect'])
                suspected=bool(review.get('ceStatus')=='ce' or person.get('suspectedCe')) and (explicit_ce or marking['suspected'])
                tag=LABELS.get(ce_kind(illegal=marks['visibleIllegalCe'],dark=marks['darkModifiedCe'],perfect=perfect,suspected=suspected),'')

                if saved:

                    styles=saved.get('tags') or []

                else:

                    styles=review.get('tags') or person.get('systemStyles') or []

                title=merged_styles(styles) if 'styles' in fields else ''

                if 'styles' in fields and not title:title=person.get('role') or '未识别流派'

                if tag and 'ce' in fields:title+=(' · ' if title else '')+tag

                pieces=[steam or link or person.get('name') or '—'] if 'steam' in fields else []

                if 'encounters' in fields:

                    count=self.encounter_count(history)

                    if count>=self.encounter_threshold():pieces.append('同场 %s 次'%count)

                warning=self.steam_warning(history,tag)

                if warning and 'historyCe' in fields:pieces.append(warning)

                pieces.extend(self.public_extra(link or '',peer,False))
                note=history.get('notes','') if 'notes' in fields else ''
                if note:pieces.append(note)

                rows.append(self.overlay_row(None if tentative else person.get('rosterId'),title,pieces,bool(tag),link or '',peer,tag if 'ce' in fields else '',note,live_network=pending))

        if connection:
            view_peers=[]
            seen=set(linked)
            for candidate in self.visible_connections():
                sid=str(candidate.get('steamId') or '')
                if not sid or sid in seen:
                    continue
                seen.add(sid)
                view_peers.append(candidate)
            for peer in view_peers[:2]:

                history=self.index.lookup(peer['steamId'])

                name=peer.get('steamName') or history.get('steamName') or peer['steamId']

                roster=early.get(str(peer['steamId']))

                first=(history.get('ceLabel') or '') if 'historyCe' in fields else ''

                pieces=[name] if 'steam' in fields else []

                if 'encounters' in fields:

                    count=self.encounter_count(history)

                    if count>=1:pieces.append('同场 %s 次'%count)

                if first:pieces.append(first)
                pieces.extend(self.public_extra(peer['steamId'],peer,False))
                note=history.get('notes','') if 'notes' in fields else ''
                if note:pieces.append(note)

                rows.append(self.overlay_row(roster,'',pieces,bool(first),peer['steamId'],peer,note=note))

        rows.sort(key=lambda row:row[0] if row[0] in (1,2,3) else 4)

        title='出击前' if connection else '进行中对局' if pending else '最近一场'

        # Equipment/source changes still reach the backend even if the visible lines stay unchanged.

        self.enqueue_observation()

        self.write_latest()

        key=(title,tuple(rows),self.settings.get('overlayMaxWidth',760),self.settings.get('overlaySecondLineWidth',0))

        if key==self.render_key:return

        self.render_key=key

        if not hasattr(self,'overlay_heading'):

            header=tk.Frame(self.account_frame,bg='#111b26');header.pack(fill='x')

            tk.Button(header,text='详情',command=self.open_review,bg='#22364a',fg='#ffffff',bd=0,padx=7,pady=1).pack(side='right',padx=6)

            self.overlay_heading=self.label(header,title,'#ffffff',True,9)

            self.overlay_cards=[]

        self.overlay_heading.full_text=title

        while len(self.overlay_cards)<len(rows):

            content=self.teammate_card(self.equipment_frame,None)

            card=content.master;stripe=card.winfo_children()[0]

            self.overlay_cards.append((card,stripe,self.label(content,'' ,bold=True),self.label(content,'','#ffffff',size=9)))

        for index,(card,stripe,first,second) in enumerate(self.overlay_cards):

            if index>=len(rows):card.pack_forget();continue

            if not card.winfo_manager():card.pack(fill='x',pady=1)

            roster,title_line,summary,alert=rows[index][:4]

            color={1:'#62b8ef',2:'#8fbd71',3:'#e87973'}.get(roster,'#748497')

            if stripe.cget('bg')!=color:stripe.configure(bg=color)

            first.full_text=title_line;second.full_text=summary

            fg='#ffffff'

            if first.cget('fg')!=fg:first.configure(fg=fg)

        self.fit_overlay(len(rows));self.keep_overlay_unfocused()

        if self.surface:

            limit=self.settings.get('overlayMaxWidth',760)

            self.surface.render(title,rows,limit,dict(self.settings,overlayInitial='x' not in self.settings),scale=self.root.winfo_fpixels('1i')/96);self.update_overlay_visibility()

    def write_latest(self):

        outbox=self.backend.outbox.summary()

        marker=(id(self.audit),json.dumps((self.live_state or {}).get('round'),sort_keys=True),

                json.dumps(outbox,sort_keys=True),json.dumps(self.manual_links,sort_keys=True),

                tuple(p.get('steamId') for p in self.peers),self.visible)

        if marker==getattr(self,'last_runtime_marker',None):return

        self.last_runtime_marker=marker

        try:

            STATE.mkdir(parents=True,exist_ok=True)

            diagnostic={'updatedAt':time.time(),'peers':self.peers,'pendingSave':self.audit,'manualAccountLinks':self.manual_links,

                        'historyPeople':self.index.record_count,'overlayVisible':self.visible,'roundMapping':self.mapping,

                        'bridgeState':self.bridge_state,'roundMappingReason':self.rounds.reason,'sharedRound':self.live_state,

                        'outbox':outbox}

            temp=STATE/'latest.tmp';temp.write_text(json.dumps(diagnostic,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(STATE/'latest.json')

        except OSError:pass



    def close(self):

        for window in list(self.review_windows):

            if window.alive() and not window.save(quiet=True): return

        self.stop.set()

        if self.desktop:self.desktop.stop()
        self.steam_info.close()

        self.network_log.close()

        if self.poll_job is not None:

            try: self.root.after_cancel(self.poll_job)

            except tk.TclError: pass

        if self.keys: self.keys.close()

        if self.gamepad_keys:self.gamepad_keys.close()

        if self.bridge and self.bridge.poll() is None:

            self.stop_bridge(self.bridge)

        self.slot_reader.close()
        if self.surface:self.surface.close()

        self.journal.close()

        self.root.destroy()





def authorize_before_window(args):
    # The portable launcher keeps its non-elevated web server alive during handoff.
    if args.smoke_test or args.restart_after_pid or not os.getenv('NIGHTREIGN_ASSISTANT_WEB'):
        return False,''
    if ctypes.windll.shell32.IsUserAnAdmin():return False,''
    try:
        from game_connection import elevate
        STATE.mkdir(parents=True,exist_ok=True)
        if not elevate('assistant',parent_pid=os.getpid()):
            return False,'已使用普通权限启动，点击连接游戏可重新申请授权'
    except Exception as exc:
        return False,'普通权限启动，管理员授权失败：'+str(exc)
    # The approved successor waits for this process to exit before taking the mutex.
    try:(STATE/'restart-admin.json').write_text(json.dumps({'until':time.time()+8}),'utf8')
    except OSError:pass
    return True,''


def main():

    from windows_identity import set_process_identity

    set_process_identity()

    parser = argparse.ArgumentParser(); parser.add_argument('--restart-after-pid',type=int); parser.add_argument('--smoke-test', action='store_true'); parser.add_argument('--screenshot')

    args = parser.parse_args()

    if args.restart_after_pid:

        from ctypes import wintypes as W

        kernel=ctypes.WinDLL('kernel32');kernel.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];kernel.OpenProcess.restype=W.HANDLE;kernel.WaitForSingleObject.argtypes=[W.HANDLE,W.DWORD];kernel.CloseHandle.argtypes=[W.HANDLE]

        handle=kernel.OpenProcess(0x00100000,False,args.restart_after_pid)

        if handle:

            kernel.WaitForSingleObject(handle,30000);kernel.CloseHandle(handle)

    mutex = None

    if not args.smoke_test:

        from ctypes import wintypes as W

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)

        kernel.CreateMutexW.argtypes = [W.LPVOID, W.BOOL, W.LPCWSTR]; kernel.CreateMutexW.restype = W.HANDLE

        mutex = kernel.CreateMutexW(None, False, 'Local\\NightreignTeamAssistant')

        if not mutex: raise ctypes.WinError(ctypes.get_last_error())

        if ctypes.get_last_error() == 183:

            ctypes.windll.user32.MessageBoxW(None, '黑夜君临 · 出击档案已经在运行；可用 Ctrl+Alt+F10 显示浮窗。', '黑夜君临 · 出击档案', 0)

            return

    if not args.smoke_test:
        from desktop import require_runtime
        if not require_runtime():return
    handed_off,startup_notice=authorize_before_window(args)
    if handed_off:return
    try: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

    except (AttributeError, OSError): pass

    root = tk.Tk()
    use_desktop=not args.smoke_test
    if use_desktop:root.withdraw()
    app=Assistant(root,workers=not args.smoke_test,startup_prompted=bool(startup_notice or args.restart_after_pid))
    if startup_notice:app.status.set(startup_notice)
    if use_desktop:
        try:
            from desktop import Desktop
            app.desktop=Desktop(app,STATE)
        except Exception:
            (STATE/'desktop-error.log').write_text(traceback.format_exc(),'utf8')
            messagebox.showerror('出击档案','主窗口启动失败，请检查程序是否完整。详见 desktop-error.log。')
            app.close()
            return

    if args.smoke_test:

        app.index.entries = {'76561198000000001': {'ceLabel': '非法CE', 'matchCount': 3, 'ceRecordCount': 2, 'notes': '测试标注'}}

        app.apply_peers({'state': 'connected', 'gamePid': 1, 'loggingEnabled': True,

                         'peers': [{'steamId': '76561198000000001', 'steamName': '测试账号', 'connectionVerified': True}]})

        app.audit = {'result': {'scope': 'pending_expedition_snapshot', 'record': {'sequence': 42, 'date': '测试数据'},

                                'players': [{'seat': 2, 'identity': '队友', 'name': '游戏昵称', 'role': '隐士',

                                             'rosterId': 3, 'illegalCe': True, 'systemStyles': ['爆散隐']}]}}

        app.render(); root.update()

        if args.screenshot:

            from PIL import ImageGrab

            app.overlay.lift(); root.update(); time.sleep(.3)

            x, y = app.overlay.winfo_rootx(), app.overlay.winfo_rooty()

            ImageGrab.grab((x, y, x + app.overlay.winfo_width(), y + app.overlay.winfo_height())).save(args.screenshot)

        app.close(); return

    root.mainloop()





if __name__ == '__main__':

    try: main()

    except Exception:

        STATE.mkdir(parents=True, exist_ok=True); (STATE / 'error.log').write_text(traceback.format_exc(), encoding='utf8')

        raise
