"""Durable in-game decisions and idempotent completed-match ingestion.

Pending observations never enter the statistical record set. Only the existing
save parser supplies final duration, outcome, weapons, relics and talismans.
"""
import copy
import hashlib
import json
import re
import struct
import threading
from pathlib import Path

from libraries import main, context, contexts, definitions
from player_library import steam_id
from save_importer import ALIASES

LOCK = threading.RLock()
API_VERSION = 1


class LiveConflict(ValueError): pass


def perfect_contributions(root):
    """Pending manually marked perfect records, before statistical archival."""
    with root.connect() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='assistant_reviews'").fetchone(): return []
        rows=[dict(r) for r in c.execute('SELECT r.owner,r.match_id,r.payload snapshot,v.seat,v.payload decision,v.version FROM assistant_rounds r JOIN assistant_reviews v ON r.owner=v.owner AND r.match_id=v.match_id WHERE r.state IN ("pending","awaiting_final","out_of_scope") AND v.version>0')]
    result=[]
    for row in rows:
        decision=json.loads(row['decision'])
        if decision.get('ceStatus')!='ce' or not decision.get('perfectCe'): continue
        if not set(decision.get('explicitFields',[])) & {'ceStatus','perfectCe'}: continue
        snapshot=json.loads(row['snapshot']);person=next((p for p in snapshot['result']['players'] if p['seat']==row['seat']),{})
        relics=person.get('relics',[])
        if len(relics)!=6: continue
        record={'id':row['match_id']+':'+str(row['seat']),'name':person['name'],'role':person['role'],'relics':relics}
        result.append(('live:'+row['owner']+':'+record['id'],record))
    return result


def ensure(root):
    with root.connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS assistant_rounds (owner TEXT NOT NULL,match_id TEXT NOT NULL,library TEXT NOT NULL,state TEXT NOT NULL,payload TEXT NOT NULL,source_path TEXT NOT NULL,source_sha TEXT NOT NULL DEFAULT "",error TEXT NOT NULL DEFAULT "",updated TEXT NOT NULL,PRIMARY KEY(owner,match_id))')
        c.execute('CREATE TABLE IF NOT EXISTS assistant_reviews (owner TEXT NOT NULL,match_id TEXT NOT NULL,seat INTEGER NOT NULL,payload TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 0,applied TEXT NOT NULL DEFAULT "{}",last_request TEXT NOT NULL DEFAULT "",updated TEXT NOT NULL,PRIMARY KEY(owner,match_id,seat))')


def _round(root, owner, mid):
    with root.connect() as c:
        row = c.execute('SELECT * FROM assistant_rounds WHERE owner=? AND match_id=?', (owner, mid)).fetchone()
    return dict(row) if row else None


def _drafts(root, owner, mid):
    with root.connect() as c:
        return {r['seat']: dict(r) for r in c.execute('SELECT * FROM assistant_reviews WHERE owner=? AND match_id=?', (owner, mid))}


def _locations(root, mid):
    return {seat: root for seat in (1, 2, 3) if mid + ':' + str(seat) in root.BYID}


def _ensure_library_location(root, saved):
    from libraries import definitions, add_library_matches
    if saved['library'] in {d['id'] for d in definitions(root)}:
        add_library_matches(root, saved['library'], {saved['match_id']})


def _default(person):
    return {'tags': list(person.get('systemStyles', [])), 'confirmedTags': [], 'ceStatus': 'unknown',
            'perfectCe': False, 'notes': '', 'accountNotes': None, 'steamId': '', 'explicitFields': [], 'bases': {}}


