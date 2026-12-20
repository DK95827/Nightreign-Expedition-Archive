"""Optional SteamID backfill for selected matches in an imported target library.

Only jobs created here are handed to the elevated worker.  They contain the
selected matches from the imported save and the target library id; no worker
request is sent from this module.
"""
import hashlib
import json
import os
import struct
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANUAL = (HERE.parent / 'manual-steam-collector').resolve()
TEAM = (HERE.parent / 'team-assistant').resolve()
WORKER_STATUS = 'worker-status.json'
WORKER_REQUEST = 'worker-request.json'
_LAUNCH_LOCK = threading.Lock()


def _manual():
    if str(MANUAL) not in sys.path:
        sys.path.append(str(MANUAL))
    import source_catalogue, model
    return source_catalogue, model


def state_dir():
    from steam_sync import state_dir as manual_state_dir
    return manual_state_dir() / 'import-steam-sync'


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text('utf8'))
    except (OSError, ValueError):
        return default


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp-' + uuid.uuid4().hex[:8])
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    try:
        for attempt in range(10):
            try:
                temp.replace(path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _snapshot(raw, selected_matches=None):
    source, _model = _manual()
    if len(raw) > 32_000_000:
        raise ValueError('单份存档上限32MB')
    owner = source.owner(raw)
    if not owner:
        raise ValueError('无法识别存档所属账号')
    meta = source.metadata(raw)
    start = meta.find(b'RSCL')
    if start < 0:
        raise ValueError('存档未包含可用的对局摘要')
    matches = source.parse(raw)
    selected = None if selected_matches is None else set(selected_matches)
    manifest = {}
    found = set()
    for match in matches:
        match_id = match['matchId']
        if selected is not None and match_id not in selected:
            continue
        offset = start + 20 + match['slot'] * match['stride'] + 0x28
        lookup = str(struct.unpack_from('<Q', meta, offset)[0])
        if lookup == '0':
            continue
        manifest.setdefault(lookup, []).append(match)
        found.add(match_id)
    missing = [] if selected is None else sorted(selected - found)
    return {'owner': owner, 'manifest': manifest}, missing


def capture_snapshot(raw):
    snapshot, _missing = _snapshot(raw, None)
    return snapshot


def _filter_snapshot(snapshot, selected_matches):
    selected = set(selected_matches)
    manifest = {}
    found = set()
    for lookup, group in (snapshot.get('manifest') or {}).items():
        rows = [match for match in group if match.get('matchId') in selected]
        if rows:
            manifest[lookup] = rows
            found.update(match['matchId'] for match in rows)
    return {'owner': snapshot.get('owner'), 'manifest': manifest}, sorted(selected - found)


def merge_snapshots(parts):
    """Merge filtered source snapshots for one target/owner into one job snapshot."""
    owner = None
    manifest = {}
    missing = set()
    collision = False
    for snapshot, selected_matches in parts:
        if not isinstance(snapshot, dict) or not snapshot.get('owner') or not isinstance(snapshot.get('manifest'), dict):
            raise ValueError('补全来源快照格式无效')
        if owner is None:
            owner = snapshot['owner']
        elif snapshot['owner'] != owner:
            raise ValueError('不能合并不同账号的补全来源快照')
        filtered, unsupported = _filter_snapshot(snapshot, selected_matches)
        missing.update(unsupported)
        for lookup, group in filtered['manifest'].items():
            if lookup in manifest:
                collision = True
            manifest.setdefault(lookup, []).extend(group)
    return {'owner': owner, 'manifest': manifest}, sorted(missing), collision


def _target_records(module, target_id, selected):
    from libraries import context, qualify
    target = context(module, target_id)
    with target.LOCK:
        records = [
            {
                'id': qualify(target.LIBRARY_KIND, record['id']),
                'matchId': record['matchId'],
                'name': record['name'],
                'role': record['role'],
                'identity': record['identity'],
                'boss': record.get('boss', ''),
                'steamId': record.get('steamId', ''),
            }
            for record in target.DATA
            if record.get('matchId') in selected and record.get('identity') == '队友'
        ]
    return target, records


def _job_payload(module, raw, selected_matches, target_id, snapshot=None):
    target, records = _target_records(module, target_id, set(selected_matches))
    if snapshot is None:
        snapshot, unsupported = _snapshot(raw, selected_matches)
    else:
        snapshot, unsupported = _filter_snapshot(snapshot, selected_matches)
    if not snapshot['manifest']:
        raise ValueError('所选对局没有可用的查询编号；该存档格式暂不支持自动补全')
    _source, model = _manual()
    pending_rows = model.pending(snapshot, records, {})
    return target, snapshot, unsupported, pending_rows


def _summary(pending_rows):
    return {
        'pendingMatches': len(pending_rows),
        'pendingPlayers': sum(len(row['missing']) for row in pending_rows),
    }


def build_job(module, raw, selected_matches, target_id, snapshot=None, source_sha=None):
    """Return a queue payload only when selected target records still lack IDs."""
    if raw is None and snapshot is None:
        raise ValueError('缺少存档快照，无法准备 SteamID 补全')
    selected = list(dict.fromkeys(selected_matches))
    target, snapshot, unsupported, pending_rows = _job_payload(
        module, raw, selected, target_id, snapshot=snapshot
    )
    info = {
        'requested': True,
        'queued': False,
        **_summary(pending_rows),
    }
    if unsupported:
        info['unsupportedMatches'] = len(unsupported)
    if not pending_rows:
        info['message'] = '目标库中这些所选对局没有缺失的 SteamID'
        return None, info
    if source_sha is None:
        if raw is None:
            raise ValueError('缺少存档校验值')
        source_sha = hashlib.sha256(raw).hexdigest()
    job = {
        'schema': 1,
        'created': time.time(),
        'target': target.LIBRARY_KIND,
        'targetName': target.LIBRARY_TITLE,
        'sourceSaveSha256': source_sha,
        'snapshot': snapshot,
        'pendingMatches': info['pendingMatches'],
        'pendingPlayers': info['pendingPlayers'],
    }
    if unsupported:
        job['unsupportedMatches'] = unsupported
    return job, info


def pending_steam_counts(module, raw, target_id, match_ids):
    """Count missing teammate IDs for selected matches already in the target library."""
    selected = list(dict.fromkeys(match_ids))
    if not selected:
        return {}
    _target, records = _target_records(module, target_id, set(selected))
    if not records:
        return {}
    snapshot, _unsupported = _snapshot(raw, selected)
    if not snapshot['manifest']:
        return {}
    _source, model = _manual()
    return {row['matchId']: len(row['missing']) for row in model.pending(snapshot, records, {})}


def pending_steam_counts_from_snapshot(module, snapshot, target_id, match_ids):
    """Count missing teammate IDs using a snapshot captured during preview."""
    selected = list(dict.fromkeys(match_ids))
    if not selected or not snapshot:
        return {}
    _target, records = _target_records(module, target_id, set(selected))
    if not records:
        return {}
    snapshot, _unsupported = _filter_snapshot(snapshot, selected)
    if not snapshot['manifest']:
        return {}
    _source, model = _manual()
    return {row['matchId']: len(row['missing']) for row in model.pending(snapshot, records, {})}


def _worker_alive(status):
    pid = status.get('pid')
    if not isinstance(pid, int) or pid <= 0:
        return False
    from steam_sync import alive
    return alive(pid)


def ensure_worker(base_url):
    if not _LAUNCH_LOCK.acquire(blocking=False):
        return {'state': 'starting', 'message': '管理员授权等待中'}
    try:
        state = state_dir()
        status = read_json(state / WORKER_STATUS, {})
        if _worker_alive(status):
            return {'state': 'running'}
        try:
            (state / WORKER_STATUS).unlink(missing_ok=True)
            (state / 'stop.flag').unlink(missing_ok=True)
        except OSError:
            pass
        if str(TEAM) not in sys.path:
            sys.path.append(str(TEAM))
        from game_connection import elevate
        request_path = state / WORKER_REQUEST
        atomic(request_path, {
            'kind': 'import-steam-sync',
            'stateDir': str(state),
            'url': base_url,
        })
        try:
            launched = elevate('listener', request=request_path)
        except Exception as exc:
            return {'state': 'error', 'error': str(exc)}
        if not launched:
            return {'state': 'error', 'error': '管理员授权被取消；游戏连接组件未启动'}
        return {'state': 'starting'}
    finally:
        _LAUNCH_LOCK.release()


def prepare_worker(base_url):
    """Start the elevated import-sync worker early; it waits for game/jobs."""
    return {'requested': True, 'worker': ensure_worker(base_url)}


def enqueue(module, raw, selected_matches, target_id, base_url=None, snapshot=None, source_sha=None):
    job, info = build_job(module, raw, selected_matches, target_id, snapshot=snapshot, source_sha=source_sha)
    if job is None:
        return info
    state = state_dir()
    job_id = uuid.uuid4().hex
    job['id'] = job_id
    job_path = state / 'pending' / (f'{time.time_ns()}-{job_id}.json')
    atomic(job_path, job)
    info.update(queued=True, jobId=job_id)
    if base_url:
        info['worker'] = ensure_worker(base_url)
    return info


def retry_worker(base_url):
    state = state_dir()
    pending = _pending_jobs(state)
    if not pending:
        return {'requested': False, 'pendingJobs': 0, 'message': '没有待处理的 SteamID 自动补全任务'}
    return {'requested': True, 'pendingJobs': pending, 'worker': ensure_worker(base_url)}


def stop_worker():
    state = state_dir()
    cleared = 0
    for folder in ('pending', 'working'):
        directory = state / folder
        if not directory.is_dir():
            continue
        for item in directory.glob('*.json'):
            try:
                item.unlink(missing_ok=True)
                cleared += 1
            except OSError:
                pass
    try:
        (state / 'stop.flag').write_text(str(time.time()), encoding='utf-8')
    except OSError:
        pass
    worker = read_json(state / WORKER_STATUS, {})
    if isinstance(worker, dict):
        worker = {**worker, 'state': 'stopped', 'lastError': ''}
        try:
            atomic(state / WORKER_STATUS, worker)
        except OSError:
            pass
    return {'stopped': True, 'clearedJobs': cleared}


def _ensure_lookup_table(conn):
    conn.execute(
        'CREATE TABLE IF NOT EXISTS match_steam_lookups ('
        'match_id TEXT PRIMARY KEY,'
        'owner TEXT NOT NULL,'
        'lookup_id TEXT NOT NULL,'
        'match_json TEXT NOT NULL,'
        'updated TEXT NOT NULL)'
    )


def _root_module(module):
    return getattr(module, 'PARENT_LIBRARY', None) or module


def record_snapshot_lookups(module, snapshot, match_ids=None):
    """Persist per-match Steam lookup metadata into root SQLite for future full-library sync."""
    if not isinstance(snapshot, dict) or not snapshot.get('owner') or not isinstance(snapshot.get('manifest'), dict):
        return 0
    root = _root_module(module)
    if not hasattr(root, 'connect'):
        return 0
    owner = str(snapshot['owner']).strip()
    if not owner:
        return 0
    wanted = None if match_ids is None else set(match_ids)
    now = root.now() if hasattr(root, 'now') else str(int(time.time()))
    rows = []
    for lookup, group in snapshot['manifest'].items():
        lookup_id = str(lookup or '').strip()
        if not lookup_id or lookup_id == '0' or not isinstance(group, list):
            continue
        for match in group:
            if not isinstance(match, dict):
                continue
            mid = match.get('matchId')
            if not isinstance(mid, str) or not mid:
                continue
            if wanted is not None and mid not in wanted:
                continue
            rows.append((mid, owner, lookup_id, json.dumps(match, ensure_ascii=False), now))
    if not rows:
        return 0
    with root.LOCK:
        with root.connect() as c:
            _ensure_lookup_table(c)
            c.executemany(
                'INSERT OR REPLACE INTO match_steam_lookups (match_id, owner, lookup_id, match_json, updated) '
                'VALUES (?, ?, ?, ?, ?)',
                rows,
            )
    return len(rows)


def record_raw_lookups(module, raw, match_ids=None):
    if not raw:
        return 0
    snapshot = capture_snapshot(raw)
    return record_snapshot_lookups(module, snapshot, match_ids)


def stored_lookup_entries(module):
    """Load persisted per-match lookup entries from root SQLite."""
    root = _root_module(module)
    if not hasattr(root, 'connect'):
        return {}
    result = {}
    with root.LOCK:
        with root.connect() as c:
            exists = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_steam_lookups'"
            ).fetchone()
            if not exists:
                return {}
            for row in c.execute('SELECT match_id, owner, lookup_id, match_json FROM match_steam_lookups'):
                try:
                    match = json.loads(row['match_json'])
                except (TypeError, ValueError):
                    continue
                if isinstance(match, dict) and match.get('matchId') and row['owner'] and row['lookup_id'] != '0':
                    result[row['match_id']] = {
                        'owner': str(row['owner']),
                        'lookup': str(row['lookup_id']),
                        'match': match,
                    }
    return result


