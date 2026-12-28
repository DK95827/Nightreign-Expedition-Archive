"""Configured, positive-affix-only style classification shared by all entry points."""
import re,unicodedata,json
from pathlib import Path
import sys
from legacy_versions import is_legacy_result
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
RULESET_VERSION='2026-12-04-v16'
_WEAPON_TYPES_PATH=Path(__file__).parent/'data/weapon-types.json'
WEAPON_TYPES={k:set(v) for k,v in json.loads(_WEAPON_TYPES_PATH.read_text(encoding='utf8'))['types'].items()} if _WEAPON_TYPES_PATH.is_file() else {'大剑':set(json.loads((Path(__file__).parent/'data/greatsword-types.json').read_text(encoding='utf8'))['names'])}
GREATSWORDS=WEAPON_TYPES.get('大剑',set())
ALIASES={'复仇者':'蜗','隐士':'隐','执行者':'执','追踪者':'追','女爵':'爵','学者':'学','送葬者':'修','无赖':'赖','守护者':'鹰','铁之眼':'眼'}

def norm(text):
 text=unicodedata.normalize('NFKC',str(text))
 text=re.sub(r'能(?=提升|恢复|降低|累积|强化)','',text)
 return ''.join(c for c in text if c.isalnum())

def _is_normal_mode(record):
 mode=record.get('mode')
 if mode is not None:return mode!=2
 if record.get('modeName'):return record.get('modeName')!='深夜'
 if record.get('depth') is not None:return not (record.get('depth',0)>0)
 return False

def record_terms(record):
 """Positive lists were split by game parameter semantics during extraction."""
 terms=[];normal_mode=_is_normal_mode(record)
 for key,source in [('relics','遗物'),('weapons','武器')]:
  for item in sorted(record.get(key,[]),key=lambda x:x['slot']):
   if key=='relics' and normal_mode and isinstance(item.get('slot'),int) and item['slot']>3:continue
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
 if is_legacy_result(record):
  return {'tags':[],'evidence':[],'version':ruleset_version()}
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