def _account_notes(root, row, draft):
    import player_library as book
    if draft.get('steamId'):
        book.select_store(root);rid=row['match_id']+':'+str(row['seat'])
        if rid in book.record_notes():book.merge_record_note(rid,draft['steamId'])
    if 'accountNotes' not in draft.get('explicitFields', []) or not draft.get('steamId'): return
    book.select_store(root); sid = draft['steamId']; value = draft['accountNotes']
    applied = json.loads(row['applied'])
    if applied.get('accountNotes') == {'steamId': sid, 'value': value}: return
    with book.locked():
        data = book._read(); book._prepare(data)
        old=data['accountPreferences'].get(sid,{}).get('notes',data['players'].get(sid,{}).get('notes',''))
        stored=value if applied.get('accountNotes',{}).get('steamId')==sid else ' '.join(dict.fromkeys((old+' '+value).split()))
        if len(stored)>4000:raise ValueError('合并后的玩家标注超过4000字')
        data['accountPreferences'].setdefault(sid, {})['notes'] = stored
        if sid in data['manualPlayers']: data['manualPlayers'][sid]['notes'] = stored
        book._materialize(data); book._write(data)
    applied['accountNotes'] = {'steamId': sid, 'value': value}
    with root.connect() as c: c.execute('UPDATE assistant_reviews SET applied=? WHERE owner=? AND match_id=? AND seat=?', (json.dumps(applied, ensure_ascii=False), row['owner'], row['match_id'], row['seat']))


def _group_values(value, group):
    keys = {'tags': ('tags', 'confirmedTags'), 'ce': ('ceStatus', 'perfectCe'), 'notes': ('notes',)}[group]
    return {k: value.get(k) for k in keys}


def round_state(root, owner, mid):
    saved = _round(root, owner, mid)
    if not saved: return {'round': None, 'players': []}
    snapshot = json.loads(saved['payload']); drafts = _drafts(root, owner, mid)
    located = _locations(root, mid)
    players = []
    for person in snapshot['result']['players']:
        row = drafts.get(person['seat']); draft = json.loads(row['payload']) if row else _default(person)
        module = located.get(person['seat']); final = None
        if module:
            rid = mid + ':' + str(person['seat']); final = module.view(module.BYID[rid], module.edit(rid), True)
            final['library'] = saved['library']
        if not final and person.get('equipment'):
            from ce_library_service import evaluate as evaluate_ce
            judgment=evaluate_ce(root,person['equipment'],tags=draft['tags'])
            person={**person,'illegalCe':judgment.get('visibleIllegalCe',False),'darkModifiedCe':judgment.get('darkModifiedCe',False),'suspectedCe':judgment.get('suspectedCe',False),'automaticPerfectCe':judgment['automaticPerfectCe'],'perfectCe':judgment['perfectCe'],'ceEvaluation':judgment,'ceReasons':judgment['reasons']}
        players.append({'person': person, 'draft': draft, 'version': row['version'] if row else 0,
                        'recordVersion': final['version'] if final else None,
                        'finalRecord': final, 'library': saved['library']})
    return {'round': {k: saved[k] for k in ('owner', 'match_id', 'library', 'state', 'error', 'updated')}, 'players': players}


def _check_snapshot(snapshot):
    if not isinstance(snapshot, dict): raise ValueError('缺少存档观察数据')
    owner = steam_id(snapshot.get('ownerSteamId', ''))
    result = snapshot.get('result', {}); record = result.get('record') or {}
    mid = record.get('id', '')
    if not isinstance(mid, str) or not re.fullmatch(r'\d{17,20}-\d{1,8}', mid): raise ValueError('对局编号无效')
    if result.get('scope') not in ('pending_expedition_snapshot', 'latest_saved_record'): raise ValueError('存档范围无效')
    players = result.get('players', [])
    if not 1 <= len(players) <= 3 or len({p.get('seat') for p in players}) != len(players): raise ValueError('队员位置无效')
    for p in players:
        if p.get('seat') not in (1, 2, 3) or p.get('rosterId') not in (1, 2, 3) or p.get('role') not in ALIASES: raise ValueError('队员角色或颜色无效')
        if p.get('identity') != ('本人' if p['seat'] == 1 else '队友'): raise ValueError('队员身份无效')
        if not isinstance(p.get('name'), str) or len(p['name']) > 120: raise ValueError('队员昵称无效')
    if not any(p['seat'] == 1 for p in players): raise ValueError('缺少本人记录')
    return owner, mid