def _all_library_pending(module, snapshot, stored=None):
    from libraries import contexts, qualify
    _source, model = _manual()
    fixed_by_match = {}
    fixed_sha = ''
    if isinstance(snapshot, dict) and snapshot.get('owner') and isinstance(snapshot.get('manifest'), dict):
        fixed_owner = str(snapshot['owner'])
        fixed_sha = str(snapshot.get('sha') or '')
        for lookup, group in snapshot['manifest'].items():
            lookup_id = str(lookup or '').strip()
            if not lookup_id or lookup_id == '0' or not isinstance(group, list):
                continue
            for match in group:
                if isinstance(match, dict) and match.get('matchId'):
                    fixed_by_match[match['matchId']] = {
                        'owner': fixed_owner,
                        'lookup': lookup_id,
                        'match': match,
                        'from_fixed': True,
                    }
    stored = stored if isinstance(stored, dict) else {}
    groups = []
    untracked = set()
    for target in contexts(module):
        with target.LOCK:
            records = [{
                'id': qualify(target.LIBRARY_KIND, row['id']),
                'matchId': row.get('matchId', ''),
                'name': row.get('name', ''),
                'role': row.get('role', ''),
                'identity': row.get('identity', ''),
                'boss': row.get('boss', ''),
                'steamId': row.get('steamId', ''),
            } for row in target.DATA]
        by_match = {}
        for rec in records:
            mid = rec['matchId'] or rec['id'].split('::')[-1].rsplit(':', 1)[0]
            by_match.setdefault(mid, []).append(rec)
        missing_mids = [
            mid for mid, rows in by_match.items()
            if len(rows) >= 2 and any(r.get('identity') == '队友' and not r.get('steamId') for r in rows)
        ]
        if not missing_mids:
            continue
        by_owner = {}
        for mid in missing_mids:
            entry = fixed_by_match.get(mid) or stored.get(mid)
            if not entry:
                untracked.add(mid)
                continue
            bucket = by_owner.setdefault(entry['owner'], {'manifest': {}, 'mids': [], 'all_fixed': True})
            bucket['manifest'].setdefault(entry['lookup'], []).append(entry['match'])
            bucket['mids'].append(mid)
            if not entry.get('from_fixed'):
                bucket['all_fixed'] = False
        for owner, bucket in by_owner.items():
            merged_snapshot = {'owner': owner, 'manifest': bucket['manifest']}
            pending_rows = model.pending(merged_snapshot, records, {})
            if pending_rows:
                sha = fixed_sha if (bucket['all_fixed'] and fixed_sha) else hashlib.sha256(
                    ('stored-lookups:' + target.LIBRARY_KIND + ':' + owner).encode()
                ).hexdigest()
                groups.append((target, sorted({row['matchId'] for row in pending_rows}), merged_snapshot, sha))
    return groups, sorted(untracked)


