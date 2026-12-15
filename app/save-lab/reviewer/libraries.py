"""Named libraries, selected-library views, and reversible person/match operations."""
import contextlib,copy,hashlib,importlib.util,io,json,sqlite3,sys,threading,uuid
from pathlib import Path
from urllib.parse import urlencode

CACHE={}
DEFINITIONS={}

def invalidate(module):
 root=main(module);prefix=str(root.DB.absolute())
 for key in list(DEFINITIONS):
  if key[0]==prefix:DEFINITIONS.pop(key,None)

def main(module):return module.PARENT_LIBRARY or module

def definitions(module):
 root=main(module)
 key=(str(root.DB.absolute()),id(root.OTHER_LIBRARY),str(root.LEGACY_ROOT),root.LIBRARY_TITLE)
 if key in DEFINITIONS:return DEFINITIONS[key]
 result=[{'id':'current','name':root.LIBRARY_TITLE,'format':'current','builtin':True}]
 if root.OTHER_LIBRARY is not None or (root.DB.parent.absolute()==(root.ROOT/'data').absolute() or root.LEGACY_ROOT.absolute()!=(root.ROOT.parent/'legacy-library').absolute()) and (root.LEGACY_ROOT/'data/records.json').is_file():
  result.append({'id':'legacy','name':'旧版库（DLC前）','format':'legacy','builtin':True})
 with root.connect() as c:
  rows=c.execute('SELECT id,name,format FROM library_registry ORDER BY created,id').fetchall()
  deleted={r['id'] for r in c.execute('SELECT id FROM deleted_libraries')}
  saved_names=c.execute("SELECT value FROM app_settings WHERE key='library_display_names'").fetchone();display_names=json.loads(saved_names['value']) if saved_names else {}
 result.extend({**dict(row),'builtin':False} for row in rows)
 result=[{**row,'name':display_names.get(row['id'],row['name'])} for row in result if row['id'] not in deleted]
 DEFINITIONS[key]=result
 return result

def context(module,library):
 root=main(module)
 if library=='current':
  if not any(d['id']=='current' for d in definitions(root)):raise ValueError('该数据库已删除')
  root.LIBRARY_TITLE=next(d['name'] for d in definitions(root) if d['id']=='current')
  return root
 if library=='legacy':
  if not any(d['id']=='legacy' for d in definitions(root)):raise ValueError('旧版库不存在')
  instance=root.legacy_context();instance.LIBRARY_TITLE=next(d['name'] for d in definitions(root) if d['id']=='legacy');return instance
 descriptor=next((d for d in definitions(root) if d['id']==library),None)
 if descriptor is None:raise ValueError('数据库不存在')
 key=(str(root.DB.resolve()),library)
 with root.LOCK:
  if key not in CACHE:
   folder=root.DB.parent/'libraries'/library/'data'
   name='nightreign_library_'+hashlib.sha256((key[0]+library).encode()).hexdigest()[:20]
   spec=importlib.util.spec_from_file_location(name,root.ROOT/'server.py');instance=importlib.util.module_from_spec(spec);sys.modules[name]=instance;spec.loader.exec_module(instance)
   instance.PARENT_LIBRARY=root
   instance.configure_library(folder/'records.json',folder,library,descriptor['name'])
   instance.PARSER_KIND=descriptor['format'];instance.initialize();CACHE[key]=instance
  instance=CACHE[key];instance.LIBRARY_TITLE=descriptor['name'];return instance

def contexts(module):return [context(module,d['id']) for d in definitions(module)]

def selection(module,value='current'):
 valid=[d['id'] for d in definitions(module)]
 if value=='all':return valid
 wanted=value.split(',') if isinstance(value,str) else []
 with main(module).connect() as c:deleted={r['id'] for r in c.execute('SELECT id FROM deleted_libraries')}
 if wanted and all(x in valid or x in deleted for x in wanted):wanted=[x for x in wanted if x in valid] or valid[:1]
 if not wanted or any(x not in valid for x in wanted):raise ValueError('请选择至少一个存在的数据库')
 return [x for x in valid if x in wanted]

def selected(module,query):return selection(module,query.get('libraries',query.get('library',[definitions(module)[0]['id']]))[0])

