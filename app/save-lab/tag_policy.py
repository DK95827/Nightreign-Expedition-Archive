"""Current user-approved tag naming, shared by migrations and review writes."""
import sys
from pathlib import Path
_rule_root=str(Path(__file__).resolve().parent/'reviewer')
if _rule_root not in sys.path:sys.path.insert(0,_rule_root)
TAG_ALIASES={}  # No legacy-name conversion.
DROPPED_TAGS={'戟鹰','双转蜗','镰刀爵','刀执','法隐','祷蜗','大剑追','特大赖','小槌修','槌修','刺剑学'}
DROPPED_TAGS.update('蓄力'+alias for alias in ('蜗','隐','执','追','爵','学','修','鹰','眼'))
DROPPED_TAGS.update('跳劈'+alias for alias in ('蜗','隐','执','爵','学','修','鹰','眼'))
MAGIC_STYLES={'爆散','迅剑','重力','隐形','辉剑','挖石','荆棘'}

def auto_confirmed_tags(tags,alias):
 # Compatibility for older consumers; confirmation was retired.
 return []

def transform_tags(tags,alias,policy=None):
 if policy is None:
  from rule_store import load
  policy=load()['policy']
 from rule_store import upgrade_policy
 policy=upgrade_policy(dict(policy))
 roles={'蜗':'复仇者','隐':'隐士','执':'执行者','追':'追踪者','爵':'女爵','学':'学者','修':'送葬者','赖':'无赖','鹰':'守护者','眼':'铁之眼'}
 current=list(dict.fromkeys(tags));mapping={t:t for t in current}
 for row in policy['outputRules']:
  if not row['enabled'] or row['roles'] and roles.get(alias) not in row['roles']:continue
  if row.get('whenAny') and not any(t in current for t in row['whenAny']):continue
  source=row['from']
  if source not in current:continue
  target=row['to'] if row['action']=='replace' else None
  current=list(dict.fromkeys(target if t==source else t for t in current if t!=source or target))
  mapping={k:target if v==source else v for k,v in mapping.items()}
 current=[t for t in current if t not in policy.get('dropped',[])]
 return current,{k:v for k,v in mapping.items() if v in current}

def normalize_tags(tags,alias,policy=None):return transform_tags(tags,alias,policy)[0]
