"""Adapt a live draft to the existing full equipment-review page, without statistical rows."""

import copy,json,uuid

from urllib.parse import parse_qs,urlsplit

from tag_policy import auto_confirmed_tags

from save_importer import ALIASES



def revision(root,owner,mid):

 import hashlib

 from libraries import contexts

 import player_library as book

 book.select_store(root)

 import rule_store,effective_rules

 paths=[book.path(),rule_store.path(),effective_rules.path()]

 for module in contexts(root):paths.extend([module.DB,module.DB.with_name(module.DB.name+'-wal')])

 # SQLite WAL and atomically replaced JSON both change this cheap revision.

 values=[]

 for path in paths:

  try:stat=path.stat();values.append((str(path),stat.st_mtime_ns,stat.st_size))

  except FileNotFoundError:pass

 return hashlib.sha256(json.dumps([owner,mid,values]).encode()).hexdigest()



def view(root,owner,mid,seat,shared=None):

 import live_assistant as live

 state=shared['state'] if shared else live.round_state(root,owner,mid);row=next((p for p in state['players'] if p['person']['seat']==seat),None)

 if row is None:raise ValueError('尚未收到这一局的队员配装，请稍后刷新')

 p=row['person'];d=row['draft'];snapshot=shared['snapshot'] if shared else json.loads(live._round(root,owner,mid)['payload']);meta=snapshot['result'].get('record',{})

 final=row.get('finalRecord');r=copy.deepcopy(final or p.get('equipment') or {})

 pending=not final

 if final:

  # Native drafts may predate a later web edit; display the authoritative final record.

  tags=final['tags'];confirmed=final['confirmedTags'];manual=final.get('manualCeStatus',final['ceStatus']);perfect=final.get('manualPerfectCe',final.get('perfectCe',False));notes=final['notes']

 else:

  tags=d['tags'];confirmed=d['confirmedTags'];manual=d['ceStatus'];perfect=bool(d['perfectCe'] and manual=='ce');notes=d['notes']

 manual='ce' if manual=='ce' else 'unknown'

 sid=(final.get('steamId','') if final else d.get('steamId')) or (owner if p['identity']=='本人' else '')

 from steam_profiles import names

 import player_library as book

 book.select_store(root)

 with book.LOCK:account_data=shared['accounts'] if shared else book._read()

 nicknames=shared['names'] if shared else names(root)

 account={**account_data.get('players',{}).get(sid,{}),**account_data.get('accountPreferences',{}).get(sid,{})}

 r.update(id=mid+':'+str(seat),matchId=mid,seat=seat,rosterId=p['rosterId'],name=p['name'],role=p['role'],alias=ALIASES[p['role']],identity=p['identity'],

  date=meta.get('date',r.get('date','')),boss=meta.get('boss',r.get('boss','')),depth=meta.get('depth',r.get('depth',0)),

  level=p.get('level',r.get('level','—')),color={1:'蓝',2:'绿',3:'红'}.get(p['rosterId'],'未知'),

  liveOwner=owner,liveMatch=mid,liveRecordVersion=row['recordVersion'],livePending=pending,version=row['version'],

  liveRoundState=state['round']['state'],library=row['library'],libraryName='进行中对局' if pending else '本场已归档',

  steamId=final.get('steamId',sid) if final else sid,steamName=nicknames.get(sid,'') or account.get('steamName',''),steamLinkManual=False,

  tags=list(tags),baseTags=list(p.get('systemStyles',[])),confirmedTags=list(confirmed),autoConfirmedTags=auto_confirmed_tags(tags,ALIASES[p['role']]),

  ceStatus=manual,manualCeStatus=manual,ce=manual=='ce',manualPerfectCe=perfect,perfectCe=perfect,notes=notes,accountNotes=account.get('notes','') if sid else account_data.get('recordNotes',{}).get(mid+':'+str(seat),{}).get('notes',d.get('accountNotes') or ''),

  updated=state['round']['updated'],approvalId='',variantStatus='无',evidence=p.get('styleEvidence',[]),relicStatus=p.get('relicStatus','未完整解析'),

  relicAudit=r.get('relicAudit') or p.get('audit'),ceLibraryMatches=p.get('ceLibraryMatches',0),ceVerdictReasons=p.get('ceReasons',[]))

 if final:

  for key in ('level','name','date','boss','depth','baseTags','evidence','relicStatus','ceLibraryMatches','ceVerdictReasons','variantStatus'): 

   if key in final:r[key]=copy.deepcopy(final[key])

 if pending:

  r.update(win=None,minutes=None,durationMs=None,interrupted=False,result='进行中')

  r['relics']=copy.deepcopy(p.get('relics',r.get('relics',[])))

  r.setdefault('weapons',[]);r.setdefault('talismans',[])

  while len(r['weapons'])<6:r['weapons'].append({'slot':len(r['weapons'])+1,'name':'未读取','empty':True,'skill':'','spells':[],'positive':[],'negative':[]})

  while len(r['relics'])<6:r['relics'].append({'slot':len(r['relics'])+1,'kind':'普通' if len(r['relics'])<3 else '深夜','empty':False,'unavailable':True,'positive':[],'negative':[]})

 r['steamProfileUrl']='https://steamcommunity.com/profiles/'+r['steamId']+'/' if r['steamId'] else ''

 r['illegalCe']=bool(p.get('illegalCe') if not final else final.get('illegalCe'))

 r['darkModifiedCe']=bool((p.get('darkModifiedCe') if not final else final.get('darkModifiedCe')) and not r['illegalCe'])

 from ce_marking import audit_flags
 marks=audit_flags({'visibleIllegalCe':r['illegalCe'],'darkModifiedCe':r['darkModifiedCe']})
 r['illegalCe']=marks['visibleIllegalCe'];r['darkModifiedCe']=marks['darkModifiedCe']
 r['ceLocked']=r['illegalCe'] or r['darkModifiedCe'];r['ceDerived']=r['ceLocked']

 r['effectiveAudit']=(final.get('effectiveAudit') if final else p.get('ceEvaluation',{}).get('effectiveAudit'))

 r['automaticPerfectCe']=bool(p.get('automaticPerfectCe') if not final else final.get('automaticPerfectCe'))

 explicit_ce=bool(set(d.get('explicitFields',[])) & {'ceStatus','perfectCe'})
 from ce_marking import flags as marking_flags
 marking=marking_flags()
 if not final and not explicit_ce:
  r['manualPerfectCe']=bool(r['manualPerfectCe'] and marking['perfect'])
  r['automaticPerfectCe']=bool(r['automaticPerfectCe'] and marking['perfect'])
  if not marking['suspected'] and not r['manualPerfectCe']:manual='unknown';r['ceStatus']='unknown';r['ce']=False

 r['perfectCe']=bool(final.get('perfectCe')) if final else (r['manualPerfectCe'] if explicit_ce else r['manualPerfectCe'] or r['automaticPerfectCe'])

 if r['ceLocked'] or r['perfectCe']:r['ceStatus']='ce';r['ce']=True;r['ceDerived']=True

 r['suspectedCe']=bool(final.get('suspectedCe')) if final else bool(not r['perfectCe'] and not r['ceLocked'] and (manual=='ce' if explicit_ce else manual=='ce' or p.get('suspectedCe')))

 if r['suspectedCe']:r['ceStatus']='ce';r['ce']=True

 if not r['ceLocked']:r['manualCeStatus']=r['ceStatus'];r['manualPerfectCe']=r['perfectCe']

 from ce_labels import labels as ce_labels

 r['ceKinds']=ce_labels(r)

 r['reviewed']=bool(tags) and set(tags)<=set(confirmed);r['partial']=bool(confirmed) and not r['reviewed'];r['reviewStatus']='complete' if r['reviewed'] else 'partial' if r['partial'] else 'pending'

 r['modified']=set(tags)!=set(r['baseTags']);r['tagsManuallyEdited']='tags' in d.get('explicitFields',[]);r['ceManuallyEdited']='ceStatus' in d.get('explicitFields',[])

 r['relicSearch']='\n'.join(t for q in r['relics'] for t in q.get('positive',[])+q.get('negative',[]))

 r['equipmentSearch']='\n'.join(t for q in r['weapons'] for t in q.get('positive',[])+q.get('negative',[]))+'\n'+'\n'.join(t.get('text','') for t in r['talismans'])

 r['weaponSearch']='\n'.join(q['name'] for q in r['weapons']);r['wasRepaired']=False

 from encounters import counts

 r['encounterCount']=counts(root).get(str(r.get('steamId','')),0) if r.get('identity')!='本人' else 0

 r['mode']=meta.get('mode',2);r['modeName']='深夜' if r['mode']==2 else '普通';r['playerCount']=len(state['players'])

 r['liveBase']={'tags':list(tags),'confirmedTags':list(confirmed),'notes':notes}

 from relic_display import present_relics

 r['relics']=present_relics(r['relics'])

 return r