def enqueue_all_pending(module, base_url=None):
    """Queue every missing teammate ID in all libraries using the fixed save and persisted lookups."""
    state = state_dir()
    active_jobs, active_matches, active_players = _pending_totals(state)
    if active_jobs:
        worker = ensure_worker(base_url) if base_url else None
        info = {
            'requested': True, 'queued': False, 'alreadyQueued': True,
            'pendingJobs': active_jobs, 'pendingMatches': active_matches,
            'pendingPlayers': active_players,
        }
        if worker is not None:
            info['worker'] = worker
        return info

    from recent_sync import get_config, validate_path
    _source, model = _manual()
    snapshot = None
    save_error = ''
    try:
        config = get_config(module)
        save_path = validate_path(config.get('savePath'))
        snapshot = model.load_save(save_path)
    except Exception as exc:
        save_error = str(exc)

    stored = stored_lookup_entries(module)
    if snapshot is None and not stored and save_error:
        raise ValueError(save_error)

    groups, untracked = _all_library_pending(module, snapshot, stored=stored)
    if not groups:
        if untracked:
            return {
                'requested': True,
                'queued': False,
                'untrackedMatches': len(untracked),
                'message': f'当前固定存档和历史查询记录中没有可补全的对局；库中另有 {len(untracked)} 场早期导入的对局未记录查询编号，请在“导入存档”中重新选择对应旧存档并勾选自动补全。',
            }
        return {'requested': True, 'queued': False, 'message': '所有库中都没有缺少队友 SteamID 的对局'}

    infos = []
    messages = []
    errors = []
    for target, match_ids, merged_snapshot, source_sha in groups:
        try:
            info = enqueue(
                module, None, match_ids, target.LIBRARY_KIND, None,
                snapshot=merged_snapshot, source_sha=source_sha,
            )
        except Exception as exc:
            errors.append(str(exc))
            continue
        if info.get('queued'):
            infos.append(info)
        elif info.get('message'):
            messages.append(info['message'])
    result = {'requested': True, 'queued': bool(infos)}
    if untracked:
        result['untrackedMatches'] = len(untracked)
    if infos:
        result['pendingJobs'] = len(infos)
        result['pendingMatches'] = sum(int(info.get('pendingMatches', 0)) for info in infos)
        result['pendingPlayers'] = sum(int(info.get('pendingPlayers', 0)) for info in infos)
        if base_url:
            result['worker'] = ensure_worker(base_url)
    else:
        if messages:
            result['message'] = messages[0]
        elif not errors:
            result['message'] = '这些对局当前没有可补全的 SteamID'
    if errors:
        result['error'] = '；'.join(errors[-3:])
    return result