def delete_library(module,library,name):
 root=main(module)
 with root.LOCK:
  descriptor=next((d for d in definitions(root) if d['id']==library),None)
  if descriptor is None:raise ValueError('数据库不存在或已删除')
  if name!=descriptor['name']:raise ValueError('库名确认不一致，未删除')
  if len(definitions(root))<=1:raise ValueError('至少保留一个库，请先新建一个空库再删除最后的库')
  instance=context(root,library)
  with instance.LOCK:
   backup=snapshot_backup(instance,'before-delete-library')
   Path(backup+'.records.json').write_text(json.dumps(instance.BASE_DATA,ensure_ascii=False),encoding='utf-8')
   Path(backup+'.library.json').write_text(json.dumps({'library':descriptor,'datasetSha256':instance.SHA,'database':backup,'baseRecords':backup+'.records.json'},ensure_ascii=False,indent=2),encoding='utf-8')
   # Keep the data files and a SQLite backup for recovery; remove the library
   # from every active view/import/sync context, including the built-in slots.
   people=len(instance.DATA);matches=len({r['matchId'] for r in instance.DATA})
   with root.connect() as c:
    c.execute('INSERT INTO deleted_libraries VALUES (?,?,?,?)',(library,name,root.now(),backup))
   invalidate(root)
  remaining=definitions(root)
  with root.connect() as c:
   c.execute("UPDATE app_settings SET value=?,updated=? WHERE key='default_sync_library' AND value=?",(remaining[0]['id'],root.now(),library))
  from player_record_links import sync
  sync(root)
 return {'deletedLibrary':library,'name':name,'people':people,'matches':matches,'backup':backup,'remainingLibraries':[d['id'] for d in remaining]}

def options(module):return [{'id':d['id'],'name':d['name']} for d in definitions(module)]+[{'id':'all','name':'全部（合并查看）'}]

def create(module,name,format='auto'):
 root=main(module)
 if not isinstance(name,str) or not name.strip() or len(name.strip())>40:raise ValueError('库名应为1～40个字符')
 if format not in ('auto','current','legacy'):raise ValueError('存档格式选项无效')
 name=name.strip()
 with root.LOCK:
  if any(d['name'].casefold()==name.casefold() for d in definitions(root)):raise ValueError('已存在同名数据库')
  library='lib_'+uuid.uuid4().hex[:12];folder=root.DB.parent/'libraries'/library/'data';folder.mkdir(parents=True)
  (folder/'records.json').write_text('[]',encoding='utf-8')
  with root.connect() as c:c.execute('INSERT INTO library_registry VALUES (?,?,?,?)',(library,name,format,root.now()))
  invalidate(root);context(root,library)
 return {'id':library,'name':name,'format':format}

def rename(module,library,name):
 root=main(module)
 if not isinstance(name,str) or not name.strip() or len(name.strip())>40:raise ValueError('库名应为1～40个字符')
 name=name.strip()
 with root.LOCK:
  rows=definitions(root)
  if not any(r['id']==library for r in rows):raise ValueError('数据库不存在')
  if any(r['id']!=library and r['name'].casefold()==name.casefold() for r in rows):raise ValueError('已存在同名数据库')
  with root.connect() as c:
   old=c.execute("SELECT value FROM app_settings WHERE key='library_display_names'").fetchone();names=json.loads(old['value']) if old else {};names[library]=name
   c.execute('INSERT INTO app_settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated',('library_display_names',json.dumps(names,ensure_ascii=False),root.now()))
   c.execute('UPDATE library_registry SET name=? WHERE id=?',(name,library))
  invalidate(root);context(root,library).LIBRARY_TITLE=name
 return {'id':library,'name':name}

def catalogue(module):
 root=main(module);rows=[]
 for d in definitions(root):
  instance=context(root,d['id'])
  rows.append({**d,'matches':len({r['matchId'] for r in instance.DATA}),'people':len(instance.DATA)})
 return {'libraries':rows}

def qualify(library,rid):return rid if library=='current' else library+'::'+rid

def locate(module,rid,allowed=None):
 library,raw=rid.split('::',1) if '::' in rid else ('current',rid)
 if allowed is not None and library not in allowed:raise ValueError('记录不在所选数据库中')
 return context(module,library),raw

