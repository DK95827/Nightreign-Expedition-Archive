"""Copy user data into the NEW package. Never import old program files."""
import contextlib
import argparse,subprocess,sys,time,urllib.request
import datetime
import json
import msvcrt
import os
from pathlib import Path
import shutil
import sqlite3
import uuid
import core

EXTRAS={
 'extra/browser-preferences.json',
 'extra/assistant/settings.json','extra/assistant/outbox.sqlite',
 'extra/assistant/round-mappings.json','extra/assistant/round-mapping-outcomes.json',
 'extra/manual-steam/settings.json','extra/manual-steam/captures.json',
 'extra/manual-steam/calibration.json',
}
PRIVATE_SEEDS=(
 'app/save-lab/reviewer/data/source-metadata.json',
 'app/save-lab/merged/excluded-matches.json',
)


@contextlib.contextmanager
def locked(package):
 with (package/'data/toolbox.lock').open('a+b') as stream:
  try:
   if os.fstat(stream.fileno()).st_size==0:stream.write(b'1');stream.flush()
   stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:raise ValueError('请先关闭正在使用这些数据的程序，等待几秒后再导入')
  try:yield
  finally:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)


def copy_data_file(source,dest):
 dest.parent.mkdir(parents=True,exist_ok=True)
 if source.suffix=='.sqlite':
  with contextlib.closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as old,contextlib.closing(sqlite3.connect(dest)) as new:
   old.backup(new)
   if new.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('导入数据库校验失败：'+source.name)
 else:
  before=source.stat();value=source.read_bytes();after=source.stat()
  if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('旧数据正在变化，请关闭旧版后重试')
  if source.suffix=='.json':json.loads(value)
  dest.write_bytes(value)


def locate_package(path):
 path=Path(path).resolve()
 return path/'程序文件' if (path/'程序文件/package.json').is_file() else path


def user_root(package):
 package=Path(package).resolve()
 return (package.parent if package.name=='程序文件' else package)/'用户数据'


MAIN='战果数据库/现有库'
LEGACY='战果数据库/旧版库/data'
FORMAT={'application':'NightreignPortable','version':1}
SCOPE_FOLDERS={'records':'战果数据库','players':'玩家记录','settings':'设置','rules':'判别规则'}
FOLDER_SCOPES={v:k for k,v in SCOPE_FOLDERS.items()}
ALL_SCOPES=tuple(SCOPE_FOLDERS.keys())
DEFAULT_MIGRATION_SCOPES=('records','players','settings')


def verify_users(root):
 if not (root/'layout.json').is_file() or json.loads((root/'layout.json').read_text('utf8'))!=FORMAT:
  raise ValueError('用户数据版本不受支持或目录不完整，请检查所选目录或使用最新版程序')
 if not (root/MAIN/'records.json').is_file():raise ValueError('用户数据缺少主记录文件，请重新复制完整目录')


def identify(new,path):
 old=locate_package(path)
 direct=(old/'layout.json').is_file()
 source=old if direct else user_root(old)
 if direct:
  sibling=old.parent/'程序文件'
  old=sibling if (sibling/'package.json').is_file() and user_root(sibling)==source else None
 if not direct and not (old/'package.json').is_file() and (old/'用户数据/layout.json').is_file():
  source=old/'用户数据';old=None
 if old and not (old/'package.json').is_file():raise ValueError('请选择旧版本软件文件夹或「用户数据」文件夹')
 if old and json.loads((old/'package.json').read_text('utf8')).get('application')!=FORMAT['application']:
  raise ValueError('请选择旧版本软件文件夹或「用户数据」文件夹')
 if not source.exists() or not any(source.iterdir()):
  if not old:raise ValueError('没有找到可导入的数据')
  source=old/'data/workspace'
  if not (source/'session.json').is_file():raise ValueError('未找到用户数据或旧版工作数据')
  kind='旧版'
 else:
  verify_users(source);kind='新版'
 source=source.resolve()
 for target in [new.resolve(),user_root(new).resolve()]:
  if target.is_relative_to(source) or source.is_relative_to(target):raise ValueError('来源与当前程序或用户数据目录重叠，请选择另一份数据')
 return old,source,kind