def _apply_one(root, saved_round, row, module):
    """Three-way field-group merge; never replace another editor's decisions."""
    mid = saved_round['match_id']; rid = mid + ':' + str(row['seat']); record = module.BYID[rid]
    draft = json.loads(row['payload']); applied = json.loads(row['applied']); conflicts = []
    source = json.loads(saved_round['payload'])
    person = next(p for p in source['result']['players'] if p['seat'] == row['seat'])
    if any(record.get(k) != person.get({'rosterId': 'rosterId'}.get(k, k)) for k in ('name', 'role', 'rosterId')):
        return ['队员身份与最终战果不一致：' + rid]
    sid = draft.get('steamId', '')
    if person.get('identity') == '本人' and 'steamId' not in draft.get('explicitFields', []): sid = ''
    if sid:
        existing = record.get('steamId', '')
        if existing and existing != sid: conflicts.append('Steam链接与主窗口已有链接不同：' + rid)
        elif not existing:
            module.backup()
            with module.connect() as c:
                c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',
                          (rid, sid, 'https://steamcommunity.com/profiles/' + sid + '/', module.now()))
            module.load_additions()
    old = module.edit(rid); before = module.view(record, old, True)
    values = {'tags': before['tags'], 'confirmedTags': before['confirmedTags'],
              'ceStatus': before.get('manualCeStatus', before['ceStatus']), 'perfectCe': before.get('manualPerfectCe',before.get('perfectCe', False)), 'notes': before['notes']}
    explicit = set(draft.get('explicitFields', [])); groups = []
    if explicit & {'tags', 'confirmedTags'}: groups.append('tags')
    if explicit & {'ceStatus', 'perfectCe'}: groups.append('ce')
    if 'notes' in explicit: groups.append('notes')
    selected = []
    for group in groups:
        desired = _group_values(draft, group); current = _group_values(values, group)
        baseline = applied.get(group, {}).get('version', draft.get('bases', {}).get(group, 0))
        protected = before.get('tagsManuallyEdited') if group == 'tags' else before.get('ceManuallyEdited') if group == 'ce' else bool(before['notes'])
        if before['version'] > baseline and protected and current != desired:
            conflicts.append({'tags': '流派', 'ce': 'CE', 'notes': '备注'}[group] + '已在主窗口修改：' + rid); continue
        if group == 'ce' and not draft.get('perfectOnly') and before.get('ceLocked') and draft['ceStatus'] != 'ce':
            conflicts.append('自动非法/暗改CE不能改为非CE或未判断：' + rid); continue
        values.update(desired); selected.append(group)
    if selected:
        changed = any(_group_values(values, group) != _group_values({'tags': before['tags'], 'confirmedTags': before['confirmedTags'],
                      'ceStatus': before.get('manualCeStatus', before['ceStatus']), 'perfectCe': before.get('manualPerfectCe',before.get('perfectCe', False)), 'notes': before['notes']}, group) for group in selected)
        if changed:
            from loadout_sync import save_review
            item = {'id': rid, 'version': before['version'], **values, 'ce': values['ceStatus'] == 'ce',
                    'reviewed': bool(values['tags']) and set(values['tags']) <= set(values['confirmedTags']),
                    'ceExplicit': 'ce' in selected, 'syncTags': False,'perfectOnly':draft.get('perfectOnly') is True}
            result = save_review(module, item)
            from ce_library_service import sync_after_review
            sync_after_review(module, [rid], explicit_ce='ce' in selected)
            for peer in result.get('loadoutSync', {}).get('records', []):
                target = context(root, peer.get('library', 'current'))
                sync_after_review(target, [peer['id'].split('::')[-1]])
            current_version = result['version']
        else: current_version = before['version']
        for group in selected: applied[group] = {'version': current_version, 'values': _group_values(values, group)}
        with root.connect() as c:
            c.execute('UPDATE assistant_reviews SET applied=?,updated=? WHERE owner=? AND match_id=? AND seat=?',
                      (json.dumps(applied, ensure_ascii=False), root.now(), row['owner'], mid, row['seat']))
    return conflicts


