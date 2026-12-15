"""Compact, themed control panel; rendering and detection remain in Assistant."""

import json,os,subprocess,sys,tkinter as tk,webbrowser,ctypes

from pathlib import Path

from tkinter import ttk

from shortcut_config import ACTIONS,KEYS,MODIFIERS,PAD_KEYS,keyboard_settings,gamepad_settings,validate

from steam_info import FIELDS,DEFAULT_FIELDS

BG='#101722';CARD='#182330';TEXT='#e9edf4';MUTED='#a7b5c5';GOLD='#e4c48b'



def paint_window_classes(root,color):

 """Use the panel color for the window classes Windows erases on restore."""

 try:

  value=color.lstrip('#');red,green,blue=(int(value[i:i+2],16) for i in (0,2,4))

  brush=ctypes.windll.gdi32.CreateSolidBrush(red|green<<8|blue<<16)

  user32=ctypes.windll.user32;user32.SetClassLongPtrW.restype=ctypes.c_void_p

  user32.SetClassLongPtrW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_void_p]

  nodes=[root]

  def walk(node):

   for child in node.winfo_children():nodes.append(child);walk(child)

  walk(root)

  handles=[root.winfo_id()]

  try:handles.append(int(root.wm_frame(),0))

  except (tk.TclError,ValueError):pass

  for hwnd in handles:

   try:user32.SetClassLongPtrW(hwnd,-10,brush)

   except (OSError,ValueError):pass

  for node in nodes:

   try:user32.SetClassLongPtrW(node.winfo_id(),-10,brush)

   except (tk.TclError,OSError,ValueError):pass

  root._class_brush_refs=getattr(root,'_class_brush_refs',[])+[brush]

 except (AttributeError,OSError,ValueError,TypeError):pass



def app_info():

 try:config=json.loads(Path(__file__).with_name('app_info.json').read_text('utf8'))

 except (OSError,ValueError):config={}

 return {'version':str(config.get('version','1.1.0-beta.2')),'github':str(config.get('github',''))}



def theme(root,mode='light'):

 dark=mode=='dark'

 bg,card_bg,text,muted,gold=('#101722','#182330','#e9edf4','#a7b5c5','#e4c48b') if dark else ('#ffffff','#f3f5f8','#182638','#556779','#85601f')

 border,button,hover,tab,accent=('#334356','#253548','#34485f','#2c3b4d','#e4c48b') if dark else ('#ccd5e0','#e9eef4','#dce5ef','#eee3ce','#e2c38a')

 style=ttk.Style(root)

 if style.theme_use()!='clam':style.theme_use('clam')

 style.configure('.',font=('Microsoft YaHei UI',10),background=bg,foreground=text)

 style.configure('TFrame',background=bg);style.configure('TLabel',background=bg,foreground=text)

 style.configure('Muted.TLabel',foreground=muted);style.configure('Title.TLabel',font=('Microsoft YaHei UI',20,'bold'),foreground=gold)

 style.configure('TLabelframe',background=bg,bordercolor=border,relief='solid');style.configure('TLabelframe.Label',foreground=gold,font=('Microsoft YaHei UI',11,'bold'))

 style.configure('TButton',padding=(14,8),background=button,foreground=text,bordercolor=border);style.map('TButton',background=[('active',hover)],foreground=[('disabled',muted)])

 style.configure('Accent.TButton',background=accent,foreground='#1b2431',font=('Microsoft YaHei UI',10,'bold'));style.map('Accent.TButton',background=[('active','#efd5a5')])

 style.configure('TCheckbutton',background=bg,foreground=text,padding=4);style.map('TCheckbutton',background=[('active',bg)])

 style.configure('TEntry',fieldbackground=card_bg,foreground=text,insertcolor=text,padding=7);style.map('TEntry',fieldbackground=[('readonly',card_bg)],foreground=[('readonly',text)])

 style.configure('TCombobox',fieldbackground=card_bg,foreground=text,padding=5);style.map('TCombobox',fieldbackground=[('readonly',card_bg)],foreground=[('readonly',text)])

 style.configure('TSpinbox',fieldbackground=card_bg,foreground=text,padding=5)

 style.configure('TNotebook',background=bg,borderwidth=0);style.configure('TNotebook.Tab',padding=(22,10),background=card_bg,foreground=text,expand=(0,0,0,0))

 style.map('TNotebook.Tab',background=[('selected',card_bg),('active',card_bg)],foreground=[('selected',text),('active',text)],expand=[('selected',(0,0,0,0))],padding=[('selected',(22,10)),('!selected',(22,10))])

 # Remove only the dotted focus decoration; tabs remain keyboard-focusable.

 def without_focus(layout):

  result=[]

  for element,options in layout:

   options=dict(options)

   if 'children' in options:options['children']=without_focus(options['children'])

   if element=='Notebook.focus':result.extend(options.get('children',[]))

   else:result.append((element,options))

  return result

 style.layout('TNotebook.Tab',without_focus(style.layout('TNotebook.Tab')))

 style.layout('Tick.TCheckbutton',[('Button.border',{'sticky':'nswe','children':[('Button.padding',{'sticky':'nswe','children':[('Checkbutton.label',{'sticky':'nswe'})]})]})])

 style.configure('Tick.TCheckbutton',padding=(10,7),borderwidth=1,relief='solid',background=button,bordercolor=border)

 style.map('Tick.TCheckbutton',background=[('selected',tab),('active',hover)],bordercolor=[('selected',gold),('active',gold)])

 root.configure(bg=bg);root.option_add('*TCombobox*Listbox.background',card_bg);root.option_add('*TCombobox*Listbox.foreground',text)

 def update_popups(widget):

  if isinstance(widget,tk.Canvas):widget.configure(background=bg)

  if isinstance(widget,ttk.Combobox):

   try:

    popup=root.tk.call('ttk::combobox::PopdownWindow',str(widget))

    root.tk.call(str(popup)+'.f.l','configure','-background',card_bg,'-foreground',text,'-selectbackground',tab,'-selectforeground',text)

   except tk.TclError:pass

  for child in widget.winfo_children():update_popups(child)

 update_popups(root)

 paint_window_classes(root,bg)

 root._panel_theme='dark' if dark else 'light'



