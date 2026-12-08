"""Explicit per-record Steam links and account-level CE source reconciliation."""
import contextlib,threading,json
import player_library as book
from ce_labels import kind as ce_kind
LOCK=threading.RLock()

def supplement_many(module,items):
 """Fill verified empty links, backing up and reconciling once per batch."""
 from libraries import main,context
 if not isinstance(items,list) or not 1<=len(items)<=32:raise ValueError('每批需提供1～32个账号')
 root=main(module);groups={};errors=[];written=[];seen=set()
 for item in items:
  rid=item.get('id') if isinstance(item,dict) else None
  try:
   if not isinstance(rid,str) or rid in seen:raise ValueError('人员编号缺失或重复')
   seen.add(rid);library,raw=rid.split('::',1) if '::' in rid else ('current',rid);instance=context(root,library)
   sid=book.steam_id(item.get('steamId',''))
   if raw not in instance.BYID:raise ValueError('人员记录不存在')
   groups.setdefault(library,(instance,[]))[1].append((rid,raw,sid))
  except (ValueError,TypeError) as exc:errors.append({'id':rid,'error':str(exc)})
 changed=False
 for instance,rows in groups.values():
  with instance.LOCK:
   accepted=[]
   for wire,raw,sid in rows:
    old=instance.BYID[raw].get('steamId','')
    if old and str(old)!=sid:errors.append({'id':wire,'error':'已有不同的Steam账号，保留原链接，不自动覆盖'})
    elif old:written.append({'id':wire,'steamId':sid})
    else:accepted.append((wire,raw,sid))
   if accepted:
    instance.backup()
    with instance.connect() as c:
     for wire,raw,sid in accepted:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(raw,sid,'https://steamcommunity.com/profiles/'+sid+'/',instance.now()))
    instance.load_additions();changed=True
    written.extend({'id':wire,'steamId':sid} for wire,raw,sid in accepted)
 if changed:sync(root)
 return {'written':written,'errors':errors}

def sync(module):
 from libraries import main,contexts
 from ce_library_service import audit,ensure
 import ce_library,ce_tags
 ensure(module);ce_snapshot=ce_library.snapshot()
 from encounters import invalidate
 invalidate()
 root=main(module);sources={};pending_notes=book.record_notes()
 with LOCK,root.LOCK:
  book.select_store(root)
  for instance in contexts(root):
   with instance.LOCK,ce_tags.batch(instance):
    linked=[r for r in instance.DATA if r.get('steamId')]
    edits=instance.edits({r['id'] for r in linked})
    for r in linked:
     try:sid=book.steam_id(r['steamId'])
     except ValueError:continue
     if r['id'] in pending_notes:book.merge_record_note(r['id'],sid)
     evidence=audit(r);saved=edits.get(r['id']) or {};kind=None
     tags=instance.normalize_tags(json.loads(saved['tags']) if saved and (saved.get('tags_manual',1) or saved.get('tag_sync_from')) else r['baseTags'],r['alias'])
     judgment=ce_library.evaluate(r,evidence,current=ce_snapshot,tags=tags)
     import ce_tags
     initial=ce_tags.initial(instance,r,judgment)
     editable=ce_tags.resolve(initial,saved,apply_policy=False)
     kind=ce_kind(illegal=evidence.get('visibleIllegalCe',evidence.get('illegalCe',False)),dark=evidence.get('darkModifiedCe'),perfect=editable['perfect'],suspected=editable['suspected'])
     if kind:sources[instance.LIBRARY_KIND+':'+r['id']]={'steamId':sid,'ceKind':kind,'name':r['name'],'date':r['date'],'library':instance.LIBRARY_KIND,'libraryName':instance.LIBRARY_TITLE,'recordId':r['id'],'manualCe':bool(initial.get('manualOverride') or saved.get('ce_manual') or saved.get('ce_sync_from'))}
  result=book.reconcile_sources(sources)
  from steam_profiles import start
  start(root,{str(r['steamId']) for instance in contexts(root) for r in instance.DATA if r.get('steamId')})
  return result

def save_link(module,item,query):
 from libraries import selected,context,locate
 ids=selected(module,query);rid=item.get('id','')
 if not isinstance(rid,str):raise ValueError('记录编号无效')
 if len(ids)>1:instance,rid=locate(module,rid,ids)
 else:instance=context(module,ids[0]);rid=rid.split('::')[-1]
 if rid not in instance.BYID:raise ValueError('人员记录不存在')
 value=item.get('value','')
 if not isinstance(value,str):raise ValueError('Steam链接格式不正确')
 resolved=book.resolve(value) if value.strip() else None
 book.select_store(module)
 with instance.LOCK:
  old_sid=instance.BYID[rid].get('steamId','')
  if item.get('onlyIfEmpty'):
   if not resolved:raise ValueError('补充账号不能清除已有链接')
   if old_sid and str(old_sid)!=resolved['steamId']:raise ValueError('已有不同的Steam账号，保留原链接，不自动覆盖')
  if not resolved and old_sid:
   old_note=book.account_note(old_sid)['notes'];pending=book.record_note(rid)['notes'];book.record_note(rid,' '.join(dict.fromkeys((pending+' '+old_note).split())))
  instance.backup()
  with instance.connect() as c:
   if resolved:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(rid,resolved['steamId'],resolved['profileUrl'],instance.now()))
   else:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(rid,'','',instance.now()))
  instance.load_additions()
  book.select_store(module)
  book.merge_account_notes(old_sid,instance.BYID[rid].get('steamId',''))
  book.merge_record_note(rid,instance.BYID[rid].get('steamId',''))
 report=sync(module);row=instance.view(instance.BYID[rid],instance.edit(rid),True)
 if len(ids)>1:
  from libraries import qualify
  row['id']=qualify(instance.LIBRARY_KIND,rid)
 return {'record':row,'playerLibrary':report}

def player_note(module,item,query):
 from libraries import main,selected,context,locate
 root=main(module);rid=item.get('id',query.get('id',[''])[0]);book.select_store(root)
 if not isinstance(rid,str):raise ValueError('记录编号无效')
 owner=item.get('liveOwner',query.get('liveOwner',[''])[0]);mid=item.get('liveMatch',query.get('liveMatch',[''])[0])
 if owner and mid:
  import live_assistant as live,live_web
  with live.LOCK,root.LOCK:
   raw=rid.split('::')[-1]
   if raw.rsplit(':',1)[0]!=mid:raise ValueError('记录不属于本场')
   record=live_web.view(root,owner,mid,int(raw.rsplit(':',1)[1]));sid=record.get('steamId','')
 else:
  ids=selected(module,query)
  if len(ids)>1:instance,raw=locate(module,rid,ids)
  else:instance=context(module,ids[0]);raw=rid.split('::')[-1]
  if raw not in instance.BYID:raise ValueError('人员记录不存在')
  sid=instance.BYID[raw].get('steamId','')
 value=item.get('notes');base=item.get('baseNotes')
 if sid:
  if value is not None and item.get('unlinked'):
   book.record_note(raw,value,base);book.merge_record_note(raw,sid);result=book.account_note(sid)
  else:
   book.merge_record_note(raw,sid);result=book.account_note(sid,value,base)
 else:result=book.record_note(raw,value,base)
 return {**result,'recordId':rid,'steamId':sid}
