"""Portable launcher; all persistent working data stays inside this folder."""

import ctypes

import sys

import json

import os

from pathlib import Path

import queue

import shutil

import socket

import subprocess

import threading

import time

import tkinter as tk

from tkinter import ttk, messagebox, filedialog

import urllib.request

import uuid

import webbrowser

import core



PACKAGE = Path(__file__).resolve().parent

identity_dir=PACKAGE/'app/save-lab/team-assistant'

if not identity_dir.is_dir():identity_dir=PACKAGE.parents[1]/'save-lab/team-assistant'

sys.path.insert(0,str(identity_dir))

from windows_identity import set_process_identity,apply_window_identity,PORTABLE_ID

from save_locator import discover,manual_preference

META = json.loads((PACKAGE / 'package.json').read_text('utf8'))

LEGACY_LOCAL = Path(os.environ['LOCALAPPDATA']) / 'NightreignPortable' / META['packageId']

LOCAL = PACKAGE / 'data'

LOCAL.mkdir(parents=True, exist_ok=True)

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))





def request(url, body=None, timeout=180):

    data = json.dumps(body, ensure_ascii=False).encode('utf8') if body is not None else None

    try:

        with OPENER.open(urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}), timeout=timeout) as f: return json.load(f)

    except urllib.error.HTTPError as e:

        raise ValueError(json.loads(e.read()).get('error', str(e))) from e