def _apply_round(root, owner, mid):
    saved = _round(root, owner, mid); locations = _locations(root, mid)
    if not saved or not locations: return []
    conflicts = []
    for seat, row in _drafts(root, owner, mid).items():
        if seat in locations: conflicts.extend(_apply_one(root, saved, row, locations[seat]))
    from player_record_links import sync
    sync(root)
    return conflicts


def _completed_records(raw, wanted, scope=None):
    from legacy_parser import decrypt_entries
    from auto_save_parser import parse_backup
    meta, _ = decrypt_entries(raw)
    owner = str(struct.unpack_from('<Q', meta, 8)[0]); start = meta.find(b'RSCL'); all_ids = set()
    if start < 0: raise ValueError('没有战果摘要')
    for stride in (1728, 1872):
        for index in range(100):
            offset = start + 20 + index * stride
            if offset + 24 > len(meta): continue
            version, seq, ft = struct.unpack_from('<IIQ', meta, offset + 8)
            if version in (7, 8, 9) and 125911584000000000 <= ft < 157469184000000000:
                all_ids.add(str(ft) + '-' + str(seq))
    records, report = parse_backup(raw, skip_matches=all_ids - set(wanted),scope=scope)
    return owner, records, report


def _archive(root, owner, source_path, current_pending=None):
    from delivery_config import get_archive_config
    from import_scope import accepts
    scope=get_archive_config(root)['scope']
    with root.connect() as c:
        rounds = [dict(r) for r in c.execute('SELECT * FROM assistant_rounds WHERE owner=? AND state IN ("pending","awaiting_final","conflict","out_of_scope") ORDER BY updated DESC LIMIT 100', (owner,)) if r['match_id'] != current_pending]
    if not rounds: return []
    # Existing records can be reconciled even if their save has fallen out of the ring.
    reports = []; missing = []
    for row in rounds:
        locations = _locations(root, row['match_id'])
        expected=len(json.loads(row['payload'])['result'].get('players',[]))
        if len(locations) == expected:
            conflicts = _apply_round(root, owner, row['match_id'])
            _ensure_library_location(root, row)
            with root.connect() as c:
                c.execute('UPDATE assistant_rounds SET state=?,error=?,updated=? WHERE owner=? AND match_id=?',
                          ('conflict' if conflicts else 'archived', '\n'.join(conflicts), root.now(), owner, row['match_id']))
            reports.append({'matchId': row['match_id'], 'state': 'conflict' if conflicts else 'archived', 'addedPeople': 0})
        else: missing.append(row)
    if not missing: return reports
    from recent_sync import validate_path, read_snapshot
    path = validate_path(source_path); raw = read_snapshot(path)
    actual_owner, parsed, parsed_report = _completed_records(raw, {r['match_id'] for r in missing},scope=scope)
    if actual_owner != owner: raise ValueError('自动录入存档账号与局内记录不符')
    for saved in missing:
        mid = saved['match_id']; target = context(root, saved['library'])
        observed = json.loads(saved['payload'])['result']
        record_meta = observed.get('record') or {}
        if not accepts(record_meta,scope,count=len(observed.get('players', []))):
            with root.connect() as c: c.execute('UPDATE assistant_rounds SET state="out_of_scope",error=?,updated=? WHERE owner=? AND match_id=?', ('不符合当前自动录入模式／人数设置；局内修改仍保留', root.now(), owner, mid))
            reports.append({'matchId': mid, 'state': 'out_of_scope'}); continue
        # Never resurrect a match/person deliberately excluded from any active library.
        global_ids = set(root.BYID)
        with root.connect() as c:
            excluded = bool(
                c.execute('SELECT 1 FROM excluded_matches WHERE match_id=?', (mid,)).fetchone()
                or c.execute('SELECT 1 FROM excluded_records WHERE id IN (?,?,?)', tuple(mid + ':' + str(i) for i in (1, 2, 3))).fetchone()
            )
        if excluded:
            with root.connect() as c: c.execute('UPDATE assistant_rounds SET state="excluded",error=?,updated=? WHERE owner=? AND match_id=?', ('主窗口中已排除，未重新导入', root.now(), owner, mid))
            reports.append({'matchId': mid, 'state': 'excluded'}); continue
        people = [r for r in parsed if r['matchId'] == mid]
        if len(people) != len(observed.get('players', [])):
            with root.connect() as c: c.execute('UPDATE assistant_rounds SET state="awaiting_final",error=?,updated=? WHERE owner=? AND match_id=?', ('等待本场所有在场玩家的完整最终战果', root.now(), owner, mid))
            reports.append({'matchId': mid, 'state': 'awaiting_final'}); continue
        with target.LOCK:
            imported = target.import_save(raw, path.name, selected_matches=[mid], parsed=(people, parsed_report), scope=scope, retain_source=False, skip_record_ids=global_ids, record_history=False)
        try:
            from import_steam_sync import record_raw_lookups
            record_raw_lookups(root, raw, [mid])
        except Exception:
            pass
        conflicts = _apply_round(root, owner, mid)
        _ensure_library_location(root, saved)
        with root.connect() as c: c.execute('UPDATE assistant_rounds SET state=?,source_sha=?,error=?,updated=? WHERE owner=? AND match_id=?', ('conflict' if conflicts else 'archived', hashlib.sha256(raw).hexdigest(), '\n'.join(conflicts), root.now(), owner, mid))
        reports.append({'matchId': mid, 'state': 'conflict' if conflicts else 'archived', 'addedPeople': imported['addedPeople']})
    return reports