def get(root,route,query):

 import live_assistant as live

 from player_library import steam_id

 if route.endswith('/connected-bootstrap'):return connected_view(root,query)

 owner=steam_id(query.get('owner',[''])[0]);mid=query.get('matchId',[''])[0]

 if route.endswith('/web-revision'):return {'revision':revision(root,owner,mid)}

 if route.endswith('/web-record'):

  rid=query.get('id',[''])[0]

  if rid.rsplit(':',1)[0]!=mid:raise ValueError('队员不属于本场')

  return view(root,owner,mid,int(rid.rsplit(':',1)[1]))

 state=live.round_state(root,owner,mid)

 if not state['round']:raise ValueError('正在等待助手同步本场配装，请稍后刷新')

 import player_library as book

 from steam_profiles import names

 book.select_store(root)

 with book.LOCK:accounts=book._read()

 shared={'state':state,'snapshot':json.loads(live._round(root,owner,mid)['payload']),'accounts':accounts,'names':names(root)}

 records=[view(root,owner,mid,p['person']['seat'],shared) for p in state['players']]

 return {'revision':revision(root,owner,mid),'dataset':'live:'+owner+':'+mid,'records':records,'roles':list(dict.fromkeys(r['role'] for r in records)),

  'library':'current','libraryTitle':'进行中对局' if any(r['livePending'] for r in records) else '本场已归档','libraries':live.definitions(root),'selectedLibraryIds':['current']}



