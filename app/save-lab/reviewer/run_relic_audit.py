"""Recover raw positions, verify relic rules, and report manual CE conflicts."""
from pathlib import Path
import contextlib,datetime,json,sqlite3
import server
from backfill_relic_raw import backfill
from relic_audit_store import apply_audits
from relic_legality import OFFICIAL,MANIFEST,VERSION,format_violation

def run():
 server.DB=server.ROOT/'data/reviews.sqlite';server.initialize();old=server.legacy_context();modules=[server,old]
 before={}
 for module in modules:
  before[module.LIBRARY_KIND]=module.edits()
  dest=module.DB.parent/'backups'/('before-illegal-relic-audit-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.sqlite')
  with module.connect() as c,contextlib.closing(sqlite3.connect(dest)) as target:c.backup(target)
 recovery=backfill(server,old)
 reports=[apply_audits(module) for module in modules]
 for module in modules:
  after=module.edits()
  for rid,row in before[module.LIBRARY_KIND].items():
   for key in ('tags','notes','confirmed_tags','tags_manual','ce_manual'):
    assert row[key]==after[rid][key],(module.LIBRARY_KIND,rid,key)
   if row['ce_status'] in ('ce','clean'):assert row['ce_status']==after[rid]['ce_status'],(rid,'existing judgment changed')
 out=server.ROOT.parents[1]/'outputs/relic-legality-audit-20261128';out.mkdir(parents=True,exist_ok=True)
 result={'version':VERSION,'parameterSha256':MANIFEST['sha256'],'parameterBinderVersion':MANIFEST['binderVersion'],
  'officialRelics':len(OFFICIAL),'rawRecovery':recovery,'libraries':reports,
  'notes':['不执行自动非CE判定。','保留既有CE/非CE人工判断；原非CE与非法规则冲突单独列出。',
   '未发现非法遗物不等于非CE，因此不推翻原CE判断。','官方固定遗物按编号核对完整正负面固定词条；其他已知随机模板检查原始槽位、槽池可达性和compatibilityId互斥。',
   '正面效果生成后会排序，检查时枚举与模板槽池的可能分配，不把展示顺序当作生成顺序。',
   '历史版接受已导出的候选行，不以现版权重为零单独判非法；缺失原始槽位或未知模板记为未能核实。']}
 (out/'全量遗物规则检查.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 (out/'官方固定遗物数据库.json').write_text(json.dumps({'parameterSha256':MANIFEST['sha256'],'relics':list(OFFICIAL.values())},ensure_ascii=False,indent=2),encoding='utf8')
 text=['黑夜君临：遗物规则检查与人工判断对照','规则 '+VERSION,'参数版本 '+MANIFEST['binderVersion'],'官方固定遗物 '+str(len(OFFICIAL))+' 件','']+result['notes']+['']
 for report in reports:
  text += [report['library']+'库统计：'+json.dumps(report['counts'],ensure_ascii=False),'原标非CE、但命中非法遗物规则：']
  for row in report['manualCleanConflicts']:
   text += [f"{row['id']}　{row['date']}　{row['name']}　{row['role']}　{row['boss']}　深度{row['depth']}"]
   text += [f"  遗物{v['slot']}：{format_violation(v)}" for v in row['violations']]
  text+=['','原标CE但本组规则未命中（不能据此判非CE）：']
  text += [f"{row['id']}　{row['date']}　{row['name']}　{row['role']}" for row in report['originalCeNotExplained']]
  text+=['']
 (out/'与人工CE判断不一致的记录.txt').write_text('\n'.join(text),encoding='utf8')
 official=[]
 for item in sorted(OFFICIAL.values(),key=lambda x:x['id']):
  official += [f"{item['id']}　{item['name']}",'词条：'+'；'.join(item['positive']+item['negative']),
   '来源：'+'；'.join(f"{s['kind']} [{s['table']}:{s['row']}]" for s in item['sources']),'']
 (out/'官方固定遗物数据库.txt').write_text('\n'.join(official),encoding='utf8')
 print(json.dumps({'rawRecovery':recovery,'libraries':[{'library':r['library'],'counts':r['counts']} for r in reports]},ensure_ascii=False,indent=2),flush=True)
 return result

if __name__=='__main__':run()
