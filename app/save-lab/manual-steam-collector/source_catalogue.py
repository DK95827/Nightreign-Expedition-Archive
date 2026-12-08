"""Read summary entry only, including ordinary/solo/duo and excluded matches."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from nr_save_crypto import _decrypt_entry

HERO = ['', '追踪者', '守护者', '铁之眼', '女爵', '无赖', '复仇者', '隐士', '执行者', '学者', '送葬者']

def metadata(raw):
    if not 512 <= len(raw) <= 32_000_000 or raw[:4] != b'BND4':
        raise ValueError('不是受支持的 PC BND4 存档')
    size, _, offset = struct.unpack_from('<3i', raw, 64 + 10 * 32 + 8)
    if offset < 512 or size < 64 or size % 16 or offset + size > len(raw):
        raise ValueError('摘要目录边界异常')
    meta = bytes(_decrypt_entry(raw, offset, size))
    if len(meta) < 32 or hashlib.md5(meta[4:-28]).digest() != meta[-28:-12]:
        raise ValueError('摘要校验失败，可能尚未复制完整')
    return meta

def owner(raw):
    value = struct.unpack_from('<Q', metadata(raw), 8)[0]
    return str(value) if 76561197960265728 < value < 76561197960265728 + 2**32 else None

def parse(raw):
    meta = metadata(raw)
    rs = meta.find(b'RSCL')
    if rs < 0:
        raise ValueError('未找到 RSCL 摘要')
    layouts = {}
    for stride in (1728, 1872):
        rows = []
        for slot in range(100):
            s = meta[rs + 20 + slot * stride:rs + 20 + (slot + 1) * stride]
            if len(s) != stride:
                continue
            version, sequence, ft = struct.unpack_from('<IIQ', s, 8)
            if (version in (7, 8, 9) and sequence < 10_000_000
                    and 125911584000000000 <= ft < 157469184000000000
                    and s[52] in (0, 1) and s[53] in (0, 1, 2)
                    and s[54] < 10 and s[55] in (0, 1)):
                rows.append((slot, sequence, ft, s))
        layouts[stride] = rows
    if not any(layouts.values()):
        return []
    if len(layouts[1728]) == len(layouts[1872]):
        raise ValueError('无法唯一识别新旧摘要格式')
    stride = max(layouts, key=lambda k: len(layouts[k]))
    matches = []
    for slot, seq, ft, s in layouts[stride]:
        players = []
        for j in range(3):
            p = 96 + j * ((stride - 96) // 3)
            color = struct.unpack_from('<I', s, p)[0]
            hero = struct.unpack_from('<H', s, p + 38)[0]
            if color not in (1, 2, 3):
                continue
            if not 1 <= hero < len(HERO):
                raise ValueError(f'摘要 {slot} 存在未知角色 {hero}')
            players.append({'seat': j + 1, 'color': color,
                'name': s[p + 4:p + 36].decode('utf-16le').split('\0')[0],
                'role': HERO[hero]})
        date = dt.datetime(1601, 1, 1) + dt.timedelta(microseconds=ft // 10)
        identity = {'matchId': f'{ft}-{seq}', 'players': players}
        fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        matches.append({**identity, 'fingerprint': fingerprint, 'slot': slot,
            'date': date.isoformat(' ', timespec='milliseconds'), 'filetime': ft,
            'sequence': seq, 'mode': s[53], 'depth': s[76], 'bossId': s[54],
            'everdark': bool(s[55]), 'win': bool(s[52]),
            'durationMs': struct.unpack_from('<I', s, 24)[0], 'stride': stride})
    return sorted(matches, key=lambda m: (m['filetime'], m['sequence']), reverse=True)