def connected_view(root,query):

 """Transient Steam account cards, never statistical or expedition records."""

 from player_library import steam_id

 import player_library as book

 from steam_profiles import names

 from libraries import contexts

 ids=list(dict.fromkeys(steam_id(v) for v in query.get('ids',[''])[0].split(',')))

 if not 1<=len(ids)<=2:raise ValueError('最多显示两位连接玩家')

 provided=json.loads(query.get('names',['[]'])[0])

 if not isinstance(provided,list) or any(not isinstance(v,str) or len(v)>120 for v in provided):raise ValueError('Steam昵称格式无效')

 book.select_store(root)

 with book.LOCK:data=book._read()

 nicknames=names(root);all_rows=[r for module in contexts(root) for r in module.DATA]

 records=[]

 for i,sid in enumerate(ids):

  account={**data.get('players',{}).get(sid,{}),**data.get('accountPreferences',{}).get(sid,{})}

  name=(provided[i] if i<len(provided) else '') or nicknames.get(sid,'') or sid

  count=len({r['matchId'] for r in all_rows if str(r.get('steamId',''))==sid})

  label=data.get('players',{}).get(sid,{}).get('label','')

  records.append(dict(id='connection:'+sid,matchId='',seat=i+2,rosterId=0,name=name,steamId=sid,steamName=name,

   steamProfileUrl='https://steamcommunity.com/profiles/'+sid+'/',steamLinkManual=False,identity='连接玩家',role='出击前',alias='',level='—',

   date='',boss='',depth=0,color='未知',livePending=True,liveConnection=True,version=0,approvalId='',updated='',

   library='current',libraryName='出击前',tags=[],baseTags=[],confirmedTags=[],autoConfirmedTags=[],ce=False,ceStatus='unknown',

   manualCeStatus='unknown',perfectCe=False,notes='',reviewed=False,partial=False,modified=False,variantStatus='无',

   relicStatus='等待出征后读取',weapons=[],relics=[],talismans=[],accountNotes=account.get('notes',''),

   encounterCount=count,connectionSummary=' · '.join(v for v in [label,'同场 %s 次'%count,account.get('notes','')] if v),

   relicSearch='',equipmentSearch='',weaponSearch='',wasRepaired=False))

 return dict(dataset='connections:'+','.join(ids),records=records,roles=['出击前'],library='current',libraryTitle='出击前',

             libraries=[{'id':'current','name':'出击前'}],selectedLibraryIds=['current'])



def save(root,item):

 import live_assistant as live

 owner=item['owner'];mid=item['matchId'];body=item['review'];seat=int(body['id'].rsplit(':',1)[1])

 if body['id'].rsplit(':',1)[0]!=mid:raise ValueError('队员不属于本场')

 base=body.get('liveBase')

 patch={}

 if base is None:patch={k:body[k] for k in ['tags','confirmedTags','notes'] if k in body}

 else:

  if any(k in body and set(body[k])!=set(base.get(k,[])) for k in ('tags','confirmedTags')):

   patch.update({k:body[k] for k in ('tags','confirmedTags') if k in body})

  if 'notes' in body and body['notes']!=base.get('notes',''):patch['notes']=body['notes']

 if 'accountNotes' in body:patch['accountNotes']=body['accountNotes']

 if body.get('ceExplicit'):

  patch.update(ceStatus=body['ceStatus'],perfectCe=bool(body.get('perfectCe')))

 request={'perfectOnly':body.get('perfectOnly') is True,'ownerSteamId':owner,'matchId':mid,'seat':seat,'version':body['version'],'recordVersion':body.get('liveRecordVersion'),

  'requestId':body.get('requestId') or uuid.uuid4().hex,'patch':patch}

 if patch:live.save_review(root,request)

 elif live._drafts(root,owner,mid)[seat]['version']!=body['version']:raise live.LiveConflict('审核已在其他窗口更新，请重新读取')

 result=view(root,owner,mid,seat);result['ceLibraryChanged']=True

 return result

