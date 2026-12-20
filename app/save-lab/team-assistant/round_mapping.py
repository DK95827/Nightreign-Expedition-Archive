"""Bind live accounts only from checked game slot messages and a unique roster."""
from datetime import datetime
import copy
import json
import time
from pathlib import Path


def valid_id(value):
    try: return 76561197960265728 < int(value) < 76561197960265728 + 2**32
    except (TypeError, ValueError): return False


SLOT_SOURCE = 'network_player_slot'
NICKNAME_SOURCE = 'network_player_nickname'
DUO_SOURCE = 'duo_unique_peer'
OUTCOME_LABELS = {'slot': '直接编号', 'nickname': '昵称对应', 'duo': '双人唯一队友', 'manual': '人工确认', 'unconfirmed': '未确认'}


def usable_nickname(value):
    if not isinstance(value, str):
        return False
    if not value.strip() or value.strip() == '某人':
        return False
    if '\ufffd' in value:
        return False
    return not any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def number_mapping(hits, owner, members, anchor=None):
    """Validate one opening's direct number evidence.

    ``anchor`` is only used for the saved self colour; omitted for provisional
    display before the current save exists. The result keeps the partial map so
    the caller can detect conflicts even when it is not complete yet.
    """
    accounts = {}
    by_number = {}
    own_seen = False
    invalid = owner not in members

    def put(sid, number):
        nonlocal invalid
        if (sid in accounts and accounts[sid] != number) or (
                number in by_number and by_number[number] != sid):
            invalid = True
            return False
        accounts[sid] = number
        by_number[number] = sid
        return True

    if anchor is not None:
        if not isinstance(anchor, dict):
            invalid = True
        else:
            for sid, number in anchor.items():
                if (str(sid) not in members or type(number) is not int
                        or number not in (1, 2, 3) or not put(str(sid), number)):
                    invalid = True
                    break

    try:
        items = iter(hits)
    except TypeError:
        items = iter(())
        invalid = True
    for item in items:
        if invalid:
            break
        try:
            peer, role, number = item
        except (TypeError, ValueError):
            invalid = True
            break
        if (not isinstance(peer, str) or peer not in members or peer == owner
                or role not in ('self', 'peer') or type(number) is not int
                or number not in (1, 2, 3)):
            invalid = True
            break
        own_seen = own_seen or role == 'self'
        if not put(owner if role == 'self' else peer, number):
            break

    complete = (not invalid and len(accounts) >= 2
                and (own_seen or len(accounts) >= 3))
    if complete and len(accounts) == 2:
        missing_numbers = {1, 2, 3} - set(by_number)
        missing_accounts = set(members) - set(accounts)
        if len(missing_numbers) != 1 or len(missing_accounts) != 1:
            invalid = True
            complete = False
        else:
            sid = next(iter(missing_accounts))
            number = next(iter(missing_numbers))
            accounts[sid] = number
            by_number[number] = sid
    if complete and (len(accounts) != 3 or set(accounts) != set(members)
                     or set(by_number) != {1, 2, 3}):
        invalid = True
        complete = False
    return {'accounts': accounts, 'own_seen': own_seen, 'invalid': invalid, 'complete': complete}


def nickname_mapping(proof, owner, members, players):
    """Map current-opened accounts to saved colours using exact, unique nicknames."""
    if not isinstance(proof, dict):
        return None
    names = proof.get('nicknames')
    conflicts = proof.get('nicknameConflicts') or []
    if not isinstance(names, dict) or not isinstance(conflicts, (list, tuple, set)):
        return None
    peers = [str(sid) for sid in members if str(sid) != str(owner)]
    if len(peers) != 2:
        return None
    expected = {'self', *peers}
    if set(names) != expected:
        return None
    if {str(value) for value in conflicts} & expected:
        return None
    own = [p for p in players if p.get('identity') == '本人']
    if len(own) != 1:
        return None
    self_row = own[0]
    self_name = names.get('self')
    if not usable_nickname(self_name) or self_name != self_row.get('name'):
        return None
    teammates = [p for p in players if p is not self_row]
    if len(teammates) != 2:
        return None
    result = {str(owner): self_row.get('rosterId')}
    used = set()
    for peer in peers:
        name = names.get(peer)
        if not usable_nickname(name):
            return None
        matches = [p for p in teammates if p.get('name') == name]
        if len(matches) != 1 or id(matches[0]) in used:
            return None
        row = matches[0]
        used.add(id(row))
        result[peer] = row.get('rosterId')
    if len(result) != 3 or set(result.values()) != {1, 2, 3}:
        return None
    return result