def card(parent,title):

 box=ttk.LabelFrame(parent,text=title,padding=14);box.pack(fill='x',pady=(0,12));return box



def wrapped_text(parent,*,text=None,textvariable=None,style=None,pady=(0,0)):

 """Wrap against actual available width; bullets occupy their own hanging column."""

 row=ttk.Frame(parent);row.pack(fill='x',pady=pady)

 bullet=isinstance(text,str) and text.startswith('• ')

 if bullet:

  ttk.Label(row,text='•',anchor='nw').grid(row=0,column=0,sticky='nw',padx=(0,6))

  text=text[2:]

 options={'justify':'left','anchor':'nw','wraplength':600,'width':1}

 if text is not None:options['text']=text

 if textvariable is not None:options['textvariable']=textvariable

 if style:options['style']=style

 label=ttk.Label(row,**options);column=1 if bullet else 0

 label.grid(row=0,column=column,sticky='new');row.columnconfigure(column,weight=1)

 def resize(event):

  indent=row.grid_bbox(0,0)[2] if bullet else 0

  width=max(40,event.width-indent)

  if int(label.cget('wraplength'))!=width:label.configure(wraplength=width)

 row.bind('<Configure>',resize)

 return label





def checkbutton(parent,text,variable,command=None):

 widget=ttk.Checkbutton(parent,variable=variable,style='Tick.TCheckbutton',command=command)

 def update(*_):widget.configure(text=('√ ' if variable.get() else '□ ')+text)

 variable.trace_add('write',update);update();return widget



class ScrollPage(ttk.Frame):

 def __init__(self,parent):

  super().__init__(parent)

  self.canvas=tk.Canvas(self,borderwidth=0,highlightthickness=0,background=parent.winfo_toplevel().cget('background'))

  scrollbar=ttk.Scrollbar(self,orient='vertical',command=self.canvas.yview);scrollbar.pack(side='right',fill='y')

  self.canvas.configure(yscrollcommand=scrollbar.set);self.canvas.pack(side='left',fill='both',expand=True)

  self.body=ttk.Frame(self.canvas,padding=(14,18));window=self.canvas.create_window(0,0,window=self.body,anchor='nw')

  self.body.bind('<Configure>',lambda e:self.canvas.configure(scrollregion=self.canvas.bbox('all')))

  self.canvas.bind('<Configure>',lambda e:self.canvas.itemconfigure(window,width=e.width))

  def wheel(event):

   node=event.widget

   while node is not None and node is not self:node=getattr(node,'master',None)

   if node is self:self.canvas.yview_scroll(-int(event.delta/120),'units')

  self.bind_all('<MouseWheel>',wheel,add='+')



