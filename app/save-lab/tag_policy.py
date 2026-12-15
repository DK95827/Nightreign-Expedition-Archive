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
 current=list(dict.fromkeys(tags))
 return current,{t:t for t in current}

def normalize_tags(tags,alias,policy=None):return transform_tags(tags,alias,policy)[0]
