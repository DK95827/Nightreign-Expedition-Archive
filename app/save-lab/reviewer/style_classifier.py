"""Configured, positive-affix-only style classification shared by all entry points."""
import re,unicodedata,json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from rule_store import defaults
RULESET_VERSION='2026-12-04-v16'
GREATSWORDS=set(json.loads((Path(__file__).parent/'data/greatsword-types.json').read_text(encoding='utf8'))['names'])
ALIASES={'复仇者':'蜗','隐士':'隐','执行者':'执','追踪者':'追','女爵':'爵','学者':'学','送葬者':'修','无赖':'赖','守护者':'鹰','铁之眼':'眼'}
# Compatibility metadata for older inspection scripts; active rules come from rule_store.
_base=defaults()['styles']
SIMPLE=[(r['id'],r['label'],r['conditions'][0]['minimum'],list(r['conditions'][0]['words']),None if r['conditions'][0]['source']=='全部' else r['conditions'][0]['source'],set(r['roles']) or None) for r in _base.values() if r['id'].startswith('S')]
FOUND_TYPES=list(_base['F01']['foundTypes']);FOUND_ALIASES=dict(_base['F01']['foundAliases'])

def norm(text):
 text=unicodedata.normalize('NFKC',str(text))
 text=re.sub(r'能(?=提升|恢复|降低|累积|强化)','',text)
 return ''.join(c for c in text if c.isalnum())

def record_terms(record):
 """Positive lists were split by game parameter semantics during extraction."""
 terms=[]
 for key,source in [('relics','遗物'),('weapons','武器')]:
  for item in sorted(record.get(key,[]),key=lambda x:x['slot']):
   if item.get('empty') or item.get('unavailable'):continue
   for i,text in enumerate(item.get('positive',[]),1):
    if text:terms.append({'source':source,'position':f'{source}{item["slot"]}/正面词条{i}','text':text,'norm':norm(text)})
 for i,t in enumerate(record.get('talismans',[]),1):
  if t.get('text'):terms.append({'source':'护符','position':f'护符{i}','text':t['text'],'norm':norm(t['text'])})
 return terms

def ruleset_version():
 from rule_store import version
 signature=version('styles')
 return 'editable-'+signature if signature else RULESET_VERSION

def classify_record(record,config=None):
 from rule_engine import classify
 return classify(record,config)


def automatic_classify_record(record):
 from ce_marking import flags
 if not flags()['styles']:return {'tags':[],'evidence':[],'version':ruleset_version()}
 return classify_record(record)

def identify_new_record(record):
 result=automatic_classify_record(record)
 record.pop('autoConfirmedTags',None)
 record.update(baseTags=result['tags'],evidence=result['evidence'],classificationVersion=result['version'])
 return record