def _pending_jobs(state):
    pending_dir = state / 'pending'
    if not pending_dir.is_dir():
        return 0
    return sum(1 for item in pending_dir.glob('*.json') if item.is_file())


def _pending_totals(state):
    jobs = 0
    matches = 0
    players = 0
    for folder in ('pending', 'working'):
        directory = state / folder
        if not directory.is_dir():
            continue
        for item in directory.glob('*.json'):
            job = read_json(item, {})
            if not isinstance(job, dict):
                continue
            jobs += 1
            matches += int(job.get('pendingMatches', 0) or 0)
            players += int(job.get('pendingPlayers', 0) or 0)
    return jobs, matches, players


def _live_pending_matches(state, worker, matches):
    live = worker.get('liveProgress')
    if not isinstance(live, dict) or worker.get('state') != 'processing':
        return matches
    name = Path(str(live.get('jobFile', ''))).name
    if not name or not (state / 'working' / name).is_file():
        return matches
    try:
        initial = int(live.get('jobInitialMatches', 0) or 0)
        remaining = int(live.get('remainingMatches', 0) or 0)
    except (TypeError, ValueError):
        return matches
    if initial < 0 or remaining < 0 or remaining > initial:
        return matches
    return max(0, matches - initial + remaining)


def status(module=None):
    state = state_dir()
    worker = read_json(state / WORKER_STATUS, {})
    if worker and not _worker_alive(worker):
        worker = {**worker, 'state': 'stopped'}
    safe = {}
    for key in (
        'state', 'pid', 'updated', 'gamePid', 'cookieReady', 'currentTarget',
        'jobsProcessed', 'jobsFailed', 'lastError', 'startedAt', 'lastBatch',
        'liveProgress', 'failedMatches', 'failedTotal',
    ):
        if key in worker:
            safe[key] = worker[key]
    pending_jobs = _pending_jobs(state)
    _, pending_matches, pending_players = _pending_totals(state)
    pending_matches = _live_pending_matches(state, worker, pending_matches)
    return {'worker': safe, 'pendingJobs': pending_jobs, 'pendingMatches': pending_matches, 'pendingPlayers': pending_players}
