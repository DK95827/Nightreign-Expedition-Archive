"""Manually selected save + manually browsed game history + compact pending overlay."""
import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk,filedialog
import uuid
from model import api,atomic,read,load_save,pending,matches

ROOT=Path(__file__).resolve().parent
STATE=Path(os.environ.get('NIGHTREIGN_MANUAL_STEAM_STATE',str(Path(os.environ['LOCALAPPDATA'])/'NightreignManualSteam')))
sys.path.insert(0,str(ROOT.parent/'team-assistant'))
from wpf_overlay import WpfOverlay


class App:
    def __init__(self,root):
        self.root=root;self.events=queue.Queue();self.snapshot=None;self.records=[];self.job=None;self.busy=False;self.sync_busy=False;self.render_key=None;self.closed=False;self.poll_job=None
        STATE.mkdir(parents=True,exist_ok=True);self.settings=read(STATE/'settings.json',{})
        self.captures=read(STATE/'captures.json',{});self.failed_sync=set()
        root.title('半自动补全SteamID · 持续监听');root.geometry('840x620')
        root.report_callback_exception=self.callback_error
        frame=ttk.Frame(root,padding=16);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='半自动补全SteamID',font=('Microsoft YaHei UI',14,'bold')).pack(anchor='w')
        ttk.Label(frame,text='自行选择游戏当前加载的存档。仅监听响应，不操作游戏、不替换存档，不使用 OCR 或虚拟手柄。',wraplength=800).pack(anchor='w',pady=8)
        line=ttk.Frame(frame);line.pack(fill='x')
        self.choose=ttk.Button(line,text='选择当前存档文件',command=self.pick);self.choose.pack(side='left')
        self.path_text=tk.StringVar(value='尚未选择；每次启动均需手动选择文件')
        ttk.Label(line,textvariable=self.path_text,wraplength=580).pack(side='left',padx=10)
        line=ttk.Frame(frame);line.pack(fill='x',pady=8)
        ttk.Label(line,text='主窗口：').pack(side='left')
        self.url=tk.StringVar(value=os.environ.get('NIGHTREIGN_ASSISTANT_WEB','http://127.0.0.1:8785'))
        ttk.Entry(line,textvariable=self.url,width=33).pack(side='left')
        ttk.Button(line,text='刷新主窗口状态',command=self.refresh).pack(side='left',padx=8)
        buttons=ttk.Frame(frame);buttons.pack(fill='x',pady=4)
        self.start_button=ttk.Button(buttons,text='开始监听（管理员）',command=self.start);self.start_button.pack(side='left')
        ttk.Button(buttons,text='停止监听',command=self.stop).pack(side='left',padx=8)
        ttk.Button(buttons,text='重试录入',command=lambda:self.sync(True)).pack(side='left')
        self.listener_text=tk.StringVar(value='监听尚未开始')
        ttk.Label(frame,textvariable=self.listener_text).pack(anchor='w',pady=(5,0))
        self.message=tk.StringVar(value='请先手动选择游戏当前加载的存档，再在游戏战果列表逐条选中待录入对局。无需进入对局详情或打开 Steam 主页。')
        ttk.Label(frame,textvariable=self.message,wraplength=800).pack(anchor='w',pady=8)
        columns=('date','boss','players','state')
        self.table=ttk.Treeview(frame,columns=columns,show='headings',height=12)
        for key,title,width in zip(columns,('时间','夜王／模式','缺少账号的队友','状态'),(175,150,275,150)):
            self.table.heading(key,text=title);self.table.column(key,width=width,minwidth=80)
        holder=ttk.Frame(frame);holder.pack(fill='both',expand=True);self.table.pack(in_=holder,side='left',fill='both',expand=True)
        scroll=ttk.Scrollbar(holder,orient='vertical',command=self.table.yview);scroll.pack(side='right',fill='y');self.table.configure(yscrollcommand=scroll.set)
        ttk.Label(frame,text='录入范围：所选存档中主窗口已收录的普通、深夜模式对局（1～3人）；单人局没有队友，不会查询 SteamID。浮窗显示前5场，完整列表见本窗口表格。\n换存档时先停止监听，再手动选择新文件。已有不同Steam链接保留，流派与CE标记不变。\n若尚未收到战果响应，请在战果记录中选中一条本次启动游戏后尚未选中过的对局记录（无需进入详情）；同一次游戏运行期间会话可复用。被玩家屏蔽时可能无法获取其 SteamID。',wraplength=800).pack(anchor='w',pady=8)
        self.surface=WpfOverlay(lambda:self.events.put(('show',None)),lambda x,y:self.events.put(('move',(x,y))),self.settings.get('x',80),self.settings.get('y',180),on_error=lambda value:self.events.put(('error',value)),state_dir=STATE)
        self.render();root.protocol('WM_DELETE_WINDOW',self.close);self.poll_job=root.after(500,self.poll)

    def callback_error(self,kind,value,tb):
        try:
            with (STATE/'gui-errors.log').open('a',encoding='utf8') as log:log.write(''.join(traceback.format_exception(kind,value,tb)))
        except OSError:pass
        self.render_key=None
        if hasattr(self,'message'):self.message.set('界面刷新失败，正在恢复：'+str(value))

    def refresh_controls(self):
        running=self.listening()
        self.start_button.state(['disabled'] if running else ['!disabled'])
        self.choose.state(['disabled'] if running or self.busy else ['!disabled'])

    def persist(self):
        self.settings.pop('autoSync',None);atomic(STATE/'settings.json',self.settings)

    def task(self,work,kind):
        if self.busy:return
        self.busy=True
        def run():
            try:self.events.put((kind,work()))
            except Exception as exc:self.events.put(('error',str(exc)))
        threading.Thread(target=run,daemon=True).start()

    def pick(self):
        if self.listening():self.message.set('请先停止监听，再选择另一份当前存档。');return
        selected=filedialog.askopenfilename(title='选择游戏当前加载的存档',filetypes=[('存档／备份','*.sl2 *.sl2.bak')])
        if not selected:return
        self.load_selected(selected)

    def load_selected(self,selected):
        base=self.url.get()
        self.message.set('正在读取所选存档及主窗口账号状态…')
        def load():return load_save(selected),api(base,'/api/bootstrap?library=all')['records']
        self.task(load,'loaded')

    def refresh(self):
        base=self.url.get();self.failed_sync.clear()
        self.task(lambda:api(base,'/api/bootstrap?library=all')['records'],'records')

    def listening(self):
        if not self.job:return False
        status=read(self.job/'status.json',{});state=status.get('state')
        if state not in ('starting','listening'):return False
        from listener import alive
        if status.get('pid') and not alive(status['pid']) or not status.get('pid') and time.time()-status.get('created',time.time())>120:
            atomic(self.job/'status.json',{'state':'error','error':'监听进程已退出或启动超时，可重新开始'})
            return False
        return True

    def start(self):
        if not self.snapshot:self.message.set('请先手动选择当前存档文件。');return
        if self.listening():self.message.set('已在监听，无需重复启动。');return
        self.job=STATE/'jobs'/uuid.uuid4().hex;self.job.mkdir(parents=True)
        ids=set(matches(self.snapshot['manifest']))
        known=[{'id':r['id'],'steamId':r.get('steamId','')} for r in self.records if r['id'].split('::')[-1].rsplit(':',1)[0] in ids]
        request={'stateDir':str(STATE),'snapshot':self.snapshot,'records':known,'parentPid':os.getpid()}
        atomic(self.job/'request.json',request);atomic(self.job/'status.json',{'state':'starting','created':time.time()})
        from game_connection import elevate,NAME
        try:
            if not elevate('listener',request=self.job/'request.json'):atomic(self.job/'status.json',{'state':'error','error':NAME+'的管理员授权已取消；未操作游戏'})
        except ValueError as error:atomic(self.job/'status.json',{'state':'error','error':str(error)})
        self.render_key=None

    def stop(self):
        if self.job:(self.job/'stop').touch()

    def sync(self,manual=False):
        if not self.snapshot or self.sync_busy:return
        rows=pending(self.snapshot,self.records,self.captures)
        ready={p['id']:p for row in rows for p in row['missing'] if p['steamId'] and (manual or p['id'] not in self.failed_sync)}
        if not ready:
            if manual:self.message.set('当前没有可写入的已核实账号。')
            return
        self.sync_busy=True;base=self.url.get()
        def work():
            written={};errors={}
            for rid,person in ready.items():
                try:
                    api(base,'/api/record-steam?library=all',{'id':rid,'value':person['steamId'],'onlyIfEmpty':True})
                    written[rid]=person['steamId']
                except Exception as exc:errors[rid]=str(exc)
            self.events.put(('synced',(written,errors)))
        threading.Thread(target=work,daemon=True).start()

    def render(self):
        all_rows=pending(self.snapshot,self.records,self.captures) if self.snapshot else []
        rows=[{**row,'missing':[p for p in row['missing'] if not p['steamId'] or p['id'] in self.failed_sync]} for row in all_rows]
        rows=[row for row in rows if row['missing']]
        status=read(self.job/'status.json',{}) if self.job else {}
        listening=status.get('state')=='listening'
        self.listener_text.set(('监听中' if listening else '监听已停止' if self.job else '监听尚未开始')+' · 收到战果响应 '+str(status.get('responses',0))+' 条 · 本次获取账号 '+str(status.get('newLinks',0))+' 个')
        shown={key:status.get(key) for key in ('state','calibrated','responses','newLinks','waitingForResponse','error','warnings','previewError')}
        key=json.dumps([rows,len(all_rows),shown,self.snapshot and self.snapshot['path']],ensure_ascii=False,sort_keys=True)
        if key==self.render_key:return
        self.table.delete(*self.table.get_children())
        for row in rows:
            received=sum(bool(p['steamId']) for p in row['missing']);state='录入失败，保留待办' if received else '尚缺 '+str(len(row['missing']))+' 个账号'
            mode=('深夜'+str(row['depth'])) if row.get('mode')==2 else '普通'
            self.table.insert('','end',values=(row['date'][:19],row['boss']+'／'+mode,'、'.join(dict.fromkeys(p['name'] for p in row['missing'])),state))
        running=status.get('state')=='listening'
        title=('监听中 · ' if running else '')+'尚未录入 '+str(len(rows))+' 场'
        lines=[]
        for row in rows[:5]:
            mode=('深夜'+str(row['depth'])) if row.get('mode')==2 else '普通'
            label=row['date'][5:16]+' · '+row['boss']+' · '+mode
            names='、'.join(dict.fromkeys(p['name'] for p in row['missing']))
            received=sum(bool(p['steamId']) for p in row['missing'])
            lines.append((0,label,('录入失败：' if received else '缺少：')+names,False))
        if len(rows)>5:lines.append((0,'另有 '+str(len(rows)-5)+' 场','点详情查看完整列表',False))
        if not self.snapshot:lines=[(0,'请手动选择当前存档','在详情面板选择文件后开始监听',False)]
        elif not rows:lines=[(0,'账号均已获取，正在后台录入' if all_rows else '当前主窗口目标均已录入','失败时会保留提示；换档前请停止监听',False)]
        if status.get('state')=='error':lines.insert(0,(0,'监听未启动或已停止',status.get('error',''),False))
        elif status.get('previewError'):lines.insert(0,(0,'实时预览暂未成功','日志仍在采集，停止监听时会统一录入',False))
        elif status.get('waitingForResponse'):lines.insert(0,(0,'尚未收到战果响应','请在战果记录中选中一条本次启动游戏后尚未选中过的多人模式记录（无需进入详情）',False))
        elif running and not status.get('calibrated'):lines.insert(0,(0,'等待队员编号校验','请选一局已知两位队友账号、本人非蓝色的三人战果',False))
        elif status.get('warnings'):lines.insert(0,(0,'本次有未能对应的响应','；'.join(status['warnings']),False))
        self.surface.render(title,lines,650,{'overlayFontSize':15,'overlayTextOpacity':1,'overlayBarOpacity':.6,'overlayBackgroundOpacity':.5,'overlayAnchorRight':self.settings.get('overlayAnchorRight',True),'overlayLeftMargin':self.settings.get('overlayLeftMargin',self.settings.get('x',0)),'overlayRightMargin':self.settings.get('overlayRightMargin',32)},show_details=False)
        self.render_key=key

    def poll(self):
        if self.poll_job:
            self.root.after_cancel(self.poll_job);self.poll_job=None
        try:self.poll_once()
        except Exception:
            self.callback_error(*sys.exc_info())
        finally:
            if not self.closed:
                try:self.refresh_controls()
                except Exception:self.callback_error(*sys.exc_info())
                self.poll_job=self.root.after(1000,self.poll)

    def poll_once(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind in ('loaded','records','error'):self.busy=False
                if kind=='loaded':
                    self.snapshot,self.records=value;self.path_text.set(self.snapshot['path']);self.failed_sync.clear();self.message.set('已载入所选存档。开始监听后，在游戏战果列表逐条选中；收到响应后约数秒更新。')
                elif kind=='records':self.records=value;self.message.set('主窗口账号状态已刷新。')
                elif kind=='error':self.message.set(value)
                elif kind=='show':self.root.deiconify();self.root.lift()
                elif kind=='move':self.settings.update(x=value[0],y=value[1],overlayAnchorRight=self.surface.anchor_right,overlayLeftMargin=self.surface.left_margin,overlayRightMargin=self.surface.right_margin);self.persist()
                elif kind=='synced':
                    self.sync_busy=False;written,errors=value;self.failed_sync.update(errors)
                    for row in self.records:
                        if row['id'] in written:row['steamId']=written[row['id']]
                    self.message.set('账号已录入。'+('未录入：'+next(iter(errors.values())) if errors else ''))
        except queue.Empty:pass
        self.captures=read(STATE/'captures.json',self.captures);self.render()
        self.sync()

    def close(self):
        self.closed=True
        if self.poll_job:self.root.after_cancel(self.poll_job);self.poll_job=None
        self.stop();self.surface.close();self.root.destroy()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--resume-request',type=Path)
    args=parser.parse_args();window=tk.Tk();app=App(window)
    if args.resume_request:
        previous=read(args.resume_request,{}).get('snapshot',{}).get('path')
        if previous:window.after(0,lambda:app.load_selected(previous))
    window.mainloop()
