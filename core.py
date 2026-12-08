"""Portable snapshots and three-way return merges. No game save writes."""
import contextlib
import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid
import zipfile

VERSION = 1
MISSING = object()

def personal_program_seed(relative):
    return relative.replace('\\','/') in ('app/save-lab/reviewer/data/source-metadata.json','app/save-lab/merged/excluded-matches.json')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def atomic_json(path, obj):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf8')
        os.replace(tmp, path)
    finally: tmp.unlink(missing_ok=True)


def copy_db(source, dest):
    dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(str(source), timeout=30)) as src, contextlib.closing(sqlite3.connect(dest)) as out:
        src.backup(out)
        if out.execute('PRAGMA quick_check').fetchone()[0] != 'ok': raise ValueError('数据库校验失败：' + str(source))


def data_files(workspace, shared, extras=None):
    """Return logical archive names -> native files, excluding logs/save caches."""
    workspace, shared = Path(workspace), Path(shared)
    result = {}
    for kind, folder in [('main', workspace / 'save-lab/reviewer/data'), ('legacy', workspace / 'save-lab/legacy-library/data')]:
        for name in ('records.json', 'reviews.sqlite', 'steam-profiles.sqlite'):
            p = folder / name
            if p.is_file(): result[kind + '/' + name] = p
        for p in (folder / 'libraries').glob('*/data/*'):
            if p.is_file() and p.name in ('records.json', 'reviews.sqlite'):
                result[kind + '/' + p.relative_to(folder).as_posix()] = p
    for name in ('ce_relics.sqlite', 'players.json','decision-rules.json','effective-rules.json','ce-marking.json'):
        p = shared / name
        if p.is_file(): result['shared/' + name] = p
    for key, p in (extras or {}).items():
        if key.startswith('extra/manual-steam/') and key not in ('extra/manual-steam/captures.json','extra/manual-steam/settings.json','extra/manual-steam/calibration.json'):continue
        if Path(p).is_file(): result[key] = Path(p)
    return result


def snapshot(files, output, package_id, parent=None):
    output = Path(output); output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_name(output.name + '.' + uuid.uuid4().hex + '.tmp')
    manifest = dict(format='nightreign-portable', version=VERSION, packageId=package_id,
                    generation=uuid.uuid4().hex, parent=parent, created=datetime.datetime.now().astimezone().isoformat(), files={})
    try:
        with tempfile.TemporaryDirectory(prefix='nr-snapshot-') as scratch, zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as z:
            for key, source in sorted(files.items()):
                if not safe_member(key): raise ValueError('非法数据路径：' + key)
                if source.suffix == '.sqlite':
                    p = Path(scratch) / (uuid.uuid4().hex + '.sqlite'); copy_db(source, p)
                else: p = source
                before = p.stat()
                data = p.read_bytes()
                after = p.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise ValueError('文件正在变化，请稍后重新保存：' + key)
                if p.suffix == '.json': json.loads(data)
                manifest['files'][key] = dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
                z.writestr('data/' + key, data)
            z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
        verify_pack(temp)
        os.replace(temp, output)
    finally: temp.unlink(missing_ok=True)
    return manifest


def safe_member(name):
    return bool(name) and '\\' not in name and ':' not in name and not name.startswith('/') and '..' not in Path(name).parts


def verify_pack(path):
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read('manifest.json'))
        if manifest.get('format') != 'nightreign-portable' or manifest.get('version') != VERSION: raise ValueError('数据包格式不支持')
        if sum(i.file_size for i in z.infolist()) > 2 * 1024**3: raise ValueError('数据包过大')
        expected = {'manifest.json'} | {'data/' + name for name in manifest['files']}
        if set(z.namelist()) != expected or len(z.namelist()) != len(expected): raise ValueError('数据包文件清单异常')
        for name, meta in manifest['files'].items():
            if not safe_member(name): raise ValueError('数据包含危险路径')
            data = z.read('data/' + name)
            if len(data) != meta['bytes'] or hashlib.sha256(data).hexdigest() != meta['sha256']: raise ValueError('数据包校验失败：' + name)
    return manifest