def update_display_state(app):

 if hasattr(app,'visibility_button'):app.visibility_button.configure(text='隐藏浮窗' if app.visible else '显示浮窗')

 if hasattr(app,'display_mode_button'):app.display_mode_button.configure(text='仅显示已选' if app.settings.get('showAllFields',False) else '显示全部')





def build_ce_mark_controls(app,parent):
 import ce_marking
 box=card(parent,'自动标注');line=ttk.Frame(box);line.pack(fill='x')
 app.ce_mark_flags={};app.ce_mark_revision=None
 for key,text in [('styles','自动识别流派'),('illegal','自动标注非法CE'),('dark','自动标注暗改CE'),('perfect','自动标注完美遗物'),('suspected','自动标注疑似CE')]:
  value=tk.BooleanVar(value=ce_marking.flags()[key]);app.ce_mark_flags[key]=value
  def changed(key=key,value=value):
   try:ce_marking.update({key:value.get()});app.render_key=None;app.render()
   except Exception as error:value.set(ce_marking.flags()[key]);app.status.set(str(error))
  checkbutton(line,text,value,changed).grid(row=0 if key=='styles' else 1 if key in ('illegal','dark') else 2,column=1 if key in ('dark','suspected') else 0,sticky='w',padx=(0,16),pady=3)
 ttk.Button(box,text='判别规则',command=lambda:app.open_archive('/?library=all&rules=styles')).pack(anchor='w',pady=(8,0))

def sync_ce_mark_controls(app):
 if not hasattr(app,'ce_mark_flags'):return
 import ce_marking
 data=ce_marking.payload()
 if data['revision']==app.ce_mark_revision:return
 app.ce_mark_revision=data['revision']
 for key,value in app.ce_mark_flags.items():value.set(data['flags'][key])
 app.render_key=None;app.render()


def build_display_controls(app,parent):

 line=ttk.Frame(parent);line.pack(fill='x',pady=(0,14))

 app.visibility_button=ttk.Button(line,command=app.toggle,width=12);app.visibility_button.pack(side='left',padx=(0,8))

 app.display_mode_button=ttk.Button(line,command=app.toggle_display_mode,width=12);app.display_mode_button.pack(side='left')

 update_display_state(app)