def _discard_superseded(root,owner,mid,source_path,auto_archive):
    """A new active match supersedes incomplete drafts, never completed records.

    Current-file archival runs first. Also check an older, separately selected
    file before discarding its draft; a switched path may still hold its final.
    """
    with root.connect() as c:
        candidates=[dict(row) for row in c.execute('SELECT * FROM assistant_rounds WHERE state IN ("pending","awaiting_final")') if (row['owner'],row['match_id'])!=(owner,mid)]
    if not candidates:return []
    from recent_sync import read_snapshot,validate_path
    wanted={old['match_id'] for old in candidates};cache={};discarded=[]
    def finals_at(path):
        key=str(Path(path).resolve())
        if key not in cache:
            try:
                raw=read_snapshot(validate_path(path))
                actual_owner,records,_=_completed_records(raw,wanted,scope={'modes':['normal','deep'],'playerCounts':[1,2,3]})
                counts={}
                for record in records:counts[record['matchId']]=counts.get(record['matchId'],0)+1
                cache[key]=(actual_owner,counts)
            except (OSError,ValueError):cache[key]=None
        return cache[key]
    for old in candidates:
        expected=len(json.loads(old['payload'])['result'].get('players',[]))
        if expected and len(_locations(root,old['match_id']))==expected:continue
        paths=[source_path]
        if old['source_path'] and Path(old['source_path']).is_file() and Path(old['source_path']).resolve()!=Path(source_path).resolve():paths.append(old['source_path'])
        uncertain=False;found=None
        for path in paths:
            final=finals_at(path)
            if final is None:uncertain=True;continue
            if final[0]==old['owner'] and final[1].get(old['match_id'])==expected:found=path;break
        if found:
            if auto_archive:_archive(root,old['owner'],found,current_pending=mid if old['owner']==owner else None)
            continue
        # A sharing violation or unreadable separate save must not destroy drafts.
        if uncertain:continue
        with root.connect() as c:
            c.execute('DELETE FROM assistant_reviews WHERE owner=? AND match_id=?',(old['owner'],old['match_id']))
            c.execute('DELETE FROM assistant_rounds WHERE owner=? AND match_id=? AND state IN ("pending","awaiting_final")',(old['owner'],old['match_id']))
        import player_library as book
        book.select_store(root);kept_seats=set(_locations(root,old['match_id']))
        book.discard_record_notes([old['match_id']+':'+str(seat) for seat in (1,2,3) if seat not in kept_seats])
        discarded.append({'owner':old['owner'],'matchId':old['match_id']})
    return discarded


