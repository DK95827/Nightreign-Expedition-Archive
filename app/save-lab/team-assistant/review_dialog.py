"""In-game review editor; saves to a durable outbox before closing the window."""
import copy
import json
import re
import threading
import uuid
import tkinter as tk
from tkinter import ttk, messagebox

ALIASES = dict(zip(('追踪者','守护者','铁之眼','女爵','无赖','复仇者','隐士','执行者','学者','送葬者'),
                   ('追','鹰','眼','爵','赖','蜗','隐','执','学','修')))
CE = {'未判断': ('unknown', False), '非CE': ('clean', False), 'CE': ('ce', False), '完美遗物': ('ce', True)}


class ReviewDialog:
    def __init__(self, app):
        self.app = app; self.window = tk.Toplevel(app.root); self.window.title('局内审核 · 与主窗口共享')
        self.window.geometry('650x700'); self.window.minsize(600, 600)
        self.observation = copy.deepcopy(app.build_observation())
        self.owner = self.observation['snapshot']['ownerSteamId']; self.mid = self.observation['snapshot']['result']['record']['id']
        self.state = None; self.person = None; self.tags = []; self.checks = {}; self.sent = set(); self.baseline = {}; self.retry_patch = None
        frame = ttk.Frame(self.window, padding=14); frame.pack(fill='both', expand=True)
        self.status = tk.StringVar(value='正在读取共享数据库……')
        ttk.Label(frame, textvariable=self.status, wraplength=610).pack(anchor='w', pady=(0, 10))
        self.who = tk.StringVar(); self.select = ttk.Combobox(frame, textvariable=self.who, state='readonly')
        self.select.pack(fill='x'); self.select.bind('<<ComboboxSelected>>', self.switch)
        self.identity = tk.StringVar(); ttk.Label(frame, textvariable=self.identity, wraplength=610).pack(anchor='w', pady=8)
        self.ce = tk.StringVar(value='未判断')
        line = ttk.Frame(frame); line.pack(fill='x')
        ttk.Label(line, text='人工CE判断').pack(side='left')
        self.ce_select = ttk.Combobox(line, textvariable=self.ce, values=list(CE), state='readonly', width=12)
        self.ce_select.pack(side='left', padx=8)
        ttk.Button(line, text='全部流派确认', command=lambda: [v.set(True) for v in self.checks.values()]).pack(side='right')
        ttk.Label(frame, text='流派（勾选表示已确认，×删除）').pack(anchor='w', pady=(12, 5))
        tag_container = ttk.Frame(frame); tag_container.pack(fill='x')
        self.tag_canvas = tk.Canvas(tag_container, height=120, highlightthickness=0)
        tag_scroll = ttk.Scrollbar(tag_container, orient='vertical', command=self.tag_canvas.yview)
        self.tag_canvas.configure(yscrollcommand=tag_scroll.set)
        self.tag_canvas.pack(side='left', fill='x', expand=True); tag_scroll.pack(side='right', fill='y')
        self.tag_frame = ttk.Frame(self.tag_canvas)
        tag_window = self.tag_canvas.create_window((0, 0), window=self.tag_frame, anchor='nw')
        self.tag_frame.bind('<Configure>', lambda _: self.tag_canvas.configure(scrollregion=self.tag_canvas.bbox('all')))
        self.tag_canvas.bind('<Configure>', lambda e: self.tag_canvas.itemconfigure(tag_window, width=e.width))
        add = ttk.Frame(frame); add.pack(fill='x', pady=5)
        self.new_tag = tk.StringVar(); entry = ttk.Entry(add, textvariable=self.new_tag); entry.pack(side='left', fill='x', expand=True)
        entry.bind('<Return>', lambda _: self.add_tag())
        ttk.Button(add, text='添加流派', command=self.add_tag).pack(side='left', padx=(6, 0))
        ttk.Label(frame, text='玩家标注（例如“大佬”，跟随Steam账号）').pack(anchor='w', pady=(12, 4))
        self.account_notes = tk.Text(frame, height=3, wrap='word'); self.account_notes.pack(fill='x')
        ttk.Label(frame, text='本局备注').pack(anchor='w', pady=(10, 4))
        self.notes = tk.Text(frame, height=3, wrap='word'); self.notes.pack(fill='x')
        ttk.Label(frame, text='保存先写入本地队列；局内暂存，战后自动合并到完整战果。', foreground='#536273', wraplength=610).pack(anchor='w', pady=10)
        actions = ttk.Frame(frame); actions.pack(fill='x', pady=6)
        self.save_button = ttk.Button(actions, text='保存此人', command=self.save); self.save_button.pack(side='left')
        ttk.Button(actions, text='保存并下一位', command=self.save_next).pack(side='left', padx=8)
        ttk.Button(actions, text='重新读取共享数据', command=self.load).pack(side='right')
        app.review_windows.append(self)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.load()

    def alive(self):
        try: return bool(self.window.winfo_exists())
        except tk.TclError: return False
    def load(self):
        self.status.set('正在读取共享数据库……')
        def work():
            try:
                self.app.backend.ensure()
                state = self.app.backend.round(self.owner, self.mid)
                if not state.get('round'):
                    state = self.app.backend.request('/api/live-assistant/observe', self.observation)
                self.app.events.put(('callback', lambda: self.loaded(state) if self.alive() else None))
            except Exception as exc:
                message = str(exc)
                self.app.events.put(('callback', lambda: self.status.set('读取失败：' + message) if self.alive() else None))
        threading.Thread(target=work, daemon=True).start()
    def loaded(self, state):
        self.state = state
        options = [str(p['person']['seat']) + ' · ' + p['person']['name'] + ' · ' + p['person']['role'] for p in state['players']]
        self.select['values'] = options
        target = next((i for i, p in enumerate(state['players']) if p['person']['seat'] == 2), 0)
        self.select.current(target); self.show_person(state['players'][target])
    def current_values(self):
        status, perfect = CE[self.ce.get()]
        return {'tags': list(self.tags), 'confirmedTags': [tag for tag in self.tags if self.checks[tag].get()],
                'ceStatus': status, 'perfectCe': perfect, 'notes': self.notes.get('1.0', 'end-1c'),
                'accountNotes': self.account_notes.get('1.0', 'end-1c')}
    def switch(self, _=None):
        if self.person: self.save(quiet=True)
        index = self.select.current()
        if self.state and 0 <= index < len(self.state['players']): self.show_person(self.state['players'][index])
    def show_person(self, person):
        self.person = person; meta = person['person']; draft = dict(person['draft']); final = person.get('finalRecord')
        if final and self.state['round']['state'] != 'conflict':
            draft.update(tags=final['tags'], confirmedTags=final['confirmedTags'], ceStatus=final.get('manualCeStatus', final['ceStatus']),
                         perfectCe=final.get('perfectCe', False), notes=final['notes'])
        sid = draft.get('steamId') or (final or {}).get('steamId', '')
        if draft.get('accountNotes') is None:
            draft['accountNotes'] = self.app.index.lookup(sid).get('notes', '') if sid else ''
        key = 'review:%s:%s:%s' % (self.owner, self.mid, meta['seat'])
        queued = self.app.backend.outbox.get(key)
        self.retry_patch = None
        if queued:
            queued_item = json.loads(queued['body']); draft.update(queued_item['patch']); self.sent.add(queued_item['requestId'])
            if queued['state'] == 'blocked': self.retry_patch = dict(queued_item['patch'])
        self.tags = list(draft['tags']); self.checks = {tag: tk.BooleanVar(value=tag in draft['confirmedTags']) for tag in self.tags}
        self.draw_tags()
        ce = '完美遗物' if draft.get('perfectCe') else {'unknown': '未判断', 'clean': '非CE', 'ce': 'CE'}[draft['ceStatus']]
        self.ce.set(ce)
        automatic = bool((final or meta).get('illegalCe') or (final or meta).get('darkModifiedCe'))
        self.ce_select.configure(values=['CE', '完美遗物'] if automatic else list(CE), state='disabled' if meta['seat'] == 1 else 'readonly')
        for widget, value in ((self.notes, draft.get('notes', '')), (self.account_notes, draft.get('accountNotes', ''))):
            widget.delete('1.0', 'end'); widget.insert('1.0', value)
        self.identity.set(meta['name'] + ' · ' + meta['role'] + '\nSteamID：' + (sid or '尚未对应；确认后会补入') + ('\n自动非法/暗改CE不能降为非CE。' if automatic else ''))
        self.baseline = self.current_values()
        self.status.set(('主窗口已有修改冲突，请核对后保存。' + self.state['round']['error']) if self.state['round']['state'] == 'conflict' else
                        '已自动录入，修改会直接写入主窗口。' if self.state['round']['state'] == 'archived' else '局内审核暂存中，尚不计入统计。')
        if queued and queued['state'] == 'blocked': self.status.set('上次暂存未合并：' + queued['error'] + '。核对后重新保存。')
    def draw_tags(self):
        for widget in self.tag_frame.winfo_children(): widget.destroy()
        for index, tag in enumerate(self.tags):
            row = ttk.Frame(self.tag_frame); row.grid(row=index // 2, column=index % 2, sticky='w', padx=(0, 18), pady=2)
            ttk.Checkbutton(row, text=tag, variable=self.checks[tag]).pack(side='left')
            ttk.Button(row, text='×', width=2, command=lambda t=tag: self.remove_tag(t)).pack(side='left', padx=3)
    def remove_tag(self, tag):
        self.tags.remove(tag); self.checks.pop(tag, None); self.draw_tags()
    def add_tag(self):
        if not self.person: return
        alias = ALIASES[self.person['person']['role']]
        additions = [s.strip() for s in re.split('[,，、;；\n]', self.new_tag.get()) if s.strip()]
        for value in additions:
            tag = value if value.endswith(alias) else value + alias
            if len(tag) > 40 or len(self.tags) >= 20: self.status.set('每人最多20个流派，单个最多40字'); return
            if tag not in self.tags: self.tags.append(tag); self.checks[tag] = tk.BooleanVar(value=False)
        self.new_tag.set(''); self.draw_tags()
    def save(self, quiet=False):
        if not self.person: return False
        values = self.current_values()
        patch = {key: value for key, value in values.items()
                 if (set(value) != set(self.baseline[key]) if key in ('tags', 'confirmedTags') else value != self.baseline[key])}
        if self.retry_patch: patch = {**self.retry_patch, **patch}
        if not patch:
            if not quiet: self.status.set('没有新的修改')
            return True
        if 'tags' in patch and 'confirmedTags' not in patch: patch['confirmedTags'] = values['confirmedTags']
        if 'ceStatus' in patch or 'perfectCe' in patch: patch.update(ceStatus=values['ceStatus'], perfectCe=values['perfectCe'])
        request = uuid.uuid4().hex
        item = {'ownerSteamId': self.owner, 'matchId': self.mid, 'seat': self.person['person']['seat'],
                'version': self.person['version'], 'recordVersion': self.person.get('recordVersion'), 'patch': patch, 'requestId': request}
        try:
            self.app.backend.review(item); self.sent.add(request); self.baseline = values; self.retry_patch = None
            self.status.set('已在本机保存，正在同步共享数据库……')
            self.app.backend_wake.set(); return True
        except Exception as exc:
            self.status.set('未保存：' + str(exc)); return False
    def save_next(self):
        if not self.save(): return
        index = self.select.current() + 1
        if index < len(self.state['players']): self.select.current(index); self.show_person(self.state['players'][index])
        else: self.close()
    def accepted(self, request, state):
        if request not in self.sent or not self.alive(): return
        self.state = state
        if self.person:
            self.person = next((p for p in state['players'] if p['person']['seat'] == self.person['person']['seat']), self.person)
        self.status.set('已写入共享数据库' + ('，完整战果已自动录入。' if state['round']['state'] == 'archived' else '，等待战后自动录入。'))
    def close(self):
        if self.person and not self.save(quiet=True): return
        if self in self.app.review_windows: self.app.review_windows.remove(self)
        self.window.destroy()