def combined_records(module,full=False,ids=None,queue=False):
 from ce_library_service import ensure
 from ce_library import snapshot as ce_snapshot_read
 root=main(module);ids=ids or selection(root,'all');records=[];seen=set()
 if not queue:ensure(root);ce_snapshot=ce_snapshot_read()
 for library in ids:
  instance=context(root,library)
  with instance.LOCK:
   selected_rows=[r for r in instance.DATA if r['id'] not in seen]
   for row in (instance.queue_rows(selected_rows) if queue else instance.list_views(selected_rows,instance.edits(),full,ce_snapshot)):
    row['id']=qualify(library,row['id']);records.append(row)
   seen.update(r['id'] for r in instance.DATA)
 return sorted(records,key=lambda r:(r['date'],r['id']),reverse=True)

def combined_queue(module,ids,limit):
 root=main(module);entries=[];seen=set()
 for library in ids:
  instance=context(root,library)
  with instance.LOCK:
   for row in instance.DATA:
    if row['id'] in seen:continue
    entries.append((library,instance,row))
   seen.update(row['id'] for row in instance.DATA)
 total=len(entries)
 entries.sort(key=lambda item:(item[2]['date'],qualify(item[0],item[2]['id'])),reverse=True)
 if limit:entries=entries[:limit]
 grouped={}
 for library,instance,row in entries:grouped.setdefault(library,(instance,[]))[1].append(row)
 rows=[]
 for library,(instance,records) in grouped.items():
  with instance.LOCK:queued=instance.queue_rows(records)
  for row in queued:
   row['id']=qualify(library,row['id']);rows.append(row)
 return sorted(rows,key=lambda row:(row['date'],row['id']),reverse=True),total

def snapshot_backup(instance,label):
 from library_guard import snapshot
 return str(snapshot(instance.DB,label))

def _match(instance,match_id):
 if not isinstance(match_id,str) or len(match_id)>100:raise ValueError('对局编号无效')
 rows=[r for r in instance.DATA if r['matchId']==match_id]
 if not rows:raise ValueError('未找到该场记录')
 return rows

def _scope(rows,record_id,scope):
 if scope=='records':
  if not isinstance(record_id,list) or not record_id or any(not isinstance(x,str) for x in record_id):raise ValueError('请选择人员记录')
  wanted=set(record_id);selected=[r for r in rows if r['id'] in wanted]
  if len(selected)!=len(wanted):raise ValueError('部分人员记录已不存在，请刷新后重试')
  return selected
 if scope not in ('record','match'):raise ValueError('操作范围无效')
 if scope=='match':return rows
 if not isinstance(record_id,str):raise ValueError('请选择要操作的人员记录')
 rows=[r for r in rows if r['id']==record_id.split('::')[-1]]
 if not rows:raise ValueError('人员记录不存在')
 return rows

def delete_match(module,library,match_id,record_id=None,scope="record"):
 root=main(module);source=context(root,library)
 with root.LOCK,source.LOCK:
  rows=_scope(source.DATA if scope=='records' else _match(source,match_id),record_id,scope);backup=snapshot_backup(source,'before-delete-match')
  with source.connect() as c:
   for r in rows:c.execute('INSERT INTO excluded_records VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET reason=excluded.reason,created=excluded.created',(r['id'],'manual-delete',source.now()))
  source.load_additions()
  with root.connect() as c:c.execute('INSERT INTO library_operations VALUES (?,?,?,?,?,?,?)',(uuid.uuid4().hex,'delete',library,'',match_id,'completed',json.dumps({'backup':backup})))
 return {'deletedMatches':int(not any(r['matchId']==match_id for r in source.DATA)),'deletedPeople':len(rows),'removedIds':[r['id'] for r in rows],'sourceLibrary':library,'backup':backup}

def _bundle_hash(records,tables):
 data={'records':sorted(records,key=lambda r:r['id']), 'tables':{key:sorted(rows,key=lambda r:(r.get('id',r.get('record_id','')),r.get('signature',''))) for key,rows in tables.items()}}
 return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def _target_hash(instance,ids):
 holders=','.join('?' for _ in ids)
 with instance.connect() as c:
  records=[json.loads(q['payload']) for q in c.execute('SELECT payload FROM additional_records WHERE id IN ('+holders+')',ids)]
  tables={table:[dict(q) for q in c.execute('SELECT * FROM '+table+' WHERE id IN ('+holders+')',ids)] for table in ('reviews','system_initials','relic_raw_details','relic_audits','record_accounts')}
  tables['loadout_versions']=[dict(q) for q in c.execute('SELECT * FROM loadout_versions WHERE record_id IN ('+holders+')',ids)]
 return _bundle_hash(records,tables)

