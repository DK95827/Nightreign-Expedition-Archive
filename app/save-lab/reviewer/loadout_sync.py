"""Delta-only label/CE propagation, with independent manual protection."""
import contextlib,json,sys,threading,unicodedata,uuid
from pathlib import Path

LOCK=threading.RLock()
INDEX={}

class VersionConflict(ValueError):pass

def signature(record):
 relics=record.get('relics',[])
 if len(relics)!=6 or any(q.get('unavailable') for q in relics):return None
 norm=lambda value:unicodedata.normalize('NFKC',value).strip()
 stones=[];nonempty=0
 for stone in relics:
  kind=stone.get('kind')
  if kind not in ('普通','深夜'):return None
  empty=bool(stone.get('empty'))
  if not empty:nonempty+=1
  stones.append((kind,empty,tuple(sorted(norm(t) for t in stone.get('positive',[]) if t.strip())) if not empty else (),
   tuple(sorted(norm(t) for t in stone.get('negative',[]) if t.strip())) if not empty else ()))
 if not nonempty:return None
 return record['role'],tuple(sorted(stones))

def index(module):
 key=str(module.DB.resolve());cached=INDEX.get(key)
 if cached is None or cached[0] is not module.DATA:
  groups={}
  for row in module.DATA:
   sig=signature(row)
   if sig is not None:groups.setdefault(sig,[]).append(row['id'])
  INDEX[key]=(module.DATA,groups)
 return INDEX[key][1]

def contexts(module):
 from libraries import contexts as all_contexts
 return all_contexts(module)

def write(connection,schema,rid,values):
 columns='id,tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status,tags_manual,ce_manual,tag_sync_from,ce_sync_from,perfect_ce'
 connection.execute(f'INSERT INTO {schema}.reviews ({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '+
  ','.join(f'{name}=excluded.{name}' for name in columns.split(',')[1:]),(rid,*values))

def values(view,version,stamp,tags_manual,ce_manual,tag_from,ce_from):
 return (json.dumps(view['tags'],ensure_ascii=False),int(view['ceStatus']=='ce'),view['notes'],int(view['reviewed']),version,stamp,
  json.dumps(view['confirmedTags'],ensure_ascii=False),view['ceStatus'],int(tags_manual),int(ce_manual),tag_from,ce_from,int(view.get('perfectCe',False) and view['ceStatus']=='ce'))

def _restore(connection,rid,before):
 if before is None:connection.execute('DELETE FROM reviews WHERE id=?',(rid,));return
 columns=list(before)
 connection.execute('INSERT INTO reviews ('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+') ON CONFLICT(id) DO UPDATE SET '+','.join(c+'=excluded.'+c for c in columns if c!='id'),tuple(before[c] for c in columns))

def _journal_write(path,data):
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');temp.replace(path)

def _commit(module,modules,plans):
 active=[m for m in modules if plans.get(m.LIBRARY_KIND)]
 for m in active:m.backup()
 if len(active)<=11:
  with active[0].connect() as connection:
   schemas={id(active[0]):'main'}
   for i,m in enumerate(active[1:],1):
    schema='peer'+str(i);connection.execute('ATTACH DATABASE ? AS '+schema,(str(m.DB),));schemas[id(m)]=schema
   connection.execute('BEGIN IMMEDIATE')
   for m in active:
    for rid,change in plans[m.LIBRARY_KIND].items():write(connection,schemas[id(m)],rid,change['values'])
  return
 # SQLite permits ten attached databases. Larger syncs use a recoverable journal.
 root=module.PARENT_LIBRARY or module;folder=root.DB.parent/'backups';folder.mkdir(exist_ok=True)
 journal=folder/('review-sync-pending-'+uuid.uuid4().hex+'.json')
 data={'state':'pending','libraries':[{'id':m.LIBRARY_KIND,'path':str(m.DB.absolute()),'rows':plans[m.LIBRARY_KIND]} for m in active]};_journal_write(journal,data)
 try:
  for m in active:
   with m.connect() as c:
    for rid,change in plans[m.LIBRARY_KIND].items():write(c,'main',rid,change['values'])
 except Exception:
  for m in active:
   with m.connect() as c:
    for rid,change in plans[m.LIBRARY_KIND].items():_restore(c,rid,change['before'])
  data['state']='rolled-back';_journal_write(journal,data);journal.replace(folder/('review-sync-rolled-back-'+uuid.uuid4().hex+'.json'));raise
 data['state']='completed';_journal_write(journal,data);journal.replace(folder/('review-sync-completed-'+uuid.uuid4().hex+'.json'))

