"""Three projections edit the same effect × role × style matrix."""
import copy,json
import effective_rules as rules

def payload(module):
 from drawable_catalog import effects
 from libraries import contexts
 import rule_store
 styleCatalog=rule_store.load().get('styleCatalog',{'magic':[],'weapon':[]})
 config=copy.deepcopy(rules.load());styles={c['style'] for c in config['cells'] if c['style']!='*'}
 for target in contexts(module):
  edits=target.edits()
  for r in target.DATA:
   tags=json.loads(edits[r['id']]['tags']) if r['id'] in edits else r['baseTags']
   styles.update(rules.plain_tags(target.normalize_tags(tags,r['alias']),r['role']))
 from relic_legality import effect_name
 rows=[{'id':eid,'name':effect_name(eid),'normal':bool(e.get('normal')),'deep':bool(e.get('deep')),
        'activation':rules.activation()['effects'].get(str(eid),{}),'foundStyle':rules.found_styles().get(eid)} for eid,e in effects().items() if not e['debuff']]
 return {'triggerGroups':[{'id':key,'name':name} for key,name in rules.TRIGGER_GROUPS.items()],'triggerEffects':[{'id':eid,'name':effect_name(eid),'negative':bool(e['debuff'])} for eid,e in effects().items()],'config':config,'etag':rules.digest(config),'roles':rules.ROLES,'styles':sorted(styles),'styleCatalog':styleCatalog,'effects':rows,'path':str(rules.path())}

def post(module,route,item,query):
 if route=='/api/effective-rules/save':
  config=rules.save(item['config'],item.get('etag'))
  # Rule changes affect future imports and on-demand evidence. Existing editable
  # CE labels do not change, so do not rebuild the player book or wait for
  # a potentially long statistics request here. Its cache key includes the rule version.
  return {'saved':True,'config':config,'etag':rules.digest(config)}
 if route=='/api/effective-rules/setting':
  if not isinstance(item,dict) or item.get('key')!='excludeNormalMode' or type(item.get('value')) is not bool:
   raise ValueError('普通模式判断设置格式无效')
  config=copy.deepcopy(rules.load());config.setdefault('settings',{})['excludeNormalMode']=item['value']
  saved=rules.save(config,item.get('etag'))
  return {'saved':True,'config':saved,'etag':rules.digest(saved)}
 if route=='/api/effective-rules/preview':
  from rules_api import record_for
  target,r=record_for(module,item,query);config=item.get('config',rules.load());rules.validate(config)
  saved=target.edit(r['id']);tags=target.normalize_tags(json.loads(saved['tags']) if saved and (saved.get('tags_manual',1) or saved.get('tag_sync_from')) else r['baseTags'],r['alias'])
  from ce_library_service import audit
  checked=rules.evaluate(r,audit(r),tags=tags,config=config)
  return {**checked,'name':r['name'],'role':r['role'],'tags':tags,'recordId':r['id']}
 raise ValueError('未知有效词条操作')