def move_match(module,source_id,target_id,match_id,record_id=None,scope="record"):
 root=main(module)
 if source_id==target_id:raise ValueError('目标库与来源库相同')
 source=context(root,source_id);target=context(root,target_id)
 with root.LOCK,contextlib.ExitStack() as stack:
  for instance in sorted({id(source):source,id(target):target}.values(),key=lambda m:m.LIBRARY_KIND):stack.enter_context(instance.LOCK)
  rows=_scope(source.DATA if scope=='records' else _match(source,match_id),record_id,scope);target.load_additions();ids=[r['id'] for r in rows];recovered=None
  if any(r['id'] in target.BYID for r in rows):
   with root.connect() as c:pending=[dict(q) for q in c.execute("SELECT * FROM library_operations WHERE kind='move' AND source_library=? AND target_library=? AND match_id=? AND state IN ('prepared','copied')",(source_id,target_id,match_id))]
   for operation_row in reversed(pending):
    meta=json.loads(operation_row['payload'])
    if set(meta.get('recordIds',[]))==set(ids) and meta.get('expectedTargetHash')==_target_hash(target,ids):recovered=operation_row['id'];break
   if recovered is None:raise ValueError('目标库已有所选人员记录，未覆盖任何记录')
  backups={'source':snapshot_backup(source,'before-move-source'),'target':snapshot_backup(target,'before-move-target')}
  ids=[r['id'] for r in rows];holders=','.join('?' for _ in ids)
  with source.connect() as c:
   copies={table:[dict(q) for q in c.execute('SELECT * FROM '+table+' WHERE id IN ('+holders+')',ids)] for table in ('reviews','system_initials','relic_raw_details','relic_audits','record_accounts')}
   copies['loadout_versions']=[dict(q) for q in c.execute('SELECT * FROM loadout_versions WHERE record_id IN ('+holders+')',ids)]
  operation=uuid.uuid4().hex
  incoming=[]
  for r in rows:
   record=copy.deepcopy(r);record['recordSource']='library-move';record['transferOperation']=operation;incoming.append(record)
  journal={**backups,'recordIds':ids,'expectedTargetHash':_bundle_hash(incoming,copies)}
  with root.connect() as c:c.execute('INSERT INTO library_operations VALUES (?,?,?,?,?,?,?)',(operation,'move',source_id,target_id,match_id,'prepared',json.dumps(journal)))
  # Copy and commit first. A failure before source exclusion can duplicate a match, never lose it.
  with target.connect() as c:
   c.execute('DELETE FROM loadout_versions WHERE record_id IN ('+holders+')',ids)
   for record in incoming:
    r=record
    c.execute('INSERT INTO additional_records VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,source_sha=excluded.source_sha,imported_at=excluded.imported_at',(r['id'],json.dumps(record,ensure_ascii=False),r.get('sourceSaveSha256','moved:'+operation),target.now()))
   for table in copies:
    for row in copies[table]:
     columns=list(row);keys=('record_id','signature') if table=='loadout_versions' else ('id',);c.execute('INSERT INTO '+table+' ('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+') ON CONFLICT('+','.join(keys)+') DO UPDATE SET '+','.join(k+'=excluded.'+k for k in columns if k not in keys),tuple(row[k] for k in columns))
   # A move back into a library must not resurrect its stale review if the active copy had none.
   for table in copies:
    if table=='loadout_versions':continue
    copied={r['id'] for r in copies[table]}
    for rid in ids:
     if rid not in copied:c.execute('DELETE FROM '+table+' WHERE id=?',(rid,))
   for mid in {r['matchId'] for r in rows}:
    if c.execute('SELECT 1 FROM excluded_matches WHERE match_id=?',(mid,)).fetchone():
     hidden={r['id'] for r in target.BASE_DATA if r['matchId']==mid}
     hidden.update(q['id'] for q in c.execute("SELECT id FROM additional_records WHERE json_extract(payload,'$.matchId')=?",(mid,)))
     for rid in hidden-set(ids):c.execute('INSERT OR IGNORE INTO excluded_records VALUES (?,?,?)',(rid,'previous-whole-match-exclusion',target.now()))
    c.execute('DELETE FROM excluded_matches WHERE match_id=?',(mid,))
   for rid in ids:c.execute('DELETE FROM excluded_records WHERE id=?',(rid,))
  with root.connect() as c:
   c.execute("UPDATE library_operations SET state='copied' WHERE id=?",(operation,))
   if recovered:c.execute("UPDATE library_operations SET state='retried' WHERE id=?",(recovered,))
  target.load_additions()
  with source.connect() as c:
   for rid in ids:c.execute('INSERT INTO excluded_records VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET reason=excluded.reason,created=excluded.created',(rid,'moved:'+target_id,source.now()))
  source.load_additions()
  with root.connect() as c:c.execute("UPDATE library_operations SET state='completed' WHERE id=?",(operation,))
 return {'movedMatches':int(not any(r['matchId']==match_id for r in source.DATA)),'movedPeople':len(rows),'sourceLibrary':source_id,'targetLibrary':target_id,'matchId':match_id,'backups':backups}