def observe(root, item):
    snapshot = item.get('snapshot'); owner, mid = _check_snapshot(snapshot)
    from recent_sync import get_config
    old = _round(root, owner, mid)
    library = old['library'] if old else item.get('targetLibrary') or get_config(root)['targetLibrary']
    context(root, library)
    path = item.get('savePath', '')
    if not isinstance(path, str) or not path: raise ValueError('缺少自动录入存档路径')
    pending = snapshot['result']['scope'] == 'pending_expedition_snapshot'
    mapping = item.get('mapping'); linked = {}
    if mapping:
        if mapping.get('recordId') != mid or mapping.get('ownerSteamId') != owner: raise ValueError('Steam对应不属于当前存档对局')
        rows = mapping.get('rows', [])
        if len(rows) != len(snapshot['result']['players']) or len({steam_id(r['steamId']) for r in rows}) != len(rows): raise ValueError('Steam对应不完整或重复')
        for person in snapshot['result']['players']:
            row = next((r for r in rows if r.get('seat') == person['seat']), None)
            if not row or row.get('rosterId') != person['rosterId'] or row.get('name') != person['name'] or row.get('role') != person['role']: raise ValueError('Steam对应的队员身份不符')
            linked[person['seat']] = steam_id(row['steamId'])
        if linked.get(1) != owner: raise ValueError('本人Steam账号不符')
    stamp = root.now(); source_sha = snapshot.get('snapshot', {}).get('sha256', '')
    stored_snapshot = snapshot
    if old:
        previous_snapshot = json.loads(old['payload'])
        if previous_snapshot['result'].get('scope') == 'latest_saved_record' and pending:
            stored_snapshot = previous_snapshot
    with root.connect() as c:
        state = old['state'] if old else 'pending' if pending else 'awaiting_final'
        c.execute('INSERT INTO assistant_rounds VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,match_id) DO UPDATE SET payload=excluded.payload,source_path=excluded.source_path,source_sha=excluded.source_sha,updated=excluded.updated',
                  (owner, mid, library, state, json.dumps(stored_snapshot, ensure_ascii=False), path, source_sha, '', stamp))
        for person in snapshot['result']['players']:
            row = c.execute('SELECT * FROM assistant_reviews WHERE owner=? AND match_id=? AND seat=?', (owner, mid, person['seat'])).fetchone()
            draft = json.loads(row['payload']) if row else _default(person)
            if not set(draft.get('explicitFields', [])) & {'tags', 'confirmedTags'}:
                draft['tags'] = list(person.get('systemStyles', []))
            if person['seat'] in linked and person.get('identity') == '队友': draft['steamId'] = linked[person['seat']]
            elif person.get('identity') == '本人' and 'steamId' not in draft.get('explicitFields', []): draft['steamId'] = ''
            c.execute('INSERT INTO assistant_reviews (owner,match_id,seat,payload,updated) VALUES (?,?,?,?,?) ON CONFLICT(owner,match_id,seat) DO UPDATE SET payload=excluded.payload', (owner, mid, person['seat'], json.dumps(draft, ensure_ascii=False), stamp))
    for row in _drafts(root, owner, mid).values(): _account_notes(root, row, json.loads(row['payload']))
    from ce_library_service import sync_live
    sync_live(root)
    archived = _archive(root, owner, path, current_pending=mid if pending else None) if item.get('autoArchive', True) else []
    discarded=_discard_superseded(root,owner,mid,path,item.get('autoArchive',True)) if pending else []
    # Late Steam links/reviews still apply to an already archived record.
    latest = _round(root, owner, mid)
    if latest['state'] in ('archived', 'conflict'):
        conflicts = _apply_round(root, owner, mid)
        with root.connect() as c: c.execute('UPDATE assistant_rounds SET state=?,error=? WHERE owner=? AND match_id=?', ('conflict' if conflicts else 'archived', '\n'.join(conflicts), owner, mid))
        sync_live(root)
    return {**round_state(root, owner, mid), 'archiveReports': archived,'discardedRounds':discarded}


