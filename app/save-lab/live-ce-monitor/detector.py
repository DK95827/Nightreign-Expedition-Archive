"""Read-only relic audit of a pending expedition, or the latest completed record."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import time
import zlib
from Crypto.Cipher import AES

RESOURCE_ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2]))
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
REVIEWER = RESOURCE_ROOT / 'save-lab/reviewer'
_ENGINE_SIGNATURE = None
_ENGINE = {}
PARAMS = {}

def _engine_location():
    configured = os.environ.get('NIGHTREIGN_SHARED_ENGINE_CONFIG')
    path = Path(configured) if configured else APP_DIR / 'shared-engine.json'
    if configured or path.exists():
        try:
            settings = json.loads(path.read_text(encoding='utf-8-sig'))
            root = Path(settings['reviewerRoot']).expanduser().resolve()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError('共享规则配置不可用：' + str(path)) from exc
        required = [root / name for name in ('relic_legality.py', 'drawable_catalog.py', 'build_presets.py', 'ce_library.py', 'style_classifier.py')]
        required += [root.parent / 'tag_policy.py', root / 'data/greatsword-types.json',root/'rule_store.py',root/'rule_engine.py',root/'data/decision-rules-default.json',root/'effective_rules.py',root/'data/effective-rules-default.json',root/'data/effect-activation.json']
        if not all(p.is_file() for p in required):
            raise ValueError('已配置的共享规则目录不完整，不会改用旧规则：' + str(root))
        return root, path
    return REVIEWER.resolve(), None

def load_engine():
    """Reload the same source modules used by the web app after source edits."""
    global _ENGINE_SIGNATURE, PARAMS
    root, config = _engine_location()
    files = [root / name for name in ('relic_legality.py', 'drawable_catalog.py', 'build_presets.py', 'ce_library.py', 'style_classifier.py')]
    files += [root.parent / 'tag_policy.py', root / 'data/greatsword-types.json',root/'rule_store.py',root/'rule_engine.py',root/'data/decision-rules-default.json',root/'effective_rules.py',root/'data/effective-rules-default.json',root/'data/effect-activation.json']
    if config is not None: files.append(config)
    signature = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files)
    if signature != _ENGINE_SIGNATURE:
        for p in (root, root.parent):
            text = str(p)
            if text in sys.path: sys.path.remove(text)
            sys.path.insert(0, text)
        importlib.invalidate_caches()
        for name, path in [('rule_store',root/'rule_store.py'),('rule_engine',root/'rule_engine.py'),('tag_policy', root.parent / 'tag_policy.py'),
                           ('relic_legality', root / 'relic_legality.py'),
                           ('drawable_catalog', root / 'drawable_catalog.py'),('effective_rules',root/'effective_rules.py'),
                           ('ce_library', root / 'ce_library.py'),
                           ('build_presets', root / 'build_presets.py'),
                           ('style_classifier', root / 'style_classifier.py')]:
            # Load from the explicit shared path, even when a frozen module with
            # that name exists. This also keeps each module's __file__ correct.
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
            _ENGINE[name] = module
        PARAMS = _ENGINE['relic_legality'].PARAMS
        _ENGINE_SIGNATURE = signature
    return root, _ENGINE

def engine_signature():
    root, modules = load_engine()
    import rule_store,effective_rules
    settings=rule_store.path()
    try:stat=settings.stat();rule_signature=(str(settings),stat.st_mtime_ns,stat.st_size)
    except FileNotFoundError:rule_signature=(str(settings),None)
    return (_ENGINE_SIGNATURE, str(root), os.environ.get('NIGHTREIGN_SHARED_CE_DB', ''), modules['ce_library'].revision(),rule_signature,effective_rules.version(),__import__('ce_marking').payload()['revision'])

def effect_name(eid):
    return _ENGINE['relic_legality'].effect_name(eid)

def inspect_record(record):
    return _ENGINE['relic_legality'].inspect_record(record)

HERO = ['未知','追踪者','守护者','铁之眼','女爵','无赖','复仇者','隐士','执行者','学者','送葬者']
BOSS_NAMES = ['三头野兽','碎身巨颚','慧心虫','征兆','平衡律法的魔物','暗中飞驰的猎人','雾中裂缝','黑夜化形者','安定者们','废弃物之王']
BOSS_TEXT = {str(131050 + i): name for i, name in enumerate(BOSS_NAMES)}
AES_KEY = bytes.fromhex('18f6326605bd178a5524523ac0a0c609')


def _decrypt_entry(raw, offset, size):
    entry = raw[offset:offset + size]
    return AES.new(AES_KEY, AES.MODE_CBC, entry[:16]).decrypt(entry[16:])


def valid_group(data, offset):
    """The existing verified seven-u32 relic layout, with strict bounds."""
    if offset < 0 or offset + 168 > len(data):
        return False
    for slot in range(6):
        row = struct.unpack_from('<7I', data, offset + slot * 28)
        if row[0] != 0xFFFFFFFF and not (row[0] >> 24 == 128 and (row[0] & 0x7FFFFFFF) < 3000000):
            return False
        if any(v != 0xFFFFFFFF and not 0 <= v <= 10_000_000 for v in row[1:]):
            return False
    return True


def parse_payload(summary, payload):
    """Pure equipment/relic parser; never imports any old snapshot or model."""
    if len(summary) not in (1728, 1872) or len(payload) < 8:
        raise ValueError('不支持的摘要或详细结果长度')
    version, seq = struct.unpack_from('<II', payload)
    if version not in (8, 9) or seq != struct.unpack_from('<I', summary, 12)[0]:
        raise ValueError('摘要与详细结果序号或版本不一致')
    stride = (len(summary) - 96) // 3
    starts = []
    for pos in range(8, len(payload) - 167):
        if payload[pos + 3] == 128 and valid_group(payload, pos) and (not starts or pos >= starts[-1] + 168):
            starts.append(pos)
    active = [j for j in range(3) if struct.unpack_from('<I', summary, 96 + j * stride)[0] in (1, 2, 3)
              and summary[100 + j * stride:132 + j * stride].decode('utf-16le', errors='replace').split('\0')[0]]
    positions = {}
    if len(starts) == 3 and starts[-1] + 168 == len(payload):
        positions = dict(enumerate(starts))
    elif len(starts) == len(active) and (starts and starts[-1] + 168 == len(payload) or payload[-168:] == b'\xff' * 168):
        # Unused player groups are entirely empty and have no 0x80 item marker.
        # Only map actually occupied seats; never audit invented absent players.
        positions = dict(zip(active, starts))
    else:
        raise ValueError('未定位到与本次队员数量一致的完整遗物组')
    players = []
    weapon_stride = (stride - 112) // 6
    for j in range(3):
        pos = 96 + j * stride
        relics = []
        for k in range(6):
            values = struct.unpack_from('<7I', payload, positions[j] + k * 28) if j in positions else (0xFFFFFFFF,) * 7
            relics.append({'slot': k + 1, 'id': values[0], 'effects': list(values[1:4]), 'curses': list(values[4:7])})
        weapons = []
        for slot in range(6):
            wp = pos + 72 + slot * weapon_stride
            values = struct.unpack_from('<' + str(weapon_stride // 4) + 'I', summary, wp)
            weapons.append({'slot': slot + 1, 'id': values[0], 'skill_id': values[1],
                            'effects': list(values[2:5]), 'magic_ids': list(values[5:7])})
        players.append({'seat': j + 1, 'roster_id': struct.unpack_from('<I', summary, pos)[0],
                        'name': summary[pos + 4:pos + 36].decode('utf-16le', errors='replace').split('\0')[0],
                        'hero': struct.unpack_from('<H', summary, pos + 38)[0], 'relics': relics, 'weapons': weapons,
                        'accessories': list(struct.unpack_from('<10I', summary, pos + stride - 40)),
                        'relic_status': '已提取'})
    return players


def convert_player(meta, player):
    """Convert the same named positive terms consumed by the web classifier."""
    text = _ENGINE['relic_legality'].TEXT
    def names(table, ident, fallback=''):
        return text.get(table, {}).get(str(ident), fallback)
    def clean(values): return [v for v in values if v not in (0, 0xFFFFFFFF)]
    def effects(values, is_negative):
        return [effect_name(v) for v in clean(values)
                if bool(PARAMS.get(v, {}).get('isDebuff', 6800000 <= v < 7000000)) == is_negative]
    def weapon_name(ident):
        if ident == 0xFFFFFFFF: return '空槽'
        ident &= 0x0FFFFFFF
        for candidate in (ident, ident // 100 * 100, ident // 10000 * 10000):
            found = names('WeaponName.fmg', candidate)
            if found: return found + (f'+{ident % 100}' if ident % 100 else '')
        return f'武器ID {ident}'
    relics = []
    for q in player['relics']:
        ids = q['effects'] + q['curses']
        positive = []; negative = []
        for eid in ids:
            if eid in (0, 0xFFFFFFFF):
                continue
            (negative if PARAMS.get(eid, {}).get('isDebuff', 6800000 <= eid < 7000000) else positive).append(effect_name(eid))
        relics.append({'slot': q['slot'], 'kind': '普通' if q['slot'] <= 3 else '深夜',
                       'empty': q['id'] == 0xFFFFFFFF, 'unavailable': False,
                       'rawItemId': q['id'], 'itemId': q['id'] & 0x7FFFFFFF,
                       'positiveEffectIds': q['effects'], 'negativeEffectIds': q['curses'],
                       'positive': positive, 'negative': negative})
    weapons = []
    for w in player.get('weapons', []):
        name = weapon_name(w['id'])
        weapons.append({'slot': w['slot'], 'name': name, 'empty': name in ('徒手','空槽'),
                        'skill': names('ArtsName.fmg', w['skill_id']),
                        'spells': [names('MagicName.fmg', v, f'法术ID {v}') for v in clean(w['magic_ids'])],
                        'positive': effects(w['effects'], False), 'negative': effects(w['effects'], True)})
    talismans = []
    for value in player.get('accessories', []):
        if value == 0xFFFFFFFF: continue
        ident = value & 0x0FFFFFFF
        talismans.append({'name': names('AccessoryName.fmg', ident, f'护符ID {ident}'),
                          'text': names('AccessoryInfo.fmg', ident)})
    role = HERO[player['hero']] if 0 < player['hero'] < len(HERO) else '未知'
    return {'id': meta['key'] + ':' + str(player['seat']), 'matchId': meta['key'],
            'name': player['name'], 'role': role, 'seat': player['seat'],
            'identity': '本人' if player['seat'] == 1 else '队友', 'date': meta['date'], 'boss': meta['boss'],
            'mode': meta.get('mode'), 'modeName': meta.get('modeName'),
            'depth': meta['depth'], 'win': meta['win'], 'relics': relics, 'weapons': weapons, 'talismans': talismans}

MAX_SAVE_BYTES = 32_000_000
RESULT_SLOT_BYTES = 0x8C04
DEFAULT_SAVE = None


class RetryableSnapshotError(RuntimeError):
    """The file may be changing or incomplete; keep the last result and retry."""


class UnsupportedSaveError(ValueError):
    """Unsupported file rather than a conclusive player verdict."""


def read_stable_snapshot(path, attempts=3, delay=0.15):
    """Return (bytes, metadata) only if stat identity stayed stable across reading."""
    path = Path(path).expanduser().resolve()
    last = None
    for attempt in range(attempts):
        try:
            before = path.stat()
            if not 512 <= before.st_size <= MAX_SAVE_BYTES:
                raise RetryableSnapshotError('备份大小异常或尚未写入完整')
            raw = path.read_bytes()
            after = path.stat()
            signature = lambda s: (s.st_size, s.st_mtime_ns, s.st_ino, s.st_dev)
            if signature(before) != signature(after) or len(raw) != after.st_size:
                raise RetryableSnapshotError('读取期间备份发生变化')
            return raw, {'path': str(path), 'size': len(raw), 'mtimeNs': after.st_mtime_ns,
                         'sha256': hashlib.sha256(raw).hexdigest()}
        except (OSError, RetryableSnapshotError) as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(delay)
    raise RetryableSnapshotError(str(last)) from last


def decode_entries(raw):
    if not 512 <= len(raw) <= MAX_SAVE_BYTES or raw[:4] != b'BND4':
        raise UnsupportedSaveError('不是受支持的 Nightreign PC BND4 存档')
    entries = []
    for index in (10, 12):
        size, _, offset = struct.unpack_from('<3i', raw, 64 + index * 32 + 8)
        if offset < 512 or size < 64 or size % 16 or offset + size > len(raw):
            raise RetryableSnapshotError(f'存档第{index}项目录边界异常，等待保存完成')
        try:
            dec = bytes(_decrypt_entry(raw, offset, size))
        except Exception as exc:
            raise RetryableSnapshotError(f'存档第{index}项暂时无法解密') from exc
        if len(dec) < 32 or hashlib.md5(dec[4:-28]).digest() != dec[-28:-12]:
            raise RetryableSnapshotError(f'存档第{index}项校验失败，等待稳定备份')
        entries.append(dec)
    return tuple(entries)


def _base_result():
    return {'status': 'unavailable', 'scope': 'latest_saved_record', 'isCurrentSession': False,
            'reason': '', 'record': None, 'players': []}


def _layout(meta, start):
    candidates = []
    for stride in (1872, 1728):
        if start + 20 + 100 * stride > len(meta):
            continue
        plausible = supported = 0
        for index in range(100):
            s = meta[start + 20 + index * stride:start + 20 + (index + 1) * stride]
            version, seq, ft = struct.unpack_from('<IIQ', s, 8)
            if 125911584000000000 <= ft < 157469184000000000 and seq < 10_000_000:
                plausible += 1
                supported += int(version in (7, 8, 9) and s[52] in (0, 1) and s[53] in (0, 1, 2))
        candidates.append(((plausible, supported), stride))
    if not candidates:
        raise UnsupportedSaveError('战果摘要块长度不完整')
    candidates.sort(reverse=True)
    if candidates[0][0][0] == 0:
        return None
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        raise UnsupportedSaveError('无法唯一识别战果摘要步长')
    return candidates[0][1]


def _people(summary):
    stride = (len(summary) - 96) // 3
    out = []
    for index in range(3):
        pos = 96 + index * stride
        roster = struct.unpack_from('<I', summary, pos)[0]
        name = summary[pos + 4:pos + 36].decode('utf-16le', errors='replace').split('\0')[0]
        if roster not in (1, 2, 3) or not name:
            continue
        hero = struct.unpack_from('<H', summary, pos + 38)[0]
        out.append({'seat': index + 1, 'rosterId': roster,
                    'identity': '本人' if index == 0 else '队友', 'name': name,
                    'role': HERO[hero] if 0 < hero < len(HERO) else f'角色编号{hero}', 'level':struct.unpack_from('<I',summary,pos+40)[0],
                    'relicStatus': '未完整解析', 'illegalCe': None, 'ce': None, 'audit': None,
                    'ceLibraryMatches': 0, 'ceReasons': [], 'systemStyles': [], 'styleEvidence': [],
                    'verdict': '未能核实'})
    return out


def _read_detail(data, start, index):
    pos = start + 20 + index * RESULT_SLOT_BYTES
    end = pos + RESULT_SLOT_BYTES
    if end > len(data) or data[pos:pos + 4] != b'DCX\0':
        return None
    unc, comp = struct.unpack_from('>II', data, pos + 28)
    marker = data.find(b'DCA\0', pos + 64, min(pos + 128, end))
    if marker < 0 or not 8 <= unc <= 1_000_000 or not 1 <= comp <= RESULT_SLOT_BYTES or marker + 8 + comp > end:
        return None
    decoder = zlib.decompressobj()
    try:
        payload = decoder.decompress(data[marker + 8:marker + 8 + comp], 1_000_001)
    except zlib.error:
        return None
    if len(payload) != unc or not decoder.eof:
        return None
    version, seq = struct.unpack_from('<II', payload)
    return index, version, seq, payload


def _pending_expedition(meta, start, stride, summaries):
    """RSCL stores one uncommitted summary and an uncompressed detail packet
    after its 100 history slots. Observed on a validated in-expedition save.
    A fresh header with damaged details must not fall back to old teammates.
    """
    offset = start + 20 + 100 * stride + 1
    if offset + stride + 16 > len(meta):
        return None
    summary = meta[offset:offset + stride]
    version, seq, ft = struct.unpack_from('<IIQ', summary, 8)
    if not version or not 125911584000000000 <= ft < 157469184000000000 or not 0 < seq < 10_000_000:
        return None
    if summaries and seq <= max(q[1] for q in summaries):
        return None  # Cleared or already committed snapshot; never reuse it.
    players = _people(summary)
    if not players or players[0]['identity'] != '本人':
        return None
    header = offset + stride
    length = struct.unpack_from('<Q', meta, header + 8)[0]
    payload_offset = header + 16
    block_end = start + 12 + struct.unpack_from('<I', meta, start + 8)[0]
    valid = (8 <= length <= RESULT_SLOT_BYTES and
             payload_offset + length <= block_end <= len(meta))
    return {'summary': summary, 'offset': offset, 'version': version, 'sequence': seq,
            'filetime': ft, 'payloadOffset': payload_offset, 'payloadLength': length,
            'payload': meta[payload_offset:payload_offset + length] if valid else None}


def scan_entries(meta, detail, snapshot=None):
    """Testable core for decrypted entries; selects newest before any mode filtering."""
    engine_root, engine = load_engine()
    result = _base_result()
    result['engine'] = {'reviewerRoot': str(engine_root), 'ceRuleVersion': engine['relic_legality'].current_version(),
                        'styleRuleVersion': engine['style_classifier'].RULESET_VERSION,
                        'libraryPath': str(engine['ce_library'].db_path()),
                        'libraryRevision': engine['ce_library'].revision()}
    owner = struct.unpack_from('<Q', meta, 8)[0] if len(meta) >= 16 else 0
    output = {'schemaVersion': 1, 'snapshot': snapshot or {}, 'result': result,
              'ownerSteamId': str(owner) if 76561197960265728 < owner < 76561197960265728 + 2**32 else None}
    start = meta.find(b'RSCL')
    if start < 0:
        result['reason'] = '未找到战果摘要'
        return output
    stride = _layout(meta, start)
    if stride is None:
        # A first expedition can exist before a single history slot is filled.
        matches = [(s, _pending_expedition(meta, start, s, [])) for s in (1872, 1728)]
        matches = [(s, pending) for s, pending in matches if pending is not None]
        if len(matches) != 1:
            result.update(status='empty', reason='存档中没有可识别的战果或进行中出击')
            return output
        stride = matches[0][0]
    summaries = []
    for index in range(100):
        summary = meta[start + 20 + index * stride:start + 20 + (index + 1) * stride]
        version, seq, ft = struct.unpack_from('<IIQ', summary, 8)
        if 125911584000000000 <= ft < 157469184000000000 and seq < 10_000_000:
            summaries.append((ft, seq, index, version, summary))
    pending = _pending_expedition(meta, start, stride, summaries)
    if pending:
        ft, seq, index, version, summary = (pending['filetime'], pending['sequence'], None,
                                          pending['version'], pending['summary'])
        result.update(scope='pending_expedition_snapshot', isCurrentSession=True,
                      reason='进行中出击的存档快照；不是内存实时数据')
    else:
        ft, seq, index, version, summary = max(summaries, key=lambda s: (s[0], s[1]))
    date = dt.datetime(1601, 1, 1) + dt.timedelta(microseconds=ft // 10)
    boss = summary[54]
    record = {'id': f'{ft}-{seq}', 'sequence': seq, 'date': date.isoformat(' ', timespec='milliseconds'),
              'dateTimezone': 'game_filetime_unverified', 'summarySlot': index, 'summaryVersion': version,
              'summaryStride': stride, 'resultSlot': None, 'resultVersion': None,
              'mode': int(summary[53]), 'modeName': '深夜' if summary[53] == 2 else '普通/其他模式',
              'depth': int(summary[76]), 'boss': ('永夜' if summary[55] == 1 else '') + BOSS_TEXT.get(str(131050 + boss), f'夜王编号{boss}'),
              'win': None if pending else bool(summary[52]), 'recordStageRaw': int(summary[48]),
              'durationMinutes': round(struct.unpack_from('<I', summary, 24)[0] / 60000, 3)}
    result.update(record=record, players=_people(summary))
    if pending:
        record.update(summaryOffset=pending['offset'], resultOffset=pending['payloadOffset'],
                      pendingPayloadLength=pending['payloadLength'])
    if version not in (7, 8, 9):
        result['reason'] = f'最新摘要版本{version}尚不支持；没有改用旧场'
        return output
    if pending:
        payload = pending['payload']
        if payload is None:
            result['reason'] = '已找到进行中出击，但详情边界不完整；没有改用上一场'
            return output
        pv, payload_seq = struct.unpack_from('<II', payload)
        if payload_seq != seq:
            result['reason'] = '进行中出击的摘要与详情序号不同；没有改用上一场'
            return output
        candidates = [(None, pv, payload_seq, payload)]
    else:
        candidates = []
    ds = detail.find(b'RSLT') if detail else -1
    if ds < 0 and not pending:
        result['reason'] = '最新战果没有详细结果；没有改用旧场'
        return output
    # An intact same-slot record with a different sequence means the ring buffer
    # has not finished saving. Do not search a different, older record instead.
    same = _read_detail(detail, ds, index) if not pending else None
    if same is not None and same[2] != seq:
        result['reason'] = '最新摘要与详细结果序号不一致；没有改用旧场'
        return output
    if same is not None:
        candidates = [same]
    elif not pending:
        candidates = [entry for i in range(100) if (entry := _read_detail(detail, ds, i)) is not None and entry[2] == seq]
    if len(candidates) != 1:
        result['reason'] = '最新战果没有唯一同序号详细结果；没有改用旧场'
        return output
    detail_slot, pv, _, payload = candidates[0]
    record.update(resultSlot=detail_slot, resultVersion=pv)
    if pv not in (8, 9) or pv != version:
        result['reason'] = '最新战果详细格式未支持或摘要与详情版本不同'
        return output
    if not result['players']:
        result['reason'] = '最新战果没有完整队员信息'
        return output
    try:
        players = parse_payload(summary, payload)
        common = {'key': record['id'], 'date': record['date'], 'boss': record['boss'],
                  'mode': record.get('mode'), 'modeName': record.get('modeName'),
                  'depth': record['depth'], 'win': record['win'], 'minutes': record['durationMinutes'],
                  'sha256': output['snapshot'].get('sha256', '')}
        lookup = {p['seat']: p for p in players}
        for person in result['players']:
            source = lookup[person['seat']]
            if source['relic_status'] != '已提取':
                continue
            converted = convert_player(common, source)
            person['relics'] = converted['relics']
            person['equipment'] = converted
            if not any(not q['empty'] for q in converted['relics']):
                person['relicStatus'] = '遗物槽均为空，无法据此核实'
                continue
            if version < 9:
                converted['legacyFormat'] = {'summaryVersion': version, 'resultVersion': pv}
            audit = inspect_record(converted)
            fully_checked = all(q['status'] not in ('unverifiable',) for q in audit['items'])
            style = engine['style_classifier'].automatic_classify_record(converted) if converted['role'] in engine['style_classifier'].ALIASES else {'tags': [], 'evidence': []}
            judgment = engine['ce_library'].evaluate(converted, audit=audit,tags=style['tags'])
            person.update(relicStatus='已提取', audit=audit,
                          illegalCe=judgment.get('visibleIllegalCe') if audit['illegalCe'] or fully_checked else None,
                          automaticPerfectCe=bool(judgment.get('automaticPerfectCe')),perfectCe=bool(judgment.get('perfectCe')),darkModifiedCe=bool(judgment.get('darkModifiedCe')),suspectedCe=bool(judgment.get('suspectedCe')),
                          ce=judgment['ce'] if judgment['ce'] or fully_checked else None,
                          ceLibraryMatches=judgment['libraryMatches'], ceReasons=judgment['reasons'],
                          ceEvaluation=judgment, systemStyles=style['tags'], styleEvidence=style['evidence'],
                          styleVersion=engine['style_classifier'].RULESET_VERSION)
            from ce_labels import kind as ce_kind,LABELS
            person['verdict'] = LABELS.get(ce_kind(illegal=person['illegalCe'],dark=person.get('darkModifiedCe'),perfect=person.get('automaticPerfectCe') or person.get('perfectCe'),suspected=person.get('suspectedCe') or person['ce']), '未命中当前CE规则' if person['ce'] is False else '未能核实')
    except (ValueError, KeyError, struct.error) as exc:
        result['reason'] = '最新战果配装未能完整核实：' + str(exc)
        return output
    complete = all(p['ce'] is not None for p in result['players'])
    result['engine']['libraryRevision'] = engine['ce_library'].revision()
    result.update(status='available' if complete else 'unavailable',
                  reason=('进行中出击的存档快照；不是内存实时数据' if pending else
                          '最近保存的战果，尚未确认属于当前对局') if complete else '最新配装部分队员遗物未能核实')
    return output


def scan_backup(path=DEFAULT_SAVE):
    if not path:
        spec=importlib.util.spec_from_file_location('nightreign_default_save',Path(__file__).resolve().parents[1]/'team-assistant/save_locator.py')
        locator=importlib.util.module_from_spec(spec);spec.loader.exec_module(locator)
        path=locator.discover()['path']
        if not path:raise UnsupportedSaveError('未确定当前账号的存档，请选择存档路径')
    raw, snapshot = read_stable_snapshot(path)
    meta, detail = decode_entries(raw)
    return scan_entries(meta, detail, snapshot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', nargs='?', const='', metavar='BACKUP')
    parser.add_argument('--path', default=None, help='optional backup path when --once has no value')
    args = parser.parse_args()
    try:
        result = scan_backup(args.path or args.once or DEFAULT_SAVE)
    except (RetryableSnapshotError, UnsupportedSaveError) as exc:
        print(json.dumps({'schemaVersion': 1, 'error': type(exc).__name__, 'message': str(exc), 'retryable': isinstance(exc, RetryableSnapshotError)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
