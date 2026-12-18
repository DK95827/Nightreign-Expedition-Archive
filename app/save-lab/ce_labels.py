"""Independent perfect-relic flag, and the derived dark+perfect CE label."""
PRIORITY={'illegal':5,'perfect_dark':4,'dark':3,'perfect':2,'ce':1}
LABELS={'illegal':'非法CE','perfect_dark':'完美CE','dark':'暗改CE','perfect':'完美遗物','ce':'疑似CE'}

def kind(*,illegal=False,dark=False,perfect=False,suspected=False):
 if illegal:return 'illegal'
 if dark and perfect:return 'perfect_dark'
 if dark:return 'dark'
 if perfect:return 'perfect'
 return 'ce' if suspected else ''

def record_kind(record):
 return kind(illegal=record.get('illegalCe'),dark=record.get('darkModifiedCe'),perfect=record.get('perfectCe'),suspected=record.get('suspectedCe'))

def label(record):return LABELS.get(record_kind(record),'')
def labels(record):
 value=label(record);return [value] if value else []

def resolve_tags(initial,saved=None,*,apply_policy=True):
 saved=saved or {};explicit=bool(initial.get('manualOverride'))
 perfect=bool(saved.get('ce_status')=='ce' and saved.get('perfect_ce'))
 suspected=bool(saved.get('ce_status')=='ce' and not perfect)
 if not explicit:
  perfect=perfect or bool(initial.get('perfect'))
  suspected=(suspected or bool(initial.get('suspected'))) and not perfect
 value={'perfect':perfect,'suspected':suspected}
 if apply_policy:
  from ce_marking import filter_editable
  marking=initial.get('marking') if isinstance(initial,dict) and isinstance(initial.get('marking'),dict) else None
  value=filter_editable(value,initial,saved,marking)
 return value
