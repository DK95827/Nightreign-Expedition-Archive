"""Elevated worker for import-selected SteamID backfill.

The worker only handles jobs created by the reviewer import flow.  It captures
the game's own WebIO request headers to obtain the current session cookie,
queries receipt data for missing teammate IDs, and writes only through the
reviewer's supplement endpoint. It never writes game saves or sends game input.
"""
import ctypes
from ctypes import wintypes as W
import csv
import hashlib
import http.client
import json
import msvcrt
import os
import queue
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path

from model import api, atomic, calibrated, pending, process, read, website_url
from request_trace import RequestHeaderTrace, cleanup_sessions, decode_headers
from result_response_parser import decoded_objects
from sync_pipeline import progress

ROOT = Path(__file__).resolve().parent
QUERY_INTERVAL = 0.1
QUERY_WORKERS = 8
QUERY_RETRY_DELAY_SECONDS = 1.0
CAPTURE_SECONDS = 8
MAX_BODY = 4 * 1024 * 1024
EXPECTED_HOST = 'cl-prod-app-steam.fromsoftware-game.net'
EXPECTED_PORT = 10901


def _alive(pid):
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return kernel.GetLastError() == 5
    try:
        code = W.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259)
    finally:
        kernel.CloseHandle(handle)


def _game():
    found = subprocess.run(
        ['tasklist', '/FI', 'IMAGENAME eq nightreign.exe', '/FO', 'CSV', '/NH'],
        capture_output=True, encoding='utf8', errors='replace',
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    rows = [
        row for row in csv.reader(found.stdout.splitlines())
        if len(row) > 1 and row[0].lower() == 'nightreign.exe'
    ]
    if len(rows) != 1:
        return None
    pid = int(rows[0][1])
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = W.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        return pid, Path(buf.value)
    finally:
        kernel.CloseHandle(handle)


def _health(base):
    try:
        request = urllib.request.Request(base.rstrip('/') + '/api/health')
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as response:
            return response.status == 200
    except Exception:
        return False


def _parse_session_headers(block):
    headers = {}
    for raw_line in block.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        name, separator, value = raw_line.partition(':')
        if not separator:
            continue
        name = name.strip().lower()
        if name not in ('host', 'cookie', 'user-agent', 'connection'):
            continue
        value = value.strip()
        if '\r' in value or '\n' in value:
            raise ValueError('游戏请求头包含非法换行')
        headers[name] = value
    cookie = headers.get('cookie', '')
    if not re.search(r'(?i)(?:^|;\s*)session-id=[^;]+', cookie):
        raise ValueError('游戏请求头没有 session-id')
    host_header = headers.get('host', '')
    parsed = urllib.parse.urlsplit('https://' + host_header)
    if parsed.hostname != EXPECTED_HOST or (parsed.port or 443) != EXPECTED_PORT:
        raise ValueError('捕获到的请求目标不是已知的 Steam 结果服务')
    return {
        'host': parsed.hostname,
        'port': parsed.port or EXPECTED_PORT,
        'host_header': host_header,
        'cookie': cookie,
        'user_agent': headers.get('user-agent') or 'CL',
        'game_pid': None,
        'captured_at': time.time(),
    }


def _capture_session(state, game_pid):
    captures = state / 'captures'
    captures.mkdir(parents=True, exist_ok=True)
    path = captures / ('headers-' + uuid.uuid4().hex + '.etl')
    trace = RequestHeaderTrace(path, game_pid)
    trace.start()
    try:
        deadline = time.monotonic() + CAPTURE_SECONDS
        while time.monotonic() < deadline:
            if not _alive(game_pid):
                break
            time.sleep(0.2)
    finally:
        try:
            trace.stop()
        except Exception:
            pass
    block = None
    try:
        if path.is_file():
            block = decode_headers(path, game_pid)
    except Exception:
        block = None
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    if not block:
        return None
    try:
        session = _parse_session_headers(block)
    except ValueError:
        return None
    session['game_pid'] = game_pid
    return session


def _exe_sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _proof_candidates(state):
    paths = [
        state.parent / 'calibration.json',
        ROOT / 'data' / 'verified-calibration.json',
        ROOT / 'data' / 'protocol-calibration.json',
    ]
    result = []
    for path in paths:
        value = read(path, None)
        if isinstance(value, dict) and value:
            result.append(value)
    return result


def _is_calibrated(state, exe_sha, owner):
    return any(calibrated(proof, exe_sha, owner) for proof in _proof_candidates(state))


def _records_for_target(rows, target):
    if target == 'current':
        return [row for row in rows if '::' not in str(row.get('id', ''))]
    prefix = str(target) + '::'
    return [row for row in rows if str(row.get('id', '')).startswith(prefix)]


def _lookup_map(snapshot):
    result = {}
    for lookup, group in snapshot['manifest'].items():
        for match in group:
            result[match['matchId']] = str(lookup)
    return result


def _result_body_objects(body, lookup):
    values = []
    for value in decoded_objects(body):
        if str(value.get('multi_game_id')) != str(lookup):
            raise ValueError('响应查询编号与请求不一致')
        values.append(value)
    if not values:
        raise ValueError('响应没有结果数据')
    return values


class _QueryPool:
    def __init__(self, session, lookups, on_result=None):
        self.session = session
        self.lookups = list(lookups)
        self.on_result = on_result
        self.count = max(1, min(QUERY_WORKERS, len(self.lookups)))
        self.tasks = queue.Queue()
        self.ready = queue.Queue()
        self.results = queue.Queue()
        self.stop = threading.Event()
        self.threads = []
        self.context = ssl.create_default_context()

    def _notify(self, lookup, kind):
        if self.on_result is None:
            return
        try:
            self.on_result(lookup, kind)
        except Exception:
            pass

    def _connect(self):
        connection = http.client.HTTPSConnection(
            self.session['host'], self.session['port'], timeout=20, context=self.context
        )
        connection.connect()
        return connection

    def _request(self, connection, lookup):
        body = json.dumps(
            {'type': 'RequestGetResultDataParams', 'value': {'multi_game_id': str(lookup)}},
            ensure_ascii=False, separators=(',', ':'),
        ).encode('utf8')
        connection.putrequest('POST', '/api/', skip_host=True, skip_accept_encoding=True)
        connection.putheader('Host', self.session['host_header'])
        connection.putheader('Cookie', self.session['cookie'])
        connection.putheader('User-Agent', self.session['user_agent'])
        connection.putheader('Connection', 'Keep-Alive')
        connection.putheader('Content-Length', str(len(body)))
        connection.endheaders(body)
        response = connection.getresponse()
        data = response.read(MAX_BODY + 1)
        if len(data) > MAX_BODY:
            raise ValueError('响应正文超出上限')
        return response.status, data, response.will_close

    def _worker(self):
        connection = None
        try:
            connection = self._connect()
        except Exception as exc:
            self.ready.put(exc)
            return
        except BaseException as exc:
            self.ready.put(RuntimeError(type(exc).__name__))
            return
        self.ready.put(None)
        try:
            while True:
                item = self.tasks.get()
                if item is None:
                    break
                lookup = item
                if self.stop.is_set():
                    self.results.put((lookup, 'cancelled', None, None, None))
                    self._notify(lookup, 'cancelled')
                    continue
                started = None
                finished = None
                try:
                    if connection is None:
                        connection = self._connect()
                    started = time.monotonic()
                    status, data, will_close = self._request(connection, lookup)
                    finished = time.monotonic()
                    if status != 200:
                        if status in (401, 403, 429):
                            self.stop.set()
                        self.results.put((lookup, 'http', status, started, finished))
                    else:
                        self.results.put((lookup, 'ok', data, started, finished))
                    self._notify(lookup, 'http' if status != 200 else 'ok')
                    if will_close:
                        connection.close()
                        connection = None
                except Exception as exc:
                    finished = time.monotonic()
                    self.results.put((lookup, 'error', type(exc).__name__, started, finished))
                    self._notify(lookup, 'error')
                    try:
                        connection.close()
                    except Exception:
                        pass
                    connection = None
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

    def run(self):
        for _ in range(self.count):
            thread = threading.Thread(target=self._worker, daemon=True, name='import-steam-query')
            self.threads.append(thread)
            thread.start()
        ready = 0
        while ready < self.count:
            item = self.ready.get()
            if isinstance(item, Exception):
                self.stop.set()
            ready += 1
        sent = []
        if not self.stop.is_set():
            for lookup in self.lookups:
                if self.stop.is_set():
                    break
                self.tasks.put(lookup)
                sent.append(lookup)
                if self.stop.wait(QUERY_INTERVAL):
                    break
        for _ in self.threads:
            self.tasks.put(None)
        for thread in self.threads:
            thread.join()
        results = {}
        request_starts = []
        request_ends = []
        ok_count = 0
        error_count = 0
        cancelled_count = 0
        while True:
            try:
                lookup, kind, value, started, finished = self.results.get_nowait()
            except queue.Empty:
                break
            results[lookup] = (kind, value)
            if kind == 'ok':
                ok_count += 1
            elif kind == 'cancelled':
                cancelled_count += 1
            else:
                error_count += 1
            if started is not None:
                request_starts.append(started)
                request_ends.append(finished if finished is not None else started)
        for lookup in sent:
            if lookup not in results:
                results[lookup] = ('cancelled', None)
                cancelled_count += 1
        request_starts.sort()
        gaps = [request_starts[i + 1] - request_starts[i] for i in range(len(request_starts) - 1)]
        metrics = {
            'workers': self.count,
            'requested': len(self.lookups),
            'dispatched': len(sent),
            'started': len(request_starts),
            'ok': ok_count,
            'errors': error_count,
            'cancelled': cancelled_count,
            'intervalSeconds': QUERY_INTERVAL,
            'startSpanSeconds': round(request_starts[-1] - request_starts[0], 4) if len(request_starts) > 1 else 0.0,
            'minStartGapSeconds': round(min(gaps), 4) if gaps else None,
            'maxStartGapSeconds': round(max(gaps), 4) if gaps else None,
            'averageStartGapSeconds': round(sum(gaps) / len(gaps), 4) if gaps else None,
            'wallSeconds': round(max(request_ends) - min(request_starts), 4) if request_starts else 0.0,
            'completedAt': round(time.time(), 3),
        }
        return results, metrics


def _supplement(base, items):
    written = 0
    errors = []
    for offset in range(0, len(items), 1024):
        response = api(base, '/api/steam-sync/supplement', {'items': items[offset:offset + 1024]})
        written += len(response.get('written', []))
        errors.extend(response.get('errors', []))
    return written, errors


@contextmanager
def _worker_lock(path):
    handle = path.open('a+b')
    try:
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('已有自动 SteamID 补全进程在运行') from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def _start_watchdog():
    try:
        subprocess.Popen(
            [sys.executable, str(ROOT / 'request_trace.py'), '--watch-worker-pid', str(os.getpid())],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True,
        )
    except OSError:
        pass


def _prepare_state(state):
    try:
        (state / 'stop').unlink(missing_ok=True)
    except OSError:
        pass
    try:
        cleanup_sessions()
    except Exception:
        pass
    _start_watchdog()


def _collect_failed_matches(missing, lookups, results, parse_failed_lookups, report, supplement_errors, retried):
    issues = report.get('matchIssues') if isinstance(report, dict) else {}
    if not isinstance(issues, dict):
        issues = {}
    supp_by_match = {}
    for err in supplement_errors or []:
        if not isinstance(err, dict):
            continue
        rid = str(err.get('id', ''))
        msg = str(err.get('error', '')).strip() or '写入失败'
        if '::' in rid:
            rid = rid.split('::', 1)[1]
        mid = rid.rsplit(':', 1)[0] if ':' in rid else rid
        if mid and mid not in supp_by_match:
            supp_by_match[mid] = '写入失败：' + msg[:120]
    failed_items = []
    for row in missing or []:
        mid = row.get('matchId', '')
        if not mid:
            continue
        lookup = lookups.get(mid)
        reason = ''
        if lookup is None:
            reason = '缺少查询编号'
        elif lookup not in results:
            reason = '查询未执行'
        else:
            kind, value = results[lookup]
            if kind == 'http':
                reason = 'Steam 查询失败：HTTP ' + str(value) + ('（已重试一次）' if retried else '')
            elif kind == 'error':
                reason = 'Steam 查询失败：' + (str(value) or '网络错误') + ('（已重试一次）' if retried else '')
            elif kind == 'cancelled':
                reason = '查询中断'
            elif lookup in parse_failed_lookups:
                reason = '响应解析失败'
        if not reason and mid in issues:
            reason = str(issues[mid])[:180]
        if not reason and mid in supp_by_match:
            reason = supp_by_match[mid]
        if reason:
            failed_items.append({
                'matchId': mid,
                'date': str(row.get('date', '')),
                'boss': str(row.get('boss', '')),
                'mode': row.get('mode'),
                'depth': row.get('depth', 0),
                'reason': reason,
            })
    return failed_items


def run(config):
    state = Path(config['stateDir']).resolve()
    base = website_url(config['url']).rstrip('/')
    for name in ('pending', 'working', 'done', 'failed', 'captures'):
        (state / name).mkdir(parents=True, exist_ok=True)
    with _worker_lock(state / 'worker.lock'):
        _prepare_state(state)
        try:
            for item in (state / 'working').glob('*.json'):
                item.replace(state / 'pending' / item.name)
        except OSError:
            pass
        for leftover in (state / 'captures').glob('headers-*.etl'):
            try:
                leftover.unlink()
            except OSError:
                pass
        status = {
            'state': 'starting',
            'pid': os.getpid(),
            'updated': time.time(),
            'gamePid': None,
            'cookieReady': False,
            'currentTarget': '',
            'jobsProcessed': 0,
            'jobsFailed': 0,
            'lastError': '',
            'failedMatches': [],
            'failedTotal': 0,
        }

        status_lock = threading.Lock()

        def save_status(**changes):
            with status_lock:
                status.update(changes)
                status['updated'] = time.time()
                atomic(state / 'worker-status.json', status)

        session = None
        exe_cache = {}
        last_health = 0.0
        health_failed_since = None
        halt_after_rate = False
        try:
            save_status()
            while True:
                if (state / 'stop').exists():
                    break
                now = time.monotonic()
                if now - last_health >= 15:
                    last_health = now
                    if _health(base):
                        health_failed_since = None
                    elif health_failed_since is None:
                        health_failed_since = now
                    elif now - health_failed_since >= 60:
                        break
                files = sorted((state / 'pending').glob('*.json'))
                if not files:
                    if status.get('state') != 'idle' or status.get('currentTarget'):
                        save_status(state='idle', currentTarget='')
                    if session is None:
                        # Prewarm a game session while waiting for the next import job.
                        game = _game()
                        if game is not None:
                            game_pid = game[0]
                            try:
                                session = _capture_session(state, game_pid)
                            except Exception:
                                session = None
                                time.sleep(2)
                                continue
                            if session is not None:
                                save_status(cookieReady=True, gamePid=game_pid)
                            else:
                                time.sleep(0.5)
                            continue
                        time.sleep(1)
                        continue
                    time.sleep(0.5)
                    continue
                job_path = files[0]
                try:
                    job = json.loads(job_path.read_text('utf8'))
                    if job.get('schema') != 1 or not isinstance(job.get('target'), str):
                        raise ValueError('任务格式无效')
                    snapshot = job['snapshot']
                    owner = snapshot['owner']
                    target = job['target']
                    if not isinstance(snapshot.get('manifest'), dict):
                        raise ValueError('任务缺少查询编号')
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    job_path.replace(state / 'failed' / job_path.name)
                    save_status(state='idle', lastError='导入的 SteamID 任务格式无效')
                    continue
                save_status(currentTarget=job.get('targetName', target))
                try:
                    rows = api(base, '/api/steam-sync/records').get('records', [])
                    rows = _records_for_target(rows, target)
                    missing = pending(snapshot, rows, {})
                except Exception as exc:
                    save_status(state='waiting-server', lastError='读取目标库失败：' + str(exc)[:240])
                    time.sleep(1)
                    continue
                if not missing:
                    job_path.replace(state / 'done' / job_path.name)
                    save_status(
                        state='idle', currentTarget='', jobsProcessed=status['jobsProcessed'] + 1,
                        lastError='', failedMatches=[], failedTotal=0,
                    )
                    continue
                lookups = _lookup_map(snapshot)
                queries = []
                for row in missing:
                    lookup = lookups.get(row['matchId'])
                    if lookup is None:
                        continue
                    if lookup not in queries:
                        queries.append(lookup)
                if not queries:
                    job_path.replace(state / 'failed' / job_path.name)
                    save_status(state='idle', jobsFailed=status['jobsFailed'] + 1,
                                lastError='目标库待补全对局没有可用查询编号')
                    continue
                match_counts = {}
                for row in missing:
                    lookup = lookups.get(row['matchId'])
                    if lookup is not None:
                        match_counts[lookup] = match_counts.get(lookup, 0) + 1
                game = _game()
                if game is None:
                    save_status(state='waiting-game', lastError='等待游戏运行')
                    time.sleep(1)
                    continue
                game_pid, game_path = game
                if session is not None and session.get('game_pid') != game_pid:
                    session = None
                cache_key = (game_pid, game_path)
                if cache_key not in exe_cache:
                    try:
                        exe_cache[cache_key] = _exe_sha(game_path)
                    except OSError as exc:
                        save_status(state='error', lastError='无法读取游戏版本：' + str(exc)[:200])
                        time.sleep(2)
                        continue
                exe_sha = exe_cache[cache_key]
                if not _is_calibrated(state, exe_sha, owner):
                    job_path.replace(state / 'failed' / job_path.name)
                    save_status(state='idle', jobsFailed=status['jobsFailed'] + 1, cookieReady=False,
                                lastError='当前游戏版本的队员对应关系尚未验证；请先在一场已知 2 名队友 SteamID 的对局上完成一次「半自动补全SteamID」，或等待工具更新适配新版本')
                    continue
                if session is None:
                    save_status(state='waiting-cookie', gamePid=game_pid, cookieReady=False,
                                lastError='等待游戏发出一次 WebIO 请求')
                    try:
                        session = _capture_session(state, game_pid)
                    except PermissionError:
                        save_status(state='error', lastError='无法启动管理员 ETW 跟踪')
                        time.sleep(5)
                        continue
                    except Exception as exc:
                        save_status(state='error', lastError='等待游戏请求失败：' + str(exc)[:200])
                        time.sleep(2)
                        continue
                    if session is None:
                        time.sleep(0.5)
                        continue
                    save_status(cookieReady=True, gamePid=game_pid, lastError='')
                try:
                    job_path.replace(state / 'working' / job_path.name)
                    job_path = state / 'working' / job_path.name
                except OSError:
                    continue
                job_initial = int(job.get('pendingMatches', 0) or 0)
                live_progress = {
                    'jobFile': job_path.name,
                    'jobId': str(job.get('id', '')),
                    'jobInitialMatches': job_initial,
                    'currentMissingMatches': len(missing),
                    'remainingMatches': len(missing),
                    'totalQueries': len(queries),
                    'completedQueries': 0,
                    'ok': 0,
                    'errors': 0,
                }
                progress_lock = threading.Lock()
                last_progress_at = [0.0]

                def on_query_result(lookup, kind):
                    if kind == 'cancelled':
                        return
                    with progress_lock:
                        live_progress['completedQueries'] += 1
                        if kind == 'ok':
                            live_progress['ok'] += 1
                            live_progress['remainingMatches'] = max(
                                0, live_progress['remainingMatches'] - match_counts.get(lookup, 0)
                            )
                        else:
                            live_progress['errors'] += 1
                        now = time.monotonic()
                        if now - last_progress_at[0] < 0.5:
                            return
                        last_progress_at[0] = now
                        snapshot = dict(live_progress)
                        try:
                            save_status(liveProgress=snapshot)
                        except Exception:
                            pass

                save_status(
                    state='processing', gamePid=game_pid, cookieReady=True,
                    liveProgress=dict(live_progress), failedMatches=[], failedTotal=0,
                )
                try:
                    results, batch = _QueryPool(session, queries, on_result=on_query_result).run()
                except Exception as exc:
                    try:
                        job_path.replace(state / 'failed' / job_path.name)
                    except OSError:
                        pass
                    save_status(
                        state='idle', currentTarget='',
                        jobsProcessed=status['jobsProcessed'] + 1,
                        jobsFailed=status['jobsFailed'] + 1,
                        lastError='SteamID 自动补全失败：' + type(exc).__name__,
                        liveProgress=None,
                    )
                    continue
                retried = False
                first_auth_or_rate = any(
                    kind == 'http' and value in (401, 403, 429)
                    for kind, value in results.values()
                )
                if not first_auth_or_rate:
                    retry_queries = [
                        lookup for lookup in queries
                        if results.get(lookup, ('missing', None))[0] != 'ok'
                    ]
                    if retry_queries:
                        retried = True
                        time.sleep(QUERY_RETRY_DELAY_SECONDS)
                        try:
                            retry_results, retry_batch = _QueryPool(
                                session, retry_queries, on_result=on_query_result
                            ).run()
                        except Exception as exc:
                            batch['retry'] = {'error': type(exc).__name__}
                        else:
                            results.update(retry_results)
                            batch['retry'] = retry_batch
                fatal = len(results) != len(queries) or any(kind != 'ok' for kind, _ in results.values())
                query_failure = ''
                for kind, value in results.values():
                    if kind == 'ok' or kind == 'cancelled':
                        continue
                    if kind == 'http':
                        query_failure = 'HTTP ' + str(value)
                    elif kind == 'error':
                        query_failure = str(value) or '网络错误'
                    if query_failure:
                        break
                if not query_failure and any(kind == 'cancelled' for kind, _ in results.values()):
                    query_failure = '查询中断'
                bodies = []
                parse_errors = 0
                parse_failed_lookups = set()
                for lookup, (kind, value) in results.items():
                    if kind != 'ok':
                        continue
                    try:
                        for result in _result_body_objects(value, lookup):
                            bodies.append(result)
                    except Exception:
                        parse_errors += 1
                        parse_failed_lookups.add(lookup)
                auth_or_rate = any(
                    kind == 'http' and value in (401, 403, 429)
                    for kind, value in results.values()
                )
                if auth_or_rate:
                    session = None
                    halt_after_rate = True
                    save_status(cookieReady=False)
                try:
                    captures = {}
                    report = process(bodies, snapshot, rows, captures, True) if bodies else {
                        'added': 0, 'errors': [], 'matchIssues': {}, 'unmatchedResponses': 0,
                    }
                    ready_items = progress(snapshot, rows, captures, {})['ready'] if captures else []
                except Exception as exc:
                    try:
                        job_path.replace(state / 'failed' / job_path.name)
                    except OSError:
                        pass
                    save_status(
                        state='idle', currentTarget='',
                        jobsProcessed=status['jobsProcessed'] + 1,
                        jobsFailed=status['jobsFailed'] + 1,
                        lastError='SteamID 自动补全失败：' + type(exc).__name__,
                        liveProgress=None,
                    )
                    continue
                supplement_errors = []
                written = 0
                if ready_items:
                    try:
                        written, supplement_errors = _supplement(
                            base, [{'id': row['id'], 'steamId': row['steamId']} for row in ready_items]
                        )
                    except Exception as exc:
                        fatal = True
                        supplement_errors = [{'id': 'batch', 'error': str(exc)[:200]}]
                failed = fatal or parse_errors > 0 or bool(supplement_errors) or bool(report.get('errors'))
                failure_detail = ''
                if failed:
                    if query_failure:
                        failure_detail = 'Steam 查询失败：' + query_failure
                        if retried:
                            failure_detail += '（已重试一次）'
                        missing_queries = max(0, len(queries) - len(results))
                        if missing_queries:
                            failure_detail += f'，另有 {missing_queries} 个查询未执行'
                    elif parse_errors:
                        failure_detail = f'响应解析失败 {parse_errors} 条'
                    elif supplement_errors:
                        failure_detail = '写入失败：' + str(supplement_errors[0].get('error', ''))[:120]
                    elif report.get('errors'):
                        failure_detail = str(report['errors'][-1])[:180]
                    elif fatal:
                        failure_detail = '部分 Steam 查询未返回结果'
                        if retried:
                            failure_detail += '（已重试一次）'
                failed_matches = _collect_failed_matches(
                    missing, lookups, results, parse_failed_lookups, report, supplement_errors, retried
                ) if failed else []
                destination = state / ('failed' if failed else 'done')
                try:
                    job_path.replace(destination / job_path.name)
                except OSError:
                    pass
                for stale in sorted(destination.glob('*.json'), key=lambda f: f.stat().st_mtime_ns, reverse=True)[5:]:
                    try:
                        stale.unlink()
                    except OSError:
                        pass
                save_status(
                    state='idle', currentTarget='', jobsProcessed=status['jobsProcessed'] + 1,
                    jobsFailed=status['jobsFailed'] + (1 if failed else 0),
                    lastError=('SteamID 自动补全未完成：' + failure_detail if failed else ''),
                    failedMatches=failed_matches[:500],
                    failedTotal=len(failed_matches),
                    cookieReady=session is not None, lastBatch=batch, liveProgress=None,
                )
                if halt_after_rate:
                    save_status(
                        state='stopped',
                        lastError='收到 401/403/429 响应，已停止自动补全',
                        liveProgress=None,
                    )
                    break
        except Exception as exc:
            save_status(
                state='error', lastError=type(exc).__name__ + ': ' + str(exc)[:240],
                liveProgress=None,
            )
            raise
        finally:
            if session is not None:
                session = None
            save_status(state='stopped', liveProgress=None)