def recover_pending_reviews(module):
 root=module.PARENT_LIBRARY or module;folder=root.DB.parent/'backups';pending=list(folder.glob('review-sync-pending-*.json')) if folder.exists() else []
 if not pending:return 0
 modules={m.LIBRARY_KIND:m for m in contexts(root)}
 for path in pending:
  data=json.loads(path.read_text(encoding='utf-8'))
  if data['state']=='pending':
   for item in data['libraries']:
    m=modules[item['id']]
    if str(m.DB.absolute())!=item['path']:raise ValueError('跨库保存恢复路径不匹配')
    with m.LOCK,m.connect() as c:
     for rid,change in item['rows'].items():
      current=c.execute('SELECT * FROM reviews WHERE id=?',(rid,)).fetchone();current=dict(current) if current else None
      columns='tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status,tags_manual,ce_manual,tag_sync_from,ce_sync_from'.split(',')
      if len(change['values'])==13:columns.append('perfect_ce')
      expected={'id':rid,'perfect_ce':0,**dict(zip(columns,change['values']))}
      if change['before'] is not None:change['before'].setdefault('perfect_ce',0)
      if current!=change['before'] and current!=expected:raise ValueError('跨库保存恢复检测到后续修改，请先核对备份，未覆盖该条记录')
      _restore(c,rid,change['before'])
  path.replace(folder/('review-sync-recovered-'+uuid.uuid4().hex+'.json'))
 return len(pending)