def translate(name):
 kind,rest=name.split('/',1)
 if kind=='shared':return Path('玩家记录' if rest in ('ce_relics.sqlite','players.json') else '判别规则')/rest
 return Path({'main':MAIN,'legacy':LEGACY,'extra':'设置'}[kind])/rest


def _collect_modern_items(root):
 return {p.relative_to(root):p for p in root.rglob('*') if p.is_file() and p.suffix.lower() in ('.json','.sqlite') and
         (p.relative_to(root).parts[0] in ('战果数据库','判别规则','玩家记录') or
          p.relative_to(root).as_posix().replace('设置/','extra/',1) in EXTRAS and p.relative_to(root).parts[0]=='设置')}


def install(package,source=None,modern=False,scopes=None):
 # Caller holds the destination lock. Build on the same volume before swapping.
 import tempfile,runpy
 destination=user_root(package)
 backup=None
 selected=set(ALL_SCOPES if scopes is None else scopes)
 if not selected or not selected.issubset(ALL_SCOPES):raise ValueError('请至少选择一项要导入的数据')
 with tempfile.TemporaryDirectory(prefix='nea-',dir=destination.parent) as temp:
  stage=Path(temp)/'ready';stage.mkdir()
  if source is None:
   source=Path(temp)/'seed'
   core.unpack(package/'data/current.nrpack',source)
   items={translate(p.relative_to(source).as_posix()):p for p in source.rglob('*') if p.is_file()}
   selected=set(ALL_SCOPES)
  elif modern:
   verify_users(source)
   items=_collect_modern_items(source)
  else:
   items={translate(n):p for n,p in core.workspace_files(source).items() if not n.startswith('extra/') or n in EXTRAS}
   for name in PRIVATE_SEEDS:
    if (source/name).is_file():items[Path(MAIN)/Path(name).name]=source/name
  items={rel:p for rel,p in items.items() if FOLDER_SCOPES.get(rel.parts[0]) in selected}
  preserved={}
  unselected=set(ALL_SCOPES)-selected
  if unselected:
   if destination.exists() and (destination/'layout.json').is_file():
    for rel,p in _collect_modern_items(destination).items():
     if FOLDER_SCOPES.get(rel.parts[0]) in unselected:preserved[rel]=p
   if 'records' in unselected and Path(MAIN)/'records.json' not in preserved and (package/'data/current.nrpack').is_file():
    seed_dir=Path(temp)/'seed_keep'
    core.unpack(package/'data/current.nrpack',seed_dir)
    for p in seed_dir.rglob('*'):
     if not p.is_file():continue
     rel=translate(p.relative_to(seed_dir).as_posix())
     if FOLDER_SCOPES.get(rel.parts[0]) in unselected and rel not in preserved:preserved[rel]=p
  guard=runpy.run_path(str(package/'app/save-lab/reviewer/library_guard.py'))
  for base_root,mapping in ((source,items),(destination,preserved)):
   for relative,p in mapping.items():
    if base_root is not None and base_root.exists() and not p.resolve().is_relative_to(base_root.resolve()):
     if not p.resolve().is_relative_to(Path(temp).resolve()):raise ValueError('数据路径异常')
    if not core.safe_member(relative.as_posix()):raise ValueError('数据路径异常')
    copy_data_file(p,stage/relative)
    if p.name=='records.json':
     if not isinstance(json.loads(p.read_text('utf8')),list):raise ValueError('记录格式错误')
     count=0
     for snapshot in guard['candidates'](p.with_name('reviews.sqlite')):
      if base_root is not None and base_root.exists() and not snapshot.resolve().is_relative_to(base_root.resolve()):continue
      if not guard['valid'](snapshot,True):continue
      folder=guard['backup_folder'](stage/relative);folder.mkdir(parents=True,exist_ok=True)
      shutil.copy2(snapshot,folder/snapshot.name);count+=1
      if count==2:break
  for folder in ('判别规则','玩家记录','设置','自动备份'):(stage/folder).mkdir(exist_ok=True)
  core.atomic_json(stage/'layout.json',FORMAT);verify_users(stage)
  if destination.exists():
   if not any(destination.iterdir()):destination.rmdir()
   else:
    backup=destination.with_name('迁移前数据-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    # Child processes and filesystem scanners may briefly hold open handles.
    deadline=time.monotonic()+8
    while True:
     try:
      os.replace(destination,backup)
      break
     except PermissionError as exc:
      if time.monotonic()>=deadline:
       raise ValueError('无法移动目标“用户数据”目录。请检查文件占用及写入权限。来源和目标数据均未替换。') from exc
      time.sleep(.2)
  try:os.replace(stage,destination)
  except Exception:
   if backup:os.replace(backup,destination)
   raise
  if backup:
   try:track_backup(package,backup)
   except OSError:pass  # A failed registration leaves the recovery copy intact.
  return dict(dataFiles=len(items),oldUntouched=True,newProgramPreserved=True,backup=str(backup or ''))


def track_backup(package,backup):
 token=uuid.uuid4().hex
 stamp=dict(name=backup.name,created=time.time(),token=token)
 core.atomic_json(backup/'.nea-migration.json',stamp)
 core.atomic_json(package/'data/migration-expiry'/(token+'.json'),stamp)


def cleanup_backups(package,now=None):
 import re
 base=user_root(package).parent.resolve()
 for ticket in (package/'data/migration-expiry').glob('*.json'):
  try:
   stamp=json.loads(ticket.read_text('utf8'))
   if not isinstance(stamp,dict) or ticket.stem!=stamp.get('token'):continue
   if not re.fullmatch(r'迁移前数据-\d{8}-\d{6}-[a-f0-9]{6}',str(stamp.get('name'))):continue
   if (time.time() if now is None else now)-float(stamp['created'])<72*3600:continue
   path=base/stamp['name']
   if not path.exists():ticket.unlink();continue
   if path.resolve()!=path or path.is_symlink() or getattr(path,'is_junction',lambda:False)():continue
   if json.loads((path/'.nea-migration.json').read_text('utf8'))!=stamp:continue
   shutil.rmtree(path)
   ticket.unlink()
  except (TypeError,ValueError,KeyError,OSError):continue


def prepare_users(package):
 root=user_root(package)
 if root.exists() and any(root.iterdir()):verify_users(root)
 else:
  old=package/'data/workspace'
  if old.exists() and any(old.iterdir()):
   if not (old/'session.json').is_file():raise ValueError('旧版工作数据不完整，请检查后再启动')
   install(package,old)
  else:install(package)
 cleanup_backups(package)
 return root


def migrate(new_package,old_package,scopes=None):
 new=locate_package(new_package)
 old,source,kind=identify(new,old_package)
 with contextlib.ExitStack() as stack:
  for package in sorted(filter(None,(new,old)),key=str):stack.enter_context(locked(package))
  return install(new,source,kind=='新版',scopes=scopes)


def choose_migration_scopes(root,source,dest):
 import tkinter as tk
 from tkinter import messagebox,ttk
 dialog=tk.Toplevel(root)
 dialog.title('确认导入数据（按项替换）')
 dialog.resizable(False,False)
 dialog.grab_set()
 frame=ttk.Frame(dialog,padding=18);frame.pack(fill='both',expand=True)
 ttk.Label(frame,text=f'数据来源：{source}\n导入目标：{dest}',wraplength=520,justify='left').pack(anchor='w',pady=(0,10))
 ttk.Label(frame,text='勾选需要导入的项目（所选项目将直接替换当前程序对应数据，并非合并；未勾选项目保留当前版本不变）。',wraplength=520,justify='left').pack(anchor='w',pady=(0,8))
 options=[
  ('records','战果记录与对局库',True),
  ('players','玩家标记库（含黑名单与 CE 遗物库）',True),
  ('settings','软件设置（Steam API Key、浮窗外观、快捷键等）',True),
  ('rules','判别规则与有效词条规则（不勾选则保留新版本最新规则）',False),
 ]
 vars_map={}
 for key,text,default in options:
  var=tk.BooleanVar(value=default);vars_map[key]=var
  ttk.Checkbutton(frame,text=text,variable=var).pack(anchor='w',pady=3)
 ttk.Label(frame,text='说明：来源数据保持不变；替换前的当前用户数据副本会保留 3 天，到期后下次启动时自动清理。',wraplength=520,justify='left').pack(anchor='w',pady=(10,12))
 chosen={'scopes':None}
 def confirm():
  picked=[k for k,v in vars_map.items() if v.get()]
  if not picked:
   messagebox.showwarning('未选择项目','请至少勾选一项要导入的数据。',parent=dialog);return
  chosen['scopes']=picked;dialog.destroy()
 buttons=ttk.Frame(frame);buttons.pack(fill='x')
 ttk.Button(buttons,text='取消',command=dialog.destroy).pack(side='right',padx=(8,0))
 ttk.Button(buttons,text='确认替换导入',command=confirm).pack(side='right')
 dialog.update_idletasks()
 w,h=dialog.winfo_reqwidth(),dialog.winfo_reqheight()
 x=max(0,(dialog.winfo_screenwidth()-w)//2);y=max(0,(dialog.winfo_screenheight()-h)//2)
 dialog.geometry(f'+{x}+{y}')
 dialog.deiconify();dialog.attributes('-topmost',True);dialog.update();dialog.lift();dialog.focus_force()
 dialog.attributes('-topmost',False)
 root.wait_window(dialog)
 return chosen['scopes']


def create_migration_window(new):
 """Create a hidden owner window; only reveal it when progress needs to be shown."""
 import tkinter as tk
 from tkinter import ttk
 identity_dir=new/'app/save-lab/team-assistant'
 sys.path.insert(0,str(identity_dir))
 from windows_identity import set_process_identity,apply_window_identity
 set_process_identity('Nightreign.ExpeditionArchive.Migration')
 root=tk.Tk();root.title('从其他版本导入数据')
 root.geometry('420x110');root.resizable(False,False)
 icon=identity_dir/'assets/app-icon.ico'
 apply_window_identity(root,icon,'Nightreign.ExpeditionArchive.Migration')
 label=ttk.Label(root,text='正在导入数据…',padding=20,wraplength=380)
 label.pack(fill='both',expand=True)
 root.withdraw();root.update_idletasks()
 return root,label


def main():
 import tkinter as tk
 from tkinter import filedialog,messagebox,ttk
 parser=argparse.ArgumentParser();parser.add_argument('--web-url');parser.add_argument('--token');args=parser.parse_args()
 new=locate_package(Path(__file__).resolve().parent);root,label=create_migration_window(new);closing=False
 try:
  root.attributes('-topmost',True)
  init_dir=user_root(new).resolve().parent.parent
  try:folder=filedialog.askdirectory(parent=root,title='选择旧版本软件文件夹或「用户数据」文件夹',initialdir=str(init_dir) if init_dir.is_dir() else None)
  finally:root.attributes('-topmost',False)
  if not folder:return
  old,source,kind=identify(new,folder)
  if old:
   with locked(old):pass
  scopes=choose_migration_scopes(root,source,user_root(new))
  if not scopes:return
  root.deiconify();root.lift();root.focus_force()
  if args.web_url:
   if not args.web_url.startswith('http://127.0.0.1:'):raise ValueError('导入控制地址无效')
   request=urllib.request.Request(args.web_url+'/api/prepare-migration',data=json.dumps({'token':args.token}).encode(),headers={'Content-Type':'application/json'})
   with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=10) as response:json.load(response)
   label.configure(text='正在关闭当前工具并等待数据保存…');root.update()
   deadline=time.monotonic()+60
   while True:
    try:
     with locked(new):pass
     closing=True
     break
    except ValueError:
     if time.monotonic()>=deadline:raise ValueError('当前工具还未退出，请关闭后重新导入')
     root.update();time.sleep(.2)
   label.configure(text='正在按所选项目替换导入数据…');root.update()
  result=migrate(new,folder,scopes=scopes)
  messagebox.showinfo('导入完成','数据已导入，来源数据保持不变。即将重新打开当前程序。' if closing else '数据已导入当前程序，来源数据保持不变。',parent=root)
 except Exception as error:
  root.deiconify();root.lift()
  messagebox.showerror('数据导入未完成',str(error)+'\n来源数据保持不变。',parent=root)
 finally:
  if args.web_url:
   marker=new/'data/migration-close.json'
   if marker.exists() and json.loads(marker.read_text('utf8')).get('token')==args.token:marker.unlink(missing_ok=True)
  if closing:
   subprocess.Popen([str(new/'runtime/python/pythonw.exe'),str(new/'launcher.py'),'--assistant'],cwd=new,creationflags=subprocess.CREATE_NO_WINDOW)
  root.destroy()


if __name__=='__main__':main()