def batch_operation(module,item):
 root=main(module);kind=item.get('kind');items=item.get('records');target_id=item.get('targetLibrary');scope=item.get('scope','record')
 if kind not in ('move','delete') or scope not in ('record','match'):raise ValueError('批量操作无效')
 if not isinstance(items,list) or not items or len(items)>50000:raise ValueError('请选择要处理的记录（最多50000条）')
 with root.LOCK:
  groups={}
  for row in items:
   if not isinstance(row,dict):raise ValueError('记录格式无效')
   source=context(root,row.get('library'));rid=row.get('id')
   if not isinstance(rid,str) or rid not in source.BYID:raise ValueError('部分记录已不存在，请刷新后重试')
   picked=[source.BYID[rid]] if scope=='record' else _match(source,source.BYID[rid]['matchId'])
   groups.setdefault(source.LIBRARY_KIND,set()).update(r['id'] for r in picked)
  if kind=='move':
   target=context(root,target_id);target.load_additions();seen=set()
   for library,ids in groups.items():
    if library==target_id:raise ValueError('选中记录包含目标库中的记录，请取消勾选这些记录')
    if ids.intersection(target.BYID) or ids.intersection(seen):raise ValueError('目标库或所选来源之间存在重复人员记录，未移动任何记录')
    seen.update(ids)
  completed=[];count=0
  try:
   for library,ids in groups.items():
    result=move_match(root,library,target_id,'batch',sorted(ids),'records') if kind=='move' else delete_match(root,library,'batch',sorted(ids),'records')
    count+=result['movedPeople' if kind=='move' else 'deletedPeople'];completed.append(library)
  except Exception as error:
   if completed:raise ValueError(f'已完成{count}条记录；其余未完成，请刷新后重新选择。原因：{error}') from error
   raise
 return {'processedPeople':count,'completedLibraries':completed}

