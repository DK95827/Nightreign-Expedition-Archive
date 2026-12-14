"""Local shared backend client with a durable, retryable assistant outbox."""
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from history import REVIEWER


class APIError(Exception):
    def __init__(self, message, status=0): super().__init__(message); self.status = status


class Outbox:
    def __init__(self, path):
        self.path = Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS jobs (key TEXT PRIMARY KEY,route TEXT NOT NULL,body TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,state TEXT NOT NULL DEFAULT "ready",error TEXT NOT NULL DEFAULT "",updated REAL NOT NULL)')
    @contextlib.contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=5); c.row_factory = sqlite3.Row
        try:
            with c: yield c
        finally: c.close()
    def put(self, key, route, item):
        with self.connect() as c:
            old = c.execute('SELECT * FROM jobs WHERE key=?', (key,)).fetchone()
            if old and route.endswith('/review'):
                previous = json.loads(old['body'])
                item = {**item, 'patch': {**previous['patch'], **item['patch']}}
            c.execute('INSERT INTO jobs VALUES (?,?,?,1,"ready","",?) ON CONFLICT(key) DO UPDATE SET route=excluded.route,body=excluded.body,revision=jobs.revision+1,state="ready",error="",updated=excluded.updated',
                      (key, route, json.dumps(item, ensure_ascii=False), time.time()))
    def next(self):
        with self.connect() as c:
            row = c.execute('SELECT * FROM jobs WHERE state="ready" ORDER BY CASE WHEN route LIKE "%/observe" THEN 0 ELSE 1 END,updated LIMIT 1').fetchone()
            return dict(row) if row else None
    def discard_rounds(self,rounds,before):
        # Preserve jobs submitted after the new match was observed. This keeps
        # a later deliberate reload distinct from queued obsolete requests.
        with self.connect() as c:
            for row in rounds:
                keys=['observe:'+row['owner']+':'+row['matchId']]+['review:%s:%s:%s'%(row['owner'],row['matchId'],seat) for seat in (1,2,3)]
                for key in keys:c.execute('DELETE FROM jobs WHERE key=? AND updated<=?',(key,before))
    def finish(self, job, response):
        with self.connect() as c:
            latest = c.execute('SELECT * FROM jobs WHERE key=?', (job['key'],)).fetchone()
            if not latest: return
            if latest['revision'] == job['revision']:
                c.execute('DELETE FROM jobs WHERE key=?', (job['key'],)); return
            if job['route'].endswith('/review'):
                sent = json.loads(job['body']); queued = json.loads(latest['body'])
                person = next((p for p in response.get('players', []) if p['person']['seat'] == sent['seat']), None)
                # Rebase only over our own acknowledged operation, never an unrelated web edit.
                if person and queued['version'] == sent['version']:
                    queued.update(version=person['version'], recordVersion=person.get('recordVersion'))
                    c.execute('UPDATE jobs SET body=? WHERE key=? AND revision=?', (json.dumps(queued, ensure_ascii=False), job['key'], latest['revision']))
    def block(self, job, error):
        with self.connect() as c: c.execute('UPDATE jobs SET state="blocked",error=? WHERE key=? AND revision=?', (error, job['key'], job['revision']))
    def get(self, key):
        with self.connect() as c:
            row = c.execute('SELECT * FROM jobs WHERE key=?', (key,)).fetchone()
            return dict(row) if row else None
    def summary(self):
        with self.connect() as c: return [dict(r) for r in c.execute('SELECT key,state,error FROM jobs ORDER BY updated')]


class Backend:
    def __init__(self, state_dir, url=None, expected_root=None):
        self.state = Path(state_dir)
        self.url = (url or os.environ.get('NIGHTREIGN_ASSISTANT_WEB') or 'http://127.0.0.1:8785').rstrip('/')
        parsed = urllib.parse.urlsplit(self.url)
        if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.path or parsed.username:
            raise ValueError('共享后台必须是本机HTTP地址')
        self.port = parsed.port or 80
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.expected_root = Path(expected_root or os.environ.get('NIGHTREIGN_MAIN_DATA') or REVIEWER / 'data').resolve()
        self.outbox = Outbox(self.state / 'outbox.sqlite')
        self.lock = threading.Lock(); self.started_at = 0
    def request(self, route, body=None, timeout=45):
        request = urllib.request.Request(self.url + route, data=json.dumps(body, ensure_ascii=False).encode('utf8') if body is not None else None,
                                         headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=timeout) as response: return json.load(response)
        except urllib.error.HTTPError as exc:
            try: message = json.loads(exc.read()).get('error', str(exc))
            except (ValueError, AttributeError): message = str(exc)
            raise APIError(message, exc.code) from exc
        except (OSError, ValueError) as exc: raise APIError('本地共享后台暂时不可用：' + str(exc)) from exc
    def ensure(self):
        with self.lock:
            try: info = self.request('/api/live-assistant/health', timeout=2)
            except APIError as exc:
                if exc.status: raise APIError('配装后台需要更新或服务地址不正确：' + str(exc), exc.status)
                # A busy application is not an absent application. Do not spawn
                # another backend on every timeout of a lock-taking endpoint.
                try: basic = self.request('/api/health', timeout=2)
                except APIError: basic = None
                if basic is not None:
                    raise APIError('共享后台仍在运行，暂时繁忙；本地队列保留并稍后重试') from exc
                # During migration the launcher owns shutdown. Do not leave an
                # elevated server holding files after the launcher releases its lock.
                package=os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE')
                if package and (Path(package)/'data/migration-close.json').exists():
                    raise APIError('正在导入数据，暂停重启后台') from exc
                if time.monotonic() - self.started_at > 10:
                    self.state.mkdir(parents=True, exist_ok=True)
                    with (self.state / 'backend-error.log').open('a', encoding='utf8') as log:
                        subprocess.Popen([sys.executable, str(REVIEWER / 'server.py'), '--port', str(self.port)],
                                         cwd=REVIEWER, stdout=subprocess.DEVNULL, stderr=log,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
                    self.started_at = time.monotonic()
                info = None
                for _ in range(30):
                    try: info = self.request('/api/live-assistant/health', timeout=1); break
                    except APIError: time.sleep(.2)
                if info is None: raise APIError('共享后台尚未启动，局内修改已在本机排队')
            if info.get('apiVersion') != 1 or Path(info.get('dataRoot', '')).resolve() != self.expected_root:
                raise APIError('后台数据库与当前助手不一致，未写入数据')
            return info
    def observe(self, item):
        owner = item['snapshot']['ownerSteamId']; mid = item['snapshot']['result']['record']['id']
        self.outbox.put('observe:' + owner + ':' + mid, '/api/live-assistant/observe', item)
    def review(self, item):
        key = 'review:%s:%s:%s' % (item['ownerSteamId'], item['matchId'], item['seat'])
        self.outbox.put(key, '/api/live-assistant/review', item)
    def round(self, owner, mid):
        return self.request('/api/live-assistant/round?' + urllib.parse.urlencode({'owner': owner, 'matchId': mid}))
