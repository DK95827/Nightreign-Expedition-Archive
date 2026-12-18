"""Parse explicit game/roster/user mappings; never infer them from log order."""
import base64
import collections
import json
import re
import zlib

BASE=76561197960265728
MAX_BODY=16*1024*1024


def steam_id(value):
    if not isinstance(value,(str,int)) or isinstance(value,bool):return None
    if isinstance(value,int):return str(value) if BASE<value<BASE+2**32 else None
    text=str(value).strip()
    if re.fullmatch(r'\d{17}',text):number=int(text)
    elif re.fullmatch(r'(?:0x)?[0-9a-fA-F]{1,16}',text):number=int(text,16)
    elif (match:=re.fullmatch(r'\[U:1:(\d+)\]',text)):number=BASE+int(match[1])
    else:return None
    return str(number) if BASE<number<BASE+2**32 else None


def result_objects(value,depth=0):
    if depth>20:return
    if isinstance(value,dict):
        if 'multi_game_id' in value and isinstance(value.get('player_info_list'),list):yield value
        for child in value.values():yield from result_objects(child,depth+1)
    elif isinstance(value,list):
        for child in value:yield from result_objects(child,depth+1)


def decoded_objects(body):
    if len(body)>MAX_BODY:raise ValueError('响应正文超出16MB限制')
    if body.startswith(b'\x1f\x8b'):
        decoder=zlib.decompressobj(31);body=decoder.decompress(body,MAX_BODY+1)
        if len(body)>MAX_BODY or not decoder.eof:raise ValueError('压缩响应过大或不完整')
    try:text=body.decode('utf-8-sig')
    except UnicodeDecodeError:return
    decoder=json.JSONDecoder();position=0;attempts=0
    while position<len(text) and attempts<1000:
        starts=[p for p in (text.find('{',position),text.find('[',position)) if p>=0]
        if not starts:return
        start=min(starts);attempts+=1
        try:value,length=decoder.raw_decode(text[start:])
        except json.JSONDecodeError:position=start+1;continue
        yield from result_objects(value);position=start+length


def parse_parts(parts):
    grouped=collections.defaultdict(bytearray)
    for part in parts:
        key=str(part['requestId']);data=base64.b64decode(part['dataBase64'],validate=True)
        if len(data)!=int(part['length']):raise ValueError('响应片段长度不符')
        if len(grouped[key])+len(data)>MAX_BODY:raise ValueError('单一请求片段过大')
        grouped[key].extend(data)
    found=[]
    for request,body in grouped.items():
        for obj in decoded_objects(bytes(body)):found.append({'requestId':request,'result':obj})
    return found


def map_result(result,manifest,account,known=None):
    key=result.get('multi_game_id')
    if isinstance(key,bool) or not isinstance(key,(str,int)) or not re.fullmatch(r'\d+',str(key)):
        return {'status':'rejected','reason':'对局查询编号格式不符'}
    candidates=manifest.get(str(int(key)),[])
    partial_ids=[]
    if len(candidates)>1:
        max_players=max(len(m['players']) for m in candidates)
        complete=[m for m in candidates if len(m['players'])==max_players]
        if len(complete)==1:
            full=complete[0];roster={p['color']:p for p in full['players']}
            def compatible_partial(other):
                people=other['players']
                return (0<len(people)<max_players and len({p['color'] for p in people})==len(people)
                    and any(p['seat']==1 for p in people)
                    and all(other.get(k)==full.get(k) for k in ('mode','depth','bossId','everdark'))
                    and all(p['color'] in roster and all(p.get(k)==roster[p['color']].get(k)
                        for k in ('seat','name','role')) for p in people))
            partial=[m for m in candidates if m is not full]
            if all(compatible_partial(m) for m in partial):
                candidates=[full];partial_ids=[m['matchId'] for m in partial]
    if len(candidates)!=1:return {'status':'rejected','reason':'查询编号未唯一对应当前存档','lookupKey':str(key)}
    match=candidates[0];report={'lookupKey':str(key),'matchId':match['matchId'],'fingerprint':match['fingerprint'],'rows':[]}
    if partial_ids:report['compatiblePartialMatchIds']=partial_ids
    def reject(reason):return {**report,'status':'rejected','reason':reason}
    players=result.get('player_info_list')
    if not isinstance(players,list) or len(players)<len(match['players']):return reject('玩家数量与存档不符')
    # Saved roster number/color is NOT the same as UI slot: our own UI slot 1
    # can have roster number 2 or 3. Join explicit player_no to this roster ID.
    roster={p['color']:p for p in match['players']}
    if len(roster)!=len(match['players']):return reject('存档队员编号不唯一')
    seen=set();seen_all=set();known=known or {};known_count=0
    for player in players:
        if not isinstance(player,dict):return reject('玩家字段格式不符')
        number=player.get('player_no')
        if isinstance(number,bool) or not isinstance(number,int) or number in seen_all:
            return reject('服务器队员编号与存档不符或重复')
        seen_all.add(number)
        if number not in roster:
            continue
        seen.add(number);saved=roster[number];sid=steam_id(player.get('user_id'))
        if sid is None:
            report.setdefault('unknownUserIdFormats',[]).append({'playerNo':number,'userId':str(player.get('user_id'))})
            return reject('账号字段格式尚未核实，不猜测解码')
        expected=known.get((match['fingerprint'],saved['seat']),set())
        if expected and expected!={sid}:return reject('与已采集的真实Steam账号冲突')
        if expected:known_count+=1
        report['rows'].append({'seat':saved['seat'],'rosterId':number,'name':saved['name'],'role':saved['role'],
            'steamId':sid,'url':f'https://steamcommunity.com/profiles/{sid}/'})
    if len(seen)!=len(roster):return reject('服务器队员编号与存档不符或重复')
    own=[p for p in report['rows'] if p['seat']==1]
    if len(own)!=1 or own[0]['steamId']!=str(account):return reject('本人账号校验失败，可能编号含义不同')
    if len({p['steamId'] for p in report['rows']})!=len(report['rows']):return reject('多人账号重复')
    report['rows'].sort(key=lambda p:p['seat'])
    return {**report,'status':'consistent','knownAccountChecks':known_count,'writtenToWebsite':False}


def reject_conflicting_responses(mappings):
    signatures=collections.defaultdict(set)
    for row in mappings:
        if row['status']=='consistent':
            signatures[row['fingerprint']].add(tuple((p['seat'],p['steamId']) for p in row['rows']))
    for row in mappings:
        if len(signatures.get(row.get('fingerprint'),set()))>1:
            row.update(status='rejected',reason='同一对局出现不同队员账号，需核实响应')
    return mappings
