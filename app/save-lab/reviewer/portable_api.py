"""Optional local portable-session controls and persistent browser preferences."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading

WRITE_LOCK = threading.RLock()
SEALED = False


def core(module):
    path = Path(os.environ.get('NIGHTREIGN_PORTABLE_TOOLS', module.ROOT.parents[1] / 'tools/nightreign-portable')) / 'core.py'
    spec = importlib.util.spec_from_file_location('nr_portable_core', path)
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result)
    return result


def preference_path(module):
    return Path(os.environ.get('NIGHTREIGN_REVIEW_PREFERENCES', str(module.ROOT / 'data/browser-preferences.json')))


def get(module):
    path = preference_path(module)
    try: values = json.loads(path.read_text('utf8'))
    except FileNotFoundError: values = {}
    session=os.environ.get('NIGHTREIGN_PORTABLE_SESSION');session_id=Path(session).name if session else ''
    if session and not os.environ.get('NIGHTREIGN_USER_DATA') and os.environ.get('NIGHTREIGN_PORTABLE_LAYOUT')=='folder':
        info=json.loads((Path(session)/'session.json').read_text('utf8'));session_id=info.get('packageId',session_id)
    return dict(enabled=True, portable=bool(session), folderData=os.environ.get('NIGHTREIGN_PORTABLE_LAYOUT')=='folder', sessionId=session_id, sealed=SEALED, values=values)


def post(module, route, item):
    global SEALED
    c = core(module)
    if route == '/api/portable/open-toolbox':
        import subprocess
        root=module.PARENT_LIBRARY or module
        package=Path(os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE',root.ROOT.parents[1]/'deliverables/Nightreign-WebOverlay-Portable-20261205')).resolve()
        launcher=package/'launcher.py'
        if not launcher.is_file() or not (package/'package.json').is_file():raise ValueError('便携工具箱未找到，请打开程序文件夹中的便携版启动器')
        executable=package/'runtime/python/pythonw.exe'
        if not executable.is_file():executable=Path(sys.executable)
        subprocess.Popen([str(executable),str(launcher)],cwd=package,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return {'opened':True}
    if route == '/api/portable/preferences':
        if SEALED: raise ValueError('已保存到U盘，此会话只读；继续编辑请重新载入')
        key, value = item.get('key'), item.get('value')
        import re
        if not isinstance(key, str) or len(key) > 250 or not re.fullmatch(r'(?:[A-Za-z0-9_,:-]+:)?nr-[\w,:-]+', key) or 'nr-draft-' in key or not isinstance(value, str) or len(value) > 10000:
            raise ValueError('设置格式无效')
        json.loads(value)
        values = get(module)['values']; values[key] = value
        c.atomic_json(preference_path(module), values)
        return dict(saved=True)
    if route == '/api/portable/checkpoint':
        session = os.environ.get('NIGHTREIGN_PORTABLE_SESSION')
        package = os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE')
        if not session or not package: raise ValueError('当前不是便携会话')
        session, package = Path(session), Path(package)
        if os.environ.get('NIGHTREIGN_PORTABLE_LAYOUT')=='folder':
            return dict(saved=True,readonly=False,path=str(session),folderData=True)
        if SEALED: return dict(saved=True, readonly=True, path=str(package / 'data/current.nrpack'))
        shared = session / 'shared'; extra = session / 'extra'
        files = c.data_files(module.ROOT.parents[1], shared, {'extra/' + p.relative_to(extra).as_posix(): p for p in extra.rglob('*') if p.is_file()})
        baseline = package / 'data/baseline.nrpack'; current = package / 'data/current.nrpack'
        info = json.loads((session / 'session.json').read_text('utf8'))
        if c.sha(current) != info['loadedPackSha256']:
            raise ValueError('U盘数据已被另一次会话更新，本机工作副本保留，不能直接覆盖')
        meta = c.verify_pack(baseline)
        previous = package / 'data/previous.nrpack'
        if current.exists():
            import shutil
            shutil.copy2(current, previous)
        result = c.snapshot(files, current, meta['packageId'], parent=c.sha(baseline))
        c.atomic_json(session / 'saved.json', result)
        SEALED = True
        return dict(saved=True, readonly=True, path=str(current), files=len(result['files']), generation=result['generation'])
    if route == '/api/portable/sync':
        session=os.environ.get('NIGHTREIGN_PORTABLE_SESSION');package=os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE')
        if not session or not package:raise ValueError('当前不是便携会话')
        session,package=Path(session),Path(package)
        info=json.loads((session/'session.json').read_text('utf8'))
        target=info.get('syncTarget')
        if not target:raise ValueError('请先在工具箱中点击“同步到…”选择U盘中的工具文件夹')
        extra=session/'extra'
        files=c.data_files(module.ROOT.parents[1],session/'shared',{'extra/'+p.relative_to(extra).as_posix():p for p in extra.rglob('*') if p.is_file() and not p.name.endswith(('-wal','-shm','.tmp','.log'))})
        pack=session/'sync-current.nrpack'
        baseline=c.sha(package/'data/baseline.nrpack')
        c.snapshot(files,pack,json.loads((package/'package.json').read_text('utf8'))['packageId'],parent=baseline)
        key=str(Path(target).resolve()).casefold()
        expected=info.get('syncGenerations',{}).get(key,info['loadedGeneration'])
        result=c.sync_pack(pack,target,baseline,expected)
        info.setdefault('syncGenerations',{})[key]=result['generation']
        info['lastSync']=result
        c.atomic_json(session/'session.json',info)
        return result
    if route in ('/api/portable/import-return', '/api/portable/refresh-package'):
        if os.environ.get('NIGHTREIGN_PORTABLE_SESSION'): raise ValueError('请在家里的正式网页导入带回数据')
        package = Path(item['packagePath']).resolve()
        if item.get('resolution') not in (None, 'home', 'away'): raise ValueError('冲突处理选项无效')
        from libraries import contexts, invalidate
        from ce_library_service import select_store
        import ce_library
        root = module.PARENT_LIBRARY or module
        if Path(item['workspacePath']).resolve() != root.ROOT.parents[1].resolve():
            raise ValueError('8785端口上的服务不属于所选工作目录，不会导入')
        with contextlib.ExitStack() as stack:
            for library in contexts(root): stack.enter_context(library.LOCK)
            stack.enter_context(ce_library._lock)
            select_store(root)
            if route.endswith('refresh-package'):
                import shutil
                meta = c.verify_pack(package / 'data/baseline.nrpack')
                assistant=Path(os.environ.get('NIGHTREIGN_ASSISTANT_STATE',Path(os.environ['LOCALAPPDATA'])/'NightreignTeamAssistant'))
                files = c.data_files(root.ROOT.parents[1], ce_library.db_path().parent,
                                     {'extra/browser-preferences.json': preference_path(root),
                                      'extra/assistant/settings.json':assistant/'settings.json',
                                      'extra/assistant/round-mappings.json':assistant/'round-mappings.json'})
                data = package / 'data'
                for name in ('baseline.nrpack', 'current.nrpack'):
                    if (data / name).exists(): shutil.copy2(data / name, data / ('before-refresh-' + name))
                c.snapshot(files, data / 'next-baseline.nrpack', meta['packageId'])
                c.snapshot(files, data / 'next-current.nrpack', meta['packageId'], parent=c.sha(data / 'next-baseline.nrpack'))
                os.replace(data / 'next-baseline.nrpack', data / 'baseline.nrpack')
                os.replace(data / 'next-current.nrpack', data / 'current.nrpack')
                if (data/'sync').exists():os.replace(data/'sync',data/('before-refresh-sync-'+__import__('uuid').uuid4().hex))
                c.archive_workspace(package)
                return dict(saved=True)
            report = c.merge_return(package / 'data/baseline.nrpack', c.latest_pack(package, root.ROOT / 'data/portable-cache'), root.ROOT.parents[1], ce_library.db_path().parent,
                                    root.ROOT / 'data', resolution=item.get('resolution'))
            if report['applied']:
                for library in contexts(root):
                    raw = (library.DB.parent / 'records.json').read_bytes()
                    library.configure_library(library.DB.parent / 'records.json', library.DB.parent, library.LIBRARY_KIND, library.LIBRARY_TITLE)
                    library.load_additions()
                invalidate(root)
                from ce_library_service import _ready
                _ready.clear(); ce_library._snapshots.clear(); ce_library._initialized.clear()
                from player_record_links import sync
                sync(root)
            return report
    raise ValueError('未知便携操作')