class Toolbox:

    def __init__(self):

        set_process_identity(PORTABLE_ID)

        self.headless='--assistant' in sys.argv

        self.root = tk.Tk();

        if self.headless:self.root.withdraw()

        try:apply_window_identity(self.root,PACKAGE/'app/save-lab/team-assistant/assets/app-icon.ico',PORTABLE_ID,subprocess.list2cmdline([str(Path(sys.executable).with_name('pythonw.exe')),str(PACKAGE/'launcher.py')]))

        except (OSError,tk.TclError):pass

        self.root.title('黑夜君临 · 出击档案 · 便携版'); self.root.geometry('840x600')

        self.events = queue.Queue(); self.session = None; self.server = None; self.overlay = None; self.manual = None; self.env = None; self.busy = False

        frame = ttk.Frame(self.root, padding=20); frame.pack(fill='both', expand=True)

        ttk.Label(frame, text='黑夜君临 · 出击档案', font=('Microsoft YaHei UI', 15, 'bold')).pack(anchor='w')

        ttk.Label(frame, text='共用战果数据库、完美遗物库、Steam 玩家库和判定规则；不包含 P2P。', wraplength=790).pack(anchor='w', pady=(8, 14))

        self.message = tk.StringVar(value='数据自动保存在本工具文件夹内。使用结束后关闭工具，复制整个文件夹即可带走。')

        ttk.Label(frame, textvariable=self.message, wraplength=790).pack(anchor='w', pady=(0, 12))

        buttons = ttk.Frame(frame); buttons.pack(fill='x')

        self.buttons = []

        for i, (label, fn) in enumerate([('载入／继续便携数据', self.load), ('打开战果记录网页', self.web), ('启动队友浮窗', self.float), ('半自动 SteamID 录入', self.manual_steam), ('打开数据文件夹', lambda: os.startfile(str(LOCAL)))]):

            b = ttk.Button(buttons, text=label, command=fn); b.grid(row=i // 2, column=i % 2, sticky='ew', padx=(0, 10), pady=5); self.buttons.append(b)

        buttons.columnconfigure(0, weight=1); buttons.columnconfigure(1, weight=1)

        ttk.Label(frame, text='本次游戏存档（只读取，不替换）：').pack(anchor='w', pady=(17, 5))

        self.save_path = tk.StringVar()

        preferred='';self.auto_switch_save=True

        from migrate_data import user_root,MAIN
        users=user_root(PACKAGE)
        saved_settings=users/'设置/assistant/settings.json'
        saved_db=users/MAIN/'reviews.sqlite'
        if not (users/'layout.json').exists():
            saved_settings=LOCAL/'workspace/extra/assistant/settings.json'
            saved_db=LOCAL/'workspace/app/save-lab/reviewer/data/reviews.sqlite'

        if saved_settings.is_file():

            try:

                saved=json.loads(saved_settings.read_text('utf8'));saved_path=saved.get('savePath','')

                self.auto_switch_save=bool(saved.get('autoSwitchSaveAccount',True))

                preferred=saved_path

            except (OSError,ValueError):pass

        if not self.auto_switch_save:preferred=manual_preference({'savePath':preferred},saved_settings.parent,saved_db)

        discovery=discover(preferred);self.save_path.set(discovery['path'] if self.auto_switch_save else preferred)

        line = ttk.Frame(frame); line.pack(fill='x')

        self.save_combo = ttk.Combobox(line, textvariable=self.save_path, values=[r['path'] for r in discovery['candidates']]); self.save_combo.pack(side='left', fill='x', expand=True)

        ttk.Button(line, text='选择并应用', command=self.pick_save).pack(side='left', padx=(8, 0))

        ttk.Label(frame, text='数据位置：本工具文件夹下的 用户数据。\n离开前等待网页显示“已保存”，关闭助手和工具箱，再把整个文件夹复制回U盘。\n不需要额外同步。原版P2P可与助手同时使用。', wraplength=790).pack(anchor='w', pady=15)

        self.root.protocol('WM_DELETE_WINDOW', self.close)

        self.root.after(0, self.poll)

        if self.headless:self.root.after(0,self.auto_start)



    def auto_start(self):

        self.task(lambda:(self._load(),self.events.put(('launch-assistant',None)),'已载入'))



    def watch_assistant(self):

        if getattr(self,'_closed',False):return

        alive=bool(self.overlay and self.overlay.poll() is None)

        # Elevation replaces the original process. The successor owns the same mutex.

        kernel=ctypes.windll.kernel32

        kernel.OpenMutexW.restype=ctypes.c_void_p

        kernel.OpenMutexW.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_wchar_p]

        handle=kernel.OpenMutexW(0x100000,False,'Local\\NightreignTeamAssistant')

        if handle:

            kernel.CloseHandle.argtypes=[ctypes.c_void_p];kernel.CloseHandle(handle);alive=True

        restart_marker=self.session/'设置/assistant/restart-admin.json' if self.session else None

        if alive:

            self._assistant_gone_since=None

            if self.overlay and self.overlay.poll() is not None and restart_marker:restart_marker.unlink(missing_ok=True)

        else:

            try:restarting=bool(restart_marker and json.loads(restart_marker.read_text('utf8')).get('until',0)>time.time())

            except (OSError,ValueError):restarting=False

            if not restarting:self.close();return

            since=getattr(self,'_assistant_gone_since',None)

            if since is None:self._assistant_gone_since=time.monotonic()

            elif time.monotonic()-since>=8:

                self.close();return

        self.root.after(750,self.watch_assistant)



    def task(self, fn):

        self.busy = True

        for b in self.buttons: b.state(['disabled'])

        def run():

            try: self.events.put(('done', fn()))

            except Exception as e: self.events.put(('error', str(e)))

        threading.Thread(target=run, daemon=True).start()



    def poll(self):
        request=PACKAGE/'data/migration-close.json'
        if request.is_file() and not self.busy:
            try:recent=0<=time.time()-json.loads(request.read_text('utf8')).get('at',0)<60
            except (OSError,ValueError,TypeError):recent=False
            # The elevated assistant is not necessarily self.overlay. It reads
            # this same request and exits first. watch_assistant then closes the
            # server and releases toolbox.lock after the shared mutex is gone.
            if recent and self.overlay is None:self.close();return


        try:

            while True:

                kind, text = self.events.get_nowait()

                if kind=='launch-assistant':

                    self.float();self.root.after(1000,self.watch_assistant);continue

                if kind == 'conflicts':

                    home, report, path = text

                    answer = messagebox.askyesnocancel('带回数据存在冲突', f"同一项在本机和网吧均有修改，共{len(report['conflicts'])}项。\n冲突明细：{path}\n\n是：冲突项采用带回值\n否：冲突项保留本机值\n取消：暂不导入\n没有冲突的修改仍会正常合并。")

                    if answer is not None:

                        self.task(lambda: (self._home_call(home, '/api/portable/import-return', {'resolution': 'away' if answer else 'home'}) and '带回数据已合并，冲突按所选方式处理，原数据已备份。'))

                    continue

                if kind in ('done', 'error'):

                    self.busy = False

                    for b in self.buttons: b.state(['!disabled'])

                self.message.set(text or '完成')

                if kind == 'error':

                    self.root.deiconify();messagebox.showerror('未完成，原数据保留', text)

        except queue.Empty: pass

        self.root.after(50, self.poll)



    def notify(self, text): self.events.put(('message', text))



    def ensure(self):

        if self.session is None: raise ValueError('请先载入便携数据')



    def url(self): return 'http://127.0.0.1:' + str(self.port)



    def _load(self):


        if self.session and self.server and self.server.poll() is None:

            return '数据已载入，自动保存在本工具文件夹内。'

        from migrate_data import prepare_users
        self.notify('正在读取用户数据…')
        program=json.loads((PACKAGE/'program-manifest.json').read_text('utf8'))
        for relative,digest in program.items():
            if relative.startswith('app/') and core.safe_member(relative) and core.sha(PACKAGE/relative)!=digest:
                raise ValueError('程序文件校验失败：'+relative)
        self.session=prepare_users(PACKAGE)
        self._start_server()

        return '已载入。数据自动保存在 用户数据；关闭工具后复制整个文件夹即可带走。'



    def _start_server(self):

        from check_dependencies import check

        report=check(PACKAGE, runtime_package=PACKAGE)

        core.atomic_json(LOCAL/'dependency-check.json',report)

        if not report['ok']:raise ValueError('便携组件不完整：'+'；'.join(report['errors']))

        if report['warnings']:self.notify('；'.join(report['warnings']))

        app = PACKAGE / 'app'; extra = self.session / '设置'; extra.mkdir(exist_ok=True)

        self.env = dict({key:value for key,value in os.environ.items() if not key.startswith('NIGHTREIGN_')}, NIGHTREIGN_USER_DATA=str(self.session),
                        NIGHTREIGN_MAIN_DATA=str(self.session/'战果数据库/现有库'),
                        NIGHTREIGN_LEGACY_ROOT=str(self.session/'战果数据库/旧版库'),
                        NIGHTREIGN_RULES_FILE=str(self.session/'判别规则/decision-rules.json'),
                        NIGHTREIGN_SHARED_CE_DB=str(self.session / '玩家记录/ce_relics.sqlite'),

                        NIGHTREIGN_PLAYER_LIBRARY=str(self.session / '玩家记录/players.json'), NIGHTREIGN_CE_STATE_DIR=str(extra / 'overlay'),

                        NIGHTREIGN_SHARED_ENGINE_CONFIG=str(LOCAL / 'shared-engine.json'), NIGHTREIGN_PORTABLE_SESSION=str(self.session),

                        NIGHTREIGN_PORTABLE_PACKAGE=str(PACKAGE), NIGHTREIGN_PORTABLE_VISIBLE_ROOT=os.environ.get('NIGHTREIGN_PORTABLE_VISIBLE_ROOT',str(PACKAGE.parent if PACKAGE.name=='程序文件' else PACKAGE)), NIGHTREIGN_PORTABLE_TOOLS=str(PACKAGE), NIGHTREIGN_PORTABLE_LAYOUT='folder',

                        NIGHTREIGN_REVIEW_PREFERENCES=str(extra / 'browser-preferences.json'), PYTHONNOUSERSITE='1', PYTHONPATH='')

        core.atomic_json(LOCAL / 'shared-engine.json', dict(reviewerRoot=str(app / 'save-lab/reviewer')))

        with socket.socket() as s:

            try:s.bind(('127.0.0.1',8785))

            except OSError:s.bind(('127.0.0.1',0))

            self.port=s.getsockname()[1]

        self.env.update(NIGHTREIGN_ASSISTANT_STATE=str(extra/'assistant'),NIGHTREIGN_ASSISTANT_WEB=self.url(),NIGHTREIGN_MANUAL_STEAM_STATE=str(extra/'manual-steam'))

        python = PACKAGE / 'runtime/python/pythonw.exe'

        # Check before starting the server, outside its startup timeout.
        import runpy
        runpy.run_path(str(app/'save-lab/reviewer/library_guard.py'))['startup'](app,self.session)
        log = (LOCAL / 'server.log').open('a', encoding='utf8')

        self.server = subprocess.Popen([str(python), str(app / 'save-lab/reviewer/server.py'), '--port', str(self.port)], cwd=app, env=self.env,

                                       stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)

        for _ in range(600):

            if self.server.poll() is not None: raise ValueError('网页服务启动失败，日志：' + str(LOCAL / 'server.log'))

            try:
                with socket.create_connection(('127.0.0.1',self.port),timeout=.05):pass
                request(self.url() + '/api/health',timeout=2); break
            except Exception: time.sleep(.05)

        else: raise ValueError('网页服务启动超时，工作副本已保留')

        self._apply_save()



    def _apply_save(self):

        path = self.save_path.get().strip()

        settings = request(self.url() + '/api/sync-config')

        valid=bool(path and Path(path).is_file())

        if path:self.env['NIGHTREIGN_ASSISTANT_SAVE']=path

        else:self.env.pop('NIGHTREIGN_ASSISTANT_SAVE',None)

        if not valid and not getattr(self,'auto_switch_save',True):return

        request(self.url() + '/api/sync-config', dict(savePath=path if valid else '', targetLibrary=settings['targetLibrary'], limit=settings['limit']))

        if valid:self.env['NIGHTREIGN_ASSISTANT_SAVE']=path

        else:self.env.pop('NIGHTREIGN_ASSISTANT_SAVE',None)

        location = self.session / '设置/assistant/settings.json'

        old = json.loads(location.read_text('utf8')) if location.exists() else {}

        old['savePath'] = path

        core.atomic_json(location, old)



    def load(self): self.task(self._load)

    def web(self):

        if self.session: webbrowser.open(self.url())

        else: self.message.set('请先载入便携数据')



    def float(self):

        try:

            self.ensure(); self._apply_save()

            if self.overlay and self.overlay.poll() is None: return

            self.overlay = subprocess.Popen([str(PACKAGE / 'runtime/python/pythonw.exe'), str(PACKAGE / 'app/save-lab/team-assistant/assistant.py')], env=self.env,

                                            cwd=PACKAGE / 'app', creationflags=subprocess.CREATE_NO_WINDOW)

        except Exception as e:

            self.root.deiconify();messagebox.showerror('无法启动浮窗', str(e))



    def pick_save(self):

        selected = filedialog.askopenfilename(title='选择本机黑夜君临存档', filetypes=[('游戏存档', '*.sl2 *.bak')])

        if selected: self.save_path.set(selected)

        if self.session: self.task(lambda: (self._apply_save() or '已更新网页和浮窗的存档路径；已开的浮窗请重新打开。'))



    def manual_steam(self):

        try:

            self.ensure()

            webbrowser.open(self.url()+'/#steam-sync')

        except Exception as exc:messagebox.showerror('无法打开半自动 SteamID 录入',str(exc))



    def home_service(self):

        home = filedialog.askdirectory(title='选择家里Nightreign工作目录（含save-lab文件夹）', initialdir=str(Path.home() / 'Documents/ChatGPT/Nightreign'))

        if not home: return None

        home = Path(home)

        if not (home / 'save-lab/reviewer/server.py').is_file(): raise ValueError('请选择包含save-lab/reviewer/server.py的目录')

        return home



    def _home_call(self, home, route, extra=None):

        url = 'http://127.0.0.1:8785'

        try: request(url + '/api/portable/preferences')

        except Exception:

            env = dict(os.environ, PYTHONNOUSERSITE='1', PYTHONPATH='')

            for key in list(env):

                if key.startswith('NIGHTREIGN_'): env.pop(key)

            self.home_process = subprocess.Popen([str(PACKAGE / 'runtime/python/pythonw.exe'), str(home / 'save-lab/reviewer/server.py'), '--port', '8785'], cwd=home, env=env,

                                                 creationflags=subprocess.CREATE_NO_WINDOW)

            for _ in range(80):

                try: request(url + '/api/portable/preferences'); break

                except Exception: time.sleep(.25)

            else: raise ValueError('本机正式网页未启动，请更新本机程序后重试')

        return request(url + route, dict(packagePath=str(PACKAGE), workspacePath=str(home), **(extra or {})))



    def import_home(self):

        try: home = self.home_service()

        except ValueError as e: return messagebox.showerror('目录无效', str(e))

        if not home: return

        def work():

            report = self._home_call(home, '/api/portable/import-return')

            if report['conflicts']:

                path = LOCAL / 'return-conflicts.json'; core.atomic_json(path, report)

                self.events.put(('conflicts', (home, report, path)))

                return '发现冲突，尚未导入；请在提示中选择处理方式。'

            return '带回数据已合并到本机，原数据已备份：' + str(report.get('backup'))

        self.task(work)



    def refresh_home(self):

        try: home = self.home_service()

        except ValueError as e: return messagebox.showerror('目录无效', str(e))

        if not home: return

        if self.session:

            return messagebox.showinfo('请先关闭便携会话', '关闭工具箱后重新打开，不载入便携数据，再从本机更新。已有工作数据会保留一份。')

        if not messagebox.askokcancel('出门前更新', '这会用本机最新数据重新建立出门基线和U盘当前包。\n若U盘有尚未导入的网吧修改，请先导入。原包仍留备份。继续？'): return

        self.task(lambda: (self._home_call(home, '/api/portable/refresh-package') and 'U盘已更新为本机最新数据，可以出门使用。'))



    @staticmethod

    def _close_window(process):

        # Ask this assistant's own window to stop its bridge cleanly.

        from ctypes import wintypes

        callback=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)

        @callback

        def visit(hwnd,param):

            pid=wintypes.DWORD();ctypes.windll.user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))

            if pid.value==process.pid:ctypes.windll.user32.PostMessageW(hwnd,0x0010,0,0)

            return True

        ctypes.windll.user32.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]

        ctypes.windll.user32.EnumWindows.argtypes=[callback,wintypes.LPARAM]

        ctypes.windll.user32.EnumWindows(visit,0)



    def close(self):

        if self.busy:

            messagebox.showinfo('正在处理', '请等待当前载入或保存完成后再退出。'); return

        try:
            manual_state = (self.env or {}).get('NIGHTREIGN_MANUAL_STEAM_STATE')
            if manual_state:
                sync_dir = Path(manual_state) / 'import-steam-sync'
                if sync_dir.is_dir():
                    (sync_dir / 'stop').write_text('stop', encoding='utf8')
        except OSError:
            pass

        for process in (self.manual, self.overlay, self.server):

            if process and process.poll() is None:

                if process is self.overlay:

                    self._close_window(process)

                else:process.terminate()

                try:process.wait(timeout=8)

                except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=5)

        self._closed=True

        self.root.destroy()





if __name__ == '__main__':

    import msvcrt

    with (LOCAL / 'toolbox.lock').open('a+b') as lock:

        try:

            if os.fstat(lock.fileno()).st_size==0:lock.write(b'1');lock.flush()

            lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)

        except OSError:

            alert=tk.Tk();alert.withdraw();messagebox.showinfo('已在运行','当前电脑已有这个工具箱，请使用已打开的窗口。');raise SystemExit(0)

        Toolbox().root.mainloop()