def save_review(root, item):
    owner = steam_id(item.get('ownerSteamId', '')); mid = item.get('matchId'); seat = item.get('seat')
    saved = _round(root, owner, mid)
    if not saved or seat not in (1, 2, 3): raise ValueError('局内审核对象不存在')
    person = next((p for p in json.loads(saved['payload'])['result']['players'] if p['seat'] == seat), None)
    if not person: raise ValueError('该位置没有队员')
    current = _drafts(root, owner, mid)[seat]; request = item.get('requestId', '')
    if not isinstance(request, str) or not re.fullmatch('[a-f0-9]{32}', request): raise ValueError('缺少审核操作编号')
    if current['last_request'] == request: return round_state(root, owner, mid)
    if type(item.get('version')) is not int or item['version'] != current['version']: raise LiveConflict('审核已在其他窗口更新，请重新打开后修改')
    patch = item.get('patch')
    allowed = {'tags', 'confirmedTags', 'ceStatus', 'perfectCe', 'notes', 'accountNotes'}
    if not isinstance(patch, dict) or not patch or set(patch) - allowed: raise ValueError('审核字段无效')
    draft = json.loads(current['payload']); updated = {**draft, **patch}
    if 'accountNotes' in patch and (not isinstance(patch['accountNotes'], str) or len(patch['accountNotes']) > 4000): raise ValueError('玩家标注最多4000字')
    rid = mid + ':' + str(seat)
    record = {'id': rid, 'alias': ALIASES[person['role']], 'identity': person['identity'], 'illegalCe': person.get('illegalCe', False)}
    values = root.validate({'id': rid, **updated, 'ce': updated['ceStatus'] == 'ce', 'reviewed': False}, records={rid: record})
    updated.update(tags=values[0], notes=values[2], confirmedTags=values[4], ceStatus=values[5])
    if not item.get('perfectOnly') and (person.get('illegalCe') or person.get('darkModifiedCe')) and set(patch) & {'ceStatus', 'perfectCe'} and updated['ceStatus'] != 'ce':
        raise ValueError('自动非法/暗改CE不能改为非CE或未判断')
    located = _locations(root, mid); module = located.get(seat)
    version = 0
    if module:
        version = (module.edit(rid) or {}).get('version', 0)
        expected = item.get('recordVersion')
        if expected is not None and expected != version: raise LiveConflict('这条战果已在主窗口修改，请重新打开后确认')
        if expected is None and version > max([v.get('version', 0) for v in json.loads(current['applied']).values()] or [0]):
            raise LiveConflict('战果已自动录入并在主窗口修改，请重新打开后确认')
    if item.get('perfectOnly') is True:updated['perfectOnly']=True
    updated['explicitFields'] = sorted(set(draft['explicitFields']) | set(patch))
    bases = dict(draft.get('bases', {}))
    for group, keys in [('tags', {'tags', 'confirmedTags'}), ('ce', {'ceStatus', 'perfectCe'}), ('notes', {'notes'})]:
        if set(patch) & keys: bases[group] = version
    updated['bases'] = bases
    applied = json.loads(current['applied'])
    if 'accountNotes' in patch: applied.pop('accountNotes', None)
    for group, keys in [('tags', {'tags', 'confirmedTags'}), ('ce', {'ceStatus', 'perfectCe'}), ('notes', {'notes'})]:
        if set(patch) & keys: applied.pop(group, None)
    root.backup()
    with root.connect() as c:
        c.execute('UPDATE assistant_reviews SET payload=?,version=version+1,applied=?,last_request=?,updated=? WHERE owner=? AND match_id=? AND seat=?',
                  (json.dumps(updated, ensure_ascii=False), json.dumps(applied), request, root.now(), owner, mid, seat))
    row = _drafts(root, owner, mid)[seat]; _account_notes(root, row, updated)
    from ce_library_service import sync_live
    sync_live(root)
    if module:
        conflicts = _apply_round(root, owner, mid)
        _ensure_library_location(root, saved)
        with root.connect() as c: c.execute('UPDATE assistant_rounds SET state=?,error=?,updated=? WHERE owner=? AND match_id=?', ('conflict' if conflicts else 'archived', '\n'.join(conflicts), root.now(), owner, mid))
    return round_state(root, owner, mid)


