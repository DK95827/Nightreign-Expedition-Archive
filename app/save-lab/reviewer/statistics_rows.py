"""Bulk projection of persisted labels; statistics do not rerun effective rules."""
import json
import ce_tags
from ce_library_service import audit
from relic_legality import current_version

def build(module,records,edits):
 if not records:return []
 initials=ce_tags.read(module)
 missing=[r for r in records if r['id'] not in initials]
 if missing:
  # Import initializes these labels normally; fill only genuinely unseen rows.
  module.list_views(missing,edits)
  initials=ce_tags.read(module)
 metadata=module.view_metadata();version=current_version();result=[]
 for r in records:
  saved=edits.get(r['id']) or {};row=dict(r);sid=str(r.get('steamId',''))
  tags=json.loads(saved['tags']) if saved and (saved.get('tags_manual',1) or saved.get('tag_sync_from')) else r['baseTags']
  row.update(tags=module.normalize_tags(tags,r['alias']),notes=saved.get('notes',''),
             steamName=metadata['names'].get(sid,''),accountNotes=metadata['notes'].get(sid,''),
             steamProfileUrl='https://steamcommunity.com/profiles/'+sid+'/' if sid else '',
             library=module.LIBRARY_KIND,libraryName=module.LIBRARY_TITLE)
  confirmed=module.normalize_tags(json.loads(saved.get('confirmed_tags','[]')),r['alias'])
  row['reviewed']=bool(row['tags']) and all(tag in confirmed for tag in row['tags'])
  initial=initials.get(r['id'],{})
  editable=ce_tags.resolve(initial,saved)
  checked=r.get('relicAudit') or {}
  if checked.get('version')!=version:checked=audit(r)
  from ce_marking import audit_flags
  marks=audit_flags(checked,initial.get('marking') if isinstance(initial,dict) else None);illegal=marks['visibleIllegalCe'];dark=marks['darkModifiedCe']
  perfect=editable['perfect'];suspected=editable['suspected'] and not illegal and not dark
  from ce_labels import kind as ce_kind,LABELS
  primary=ce_kind(illegal=illegal,perfect=perfect,dark=dark,suspected=suspected);kinds=[LABELS[primary]] if primary else []
  row.update(ce=bool(kinds),ceStatus='ce' if kinds else 'unknown',perfectCe=perfect,suspectedCe=suspected,
             illegalCe=illegal,darkModifiedCe=dark,ceKinds=kinds)
  result.append(row)
 return result