def save_review(module,item):
 sync_tags=item.get('syncTags',False)
 if type(sync_tags) is not bool:raise ValueError('流派同步开关必须为布尔值')
 with LOCK,(module.PARENT_LIBRARY or module).LOCK:
  modules=contexts(module)
  with contextlib.ExitStack() as stack:
   for context in modules:stack.enter_context(context.LOCK)
   tags,ce,notes,reviewed,confirmed,ce_status=module.validate(item)
   origin=module.BYID[item['id']];sig=signature(origin);stamp=module.now();old=module.edit(item['id']);version=old['version'] if old else 0
   if item['version']!=version:raise VersionConflict('这条记录已在另一个页面更新，请刷新后再修改')
   before=module.view(origin,old);stored_ce_status=old['ce_status'] if old else 'unknown'
   perfect_only=item.get('perfectOnly') is True
   if perfect_only and item.get('ceExplicit'):
    ce=ce_status=='ce'
   if not perfect_only and (before.get('illegalCe') or before.get('darkModifiedCe')) and ce_status!='ce' and item.get('ceExplicit') is not False:
    raise ValueError('自动判定的非法CE或暗改CE不能改为非CE或未判断；可查看检测依据')
   if item.get('ceExplicit') is False or before.get('ceDerived') and ce_status==before['ceStatus'] and not item.get('ceExplicit',False):ce_status=stored_ce_status;ce=ce_status=='ce'
   added=[t for t in tags if t not in before['tags']];removed=set(before['tags'])-set(tags)
   perfect=bool((old.get('perfect_ce',False) if old else False) if item.get('ceExplicit') is False else item.get('perfectCe',before.get('manualPerfectCe',False))) and ce_status=='ce'
   tags_changed=bool(added or removed);ce_changed=bool(item.get('ceExplicit')) or (ce_status!=stored_ce_status or perfect!=before.get('manualPerfectCe',False))
   source={**before,'tags':tags,'ceStatus':ce_status,'perfectCe':perfect,'notes':notes,'reviewed':reviewed,'confirmedTags':confirmed}
   plans={module.LIBRARY_KIND:{item['id']:{'before':old,'values':values(source,version+1,stamp,before['tagsManuallyEdited'] or tags_changed,before['ceManuallyEdited'] or ce_changed,'' if tags_changed else before['tagSyncFrom'],'' if ce_changed else before['ceSyncFrom'])}}}
   ce_written=[];changed=[];protected_tags=0;protected_ce=0;tag_count=0;ce_count=0;source_key=module.LIBRARY_KIND+':'+item['id']
   if sig is not None and (tags_changed and sync_tags or ce_changed):
    for context in modules:
     matches=index(context).get(sig,[]);stored_rows=context.edits(matches)
     for rid in matches:
      if context is module and rid==item['id']:continue
      candidate=context.BYID[rid];stored=stored_rows.get(rid);previous=context.view(candidate,stored);new=dict(previous);tag_write=False;ce_write=False
      if tags_changed and sync_tags:
       if previous['tagsManuallyEdited']:protected_tags+=1
       else:
        new_tags=[t for t in previous['tags'] if t not in removed];new_tags.extend(t for t in added if t not in new_tags);new_tags=context.normalize_tags(new_tags,candidate['alias'])
        if len(new_tags)<=20 and new_tags!=previous['tags']:
         new['tags']=new_tags;new['confirmedTags']=list(dict.fromkeys([t for t in previous['confirmedTags'] if t in new_tags]+context.auto_confirmed_tags(new_tags,candidate['alias'])));new['reviewed']=bool(new_tags) and len(new['confirmedTags'])==len(new_tags);tag_write=True
      if ce_changed and candidate['identity']=='队友':
       if previous['ceManuallyEdited'] or (previous.get('illegalCe') or previous.get('darkModifiedCe')) and ce_status!='ce':protected_ce+=1
       elif previous['ceStatus']!=ce_status or previous.get('perfectCe',False)!=perfect:new['ceStatus']=ce_status;new['perfectCe']=perfect;ce_write=True
      if not(tag_write or ce_write):continue
      plans.setdefault(context.LIBRARY_KIND,{})[rid]={'before':stored,'values':values(new,previous['version']+1,stamp,previous['tagsManuallyEdited'],previous['ceManuallyEdited'],source_key if tag_write else previous['tagSyncFrom'],source_key if ce_write else previous['ceSyncFrom'])}
      if ce_write:ce_written.append((context,rid))
      tag_count+=int(tag_write);ce_count+=int(ce_write);changed.append((context,rid))
   _commit(module,modules,plans)
   import ce_tags
   if item.get('ceExplicit'):ce_written.append((module,item['id']))
   for context in modules:ce_tags.mark_manual(context,[rid for target,rid in ce_written if target is context])
   result=module.view(origin,module.edit(item['id']),True)
   if changed or protected_tags or protected_ce:
    result['loadoutSync']={'tagsUpdated':tag_count,'ceUpdated':ce_count,'protectedTags':protected_tags,'protectedCe':protected_ce,'records':[{key:record[key] for key in ('id','library','tags','confirmedTags','autoConfirmedTags','reviewed','partial','reviewStatus','version','ce','ceStatus','perfectCe','notes','updated','modified','tagsManuallyEdited','ceManuallyEdited','tagSyncFrom','ceSyncFrom')} for record in (context.view(context.BYID[rid],context.edit(rid)) for context,rid in changed)]}
   result['reviewSourceChanged']=bool(tags_changed or ce_changed)
   if result['reviewSourceChanged']:
    result['reviewSourceChangedKeys']=list(dict.fromkeys([module.LIBRARY_KIND+':'+item['id']]+[context.LIBRARY_KIND+':'+rid for context,rid in changed]))
   return result