def unpack(path, destination):
    manifest = verify_pack(path); destination = Path(destination)
    with zipfile.ZipFile(path) as z:
        for name in manifest['files']:
            p = destination / name; p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(z.read('data/' + name))
    return manifest


def install_data(data, workspace, shared, extra):
    data, workspace, shared, extra = map(Path, (data, workspace, shared, extra))
    for kind, dest in [('main', workspace / 'save-lab/reviewer/data'), ('legacy', workspace / 'save-lab/legacy-library/data'), ('shared', shared), ('extra', extra)]:
        if (data / kind).is_dir(): shutil.copytree(data / kind, dest, dirs_exist_ok=True)


def workspace_path(package):
    return Path(package) / 'data/workspace'


def workspace_files(session):
    session=Path(session);extra=session/'extra'
    extras={'extra/'+p.relative_to(extra).as_posix():p for p in extra.rglob('*')
            if p.is_file() and not p.name.endswith(('-wal','-shm','.tmp','.log','.jsonl'))}
    return data_files(session/'app',session/'shared',extras)


def prepare_workspace(package, legacy_root=None):
    """Keep the durable working copy inside the portable folder, across moves."""
    package=Path(package);identity=json.loads((package/'package.json').read_text('utf8'))['packageId']
    dest=workspace_path(package);marker=package/'data/folder-layout.json'
    if (dest/'session.json').is_file():
        info=json.loads((dest/'session.json').read_text('utf8'))
        if info.get('packageId')!=identity:raise ValueError('工作数据与当前便携工具不匹配，未覆盖数据')
        if not marker.exists():atomic_json(marker,dict(version=2,packageId=identity))
        return dest
    if dest.exists():raise ValueError('工作数据初始化未完成，请先保留 data/workspace，再检查其中的文件')
    old=None
    if not marker.exists() and legacy_root is not None:
        old_file=Path(legacy_root)/'last-session.json'
        if old_file.is_file():
            previous=json.loads(old_file.read_text('utf8'));candidate=Path(previous.get('path',''))
            if candidate.is_dir() and (candidate/'session.json').is_file() and not (candidate/'saved.json').exists():old=candidate
    latest=latest_pack(package,package/'data/pack-cache',include_workspace=False);meta=verify_pack(latest)
    if old:
        info=json.loads((old/'session.json').read_text('utf8'))
        own=info.get('syncGenerations',{}).get(str(package.resolve()).casefold())
        if info.get('loadedGeneration')!=meta['generation'] and own!=meta['generation']:
            raise ValueError('旧工作副本与便携包均有更新，原数据保留；请先用旧版工具箱合并')
    stage=package/'data'/('workspace-building-'+uuid.uuid4().hex);stage.mkdir(parents=True)
    # SQLite backup captures committed WAL data; never copy its live sidecars.
    source=old or package
    shutil.copytree(source/'app',stage/'app',ignore=shutil.ignore_patterns('__pycache__','*.sqlite','*-wal','*-shm','*.log'))
    if old:
        for name in ('shared','extra'):
            if (old/name).exists():shutil.copytree(old/name,stage/name,ignore=shutil.ignore_patterns('__pycache__','*.sqlite','*-wal','*-shm','*.log'))
        for key,p in workspace_files(old).items():
            if p.suffix!='.sqlite':continue
            copy_db(p,stage/p.relative_to(old))
    else:
        unpack(latest,stage/'loaded-data')
        install_data(stage/'loaded-data',stage/'app',stage/'shared',stage/'extra')
        extracted=(stage/'loaded-data').resolve()
        if extracted.parent!=stage.resolve():raise ValueError('初始化目录异常，未清理任何目录')
        shutil.rmtree(extracted)
    atomic_json(stage/'session.json',dict(layout='folder',packageId=identity,loadedGeneration=meta['generation'],loadedPackSha256=sha(latest),baselineSha256=sha(package/'data/baseline.nrpack')))
    os.replace(stage,dest)
    atomic_json(marker,dict(version=2,packageId=identity,migratedFrom=str(old) if old else None))
    return dest