def method_for_source(source):
    if source == SLOT_SOURCE:
        return 'slot'
    if source == NICKNAME_SOURCE:
        return 'nickname'
    if source == DUO_SOURCE:
        return 'duo'
    if source in ('manual', 'manual_swap', 'user_confirmed_profile_order'):
        return 'manual'
    return 'unconfirmed'


def compact_player(player):
    return {key: player[key] for key in ('seat', 'rosterId', 'name', 'role', 'identity') if key in player}


class RoundMappings:
    def __init__(self, path):
        self.path = Path(path); self.candidates = {}; self.duo_candidate = None; self.game_pid = None; self.own_id = None
        try: self.saved = json.loads(self.path.read_text('utf8'))
        except FileNotFoundError: self.saved = {'schemaVersion': 1, 'rounds': {}}
        if self.saved.get('schemaVersion') != 1 or not isinstance(self.saved.get('rounds'), dict):
            raise ValueError('对局账号对应缓存格式异常，未覆盖原文件')
        self.reason = ''
        self.preview_path = self.path.with_name('pending-steam-preview.json')
        self.preview = None
        try:
            proposal=json.loads(self.preview_path.read_text('utf8'))
            if isinstance(proposal,dict):self.preview=proposal
        except (OSError,ValueError):pass
        self.outcome_path = self.path.with_name('round-mapping-outcomes.json')
        self.outcomes = None
        try:
            outcomes=json.loads(self.outcome_path.read_text('utf8'))
            if not isinstance(outcomes,dict):raise ValueError('outcome file is not an object')
            if outcomes.get('schemaVersion')==1 and isinstance(outcomes.get('rounds'),dict):
                self.outcomes={'schemaVersion':1,'rounds':outcomes['rounds']}
        except FileNotFoundError:
            self.outcomes={'schemaVersion':1,'rounds':{}}
        except (OSError,ValueError,AttributeError):
            pass

    def proposal(self,payload):
        if not payload or self.get(payload) or not self.preview:return None
        if self.identity(payload)!=self.preview.get('match'):return None
        players=payload['result'].get('players',[])
        rows=self.preview.get('rows',[])
        if not isinstance(rows,list) or len(rows)!=3 or len(players)!=3 or not all(isinstance(r,dict) for r in rows):return None
        if any(compact_player(p)!=compact_player(r) for p,r in zip(players,rows)):return None
        ids=[r.get('steamId') for r in rows]
        if not all(isinstance(i,str) and valid_id(i) for i in ids) or len(set(ids))!=3:return None
        if not any(r.get('seat')==1 and r['steamId']==str(payload['ownerSteamId']) for r in rows):return None
        return rows

    def propose(self,payload,msg):
        result=payload.get('result') or {}
        if self.get(payload) or self.proposal(payload) or not self.identity(payload):return
        if result.get('scope')!='pending_expedition_snapshot' or not result.get('isCurrentSession'):return
        owner=str(payload['ownerSteamId'])
        if not msg.get('gamePid') or str(msg.get('ownSteamId'))!=owner:return
        ps=result.get('players',[])
        if len(ps)!=3 or {p.get('seat') for p in ps}!={1,2,3} or {p.get('rosterId') for p in ps}!={1,2,3}:return
        if any(p.get('identity')!=('本人' if p['seat']==1 else '队友') for p in ps):return
        peers={str(p.get('steamId')) for p in msg.get('peers',[]) if p.get('connectionVerified')}
        if len(peers)!=2 or owner in peers or not all(valid_id(p) for p in peers):return
        groups=[]
        for lobby in msg.get('lobbies',[]):
            members=lobby.get('members',[])
            if len(members)!=3 or lobby.get('memberCount')!=3:continue
            ids=[str(m.get('steamId')) for m in members]
            if len(set(ids))!=3 or set(ids)!=peers|{owner} or not all(valid_id(sid) for sid in ids):continue
            by_no={m.get('enumerationIndexNotRoster'):m for m in members}
            if set(by_no)=={0,1,2}:groups.append(by_no)
        if len(groups)!=1:return
        members_by_no=groups[0]
        rows=None
        if all(str(members_by_no[p['rosterId']-1].get('steamId'))==owner
               for p in ps if p.get('identity')=='本人'):
            rows=[dict(compact_player(p),steamId=str(members_by_no[p['rosterId']-1]['steamId']),
                       steamName=members_by_no[p['rosterId']-1].get('steamName') or '') for p in ps]
        if rows is None:
            # 本人账号已由当前 Steam 会话确定；只在两位队友之间按 Steam
            # 大厅成员枚举顺序给出可交换、待确认的预览，不会自动保存对应。
            owner_member=next((m for m in members_by_no.values() if str(m.get('steamId'))==owner),None)
            ordered=[member for _,_,member in sorted(
                ((m.get('enumerationIndexNotRoster'),i,m) for i,m in enumerate(members_by_no.values())
                 if str(m.get('steamId'))!=owner),
                key=lambda item:(item[0] if isinstance(item[0],int) else 10**9,item[1]))]
            teammates=sorted((p for p in ps if p.get('identity')=='队友'),key=lambda p:p['rosterId'])
            if not owner_member or len(ordered)!=2 or len(teammates)!=2:return
            assigned={p['rosterId']:member for p,member in zip(teammates,ordered)}
            rows=[]
            for p in ps:
                member=owner_member if p.get('identity')=='本人' else assigned.get(p['rosterId'])
                if member is None:return
                rows.append(dict(compact_player(p),steamId=str(member.get('steamId')),
                                 steamName=member.get('steamName') or ''))
        self.preview={'match':self.identity(payload),'rows':rows}
        self.preview_path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.preview_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.preview,ensure_ascii=False),encoding='utf8')
        tmp.replace(self.preview_path)

    def persist(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.saved, ensure_ascii=False, indent=2), encoding='utf8'); temp.replace(self.path)

    def persist_outcomes(self):
        if self.outcomes is None: return
        rounds = self.outcomes.get('rounds') if isinstance(self.outcomes, dict) else {}
        if not isinstance(rounds, dict): return
        counts = {name: 0 for name in OUTCOME_LABELS}
        for entry in rounds.values():
            if isinstance(entry, dict) and entry.get('method') in counts:
                counts[entry['method']] += 1
        data = {'schemaVersion': 1, 'updatedAt': time.time(),
                'methodLabels': dict(OUTCOME_LABELS), 'counts': counts, 'rounds': rounds}
        try:
            self.outcome_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.outcome_path.with_suffix('.tmp')
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
            temp.replace(self.outcome_path)
        except OSError:
            pass

    def record_outcome(self, payload, method=None, source=None):
        if self.outcomes is None: return
        key = self.identity(payload)
        if not key: return
        if method is None and source is not None:
            method = method_for_source(source)
        if method not in OUTCOME_LABELS:
            method = 'unconfirmed'
        rounds = self.outcomes.setdefault('rounds', {})
        previous = rounds.get(key) or {}
        if previous.get('method') == method and (previous.get('source') or '') == (source or ''):
            return
        record = (payload.get('result') or {}).get('record') or {}
        entry = {'recordId': record.get('id'), 'method': method, 'updatedAt': time.time()}
        if source:
            entry['source'] = source
        rounds[key] = entry
        self.persist_outcomes()

    def record_outcome_from_source(self, payload, source):
        self.record_outcome(payload, method=method_for_source(source), source=source)

    def observe(self, message):
        pid = message.get('gamePid')
        if pid != self.game_pid:
            self.candidates.clear(); self.duo_candidate = None; self.game_pid = pid
        owner = message.get('ownSteamId')
        if valid_id(owner): self.own_id = str(owner)
        now = time.time()
        self.candidates.clear()
        self.duo_candidate = None
        if pid and valid_id(owner) and 'peers' in message:
            verified = [p for p in message.get('peers', [])
                        if p.get('connectionVerified') and valid_id(p.get('steamId')) and str(p['steamId']) != str(owner)]
            if len(verified) == 1:
                peer = verified[0]; peer_id = str(peer['steamId'])
                for lobby in message.get('lobbies', []):
                    members = lobby.get('members', [])
                    if len(members) != 2 or lobby.get('memberCount') != 2: continue
                    ids = {str(m.get('steamId', '')) for m in members}
                    if ids == {str(owner), peer_id}:
                        peer_member = next((m for m in members if str(m.get('steamId', '')) == peer_id), {})
                        self.duo_candidate = {
                            'ownSteamId': str(owner),
                            'peerSteamId': peer_id,
                            'peerSteamName': str(peer.get('steamName') or peer_member.get('steamName') or ''),
                            'lobbyId': str(lobby.get('lobbyId', '')),
                            'observedAt': lobby.get('observedAt'),
                            'lastSeen': now,
                        }
                        break
        proof = message.get('slotProof') or {}
        if not proof.get('token') or not pid or 'peers' not in message:
            return
        for priority, lobby in enumerate(message.get('lobbies', [])):
            members = lobby.get('members', [])
            if len(members) != 3 or lobby.get('memberCount') != 3 or not valid_id(owner): continue
            lid = str(lobby.get('lobbyId',''))
            if not lid.isdecimal() or (int(lid) & 0xffffffff) != proof.get('lobby'): continue
            ids = [str(m.get('steamId', '')) for m in members]
            if len(set(ids)) != 3 or str(owner) not in ids or not all(valid_id(i) for i in ids): continue
            if 'peers' in message:
                connected = {str(p['steamId']) for p in message['peers'] if p.get('connectionVerified')}
                if connected != set(ids) - {str(owner)} or connected != set(proof['peers']): continue
            key = str(lobby['lobbyId'])
            # Live candidates can change; only the per-round locked mapping freezes.
            self.candidates[key] = {**copy.deepcopy(lobby), 'ownSteamId': str(owner),
                                    'lastSeen': now, 'priority': priority, 'proof': copy.deepcopy(proof)}

    def provisional_colors(self, now=None):
        if len(self.candidates) != 1:
            return {}
        lobby = next(iter(self.candidates.values()))
        if (time.time() if now is None else now) - lobby.get('lastSeen', 0) > 5:
            return {}
        owner = str(lobby.get('ownSteamId', ''))
        members = {str(m.get('steamId')): m for m in lobby.get('members', [])}
        proof = lobby.get('proof') or {}
        if proof.get('token') and any(m.get('openingToken') == proof.get('token')
               for m in self.saved['rounds'].values()):
            return {}
        result = number_mapping(proof.get('hits') or [], owner, members)
        if result['invalid'] or not result['complete']:
            return {}
        return result['accounts']

    def identity(self, payload):
        owner = payload.get('ownerSteamId')
        record = payload.get('result', {}).get('record') or {}
        rid = record.get('id')
        return str(owner) + ':' + str(rid) if valid_id(owner) and rid else None

    def get(self, payload):
        return self.saved['rounds'].get(self.identity(payload))

    def lock(self, payload):
        existing = self.get(payload)
        if existing:
            self.reason = ''
            self.record_outcome_from_source(payload, existing.get('source'))
            return existing
        result = payload.get('result', {}); owner = str(payload.get('ownerSteamId', ''))
        key = self.identity(payload)
        if not key or result.get('scope') != 'pending_expedition_snapshot':
            self.reason = '最近一局只读取已保存对应，不套用当前连接的新队友'; return None
        players = result.get('players', [])
        if len(players) == 2:
            own = [p for p in players if p.get('identity') == '本人']
            teammates = [p for p in players if p.get('identity') == '队友']
            roster_ids = {p.get('rosterId') for p in players}
            if len(own) != 1 or len(teammates) != 1 or len(roster_ids) != 2 or not roster_ids <= {1, 2, 3}:
                self.reason = '双人存档成员信息不完整，未自动对应'; return None
            self.reason = '等待本场双人队友连接'
            cand = self.duo_candidate
            if (not result.get('isCurrentSession') or not cand or cand.get('ownSteamId') != owner
                    or time.time() - cand.get('lastSeen', 0) > 5
                    or not valid_id(cand.get('peerSteamId')) or cand['peerSteamId'] == owner):
                return None
            rows = [{**compact_player(p),
                     'steamId': owner if p.get('identity') == '本人' else cand['peerSteamId'],
                     'steamName': '' if p.get('identity') == '本人' else cand.get('peerSteamName', '')}
                    for p in players]
            mapping = {'recordId': result['record']['id'], 'ownerSteamId': owner, 'lobbyId': cand.get('lobbyId', ''),
                       'source': DUO_SOURCE, 'lockedAt': time.time(),
                       'openingSnapshotAt': cand.get('observedAt'), 'rows': rows}
            self.saved['rounds'][key] = mapping; self.persist()
            self.record_outcome_from_source(payload, DUO_SOURCE)
            self.reason = ''; return mapping
        if len(players) != 3 or {p.get('rosterId') for p in players} != {1, 2, 3}:
            self.reason = '存档不是完整双人或三人，未自动对应'; return None
        own = [p for p in players if p.get('identity') == '本人']
        if len(own) != 1: self.reason = '无法唯一识别本人编号'; return None
        self.reason = '等待本场队员编号或昵称，未按连接顺序推断账号'
        if not result.get('isCurrentSession') or len(self.candidates) != 1: return None
        for lobby in self.candidates.values():
            if lobby['ownSteamId'] != owner or time.time()-lobby['lastSeen'] > 5: continue
            proof = lobby['proof']
            # Do not attach a new party to a pending snapshot left by a prior run.
            if 'opened' in proof:
                try:
                    started = datetime.fromisoformat(result['record']['date']).timestamp()
                except (KeyError, TypeError, ValueError, OSError, OverflowError):
                    return None
                if not -5 <= started - proof['opened'] <= 240:
                    self.reason = '存档开局时间与队伍连接时间不符'
                    return None
            if any(m.get('openingToken') == proof['token'] for m in self.saved['rounds'].values()):
                self.reason = '该组编号已用于其他对局'
                return None
            members = {str(m['steamId']): m for m in lobby['members']}
            if not all(valid_id(sid) for sid in members): continue
            numeric = number_mapping(proof.get('hits') or [], owner, members,
                                     anchor={owner: own[0]['rosterId']})
            if numeric['invalid']:
                self.reason = '网络队员编号冲突，未绑定账号'
                return None
            nicknamed = nickname_mapping(proof, owner, members, players)
            if numeric['complete']:
                if nicknamed is not None and nicknamed != numeric['accounts']:
                    self.reason = '编号与昵称对应冲突，未绑定账号'
                    return None
                accounts, source = numeric['accounts'], SLOT_SOURCE
            else:
                if nicknamed is None:
                    continue
                if any(nicknamed.get(sid) != number
                       for sid, number in numeric['accounts'].items()):
                    self.reason = '编号与昵称对应冲突，未绑定账号'
                    return None
                accounts, source = nicknamed, NICKNAME_SOURCE
            by_number = {number: members[sid] for sid, number in accounts.items()}
            if len(accounts) != 3 or set(accounts) != set(members) or set(by_number) != {1, 2, 3}:
                self.reason = '队员编号不完整，未绑定账号'
                return None
            rows = [{**compact_player(p), 'steamId': str(by_number[p['rosterId']]['steamId']),
                     'steamName': by_number[p['rosterId']].get('steamName', '')}
                    for p in players]
            mapping = {'recordId': result['record']['id'], 'ownerSteamId': owner, 'lobbyId': lobby['lobbyId'],
                       'source': source, 'openingToken': proof['token'], 'lockedAt': time.time(),
                       'openingSnapshotAt': lobby.get('observedAt'), 'rows': rows}
            self.saved['rounds'][key] = mapping; self.persist()
            self.record_outcome_from_source(payload, source)
            self.reason = ''; return mapping
        return None

    def swap(self, payload):
        key = self.identity(payload)
        mapping = self.saved['rounds'].get(key) if key else None
        if not mapping: return None
        rows = mapping.get('rows', [])
        by_seat = {row.get('seat'): row for row in rows}
        if not {2, 3} <= set(by_seat): return None
        second, third = by_seat[2], by_seat[3]
        second['steamId'], third['steamId'] = third.get('steamId', ''), second.get('steamId', '')
        second['steamName'], third['steamName'] = third.get('steamName', ''), second.get('steamName', '')
        mapping['source'] = 'manual_swap'; mapping['lockedAt'] = time.time()
        self.persist(); self.record_outcome_from_source(payload, 'manual_swap'); return mapping

    def manual(self, payload, seats, names=None):
        key = self.identity(payload)
        if not key: raise ValueError('存档缺少账号或对局编号，无法保存对应')
        owner = str(payload['ownerSteamId']); players = payload['result']['players']
        rows = [{**compact_player(p), 'steamId': owner if p['identity'] == '本人' else seats.get(p['seat'], '')} for p in players]
        if len(rows) != 3 or len({r['steamId'] for r in rows}) != 3 or not all(valid_id(r['steamId']) for r in rows):
            raise ValueError('三位玩家必须对应不同的有效Steam账号')
        if names:
            for row in rows:row['steamName']=names.get(row['steamId'],'')
        mapping = {'recordId': payload['result']['record']['id'], 'ownerSteamId': owner,
                   'source': 'manual', 'lockedAt': time.time(), 'rows': rows}
        self.saved['rounds'][key] = mapping; self.persist()
        self.record_outcome_from_source(payload, 'manual'); return mapping

    def seed_verified(self, path):
        try: case = json.loads(Path(path).read_text('utf8'))
        except FileNotFoundError: return
        if case.get('mappingStatus') != 'verified_for_this_match_by_user_profile_order': return
        key = str(case['ownSteamId']) + ':' + case['matchId']
        if key in self.saved['rounds']: return
        by_number = {r['rosterId']: r for r in case.get('verifiedRows', [])}
        if set(by_number) != {1, 2, 3} or len({r['steamId'] for r in by_number.values()}) != 3: return
        rows = [{**compact_player(p), 'steamId': by_number[p['rosterId']]['steamId'],
                 'steamName': by_number[p['rosterId']].get('steamName', '')} for p in case['savedPlayers']]
        self.saved['rounds'][key] = {'recordId': case['matchId'], 'ownerSteamId': case['ownSteamId'],
                                   'source': 'user_confirmed_profile_order', 'rows': rows, 'lockedAt': time.time()}
        self.persist()
        self.record_outcome_from_source({'ownerSteamId': case['ownSteamId'],
                                        'result': {'record': {'id': case['matchId']}}},
                                       'user_confirmed_profile_order')
