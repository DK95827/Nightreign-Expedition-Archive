from pathlib import Path
import json,sys,hashlib
ROOT=Path(__file__).resolve().parent;LAB=ROOT.parent;sys.path.insert(0,str(LAB))
from build_merged_data import TEXT,effect,weapon_name,accessory
from classify_builds import negative,ALIASES
load=lambda n:json.loads((LAB/'merged'/n).read_text('utf8'))
rows=load('final-players.json');raw={m['key']:m for m in load('all-loadouts-raw.json')}
proof={};review={(r['对局ID'],r['队伍位置']):r for r in load('final-approved-review.json')}
for e in load('final-style-evidence.json'):proof.setdefault((e['对局ID'],e['队伍位置']),[]).append({'tag':e['流派'],'rule':e['规则'],'text':e['命中依据']})
records=[]

def clean(vs):return [v for v in vs if v not in (0,0xffffffff)]
for r in rows:
 p=raw[r['对局ID']]['players'][r['队伍位置']-1];weapons=[];relics=[]
 for w in p['weapons']:
  vs=clean(w['effects']);name=weapon_name(w['id'])
  weapons.append({'slot':w['slot'],'name':name,'empty':name in ['徒手','空槽'],'skill':TEXT.get('ArtsName.fmg',{}).get(str(w['skill_id']),''),'spells':[TEXT.get('MagicName.fmg',{}).get(str(v),f'法术ID {v}') for v in clean(w['magic_ids'])],'positive':[effect(v) for v in vs if not negative(v)],'negative':[effect(v) for v in vs if negative(v)]})
 for i in range(6):
  q=next((q for q in p['relics'] if q['slot']==i+1),None);vs=clean(q['effects']+q['curses']) if q else []
  relics.append({'slot':i+1,'kind':'普通' if i<3 else '深夜','unavailable':q is None,'empty':q is not None and q['id']==0xffffffff,'positive':[effect(v) for v in vs if not negative(v)],'negative':[effect(v) for v in vs if negative(v)]})
 talismans=[{'name':accessory(v),'text':TEXT.get('AccessoryInfo.fmg',{}).get(str(v&0x0fffffff),'')} for v in p['accessories'] if v!=0xffffffff]
 key=(r['对局ID'],r['队伍位置']);rv=review.get(key)
 records.append({'id':r['对局ID']+':'+str(r['队伍位置']),'matchId':r['对局ID'],'seat':r['队伍位置'],'identity':r['身份'],'name':r['名字'],'role':r['角色'],'alias':ALIASES[r['角色']],'date':r['记录时间_时区待核'],'boss':r['夜王'],'depth':r['深度'],'win':r['是否胜利']=='胜利','level':r['等级'],'minutes':r['时长分钟'],'baseTags':r['流派'].splitlines(),'weapons':weapons,'relics':relics,'talismans':talismans,'relicStatus':p['relic_status'],'variantStatus':r['跨存档配装差异'],'evidence':proof.get(key,[]),'approvalId':rv['审批编号'] if rv else ''})
assert len(records)==len(rows) and len({r['id'] for r in records})==len(rows)
body=json.dumps(records,ensure_ascii=False,separators=(',',':'))
(ROOT/'data').mkdir(exist_ok=True)
(ROOT/'data'/'records.json').write_text(body,encoding='utf8')
print(json.dumps({'records':len(records),'bytes':len(body.encode()),'sha256':hashlib.sha256(body.encode()).hexdigest()},ensure_ascii=False))