def archive_workspace(package):
    """Preserve the previous folder before an explicit refresh from the home PC."""
    dest=workspace_path(package)
    if dest.exists():
        archived=dest.with_name('previous-workspace-'+uuid.uuid4().hex)
        os.replace(dest,archived)
        return str(archived)


def latest_pack(package, cache, *, include_workspace=True):
    """Materialize an incremental USB snapshot locally; never rewrite USB blobs."""
    package,cache=Path(package),Path(cache)
    session=workspace_path(package)
    if include_workspace and (session/'session.json').is_file():
        info=json.loads((session/'session.json').read_text('utf8'))
        identity=json.loads((package/'package.json').read_text('utf8'))['packageId']
        if info.get('packageId')!=identity:raise ValueError('工作数据与当前便携工具不匹配')
        baseline=sha(package/'data/baseline.nrpack')
        if info.get('baselineSha256')!=baseline:raise ValueError('工作数据的出门基线已变化，未自动覆盖')
        output=cache/'workspace-current.nrpack'
        snapshot(workspace_files(session),output,identity,parent=baseline)
        return output
    index=package/'data/sync/manifest.json'
    if not index.exists():return package/'data/current.nrpack'
    meta=json.loads(index.read_text('utf8'))
    identity=json.loads((package/'package.json').read_text('utf8'))['packageId']
    if meta.get('format')!='nightreign-portable' or meta.get('packageId')!=identity:raise ValueError('同步数据身份不匹配')
    output=cache/(sha(index)+'.nrpack');output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists():verify_pack(output);return output
    temp=output.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
            for name,item in meta['files'].items():
                digest=item['sha256']
                if not safe_member(name) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):raise ValueError('同步清单路径异常')
                blob=package/'data/sync/blobs'/digest
                if blob.stat().st_size!=item['bytes'] or sha(blob)!=digest:raise ValueError('同步数据校验失败：'+name)
                z.write(blob,'data/'+name)
            z.writestr('manifest.json',json.dumps(meta,ensure_ascii=False))
        verify_pack(temp);os.replace(temp,output)
    finally:temp.unlink(missing_ok=True)
    return output


def sync_pack(pack, target, baseline, expected_generation):
    """Only changed logical files cross to USB. Publish manifest last."""
    target=Path(target);meta=verify_pack(pack)
    identity=json.loads((target/'package.json').read_text('utf8'))['packageId']
    if identity!=meta['packageId'] or sha(target/'data/baseline.nrpack')!=baseline:raise ValueError('请选择同一份便携工具的U盘目录，出门基线必须一致')
    folder=target/'data/sync';folder.mkdir(parents=True,exist_ok=True)
    # Exclusive file also protects concurrent publishers on another computer.
    lock=folder/'publish.lock'
    try:handle=lock.open('x')
    except FileExistsError:raise ValueError('目标正在同步；若上次断电，请先保留数据并检查 publish.lock')
    try:
        index=folder/'manifest.json'
        old=json.loads(index.read_text('utf8')) if index.exists() else verify_pack(target/'data/current.nrpack')
        if old['generation']!=expected_generation:raise ValueError('目标已有另一份更新，本机修改保留；请先合并，不能直接覆盖')
        blobs=folder/'blobs';blobs.mkdir(exist_ok=True);copied=0;size=0
        with zipfile.ZipFile(pack) as z:
            for name,item in meta['files'].items():
                dest=blobs/item['sha256']
                if dest.exists() and dest.stat().st_size==item['bytes'] and sha(dest)==item['sha256']:continue
                tmp=dest.with_suffix('.tmp')
                with z.open('data/'+name) as src,tmp.open('wb') as out:shutil.copyfileobj(src,out)
                if sha(tmp)!=item['sha256']:raise ValueError('同步校验失败：'+name)
                os.replace(tmp,dest);copied+=1;size+=item['bytes']
        if index.exists():
            history=folder/'history';history.mkdir(exist_ok=True)
            shutil.copy2(index,history/(old['generation']+'.json'))
        atomic_json(index,meta)
        return dict(saved=True,readonly=False,path=str(target),generation=meta['generation'],changedFiles=copied,bytes=size)
    finally:handle.close();lock.unlink(missing_ok=True)


