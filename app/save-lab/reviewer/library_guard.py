"""Verified local snapshots and startup recovery for each battle library."""
import contextlib, ctypes, datetime, json, os, re, shutil, sqlite3, threading, uuid
from pathlib import Path

_LOCK = threading.RLock()
_day = {}
_MANAGED = re.compile(r'(?:reviews-\d{4}-\d\d-\d\d|before-(?:delete-library|delete-match|move-source|move-target|rules-initials|rules-relics|loadout-sync|perfect-ce|per-tag|ce-three-state|match-(?:delete|copy|move))-[\da-f-]+)\.sqlite')


def valid(path, snapshot=False):
    if not path.is_file() or path.stat().st_size == 0:
        return False
    uri = path.resolve().as_uri() + ('?mode=ro&immutable=1' if snapshot else '?mode=ro')
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=5)) as c:
            if c.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                return False
            fields = {row[1] for row in c.execute('PRAGMA table_info(reviews)')}
            return {'id','tags','notes','ce'} <= fields
    except sqlite3.DatabaseError as exc:
        if getattr(exc,'sqlite_errorcode',0) & 255 in (11,26):
            return False
        raise  # A busy or inaccessible database is not evidence of corruption.


def backup_folder(db):
    for parent in db.parents:
        if parent.name=='战果数据库':
            parts=db.relative_to(parent).parts
            if len(parts)==2 or parts==('旧版库','data','reviews.sqlite') or parts==('旧版库','data','records.json'):
                return parent.parent/'自动备份'/parts[0]
            if len(parts)==5 and parts[1]=='libraries':
                return parent.parent/'自动备份'/parts[2]
    return db.parent/'backups'


def candidates(db):
    folder = backup_folder(db)
    return sorted((p for p in folder.glob('*.sqlite') if _MANAGED.fullmatch(p.name)
                   and p.is_file() and not p.is_symlink()), key=lambda p:p.stat().st_mtime_ns, reverse=True)


def prune(db):
    with _LOCK:
        paths = candidates(db)
        if len(paths) <= 2:
            return
        good = 0
        for path in paths:
            if not valid(path, True):
                continue
            good += 1
            if good > 2:
                path.unlink()
                if path.name.startswith('before-delete-library-'):
                    Path(str(path)+'.records.json').unlink(missing_ok=True)


def snapshot(db, label=None):
    db = Path(db)
    today = datetime.date.today().isoformat()
    with _LOCK:
        folder = backup_folder(db)
        folder.mkdir(parents=True,exist_ok=True)
        if label is None:
            prior = _day.get(db)
            if prior and prior[0] == today and prior[1].is_file():
                return prior[1]
            for recent in candidates(db):
                if datetime.date.fromtimestamp(recent.stat().st_mtime).isoformat()==today and valid(recent,True):
                    _day[db]=(today,recent)
                    return recent
            dest = folder/('reviews-'+today+'.sqlite')
        else:
            dest = folder/(label+'-'+uuid.uuid4().hex+'.sqlite')
        temp = folder/('.'+uuid.uuid4().hex+'.tmp')
        try:
            with contextlib.closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as src, contextlib.closing(sqlite3.connect(temp)) as out:
                src.backup(out)
                out.execute('PRAGMA journal_mode=DELETE')
            if not valid(temp,True):
                raise ValueError('数据库备份校验失败，已保留原有备份')
            os.replace(temp,dest)
        finally:
            temp.unlink(missing_ok=True)
        _day[db]=(today,dest)
        prune(db)
        return dest


class GuardedConnection(sqlite3.Connection):
    guarded_db = None
    def protect(self, sql):
        if self.guarded_db and re.match(r'\s*(?:INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP)\b',sql,re.I):
            snapshot(self.guarded_db)
    def execute(self,sql,*args,**kw):
        self.protect(sql)
        return super().execute(sql,*args,**kw)
    def executemany(self,sql,*args,**kw):
        self.protect(sql)
        return super().executemany(sql,*args,**kw)


def ask(message):
    return ctypes.windll.user32.MessageBoxW(None,message,'黑夜君临 · 出击档案 — 恢复战果库',0x40000|0x100|0x30|0x04)==6


def recover(db, title, confirm=ask):
    db=Path(db)
    if not db.exists() and not candidates(db):
        return
    if valid(db):
        prune(db)
        return
    good=next((p for p in candidates(db) if valid(p,True)),None)
    if good is None:
        raise ValueError(f'「{title}」数据库未通过完整性检查，未找到有效备份。原文件已保留。\n{db}')
    stamp=datetime.datetime.fromtimestamp(good.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')
    if not confirm(f'「{title}」数据库已损坏或缺失。是否恢复到 {stamp} 的备份？\n\n此后新增的记录和修改可能丢失。原文件将保存在同目录的 recovery 文件夹中。\n选择“否”会停止启动，不覆盖原库。\n\n{db}'):
        raise ValueError('已取消恢复，原库保留。请退出程序后检查数据库。')
    archive=db.parent/'recovery'/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
    archive.mkdir(parents=True)
    temp=archive/'verified.tmp'
    shutil.copyfile(good,temp)
    if not valid(temp,True):
        raise ValueError('恢复副本校验失败，未替换原库')
    moved=[]
    try:
        for suffix in ('-wal','-shm','-journal',''):
            file=db.with_name(db.name+suffix)
            if file.exists():
                old=archive/file.name
                os.replace(file,old)
                moved.append((old,file))
        os.replace(temp,db)
    except Exception:
        for old,file in reversed(moved):
            os.replace(old,file)
        raise
    _day.pop(db,None)
    prune(db)


def startup(app,users=None):
    base=Path(app)/'save-lab'
    root=users/'战果数据库/现有库/reviews.sqlite' if users else base/'reviewer/data/reviews.sqlite'
    recover(root,'默认库')
    deleted=set()
    custom=[]
    names={}
    if root.is_file():
        with contextlib.closing(sqlite3.connect(root.resolve().as_uri()+'?mode=ro',uri=True)) as c:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'deleted_libraries' in tables:
                deleted={row[0] for row in c.execute('SELECT id FROM deleted_libraries')}
            if 'library_registry' in tables:
                custom=c.execute('SELECT id,name FROM library_registry').fetchall()
            if 'app_settings' in tables:
                row=c.execute("SELECT value FROM app_settings WHERE key='library_display_names'").fetchone()
                if row:names=json.loads(row[0])
    if 'legacy' not in deleted:
        recover(users/'战果数据库/旧版库/data/reviews.sqlite' if users else base/'legacy-library/data/reviews.sqlite',names.get('legacy','旧版库（DLC前）'))
    for key,name in custom:
        if key not in deleted and re.fullmatch(r'lib_[a-zA-Z0-9_-]+',key):
            recover(root.parent/'libraries'/key/'data/reviews.sqlite',names.get(key,name))
