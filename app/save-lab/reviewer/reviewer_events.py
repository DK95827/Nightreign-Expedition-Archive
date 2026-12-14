"""Single local reviewer window routing and incremental archived round updates."""
import collections
import threading
import time
import uuid

condition = threading.Condition()
pending = {}
receipts = set()
changes = collections.deque(maxlen=128)
revision = time.time_ns() // 1000000


def notify(result):
    global revision
    row = result.get('round') or {}
    ids = {r.get('matchId') for r in result.get('archiveReports', [])}
    if row.get('state') in ('archived', 'conflict'):
        ids.add(row.get('match_id'))
    with condition:
        for mid in ids:
            if mid:
                revision += 1
                changes.append((revision, mid))
        if ids:
            condition.notify_all()


def wait(query):
    name = query['page'][0][:64]
    cursor = int(query.get('since', ['0'])[0])
    end = time.monotonic()+16
    with condition:
        ack = query.get('ack',[''])[0]
        if ack in receipts:
            receipts.discard(ack)
            condition.notify_all()
            return {'ok':True}
        if ack:return {'ok':False}
        client = dict(visible=query.get('visible') == ['1'], command=None,
                      focused=int(query.get('focus',['0'])[0]))
        pending[name] = client
        condition.notify_all()
        try:
            while pending.get(name) is client and cursor == revision and not client['command'] and time.monotonic()<end:
                condition.wait(max(0,end-time.monotonic()))
            reset = cursor and cursor!=revision and (not changes or cursor<changes[0][0]-1 or cursor>revision)
            return dict(command=client['command'], revision=revision, reset=bool(reset),
                        matches=list({mid for rev, mid in changes if cursor and rev>cursor}))
        finally:
            if pending.get(name) is client:
                pending.pop(name)


def navigate(path):
    if not isinstance(path,str) or not path.startswith(('/?', '/#')) or len(path)>4096:
        raise ValueError('页面地址无效')
    with condition:
        condition.wait_for(lambda: bool(pending), timeout=.18)
        if not pending:
            return {'sent':False}
        client=max(pending.values(),key=lambda x:(x['visible'],x['focused']))
        key=uuid.uuid4().hex
        receipts.add(key)
        client['command']={'path':path,'key':key}
        condition.notify_all()
        delivered=condition.wait_for(lambda:key not in receipts,timeout=1.2)
        receipts.discard(key)
        return {'sent':delivered}


def delta(root,query):
    from libraries import selected,context
    mids=set(query.get('match',[])[:128])
    result=[]
    for library in selected(root,query):
        instance=context(root,library)
        with instance.LOCK:
            rows=[r for r in instance.DATA if r['matchId'] in mids]
            if rows:
                result.extend(instance.queue_rows(rows))
    return {'records':result}