def choose(base, home, away, path, conflicts, resolution=None):
    if home == away: return home
    if away == base: return home
    if home == base: return away
    if isinstance(home, dict) and isinstance(away, dict) and (isinstance(base, dict) or base is MISSING):
        original = {} if base is MISSING else base; result = {}
        for key in sorted(set(original) | set(home) | set(away)):
            if key in ('revision', 'version') and all(isinstance(v, int) for v in (home.get(key, 0), away.get(key, 0))):
                result[key] = max(home.get(key, 0), away.get(key, 0)) + 1; continue
            if key in ('updated', 'exportedAt'):
                result[key] = max(str(home.get(key, '')), str(away.get(key, ''))); continue
            value = choose(original.get(key, MISSING), home.get(key, MISSING), away.get(key, MISSING), path + '/' + str(key), conflicts, resolution)
            if value is not MISSING: result[key] = value
        return result
    conflicts.append(dict(path=path, home=None if home is MISSING else home, away=None if away is MISSING else away))
    return away if resolution == 'away' else home


def table_data(connection, name):
    info = connection.execute('PRAGMA table_info("' + name.replace('"', '""') + '")').fetchall()
    columns = [r[1] for r in info]
    pk = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
    if not pk: raise ValueError('数据表缺少主键，不能自动合并：' + name)
    rows = [dict(zip(columns, r)) for r in connection.execute('SELECT * FROM "' + name.replace('"', '""') + '"')]
    return columns, pk, {tuple(r[k] for k in pk): r for r in rows}


def merge_db(base, home, away, output, label, conflicts, resolution=None):
    copy_db(home, output)
    with contextlib.ExitStack() as stack:
        hc = stack.enter_context(contextlib.closing(sqlite3.connect(home))); ac = stack.enter_context(contextlib.closing(sqlite3.connect(away)))
        bc = stack.enter_context(contextlib.closing(sqlite3.connect(base))) if base.exists() else None
        oc = stack.enter_context(contextlib.closing(sqlite3.connect(output)))
        names = lambda c: {r[0]: r[1] for r in c.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")} if c else {}
        ht, at, bt = names(hc), names(ac), names(bc)
        for name in at:
            if name not in ht:
                if name in bt: raise ValueError('本机删除了数据表，需人工检查：' + name)
                oc.execute(at[name])
                for index_sql, in ac.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (name,)):
                    oc.execute(index_sql)
            cols, pk, ar = table_data(ac, name)
            _, _, hr = table_data(hc, name) if name in ht else (cols, pk, {})
            _, _, br = table_data(bc, name) if name in bt else (cols, pk, {})
            if name in ht and table_data(hc, name)[0] != cols: raise ValueError('数据库版本不同，先更新程序：' + name)
            for key in set(br) | set(hr) | set(ar):
                prior, local, remote = br.get(key, MISSING), hr.get(key, MISSING), ar.get(key, MISSING)
                if name == 'app_settings' and key == ('default_sync_save',):
                    result = local
                elif name == 'meta' and key == ('revision',) and local is not MISSING and remote is not MISSING:
                    result = dict(local, value=str(max(int(local['value']), int(remote['value'])) + 1))
                else: result = choose(prior, local, remote, label + '/' + name + '/' + repr(key), conflicts, resolution)
                if result is MISSING:
                    if local is not MISSING: oc.execute('DELETE FROM "' + name + '" WHERE ' + ' AND '.join('"' + k + '"=?' for k in pk), key)
                elif result != local:
                    oc.execute('INSERT OR REPLACE INTO "' + name + '" (' + ','.join('"' + c + '"' for c in cols) + ') VALUES (' + ','.join('?' for _ in cols) + ')', [result[c] for c in cols])
        oc.commit()
        if oc.execute('PRAGMA quick_check').fetchone()[0] != 'ok': raise ValueError('合并结果校验失败')


