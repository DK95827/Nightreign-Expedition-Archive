"""Explicit user scope additions; shared by the default seed and migrations."""
import copy

ADDITIONS=[
 (6632200,['无赖'],[]),
 (7000002,[],['肉']),
 (7036500,['学者'],[]),
 (6630600,[],['刀']),
 (7080600,[],['刀']),
 (7080800,['学者'],[]),
 (6610500,['学者','隐士','复仇者'],['法','祷','战技']),
 (6610700,['学者','隐士','复仇者'],['法','祷']),
 (7240000,['无赖','送葬者','追踪者'],[]),
 (7342000,[],['拳套']),
 (7000802,['铁之眼','无赖','追踪者','送葬者'],[]),
 (7040200,[],['致命一击']),
 (7120900,['*'],[]),
 (6642100,['铁之眼'],[]),
 (6624000,['铁之眼','女爵','隐士','复仇者'],[]),
]
SPECIFIC=[(6631800,'女爵','战技'),(7000002,'守护者','肉')]

def apply(config):
 from effective_rules import unified,ROLES,cell_allowed,restrict_found
 result=unified(config);rows=result['cells'];scopes=[]
 def grant(eid,role,style):
  existing=next((c for c in rows if c['effectId']==eid and c['role']==role and c['style']==style),None)
  if existing:existing['allow']=True
  else:rows.append({'effectId':eid,'mode':'all','role':role,'style':style,'allow':True})
 for eid,roles,styles in ADDITIONS:
  for role in dict.fromkeys(roles):grant(eid,role,'*');scopes.append((eid,role,'*'))
  for style in dict.fromkeys(styles):grant(eid,'*',style);scopes.append((eid,'*',style))
 for eid,role,style in SPECIFIC:grant(eid,role,style);scopes.append((eid,role,style))
 # Earlier explicit exclusions outside the requested scope remain intact.
 # Inside a newly requested scope, add exact exceptions if necessary.
 styles={c['style'] for c in rows}|{'*'}
 for eid,role,style in scopes:
  for r in ROLES if role=='*' else [role]:
   for s in styles if style=='*' else [style]:
    if not cell_allowed([c for c in rows if c['effectId']==eid],r,s):grant(eid,r,s)
 return restrict_found(result,add_defaults=True)
