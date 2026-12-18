"""Small, input-free history/account model. No OCR, screenshots or controllers."""
import hashlib
import json
from pathlib import Path
import struct
import time
import urllib.parse
import urllib.request
from source_catalogue import parse, metadata, owner
from result_response_parser import map_result, reject_conflicting_responses


def atomic(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    # The web page and the listener read this file while the listeners write
    # it. On Windows a reader can briefly hold the destination open; retry.
    for attempt in range(10):
        try:
            temp.replace(path);return
        except PermissionError:
            if attempt==9:raise
            time.sleep(.02*(attempt+1))


def read(path, default):
    for attempt in range(3):
        try:return json.loads(Path(path).read_text('utf8'))
        except (OSError,ValueError):
            if attempt<2:time.sleep(.005)
    return default


def website_url(value):
    url=urllib.parse.urlsplit(value)
    if url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost') or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
        raise ValueError('主窗口地址必须是本机 http://127.0.0.1:端口')
    return value.rstrip('/')


def api(base,path,body=None):
    data=json.dumps(body,ensure_ascii=False).encode('utf8') if body is not None else None
    req=urllib.request.Request(website_url(base)+path,data=data,headers={'Content-Type':'application/json'})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=60) as response:return json.load(response)
    except urllib.error.HTTPError as exc:
        try:message=json.loads(exc.read()).get('error',str(exc))
        except ValueError:message=str(exc)
        raise ValueError(message) from exc


def load_save(path):
    path=Path(path);before=path.stat();raw=path.read_bytes();after=path.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('存档仍在写入，请稍后重新选择')
    account=owner(raw)
    if not account:raise ValueError('未识别到存档所属账号')
    matches=parse(raw);meta=metadata(raw);start=meta.find(b'RSCL');manifest={}
    for match in matches:
        lookup=str(struct.unpack_from('<Q',meta,start+20+match['slot']*match['stride']+0x28)[0])
        manifest.setdefault(lookup,[]).append(match)
    return {'owner':account,'manifest':manifest,'path':str(path.resolve()),'sha':hashlib.sha256(raw).hexdigest()}


def matches(manifest):
    return {m['matchId']:m for group in manifest.values() for m in group}


def known_accounts(manifest,records):
    result={};by_id={}
    for record in records:
        if record.get('steamId'):by_id.setdefault(record['id'].split('::')[-1],set()).add(str(record['steamId']))
    for match in matches(manifest).values():
        for player in match['players']:
            ids=by_id.get(match['matchId']+':'+str(player['seat']))
            if ids:result[(match['fingerprint'],player['seat'])]=ids
    return result


def pending(snapshot,records,captures):
    by_id={}
    for record in records:
        if record.get('identity')!='本人':by_id.setdefault(record['id'].split('::')[-1],[]).append(record)
    result=[]
    for match in matches(snapshot['manifest']).values():
        # 单人局没有队友，不产生 SteamID 查询或写入。
        if len(match['players'])<2:continue
        missing=[];boss=''
        for player in match['players']:
            if player['seat']==1:continue
            rid=match['matchId']+':'+str(player['seat']);capture=captures.get(snapshot['owner']+'|'+rid,{})
            if (capture.get('name'),capture.get('role'))!=(player['name'],player['role']):capture={}
            for record in by_id.get(rid,[]):
                if (record.get('name'),record.get('role'))!=(player['name'],player['role']):continue
                boss=record.get('boss','')
                if record.get('steamId'):continue
                missing.append({'id':record['id'],'name':player['name'],'role':player['role'],'color':player['color'],
                                'steamId':capture.get('steamId') if not capture.get('conflict') else None})
        if missing:result.append({'matchId':match['matchId'],'mode':match['mode'],'date':match['date'],'depth':match['depth'],'boss':boss,'missing':missing})
    return sorted(result,key=lambda row:row['date'],reverse=True)


def calibrated(proof,exe_sha,account):
    if not proof or proof.get('exeSha')!=exe_sha:return False
    try:
        saved=proof['match']
        # A shipped, anonymized protocol fixture verifies roster semantics for
        # this executable version. Real responses still match snapshot.owner.
        reference_owner=proof.get('ownerSteamId') if proof.get('kind')=='protocol-reference' else account
        if not reference_owner:return False
        mapping=map_result(proof['result'],{str(proof['result']['multi_game_id']):[saved]},reference_owner)
        return mapping['status']=='consistent' and next(p['color'] for p in saved['players'] if p['seat']==1)!=1
    except (KeyError,StopIteration,ValueError,TypeError):return False


def process(results,snapshot,records,captures,is_calibrated):
    known=known_accounts(snapshot['manifest'],records)
    mappings=reject_conflicting_responses([map_result(result,snapshot['manifest'],snapshot['owner'],known) for result in results])
    proof=None
    if not is_calibrated:
        for raw,mapping in zip(results,mappings):
            if mapping['status']!='consistent' or mapping.get('knownAccountChecks',0)<2:continue
            saved=next(m for m in snapshot['manifest'][str(raw['multi_game_id'])] if m['fingerprint']==mapping['fingerprint'])
            if next(p['color'] for p in saved['players'] if p['seat']==1)==1:continue
            is_calibrated=True;proof={'result':raw,'match':saved};break
    added=0;errors=[];issues={};unmatched=0
    for mapping in mappings:
        if mapping['status']!='consistent':
            if mapping['status']=='ignored':continue
            reason=mapping.get('reason','未对应')
            if mapping.get('matchId'):issues[mapping['matchId']]=reason
            else:
                candidates=snapshot['manifest'].get(mapping.get('lookupKey'),[])
                if candidates:
                    reason='同一查询编号对应多条战果，无法唯一匹配'
                    for match in candidates:issues[match['matchId']]=reason
                else:
                    unmatched+=1
                    if 'lookupKey' in mapping:reason='当前存档中没有该查询编号'
            errors.append(reason)
            continue
        if not is_calibrated:
            issues[mapping['matchId']]='当前游戏版本的队员对应关系尚未验证'
            continue
        keys=[(snapshot['owner']+'|'+mapping['matchId']+':'+str(p['seat']),p) for p in mapping['rows'] if p['seat']!=1]
        if any(key in captures and captures[key].get('steamId')!=p['steamId'] for key,p in keys):
            errors.append('同一局出现不同账号，已停止自动使用该局对应')
            issues[mapping['matchId']]=errors[-1]
            for key,p in keys:
                if key in captures:captures[key]['conflict']=True
            continue
        for key,player in keys:
            if key not in captures:
                captures[key]={'steamId':player['steamId'],'name':player['name'],'role':player['role'],'matchId':mapping['matchId']};added+=1
    return {'added':added,'calibrated':is_calibrated,'proof':proof,'errors':errors[-5:],'matchIssues':issues,'unmatchedResponses':unmatched,'responses':len(results)}
