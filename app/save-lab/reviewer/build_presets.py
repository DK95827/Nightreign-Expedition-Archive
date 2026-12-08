"""Editable build whitelists stored alongside the shared perfect-relic library."""
import json
from pathlib import Path
import uuid
from drawable_catalog import allowed
from relic_legality import effect_name

SEED = Path(__file__).resolve().parent / 'data/nrrelics-presets.json'
FIELDS = ('normalPositive', 'normalNegative', 'deepPositive', 'deepNegative')
ROLES = ('追踪者','守护者','铁之眼','女爵','无赖','复仇者','隐士','执行者','学者','送葬者')


def initialize(c):
    c.execute('CREATE TABLE IF NOT EXISTS build_presets (id TEXT PRIMARY KEY,name TEXT NOT NULL,role TEXT NOT NULL,payload TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,deleted INTEGER NOT NULL DEFAULT 0,source TEXT NOT NULL,updated TEXT NOT NULL)')
    if not c.execute("SELECT 1 FROM meta WHERE key='nrrelics_seed_v1'").fetchone() and SEED.exists():
        seed = json.loads(SEED.read_text('utf8'))
        for row in seed['presets']:
            validate(row)
            c.execute('INSERT OR IGNORE INTO build_presets VALUES (?,?,?,?,?,0,?,?)',
                      (row['id'],row['name'],row['role'],json.dumps({f:row[f] for f in FIELDS}),int(row['enabled']),row['source'],'seed-v1'))
        c.execute('INSERT INTO meta VALUES (?,?)', ('nrrelics_seed_v1', seed['sourceSha256']))


def validate(item):
    if item.get('role') not in ROLES: raise ValueError('请选择有效角色')
    if not isinstance(item.get('name'), str) or not item['name'].strip() or len(item['name']) > 120: raise ValueError('流派名称需要1～120字')
    if type(item.get('enabled', True)) is not bool: raise ValueError('启用状态无效')
    for field in FIELDS:
        ids = item.get(field, [])
        mode = 'normal' if field.startswith('normal') else 'deep'
        negative = field.endswith('Negative')
        if not isinstance(ids, list) or len(ids) > 600 or any(type(e) is not int or not allowed(e,mode,negative) for e in ids):
            raise ValueError('预设包含该模式不可抽取或正负类型不符的词条：' + field)


def _row(row):
    data = json.loads(row['payload'])
    return {'id':row['id'],'name':row['name'],'role':row['role'],'enabled':bool(row['enabled']),
            'source':row['source'],'updated':row['updated'],**data,
            'terms':{f:[{'id':e,'name':effect_name(e)} for e in data[f]] for f in FIELDS}}


def list_presets():
    import ce_library as core
    with core._connect() as c: return [_row(r) for r in c.execute('SELECT * FROM build_presets WHERE deleted=0 ORDER BY role,name,id')]


def compiled(c):
    result = []
    for row in c.execute('SELECT * FROM build_presets WHERE deleted=0 AND enabled=1'):
        data = json.loads(row['payload'])
        result.append({'id':row['id'],'name':row['name'],'role':row['role'],
                       'normal':frozenset(data['normalPositive']),'deep':frozenset(data['deepPositive'])})
    return result


def save(item):
    import ce_library as core
    validate(item); key = item.get('id') or 'custom:' + uuid.uuid4().hex
    with core._lock,core._connect() as c:
        old = c.execute('SELECT * FROM build_presets WHERE id=? AND deleted=0',(key,)).fetchone()
        if item.get('id') and old is None: raise ValueError('流派预设不存在')
        payload = json.dumps({f:list(dict.fromkeys(item.get(f,[]))) for f in FIELDS})
        c.execute('INSERT INTO build_presets VALUES (?,?,?,?,?,0,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,role=excluded.role,payload=excluded.payload,enabled=excluded.enabled,updated=excluded.updated',
                  (key,item['name'].strip(),item['role'],payload,int(item.get('enabled',True)),old['source'] if old else '手动创建',core._now()))
        core._bump(c)
        return _row(c.execute('SELECT * FROM build_presets WHERE id=?',(key,)).fetchone())


def delete(key):
    import ce_library as core
    with core._lock,core._connect() as c:
        if not c.execute('SELECT 1 FROM build_presets WHERE id=? AND deleted=0',(str(key),)).fetchone(): raise ValueError('流派预设不存在')
        c.execute('UPDATE build_presets SET deleted=1,enabled=0,updated=? WHERE id=?',(core._now(),str(key)));core._bump(c)
    return {'deleted':True,'id':str(key)}