def combined_get(handler,module,p,q,ids):
 from statistics_report import statistics_selection,export_bundle,export_workbook,personnel_rows,csv_content
 from ce_consistency import ce_conflicts
 root=main(module);instances=[context(root,x) for x in ids]
 if p.path=='/api/record':
  rid=q.get('id',[''])[0];instance,raw=locate(root,rid,ids)
  if raw not in instance.BYID:return handler.send(404,{'error':'记录不存在'})
  from loadout_versions import select as select_loadout
  row=instance.view(select_loadout(instance.BYID[raw],q.get('loadout',[''])[0]),instance.edit(raw),True);row['id']=qualify(instance.LIBRARY_KIND,raw);return handler.send(200,row)
 if p.path=='/api/bootstrap':
  limit=module.queue_limit(q);rows,total=combined_queue(root,ids,limit) if limit else (combined_records(root,ids=ids,queue=True),None)
  if total is None:total=len(rows)
  return handler.send(200,{'dataset':hashlib.sha256(''.join(i.SHA+i.LIBRARY_KIND for i in instances).encode()).hexdigest(),'records':rows,'roles':list(dict.fromkeys(r['role'] for r in rows)),'library':'all' if len(ids)==len(definitions(root)) else 'selection','libraryTitle':'＋'.join(i.LIBRARY_TITLE for i in instances),'libraries':options(root),'selectedLibraryIds':ids,'recordCount':total})
 if p.path=='/api/health':return handler.send(200,{'application':root.APP,'dataset':root.SHA,'records':len(combined_records(root,ids=ids))})
 if p.path=='/api/ce-conflicts':
  dismissed={}
  for instance in instances:
   for key,members in instance.dismissed_groups().items():dismissed[key]=list(set(dismissed.get(key,[]))|set(members))
  return handler.send(200,ce_conflicts(combined_records(root,ids=ids),dismissed))
 def backup():return {'application':'nightreign-multi-library-backup-v1','libraryDefinitions':definitions(root),'libraries':{i.LIBRARY_KIND:i.snapshot() for i in instances}}
 if p.path=='/api/backup':return handler.send(200,backup())
 if p.path=='/api/import-history':
  imports=[]
  for instance in instances:
   with instance.connect() as c:imports.extend({'filename':r['filename'],'created':r['created'],'libraryName':instance.LIBRARY_TITLE,**json.loads(r['report'])} for r in c.execute('SELECT * FROM save_imports ORDER BY created DESC LIMIT 30'))
  return handler.send(200,{'imports':sorted(imports,key=lambda r:r['created'],reverse=True)})
 from statistics_cache import get as statistics_snapshot
 records,report=statistics_snapshot(root,q,ids,details=p.path in ('/api/export','/api/statistics-workbook','/api/statistics-bundle'))
 if p.path=='/api/statistics-report':return handler.send(200,report)
 if p.path=='/api/statistics-workbook':return handler.send(200,export_workbook(records,report),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','nightreign-selected-libraries.xlsx')
 if p.path=='/api/statistics-bundle':return handler.send(200,export_bundle(records,backup(),report),'application/zip','nightreign-selected-libraries.zip')
 if p.path=='/api/export':
  rows=personnel_rows(records);return handler.send(200,csv_content(list(rows[0]),[list(r.values()) for r in rows]) if rows else b'','text/csv; charset=utf-8','nightreign-selected-personnel.csv')
 if p.path=='/api/statistics':
  table=report['tables'][1];rows=[r for r in table['rows'] if r[0]=='全部'];return handler.send(200,csv_content(table['headers'],rows,[i for i,h in enumerate(table['headers']) if '率' in h]),'text/csv; charset=utf-8','nightreign-selected-styles.csv')
 return handler.send(404,{'error':'所选库视图不支持此操作'})

def dispatch_post(handler,module,p,q,body):
 """Forward to the chosen context without rereading a consumed request body."""
 root=main(module);ids=selected(root,q)
 if p.path=='/api/import-save':
  target=q.get('targetLibrary',[ids[0] if len(ids)==1 else ''])[0]
  if not target:raise ValueError('请选择存档导入目标库')
  target=context(root,target)
 elif p.path=='/api/review':
  item=json.loads(body)
  if len(ids)>1:target,rid=locate(root,str(item.get('id','')),ids)
  else:target=context(root,ids[0]);rid=str(item.get('id',''))
  item['id']=rid;body=json.dumps(item).encode()
 elif p.path=='/api/ce-conflicts/dismiss' and len(ids)>1:
  from ce_consistency import group_members
  item=json.loads(body);key=item.get('key');dismiss=item.get('dismiss',True);records=combined_records(root,ids=ids)
  if not isinstance(key,str) or not key.startswith(('name:','steam:')) or type(dismiss) is not bool:raise ValueError('检查分组无效')
  members=group_members(records,key)
  if not members:raise ValueError('检查分组没有对应记录')
  root.backup()
  for library in ids:
   instance=context(root,library)
   with instance.connect() as c:
    if dismiss:c.execute('INSERT INTO ce_conflict_dismissals (key,updated,member_ids) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET updated=excluded.updated,member_ids=excluded.member_ids',(key,root.now(),json.dumps(sorted(members))))
    else:c.execute('DELETE FROM ce_conflict_dismissals WHERE key=?',(key,))
  handler.send(200,{'saved':True});return True
 else:
  if len(ids)!=1:raise ValueError('请先选择具体数据库')
  target=context(root,ids[0])
 if target is root:return False
 handler.path=p.path;handler.rfile=io.BytesIO(body);handler.headers.replace_header('Content-Length',str(len(body)))
 original_send=handler.send
 def send(status,value,*args):
  if p.path=='/api/review' and len(ids)>1 and status==200 and isinstance(value,dict) and 'id' in value:value={**value,'id':qualify(target.LIBRARY_KIND,value['id'])}
  return original_send(status,value,*args)
 handler.send=send
 try:target.Handler.do_POST(handler)
 finally:handler.send=original_send
 return True