def build_display_settings(app,page):

 box=card(page,'显示内容');ttk.Label(box,text='选择“已选项目”时显示以下内容：',style='Muted.TLabel').pack(anchor='w')

 grid=ttk.Frame(box);grid.pack(fill='x',pady=(8,0));grid.columnconfigure((0,1),weight=1)

 chosen=set(app.settings.get('displayFields',DEFAULT_FIELDS));app.display_fields_vars={}

 def save_fields():

  app.settings['displayFields']=[key for key,var in app.display_fields_vars.items() if var.get()];app.persist();app.render_key=None;app.render()

 for i,(key,label) in enumerate(FIELDS.items()):

  var=tk.BooleanVar(value=key in chosen);app.display_fields_vars[key]=var

  checkbutton(grid,label,var,save_fields).grid(row=i//2,column=i%2,sticky='ew',padx=4,pady=4)

 box=card(page,'Steam信息');ttk.Label(box,text='Steam Web API Key（游戏时长可选，好友关系必填）').pack(anchor='w')

 app.steam_api_key=tk.StringVar(value=app.settings.get('steamWebApiKey',''));ttk.Entry(box,textvariable=app.steam_api_key,show='•').pack(fill='x',pady=8)

 def save_api():

  app.settings['steamWebApiKey']=app.steam_api_key.get().strip();app.persist();app.steam_info.issued.clear();app.render_key=None;app.render()

 ttk.Button(box,text='保存API Key并查询',command=save_api).pack(anchor='w')

 wrapped_text(box,text='只显示已发现的好友关系，用于推测组队；未找到时不显示。',style='Muted.TLabel',pady=(8,0))

 box=card(page,'网络指标')
 app.colored_ping_var=tk.BooleanVar(value=bool(app.settings.get('coloredPing',True)))
 def save_ping_color():
  app.settings['coloredPing']=app.colored_ping_var.get();app.persist();app.render_key=None;app.render()
 checkbutton(box,'彩色 Ping（按延迟分色）',app.colored_ping_var,save_ping_color).pack(anchor='w',pady=(0,8))

 wrapped_text(box,text='默认按延迟分成蓝、绿、黄、红；取消勾选后只显示白色数字，两种模式都不带单位。',style='Muted.TLabel',pady=(0,8))


 for text in [

  'Ping：数据发到对方、再返回本机所需的时间（毫秒），显示最近一次测得的数值。',

  '连接质量 = 1÷(1+0.01×√[(10×ΣPing²−(ΣPing)²)÷100])，以小数显示（如0.94）\n使用最近10次有效Ping。',

 ]:wrapped_text(box,text=text,pady=2)

 line=ttk.Frame(box);line.pack(fill='x',pady=(10,0))

 def logs():

  path=Path(app.network_log.handler.baseFilename).parent;path.mkdir(parents=True,exist_ok=True);os.startfile(path)

 ttk.Button(line,text='打开网络日志',command=logs).pack(side='left')



def build_main(app):

 root=app.root;info=app_info();

 try:

  from windows_identity import apply_window_identity

  package=os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE')

  command=[str(Path(package)/'runtime/python/pythonw.exe'),str(Path(package)/'launcher.py'),'--assistant'] if package else [sys.executable,str(Path(__file__).parent/'assistant.py')]

  apply_window_identity(root,Path(__file__).parent/'assets/app-icon.ico',command=subprocess.list2cmdline(command))

 except (OSError,tk.TclError):pass

 theme(root,app.settings.get('panelTheme','light'));root.title('黑夜君临 · 出击档案');root.geometry('840x760');root.minsize(800,730)

 def repaint_panel(_=None):root.update_idletasks();root.after(1,root.update_idletasks)

 def hide_before_restore():
  if root.state()=='iconic':
   app._panel_was_minimized=True;root.attributes('-alpha',0)
   def safety():
    if root.state()!='iconic':root.attributes('-alpha',1)
   root.after(1500,safety)

 def restore_after_paint(event=None):
  if event is not None and event.widget is not root:return
  if not getattr(app,'_panel_was_minimized',False):return
  root.attributes('-alpha',0);root.update_idletasks()
  def show():
   root.update_idletasks();root.attributes('-alpha',1);app._panel_was_minimized=False
  root.after(60,show)

 root.bind('<Unmap>',lambda e:root.after(40,hide_before_restore) if e.widget is root else None,add='+')
 root.bind('<Map>',restore_after_paint,add='+')

 shell=ttk.Frame(root,padding=20);shell.pack(fill='both',expand=True)

 header=ttk.Frame(shell);header.pack(fill='x')

 ttk.Label(header,text='黑夜君临 · 出击档案',style='Title.TLabel').pack(side='left');ttk.Label(header,text='v'+info['version'],style='Muted.TLabel').pack(side='right')

 ttk.Label(shell,text='Nightreign Expedition Archive',style='Muted.TLabel').pack(anchor='w',pady=(4,16))

 bar=ttk.Frame(shell);bar.pack(fill='x',pady=(0,16))

 app.connect_button=ttk.Button(bar,text='连接游戏',command=app.reconnect_game,style='Accent.TButton');app.connect_button.pack(side='left',padx=(0,8))

 ttk.Button(bar,text='全部记录',command=app.open_archive).pack(side='left',padx=(0,8))

 build_display_controls(app,shell)

 book=ttk.Notebook(shell);book.pack(fill='both',expand=True);app.panel_tabs={}

 for key,title in [('overview','概览'),('overlay','浮窗'),('shortcuts','快捷键'),('about','设置与关于')]:

  page=ScrollPage(book);book.add(page,text=title);app.panel_tabs[key]=page

 app.panel_notebook=book

 page=app.panel_tabs['overview'].body;status=card(page,'运行状态')

 app.status=tk.StringVar(value='正在加载本地历史……');app.capture_status=tk.StringVar(value='队伍账号：等待连接');app.audit_status=tk.StringVar(value='正在读取进行中或最近一局')

 for var in [app.status,app.capture_status,app.audit_status]:wrapped_text(status,textvariable=var,pady=3)

 build_ce_mark_controls(app,page)
 saves=card(page,'存档与记录')

 app.steam_account_label=tk.StringVar();app.save_account_label=tk.StringVar()

 for var in (app.steam_account_label,app.save_account_label):wrapped_text(saves,textvariable=var,pady=(0,4))

 app.auto_save_account=tk.BooleanVar(value=app.auto_switch_save)

 checkbutton(saves,'自动切换存档账号',app.auto_save_account,app.change_auto_save).pack(anchor='w')

 ttk.Label(saves,text='默认同步存档',style='Muted.TLabel').pack(anchor='w')

 line=ttk.Frame(saves);line.pack(fill='x',pady=6);app.path_var=tk.StringVar(value=app.target_path)

 ttk.Entry(line,textvariable=app.path_var,state='readonly').pack(side='left',fill='x',expand=True);ttk.Button(line,text='选择存档',command=app.browse).pack(side='left',padx=(8,0));ttk.Button(line,text='导入与同步设置',command=lambda:app.open_archive('/#import')).pack(side='left',padx=(8,0));app.path_var.trace_add('write',app.path_changed)

 app.auto=tk.BooleanVar(value=app.auto_enabled);checkbutton(saves,'存档变化时自动检测遗物',app.auto,app.change_auto).pack(anchor='w')

 app.archive_auto=tk.BooleanVar(value=app.archive_enabled);checkbutton(saves,'对局结束后自动归档',app.archive_auto,app.change_archive).pack(anchor='w')

 line=ttk.Frame(saves);line.pack(fill='x',pady=6);ttk.Label(line,text='默认归档库').pack(side='left');app.library_var=tk.StringVar(value='读取网页默认库……');app.library_select=ttk.Combobox(line,textvariable=app.library_var,state='readonly',width=28);app.library_select.pack(side='left',padx=10);app.library_select.bind('<<ComboboxSelected>>',app.change_library)

 ttk.Button(saves,text='从其他版本导入数据',command=app.begin_data_migration).pack(anchor='w',pady=(6,0))
 app.archive_status=tk.StringVar(value='共享后台：正在连接');wrapped_text(saves,textvariable=app.archive_status,style='Muted.TLabel',pady=(4,0))

 page=app.panel_tabs['overlay'].body;box=card(page,'外观')

 line=ttk.Frame(box);line.pack(fill='x',pady=4)

 app.width_limit=tk.IntVar(value=app.settings.get('overlayMaxWidth',760));app.font_size=tk.DoubleVar(value=app.settings.get('overlayFontSize',20.25));app.second_width=tk.IntVar(value=app.settings.get('overlaySecondLineWidth',0))

 for label,var,lo,hi,step,callback in [('最大宽度',app.width_limit,320,1600,40,app.change_width),('字体大小',app.font_size,10,32,.25,app.change_opacity)]:

  ttk.Label(line,text=label).pack(side='left',padx=(0,8));spin=ttk.Spinbox(line,from_=lo,to=hi,increment=step,textvariable=var,width=7,command=callback);spin.pack(side='left',padx=(0,24));spin.bind('<Return>',callback);spin.bind('<FocusOut>',callback)

 line=ttk.Frame(box);line.pack(fill='x',pady=4)


 app.text_percent=tk.DoubleVar(value=app.settings.get('overlayTextOpacity',1)*100);app.bar_percent=tk.DoubleVar(value=app.settings.get('overlayBarOpacity',1)*100);app.background_percent=tk.DoubleVar(value=app.settings.get('overlayBackgroundOpacity',app.settings.get('overlayOpacity',.35))*100);app.alpha_percent=app.text_percent

 line=ttk.Frame(box);line.pack(fill='x',pady=(12,4))

 for label,var in [('文字不透明度',app.text_percent),('颜色条',app.bar_percent),('背景',app.background_percent)]:

  ttk.Label(line,text=label).pack(side='left',padx=(0,6));spin=ttk.Spinbox(line,from_=0,to=100,textvariable=var,width=5,command=app.change_opacity);spin.pack(side='left');spin.bind('<Return>',app.change_opacity);spin.bind('<FocusOut>',app.change_opacity);ttk.Label(line,text='%').pack(side='left',padx=(3,16))

 line=ttk.Frame(box);line.pack(fill='x',pady=8)

 app.outline_var=tk.BooleanVar(value=app.settings.get('overlayOutline',False));checkbutton(line,'文字描边',app.outline_var,app.change_opacity).pack(side='left')

 ttk.Label(line,text='宽度').pack(side='left',padx=(16,6));app.outline_width=tk.DoubleVar(value=app.settings.get('overlayOutlineWidth',.35));spin=ttk.Spinbox(line,from_=0,to=2,increment=.05,textvariable=app.outline_width,width=6,command=app.change_opacity);spin.pack(side='left');spin.bind('<Return>',app.change_opacity);spin.bind('<FocusOut>',app.change_opacity)



 box=card(page,'浮窗操作');wrapped_text(box,text='点击“最近一场／进行中对局”打开本场战果。\n点击Steam昵称，打开玩家主页。\n点击“同场N次”打开该Steam账号的全部记录。\n拖动空白区域可移动浮窗。')

 line=ttk.Frame(box);line.pack(fill='x',pady=(8,0));app.swap_button=ttk.Button(line,text='交换队友 Steam 顺序',command=app.swap_teammates);app.swap_button.pack(side='left')

 wrapped_text(box,text='开局前只在已取得可靠本场编号证据时提前显示颜色；证据不足时保持灰色。开局后如果绿色和红色的 Steam 账号相反，点一次交换即可。',style='Muted.TLabel',pady=(8,0))

 build_display_settings(app,page)

 build_shortcuts(app,app.panel_tabs['shortcuts'].body)

 box=card(app.panel_tabs['about'].body,'面板设置');line=ttk.Frame(box);line.pack(fill='x')

 ttk.Label(line,text='面板主题').pack(side='left',padx=(0,12))

 app.panel_theme_var=tk.StringVar(value='深色' if app.settings.get('panelTheme')=='dark' else '浅色')

 selector=ttk.Combobox(line,textvariable=app.panel_theme_var,values=['浅色','深色'],state='readonly',width=8);selector.pack(side='left')

 selector.bind('<<ComboboxSelected>>',lambda e:app.change_panel_theme('dark' if app.panel_theme_var.get()=='深色' else 'light'))

 box=card(app.panel_tabs['about'].body,'关于');ttk.Label(box,text='黑夜君临 · 出击档案',font=('Microsoft YaHei UI',15,'bold')).pack(anchor='w');ttk.Label(box,text='Nightreign Expedition Archive',style='Muted.TLabel').pack(anchor='w',pady=(4,0));ttk.Label(box,text='版本 '+info['version'],style='Muted.TLabel').pack(anchor='w',pady=(5,16))

 ttk.Label(box,text='GitHub').pack(anchor='w');app.github_url_var=tk.StringVar(master=app.root,value=info['github']);line=ttk.Frame(box);line.pack(fill='x',pady=6);ttk.Entry(line,textvariable=app.github_url_var,state='readonly').pack(side='left',fill='x',expand=True);ttk.Button(line,text='打开',state='normal' if info['github'].startswith('https://') else 'disabled',command=lambda:webbrowser.open(info['github'])).pack(side='left',padx=(8,0))

 box=card(app.panel_tabs['about'].body,'致谢与第三方组件')

 wrapped_text(box,text='部分Steam连接识别、网络测量及浮窗文字绘制参考或改编自SteamP2PInfo（MIT）。\n© 2022 William Tremblay · © 2026 HiKi',pady=(0,8))

 ttk.Button(box,text='SteamP2PInfo 源代码',command=lambda:webbrowser.open('https://github.com/tremwil/SteamP2PInfo')).pack(anchor='w')

 wrapped_text(box,text='游戏内消息解码使用 Omnitreign 组件，感谢 Smillick 及项目贡献者。',pady=(8,8))

 ttk.Button(box,text='Omnitreign 源代码',command=lambda:webbrowser.open('https://github.com/Smiunion/Omnitreign')).pack(anchor='w')

 def notices():os.startfile(str(Path(__file__).resolve().parents[2]/'THIRD_PARTY_NOTICES.txt'))

 ttk.Button(box,text='第三方说明与许可证',command=notices).pack(anchor='w',pady=(8,0))

 box=card(app.panel_tabs['about'].body,'免责声明')

 for paragraph in [

  '本软件为非官方社区工具，仅供个人记录与学习交流，与游戏开发商、发行商及Valve无关联。',

  '• 工具读取本地存档及Steam连接信息，不修改游戏存档，不自动操作游戏。',

  '• CE标签来自规则推断或用户标记，可能误判或漏判，不代表官方作弊认定。请勿据此骚扰、公开指控其他玩家。',

  '• 请遵守游戏与Steam的使用规则，自行评估使用风险，并妥善保管数据及API Key。',

 ]:wrapped_text(box,text=paragraph,pady=(0,10))

 paint_window_classes(app.root,app.root.cget('background'))







def build_shortcuts(app,parent):

 rows=keyboard_settings(app.settings);pads=gamepad_settings(app.settings);keys={};controllers={}

 box=card(parent,'键盘快捷键')

 for col,title in [(0,'动作'),(1,'修饰键'),(3,'按键')]:ttk.Label(box,text=title,style='Muted.TLabel').grid(row=0,column=col,sticky='w',padx=(0,12),pady=4)

 for i,(action,label) in enumerate(ACTIONS.items(),1):

  ttk.Label(box,text=label).grid(row=i,column=0,sticky='w',padx=(0,24),pady=8)

  r=rows[action];mods=tk.StringVar(value=' + '.join(r.get('modifiers',['Ctrl','Alt'])));key=tk.StringVar(value=r.get('key','禁用'));keys[action]=(mods,key)

  combo=ttk.Combobox(box,textvariable=mods,values=['Ctrl + Alt','Ctrl + Shift','Alt + Shift','Ctrl','Alt','Shift','Win + Shift'],state='readonly',width=16);combo.grid(row=i,column=1,padx=4)

  plus=ttk.Label(box,text='+');plus.grid(row=i,column=2,padx=10)

  select=ttk.Combobox(box,textvariable=key,values=['禁用',*KEYS],state='readonly',width=12);select.grid(row=i,column=3,padx=4)

  def update_key(*_,v=key,c=combo,p=plus):c.configure(state='disabled' if v.get()=='禁用' else 'readonly');p.configure(text='' if v.get()=='禁用' else '+')

  select.bind('<<ComboboxSelected>>',update_key);update_key()

 box=card(parent,'手柄快捷键')

 for col,title in [(0,'动作'),(1,'组合键1'),(3,'组合键2')]:ttk.Label(box,text=title,style='Muted.TLabel').grid(row=0,column=col,sticky='w',padx=(0,12),pady=4)

 for i,(action,label) in enumerate(ACTIONS.items(),1):

  ttk.Label(box,text=label).grid(row=i,column=0,sticky='w',padx=(0,24),pady=8)

  tokens=pads.get(action,[]);one=tk.StringVar(value=tokens[0] if tokens else '禁用');two=tk.StringVar(value=tokens[1] if len(tokens)>1 else '');controllers[action]=(one,two)

  first=ttk.Combobox(box,textvariable=one,values=['禁用',*PAD_KEYS],state='readonly',width=16);first.grid(row=i,column=1,padx=4)

  plus=ttk.Label(box,text='+');plus.grid(row=i,column=2,padx=10)

  second=ttk.Combobox(box,textvariable=two,values=PAD_KEYS,state='readonly',width=12);second.grid(row=i,column=3,padx=4)

  def update_pad(*_,a=one,b=two,c=second,p=plus):

   disabled=a.get()=='禁用';c.configure(state='disabled' if disabled else 'readonly');p.configure(text='' if disabled else '+')

   if disabled:b.set('')

   elif not b.get():b.set('L3' if a.get()=='R3' else 'R3')

  first.bind('<<ComboboxSelected>>',update_pad);update_pad()

 app.shortcut_status=tk.StringVar(value='')

 def apply():

  keyboard={a:{'modifiers':[m.strip() for m in v[0].get().split('+')],'key':v[1].get()} for a,v in keys.items()};gamepad={a:[] if v[0].get()=='禁用' else [v[0].get(),v[1].get()] for a,v in controllers.items()}

  try:validate(keyboard,gamepad);app.apply_shortcut_settings(keyboard,gamepad);app.shortcut_status.set('已保存并应用；被系统占用的按键请更换组合。')

  except ValueError as error:app.shortcut_status.set(str(error));app.status.set(str(error))

 line=ttk.Frame(parent);line.pack(fill='x');ttk.Button(line,text='应用快捷键',command=apply,style='Accent.TButton').pack(side='left')