def get(module, route, query):
    root = main(module)
    with LOCK, root.LOCK:
        ensure(root)
        if route in ('/api/live-assistant/web-bootstrap','/api/live-assistant/web-record','/api/live-assistant/web-revision','/api/live-assistant/connected-bootstrap'):
            from live_web import get as web_get
            return web_get(root,route,query)
        if route == '/api/live-assistant/health':
            from recent_sync import get_config
            from delivery_config import get_archive_config
            config={**get_config(root),**get_archive_config(root)}
            return {'application': root.APP, 'apiVersion': API_VERSION, 'dataRoot': str(root.DB.parent.resolve()),
                    'config': config, 'libraries': definitions(root)}
        if route == '/api/live-assistant/round': return round_state(root, steam_id(query.get('owner', [''])[0]), query.get('matchId', [''])[0])
        raise ValueError('接口不存在')


def save_record_steam(root, item):
    """Set or clear the Steam profile link on a pending or already archived live record."""
    owner = steam_id(item.get('ownerSteamId', ''))
    mid = item.get('matchId', '')
    rid = item.get('id', '')
    if not isinstance(rid, str) or not mid or mid + ':' not in rid:
        raise ValueError('局内记录编号无效')
    try: seat = int(rid.rsplit(':', 1)[1])
    except (TypeError, ValueError): raise ValueError('局内记录编号无效')
    if seat not in (1, 2, 3): raise ValueError('局内记录位置无效')
    saved = _round(root, owner, mid)
    if not saved: raise ValueError('局内记录不存在')
    person = next((p for p in json.loads(saved['payload'])['result']['players'] if p['seat'] == seat), None)
    if not person: raise ValueError('该位置没有队员')
    value = item.get('value', '')
    if not isinstance(value, str): raise ValueError('Steam链接格式不正确')

    import player_library as book
    from player_record_links import sync
    book.select_store(root)
    resolved = book.resolve(value) if value.strip() else None
    new_sid = resolved['steamId'] if resolved else ''
    new_name = str(resolved.get('name', '') if resolved else '').strip()
    if new_sid and not new_name:
        try:
            from steam_profiles import fetch
            new_name = fetch(new_sid, timeout=3)
        except Exception:
            new_name = ''
    if new_sid and new_name:
        try:
            from steam_profiles import remember
            remember(root, new_sid, new_name)
        except Exception:
            pass
    current = _drafts(root, owner, mid).get(seat)
    draft = json.loads(current['payload']) if current else _default(person)
    old_sid = draft.get('steamId', '')
    draft['steamId'] = new_sid
    draft['explicitFields'] = sorted(set(draft.get('explicitFields', [])) | {'steamId'})
    root.backup()
    with root.connect() as c:
        if current:
            c.execute('UPDATE assistant_reviews SET payload=?,version=version+1,updated=? WHERE owner=? AND match_id=? AND seat=?',
                      (json.dumps(draft, ensure_ascii=False), root.now(), owner, mid, seat))
        else:
            c.execute('INSERT INTO assistant_reviews VALUES (?,?,?,?,0,"{}","",?)',
                      (owner, mid, seat, json.dumps(draft, ensure_ascii=False), root.now()))
    if old_sid and old_sid != new_sid:
        book.merge_account_notes(old_sid, new_sid)
        book.merge_record_note(mid + ':' + str(seat), new_sid)

    located = _locations(root, mid)
    module = located.get(seat)
    if module:
        with module.LOCK:
            module.backup()
            with module.connect() as c:
                c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',
                          (mid + ':' + str(seat), new_sid, 'https://steamcommunity.com/profiles/' + new_sid + '/' if new_sid else '', module.now()))
            module.load_additions()
        sync(root)
    from live_web import view
    return {'record': view(root, owner, mid, seat), 'playerLibrary': {}}


def post(module, route, item):
    root = main(module)
    with LOCK, root.LOCK:
        ensure(root)
        if route == '/api/live-assistant/web-review':
            from live_web import save
            return save(root,item)
        if route == '/api/live-assistant/record-steam': return save_record_steam(root, item)
        if route == '/api/live-assistant/observe': return observe(root, item)
        if route == '/api/live-assistant/review': return save_review(root, item)
        raise ValueError('接口不存在')
