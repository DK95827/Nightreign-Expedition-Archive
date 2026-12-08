"""Read-only CE consistency checks grouped exclusively by Steam account."""
from collections import defaultdict,Counter

def member_id(record):
 rid=record['id'];library=record.get('library','current')
 return rid if '::' in rid else library+'::'+rid

def group_members(records,key):
 return {member_id(r) for r in records if r['identity']=='队友' and r.get('name','').strip().casefold()!='player' and
  bool(r.get('steamId')) and key=='steam:'+str(r['steamId'])}

def ce_conflicts(records,dismissed=()):
 teammates=[r for r in records if r['identity']=='队友']
 accounts=defaultdict(list)
 for r in teammates:
  if r.get('name','').strip().casefold()=='player':continue
  steam=str(r.get('steamId',''))
  if steam.isdigit() and len(steam)==17:accounts[steam].append(r)
 def group(key,label,kind,rows):
  counts=Counter(r['ceStatus'] for r in rows)
  if (not counts['ce'] or not counts['clean']) and key not in dismissed:return None
  steam_name=next((r['steamName'] for r in rows if r.get('steamName')),'')
  return {'key':key,'label':steam_name or label,'steamId':label,'steamName':steam_name,'kind':kind,'ce':counts['ce'],'clean':counts['clean'],'unknown':counts['unknown'],'distinctVerifiedAccounts':len({r['steamId'] for r in rows if r.get('steamId')}),'records':[{k:r.get(k,'') for k in ('id','name','role','date','boss','depth','ceStatus','perfectCe','steamId','steamName')} for r in sorted(rows,key=lambda r:r['date'],reverse=True)]}
 groups=[]
 for steam,rows in accounts.items():
  g=group('steam:'+steam,steam,'account',rows)
  if g:groups.append(g)
 def is_hidden(g):
  if g['key'] not in dismissed:return False
  if isinstance(dismissed,dict):return group_members(records,g['key']).issubset(set(dismissed[g['key']]))
  return True # Compatibility for callers using the old key-only helper.
 if isinstance(dismissed,dict):
  for g in groups:
   g['newRecords']=len(group_members(records,g['key'])-set(dismissed[g['key']])) if g['key'] in dismissed else 0
 hidden=[g for g in groups if is_hidden(g)]
 groups=[g for g in groups if not is_hidden(g)]
 groups.sort(key=lambda g:(g['kind']!='account',-g['ce']-g['clean'],g['label']))
 return {'groups':groups,'dismissedGroups':[{'key':g['key'],'label':g['label']} for g in hidden],'accountConflicts':sum(g['kind']=='account' for g in groups),'nameConflicts':sum(g['kind']=='name' for g in groups),'teammateRecords':len(teammates),'verifiedAccountRecords':sum(bool(r.get('steamId')) for r in teammates)}
