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
 'extra/assistant/round-mappings.json',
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
  except OSError:raise ValueError('请先关闭新版和旧版助手及工具箱，等待几秒后再迁移')
  try:yield
  finally:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)


def copy_data_file(source,dest):
 dest.parent.mkdir(parents=True,exist_ok=True)
 if source.suffix=='.sqlite':
  with contextlib.closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as old,contextlib.closing(sqlite3.connect(dest)) as new:
   old.backup(new)
   if new.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('迁移数据库校验失败：'+source.name)
 else:
  before=source.stat();value=source.read_bytes();after=source.stat()
  if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('旧数据正在变化，请关闭旧版后重试')
  if source.suffix=='.json':json.loads(value)
  dest.write_bytes(value)


def locate_package(path):
 path=Path(path).resolve()
 return path/'程序文件' if (path/'程序文件/package.json').is_file() else path


def migrate(new_package,old_package):
 new_package,old_package=map(locate_package,(new_package,old_package))
 if new_package==old_package or new_package.is_relative_to(old_package) or old_package.is_relative_to(new_package):
  raise ValueError('请选择另一个独立的旧版程序目录，不要选择新版本身或它的父子目录')
 metadata=json.loads((new_package/'package.json').read_text('utf8'))
 old_metadata=json.loads((old_package/'package.json').read_text('utf8'))
 if any(v.get('application')!='NightreignPortable' for v in (metadata,old_metadata)):
  raise ValueError('请选择包含package.json和data的完整出击档案程序目录')
 source=old_package/'data/workspace'
 if not (source/'session.json').is_file():raise ValueError('未找到旧版data/workspace工作数据，请选择当前实际使用的完整程序目录')
 if json.loads((source/'session.json').read_text('utf8')).get('packageId')!=old_metadata['packageId']:
  raise ValueError('旧版工作数据编号不匹配，未修改任何数据')
 program=json.loads((new_package/'program-manifest.json').read_text('utf8'))
 for name,digest in program.items():
  if not core.safe_member(name) or core.sha(new_package/name)!=digest:raise ValueError('新版程序校验失败：'+name)
 seed=core.verify_pack(new_package/'data/current.nrpack')
 if seed['packageId']!=metadata['packageId']:raise ValueError('新版数据种子编号不匹配')
 destination=new_package/'data/workspace'
 with contextlib.ExitStack() as stack:
  for package in sorted((new_package,old_package),key=lambda p:str(p).casefold()):stack.enter_context(locked(package))
  stage=new_package/'data'/('migration-building-'+uuid.uuid4().hex)
  backup=None;installed=False
  try:
   stage.mkdir()
   # Start with exactly the NEW release's code. Old executable/cache folders
   # are intentionally absent from this whitelist and cannot enter the result.
   for name in program:
    if name.startswith('app/'):
     target=stage/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(new_package/name,target)
   files=core.workspace_files(source)
   selected={name:path for name,path in files.items() if not name.startswith('extra/') or name in EXTRAS}
   for name,path in selected.items():
    if not core.safe_member(name) or not path.resolve().is_relative_to(source.resolve()):raise ValueError('旧数据路径异常')
    if name.startswith('main/'):relative='app/save-lab/reviewer/data/'+name[5:]
    elif name.startswith('legacy/'):relative='app/save-lab/legacy-library/data/'+name[7:]
    else:relative=name
    copy_data_file(path,stage/relative)
   for name in PRIVATE_SEEDS:
    if (source/name).is_file():copy_data_file(source/name,stage/name)
   if not (stage/'app/save-lab/reviewer/data/records.json').is_file():raise ValueError('旧版缺少主记录文件，未替换新版数据')
   core.atomic_json(stage/'session.json',dict(layout='folder',packageId=metadata['packageId'],loadedGeneration=seed['generation'],loadedPackSha256=core.sha(new_package/'data/current.nrpack'),baselineSha256=core.sha(new_package/'data/baseline.nrpack')))
   if destination.exists():
    backup=new_package/'data'/('workspace-before-migration-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    os.replace(destination,backup)
   os.replace(stage,destination);installed=True
   core.atomic_json(new_package/'data/folder-layout.json',dict(version=2,packageId=metadata['packageId']))
   return dict(dataFiles=len(selected),oldUntouched=True,newProgramPreserved=True,backup=str(backup) if backup else '')
  except Exception:
   if installed and destination.exists():
    failed=new_package/'data'/('migration-uncommitted-'+uuid.uuid4().hex);os.replace(destination,failed)
   if backup is not None and backup.exists():os.replace(backup,destination)
   raise
  finally:
   if stage.exists():
    assert stage.resolve().is_relative_to((new_package/'data').resolve()) and stage.name.startswith('migration-building-')
    shutil.rmtree(stage)


def create_migration_window(new):
 """Give the chooser a visible, branded owner and raise it on opening."""
 import tkinter as tk
 from tkinter import ttk
 identity_dir=new/'app/save-lab/team-assistant'
 sys.path.insert(0,str(identity_dir))
 from windows_identity import set_process_identity,apply_window_identity
 set_process_identity('Nightreign.ExpeditionArchive.Migration')
 root=tk.Tk();root.title('黑夜君临 · 出击档案 — 迁移旧版数据')
 root.geometry('480x130');root.resizable(False,False)
 icon=identity_dir/'assets/app-icon.ico'
 apply_window_identity(root,icon,'Nightreign.ExpeditionArchive.Migration')
 label=ttk.Label(root,text='请选择旧版出击档案的完整程序文件夹。',padding=20,wraplength=440)
 label.pack(fill='both',expand=True)
 root.attributes('-topmost',True);root.update();root.lift();root.focus_force()
 return root,label


def main():
 import tkinter as tk
 from tkinter import filedialog,messagebox,ttk
 parser=argparse.ArgumentParser();parser.add_argument('--web-url');parser.add_argument('--token');args=parser.parse_args()
 new=locate_package(Path(__file__).resolve().parent);root,label=create_migration_window(new);closing=False
 try:
  try:folder=filedialog.askdirectory(parent=root,title='选择旧版出击档案完整程序目录')
  finally:root.attributes('-topmost',False)
  if not folder:return
  old=locate_package(folder)
  if old==new or old.is_relative_to(new) or new.is_relative_to(old):raise ValueError('请选择另一个旧版目录，不要选择当前新版')
  if not (old/'data/workspace/session.json').is_file():raise ValueError('旧目录中没有工作数据，请选择完整的旧版程序文件夹')
  with locked(old):pass
  if args.web_url:
   if not args.web_url.startswith('http://127.0.0.1:'):raise ValueError('迁移控制地址无效')
   request=urllib.request.Request(args.web_url+'/api/prepare-migration',data=json.dumps({'token':args.token}).encode(),headers={'Content-Type':'application/json'})
   with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=10) as response:json.load(response)
   closing=True;label.configure(text='正在关闭当前工具并等待数据保存…');root.update()
   deadline=time.monotonic()+60
   while True:
    try:
     with locked(new):pass
     break
    except ValueError:
     if time.monotonic()>=deadline:raise ValueError('当前工具还未退出，请关闭后重新迁移')
     root.update();time.sleep(.2)
   label.configure(text='正在迁入记录、规则与设置…');root.update()
  result=migrate(new,old)
  messagebox.showinfo('迁移完成','旧版数据已迁入新版。旧版目录保留，接下来自动打开新版。' if closing else '数据已迁入当前新版目录，请从新版启动出击档案。',parent=root)
 except Exception as error:messagebox.showerror('数据迁移未完成',str(error)+'\n旧版数据保留。',parent=root)
 finally:
  if closing:
   (new/'data/workspace/extra/assistant/migration-close.json').unlink(missing_ok=True)
   subprocess.Popen([str(new/'runtime/python/pythonw.exe'),str(new/'launcher.py'),'--assistant'],cwd=new,creationflags=subprocess.CREATE_NO_WINDOW)
  root.destroy()


if __name__=='__main__':main()
