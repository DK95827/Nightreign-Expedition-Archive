"""Extract supplied NRrelics JSON presets without executing its application."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from drawable_catalog import effects

ROOT = Path(__file__).resolve().parent
ROLES = {'追踪者','守护者','铁之眼','女爵','无赖','复仇者','隐士','执行者','学者','送葬者'}


def norm(text):
    text = unicodedata.normalize('NFKC', text)
    text = re.sub(r'※.*$', '', text)
    text = re.sub('[“”‘’"\'「」『』]', '', text)
    return ''.join(text.split())


def extract(folder):
    folder = Path(folder)
    presets_path = folder / 'data/presets.json'
    if not presets_path.exists(): presets_path = folder / '_internal/data/default_presets.json'
    catalog_path = folder / '_internal/data/affix_catalog.json'
    raw = presets_path.read_bytes(); source = json.loads(raw.decode('utf-8-sig'))
    catalog = json.loads(catalog_path.read_text('utf-8-sig'))['effects']
    drawable = effects(); by_name = collections.defaultdict(set)
    for row in catalog: by_name[norm(row['name'])].add(int(row['id']))
    for eid, row in drawable.items(): by_name[norm(row['name'])].add(eid)
    combined = {}; rejected = []; converted = 0
    for section, mode in [('normal_dedicated', 'normal'), ('deepnight_whitelist_dedicated', 'deep')]:
        for key, row in source.get(section, {}).items():
            build = re.sub(r'^build_|_(?:normal|deepnight)$', '', key)
            name = row['name']; role = re.split('[｜|：:]', name)[0].strip()
            if role not in ROLES:
                rejected.append({'section': section, 'preset': key, 'reason': '角色无法核实', 'name': name}); continue
            target = combined.setdefault(build, {'id': 'nrrelics:' + build, 'name': name, 'role': role,
                         'enabled': True, 'normalPositive': [], 'normalNegative': [], 'deepPositive': [], 'deepNegative': [],
                         'source': 'NRrelics v3.1.2', 'sourcePresetIds': []})
            target['sourcePresetIds'].append(key)
            for text in row.get('affixes', []):
                candidates=by_name.get(norm(text), set())
                ids = {eid for eid in candidates if eid in drawable and drawable[eid].get(mode)}
                if not ids:
                    rejected.append({'section': section, 'preset': key, 'text': text,'candidateIds':sorted(candidates),
                                     'reason': '该模式无可抽取效果ID' if candidates else '名称未能匹配到已核实效果ID'}); continue
                for eid in ids:
                    field = mode + ('Negative' if drawable[eid]['debuff'] else 'Positive')
                    target[field].append(eid); converted += 1
    for target in combined.values():
        for field in ('normalPositive', 'normalNegative', 'deepPositive', 'deepNegative'): target[field] = sorted(set(target[field]))
        if not target['normalPositive'] and not target['deepPositive']: target['enabled'] = False
    seed = {'schemaVersion': 1, 'source': str(presets_path), 'sourceSha256': hashlib.sha256(raw).hexdigest(),
            'presets': list(combined.values())}
    report = {'source': str(presets_path), 'sourceSha256': seed['sourceSha256'], 'presets': len(combined),
              'roles': dict(collections.Counter(r['role'] for r in combined.values())), 'convertedEffectReferences': converted,
              'excludedReferences': len(rejected), 'excluded': rejected,
              'notes': ['只导入角色专用白名单；不把通用配置或负面黑名单当作一个流派。',
                        '正面、负面只接受在本地随机生成池中具有正权重的效果ID。',
                        '疑似CE只按同角色同一流派的普通/深夜正面白名单核对；负面配置供编辑维护。']}
    return seed, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('folder', type=Path); args = parser.parse_args()
    seed, report = extract(args.folder)
    (ROOT / 'data/nrrelics-presets.json').write_text(json.dumps(seed, ensure_ascii=False, indent=2), encoding='utf8')
    (ROOT / 'data/nrrelics-presets-import-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k != 'excluded'}, ensure_ascii=False))
