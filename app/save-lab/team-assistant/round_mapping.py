"""Bind live accounts only from checked game slot messages and a unique roster."""
from datetime import datetime
import copy
import json
import time
from pathlib import Path


def valid_id(value):
    try: return 76561197960265728 < int(value) < 76561197960265728 + 2**32
    except (TypeError, ValueError): return False


def compact_player(player):
    return {key: player[key] for key in ('seat', 'rosterId', 'name', 'role', 'identity') if key in player}


class RoundMappings:
    def __init__(self, path):
        self.path = Path(path); self.candidates = {}; self.game_pid = None; self.own_id = None
        try: self.saved = json.loads(self.path.read_text('utf8'))
        except FileNotFoundError: self.saved = {'schemaVersion': 1, 'rounds': {}}
        if self.saved.get('schemaVersion') != 1 or not isinstance(self.saved.get('rounds'), dict):
            raise ValueError('对局账号对应缓存格式异常，未覆盖原文件')
        self.reason = ''

    def persist(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.saved, ensure_ascii=False, indent=2), encoding='utf8'); temp.replace(self.path)

    def observe(self, message):
        pid = message.get('gamePid')
        if pid != self.game_pid:
            self.candidates.clear(); self.game_pid = pid
        owner = message.get('ownSteamId')
        if valid_id(owner): self.own_id = str(owner)
        now = time.time()
        self.candidates.clear()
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
            return existing
        result = payload.get('result', {}); owner = str(payload.get('ownerSteamId', ''))
        key = self.identity(payload)
        if not key or result.get('scope') != 'pending_expedition_snapshot':
            self.reason = '最近一局只读取已保存对应，不套用当前连接的新队友'; return None
        players = result.get('players', [])
        if len(players) != 3 or {p.get('rosterId') for p in players} != {1, 2, 3}:
            self.reason = '存档不是完整三人，未自动对应'; return None
        own = [p for p in players if p.get('identity') == '本人']
        if len(own) != 1: self.reason = '无法唯一识别本人编号'; return None
        self.reason = '等待本场队员编号，未按连接顺序推断账号'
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
            roster = own[0]['rosterId']
            by_number = {roster: members[owner]}
            seen = {owner: roster}
            own_seen = False
            for peer, role, number in proof['hits']:
                if (peer not in members or peer == owner or role not in ('self','peer')
                    or type(number) is not int or number not in (1,2,3)): return None
                sid = owner if role == 'self' else peer
                own_seen |= role == 'self'
                if (sid in seen and seen[sid] != number) or (number in by_number and by_number[number] is not members[sid]):
                    self.reason = '网络队员编号冲突，未绑定账号'
                    return None
                by_number[number] = members[sid]
                seen[sid] = number
            if len(seen) < 2 or (not own_seen and len(seen) < 3): continue
            if len(seen) == 2:
                missing, = {1,2,3} - by_number.keys()
                sid, = members.keys() - seen.keys()
                by_number[missing] = members[sid]
            rows = [{**compact_player(p), 'steamId': str(by_number[p['rosterId']]['steamId']),
                     'steamName': by_number[p['rosterId']].get('steamName', '')}
                    for p in players]
            mapping = {'recordId': result['record']['id'], 'ownerSteamId': owner, 'lobbyId': lobby['lobbyId'],
                       'source': 'network_player_slot', 'openingToken': proof['token'], 'lockedAt': time.time(),
                       'openingSnapshotAt': lobby.get('observedAt'), 'rows': rows}
            self.saved['rounds'][key] = mapping; self.persist(); self.reason = ''; return mapping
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
        self.persist(); return mapping

    def manual(self, payload, seats):
        key = self.identity(payload)
        if not key: raise ValueError('存档缺少账号或对局编号，无法保存对应')
        owner = str(payload['ownerSteamId']); players = payload['result']['players']
        rows = [{**compact_player(p), 'steamId': owner if p['identity'] == '本人' else seats.get(p['seat'], '')} for p in players]
        if len(rows) != 3 or len({r['steamId'] for r in rows}) != 3 or not all(valid_id(r['steamId']) for r in rows):
            raise ValueError('三位玩家必须对应不同的有效Steam账号')
        mapping = {'recordId': payload['result']['record']['id'], 'ownerSteamId': owner,
                   'source': 'manual', 'lockedAt': time.time(), 'rows': rows}
        self.saved['rounds'][key] = mapping; self.persist(); return mapping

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