def merge_return(base_pack, away_pack, workspace, shared, extra, resolution=None):
    """Prepare every change before writing. Conflicts default to NO mutation."""
    base_meta, away_meta = verify_pack(base_pack), verify_pack(away_pack)
    if base_meta['packageId'] != away_meta['packageId']: raise ValueError('不是同一个便携工具箱的数据')
    if away_meta.get('parent') != sha(base_pack): raise ValueError('数据包与出门前基线不匹配')
    report = dict(conflicts=[], changed=[], applied=False)
    originals = data_files(workspace, shared, {('extra/' + p.relative_to(extra).as_posix()): p for p in Path(extra).rglob('*') if p.is_file()} if Path(extra).exists() else {})
    with tempfile.TemporaryDirectory(prefix='nr-return-') as tmp:
        temp = Path(tmp); unpack(base_pack, temp / 'base'); unpack(away_pack, temp / 'away')
        updates = []
        for key in set(base_meta['files']) | set(away_meta['files']):
            if key.startswith('extra/'):
                # Browser/overlay settings follow the traveller; no local-machine paths imported.
                if key not in away_meta['files']: continue
                if key not in ('extra/browser-preferences.json',): continue
            local = originals.get(key)
            source = temp / 'away' / key; baseline = temp / 'base' / key
            if not source.exists():
                # Deleted libraries are represented by registry tombstones, not by deleting DB files.
                continue
            if local is None:
                category, rel = key.split('/', 1)
                dest = {'main': Path(workspace) / 'save-lab/reviewer/data', 'legacy': Path(workspace) / 'save-lab/legacy-library/data', 'shared': Path(shared), 'extra': Path(extra)}[category] / rel
                prepared = source
            else:
                dest = local; prepared = temp / 'merged' / key; prepared.parent.mkdir(parents=True, exist_ok=True)
                if source.suffix == '.sqlite':
                    merge_db(baseline, local, source, prepared, key, report['conflicts'], resolution)
                elif source.suffix == '.json':
                    b = json.loads(baseline.read_text('utf8')) if baseline.exists() else MISSING
                    h, a = json.loads(local.read_text('utf8')), json.loads(source.read_text('utf8'))
                    merged = choose(b, h, a, key, report['conflicts'], resolution)
                    if merged == h: prepared = local
                    else: prepared.write_text(json.dumps(merged, ensure_ascii=False), encoding='utf8')
                else:
                    if baseline.exists() and sha(local) != sha(baseline) and sha(source) != sha(baseline) and sha(source) != sha(local):
                        report['conflicts'].append(dict(path=key, home='本机文件', away='带回文件'))
                        prepared = source if resolution == 'away' else local
                    else: prepared = source if not baseline.exists() or sha(source) != sha(baseline) else local
            if local is None or sha(prepared) != sha(local): updates.append((key, prepared, dest))
        if report['conflicts'] and resolution not in ('home', 'away'): return report
        backup = Path(workspace) / 'save-lab/reviewer/data/backups' / ('portable-return-' + uuid.uuid4().hex)
        backup.mkdir(parents=True)
        # Preserve all affected originals before the first write, for recovery after interruption.
        for key, _, dest in updates:
            if dest.exists():
                old = backup / key; old.parent.mkdir(parents=True, exist_ok=True)
                if dest.suffix == '.sqlite': copy_db(dest, old)
                else: shutil.copy2(dest, old)
        atomic_json(backup / 'restore-map.json', {key: str(dest) for key, _, dest in updates})
        # New child-library files must exist before publishing their registry rows.
        updates.sort(key=lambda entry: entry[0] == 'main/reviews.sqlite')
        try:
            for key, prepared, dest in updates:
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.suffix == '.sqlite': copy_db(prepared, dest)
                else:
                    staged = dest.with_name(dest.name + '.portable-' + uuid.uuid4().hex)
                    shutil.copyfile(prepared, staged); os.replace(staged, dest)
                report['changed'].append(key)
        except Exception:
            for key, _, dest in updates:
                old = backup / key
                if old.exists():
                    if dest.suffix == '.sqlite': copy_db(old, dest)
                    else: shutil.copyfile(old, dest)
            raise
        report.update(applied=True, backup=str(backup))
        atomic_json(backup / 'report.json', report)
    return report
