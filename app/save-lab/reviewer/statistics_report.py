"""Pure aggregation and Excel-readable CSV bundle for the current review state."""
import collections,csv,datetime,io,json,zipfile,subprocess,tempfile,hashlib,threading,shutil
from pathlib import Path
from battle_outcome import is_interrupted,outcome
ROLES=['复仇者','隐士','执行者','追踪者','女爵','学者','送葬者','无赖','守护者','铁之眼']
CE_LABELS={'ce':'疑似CE','clean':'','unknown':''}
WORKBOOK_LOCK=threading.Lock()
def rate(n,d):return n/d if d else None
def ce_metrics(rows):
 counts=collections.Counter('ce' if r['ceStatus']=='ce' else 'clean' for r in rows)
 return [len(rows),counts['ce'],counts['clean'],counts['unknown'],rate(counts['ce'],len(rows)),rate(counts['ce'],counts['ce']+counts['clean'])]
def metrics(rows):
 all_rows=rows;rows=[r for r in rows if not is_interrupted(r)]
 clean=[r for r in rows if r['ceStatus']!='ce']
 n=len(rows);w=sum(r['win'] for r in rows);cn=len(clean);cw=sum(r['win'] for r in clean)
 ce=sum(r['ceStatus']=='ce' for r in all_rows)
 unknown=sum(r['identity']=='队友' and r['ceStatus']=='unknown' for r in all_rows)
 return [n,w,rate(w,n),cn,cw,rate(cw,cn),ce,rate(ce,len(all_rows)),unknown,len(all_rows)-n,len(all_rows)]
METRIC_HEADERS=['总场次／人次','胜场／胜次','胜率','非CE总场次／人次','非CE胜场／胜次','非CE胜率','CE人次','CE率','未判断人次','中断人次','CE统计总人次']
def filter_records_by_date(records,start=None,end=None):
 def parse(value,label):
  if not value:return None
  try:dt=datetime.datetime.fromisoformat(value)
  except (TypeError,ValueError):raise ValueError(label+'格式应为日期或本地日期时间')
  if dt.tzinfo is not None:raise ValueError(label+'请使用记录显示的本地时间，不带时区')
  return dt
 lower=parse(start,'开始时间');upper=parse(end,'结束时间')
 date_end=bool(end and len(end)==10)
 if lower and upper and lower>upper:raise ValueError('开始时间不能晚于结束时间')
 if date_end:upper+=datetime.timedelta(days=1)
 if not lower and not upper:return list(records)
 selected=[]
 for r in records:
  try:when=datetime.datetime.fromisoformat(r['date'])
  except (KeyError,ValueError):raise ValueError('记录时间异常，无法按时间统计')
  if lower and when<lower:continue
  if upper and (when>=upper if date_end else when>upper):continue
  selected.append(r)
 return selected

def statistics_selection(records,query):
 start=query.get('dateFrom',[''])[0];end=query.get('dateTo',[''])[0]
 records=filter_records_by_date(records,start,end)
 selected=query.get('depths',[''])[0]
 if selected:
  try:depths={int(x) for x in selected.split(',')}
  except ValueError:raise ValueError('深度选择无效')
  if not depths or not depths<=set(range(1,6)):raise ValueError('深度选择无效')
  records=[r for r in records if r['depth'] in depths]
 report=build_report(records)
 report['selectedDepths']=sorted(depths) if selected else list(range(1,6))
 report['dateRange']={'from':start,'to':end,'endDateInclusive':True}
 if start or end:report['notes'].insert(0,'统计时间范围：'+(start or '不限')+' 至 '+(end or '不限')+'；日期结束值包含当天，按记录显示时间筛选。')
 return records,report

def build_report(records):
 groups=collections.defaultdict(list)
 for r in records:groups[r['matchId']].append(r)
 bad=[key for key,rs in groups.items() if len({r['seat'] for r in rs})!=len(rs) or len({r['win'] for r in rs})!=1]
 if bad:raise ValueError('存在人员位置重复或胜负不一致的对局，不能统计：'+','.join(bad[:3]))
 strict={key for key,rs in groups.items() if not any(is_interrupted(r) for r in rs) and all(r['ceStatus']!='ce' for r in rs)}
 own=[r for r in records if r['identity']=='本人'];team=[r for r in records if r['identity']=='队友']
 summary=[[label]+metrics(rs) for label,rs in [('本人',own),('队友',team),('合计',records)]]
 styles=collections.defaultdict(list);merged=collections.defaultdict(list)
 for r in records:
  tags=set(r['tags']) or {'未分类'+r['alias']}
  for tag in tags:
   for identity in (r['identity'],'合计'):
    styles[(identity,r['role'],tag)].append(r)
    plain=tag[:-len(r['alias'])] if tag.endswith(r['alias']) else tag
    merged[(identity,plain)].append(r)
 identity_order={'本人':0,'队友':1,'合计':2}
 style_rows=[list(key)+metrics(rs) for key,rs in sorted(styles.items(),key=lambda x:(identity_order[x[0][0]],-len(x[1]),x[0][2]))]
 merged_rows=[list(key)+metrics(rs) for key,rs in sorted(merged.items(),key=lambda x:(identity_order[x[0][0]],-len(x[1]),x[0][1]))]
 bosses=collections.defaultdict(list)
 for rs in groups.values():
  r=next((r for r in rs if r['identity']=='本人'),rs[0])
  if not is_interrupted(r):bosses[r['boss']].append(r)
 boss_rows=[]
 for name,rs in sorted(bosses.items(),key=lambda x:-len(x[1])):
  clean=[r for r in rs if r['matchId'] in strict];w=sum(r['win'] for r in rs);cw=sum(r['win'] for r in clean)
  boss_rows.append([name,len(rs),w,rate(w,len(rs)),len(clean),cw,rate(cw,len(clean))])
 ce_rows=[]
 for role in ROLES:
  rs=[r for r in team if r['role']==role]
  ce_rows.append([role]+ce_metrics(rs))
 ce_rows.sort(key=lambda r:-(r[5] if r[5] is not None else -1))
 depth_ce=[];depth_role_ce=[]
 for depth in range(1,6):
  rs=[r for r in team if r['depth']==depth]
  depth_ce.append([depth,len({r['matchId'] for r in rs})]+ce_metrics(rs))
  for role in ROLES:depth_role_ce.append([depth,role]+ce_metrics([r for r in rs if r['role']==role]))
 sheets=[
  {'name':'总览','headers':['身份']+METRIC_HEADERS,'rows':summary},
  {'name':'各角色流派','headers':['身份','角色','流派']+METRIC_HEADERS,'rows':style_rows},
  {'name':'跨角色流派','headers':['身份','流派']+METRIC_HEADERS,'rows':merged_rows},
  {'name':'夜王胜率','headers':['夜王','总场次','胜场','胜率','无CE对局场次','无CE对局胜场','无CE对局胜率'],'rows':boss_rows},
  {'name':'各角色队友CE率','headers':['角色','队友总人次','CE人次','非CE人次','未判断人次','CE率','已判断中的CE率'],'rows':ce_rows},
  {'name':'分深度队友CE率','headers':['深度','对局场次','队友总人次','CE人次','非CE人次','未判断人次','CE率','已判断中的CE率'],'rows':depth_ce},
  {'name':'分深度各角色CE率','headers':['深度','角色','队友总人次','CE人次','非CE人次','未判断人次','CE率','已判断中的CE率'],'rows':depth_role_ce}]
 return {'generatedAt':datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds'),
  'matches':len(groups),'interruptedMatches':sum(any(is_interrupted(r) for r in rs) for rs in groups.values()),'completedMatches':sum(not any(is_interrupted(r) for r in rs) for rs in groups.values()),'people':len(records),'pendingStyles':sum(not r['tags'] for r in records),
  'unconfirmed':sum(not r['reviewed'] for r in records),'unknownCe':sum(r['ceStatus']=='unknown' for r in team),'strictCleanMatches':len(strict),
  'notes':[
   '中断判定：少于 12 分钟（不含 12 分钟）的对局记为中断，不计入胜场、败场及胜率分母，但保留在明细与 CE 统计中。',
   '统计范围：跟随主页面所选库（多库合并且同记录只计一次），仅统计已导入的深夜模式记录；时间沿用存档原值。',
   '计数方式：总览与流派表按人员出场人次计（多流派各计一次，不可直接相加作总场次；未填流派归为“未分类”）；夜王表按对局编号去重计数。',
   'CE 与去 CE 胜率：CE 率＝CE 人次 ÷ 总人次，无标记保留在分母中（无标记不代表已核实非 CE）。角色／流派／总览的去 CE 胜率仅剔除 CE 玩家本人；夜王表若同局任一已保留人员为 CE，则整场排除出无 CE 对局。',
   '深度与汇总：按深度 1～5 分层；“全部”为跨深度汇总，不可与明细行相加。魔法／祷告名录内的流派另按角色合并为“法*／祷*”汇总行（同条记录去重计一次）。分深度 CE 表仅统计队友，无样本时比例留空。',
   '排序与颜色：默认降序（胜率表按非 CE 胜率／无 CE 对局胜率，CE 表按 CE 率，重复队友按同场次数；同值样本大者优先）。颜色按存档原位次：1 蓝、2 绿、3 红。',
   '重复队友：按不同对局计，仅列同场 ≥ 2 次；优先按 SteamID 合并，无 ID 时按完全相同昵称归为候选（同名不保证同一账号）。'],
  'sheets':sort_tables(sheets),'tables':sort_tables(consolidated_tables(records,strict))}

def sort_tables(tables):
 for table in tables:
  removed={'未判断人次','已判断中的CE率'}
  keep=[i for i,h in enumerate(table['headers']) if h not in removed]
  table['headers']=[('无标记人次' if h=='非CE人次' else h) for i,h in enumerate(table['headers']) if i in keep]
  table['rows']=[[row[i] for i in keep] for row in table['rows']]

  headers=table['headers']
  primary=next((h for h in ('非CE胜率','无CE对局胜率','CE率','同场次数','胜率') if h in headers),None)
  # Repeated-player frequency is the subject of that table, ahead of its win-rate column.
  if table['name']=='重复队友':primary='同场次数'
  if primary is None:continue
  index=headers.index(primary)
  sample=next((headers.index(h) for h in ('非CE总场次／人次','无CE对局场次','队友总人次','总人次','总场次／人次','总场次','同场次数') if h in headers),None)
  table['rows'].sort(key=lambda row:(row[index] is not None,row[index] if row[index] is not None else 0,row[sample] if sample is not None else 0),reverse=True)
 return tables

def consolidated_tables(records,strict):
 """One filterable table per subject; all depths and identities share columns."""
 import rule_store
 catalog=rule_store.style_catalog()
 magic_set=set(catalog.get('magic') or ());incant_set=set(catalog.get('incantation') or ())
 totals=[];styles=[];bosses=[];ce=[];roles=[];style_ce=[]
 for depth in ['全部',1,2,3,4,5]:
  subset=records if depth=='全部' else [r for r in records if r['depth']==depth]
  for identity in ['本人','队友','合计']:
   rows=subset if identity=='合计' else [r for r in subset if r['identity']==identity]
   totals.append([depth,identity]+metrics(rows))
   for role in ROLES:
    rr=[r for r in rows if r['role']==role]
    if rr:roles.append([depth,identity,role]+metrics(rr))
   grouped=collections.defaultdict(list)
   for r in rows:
    has_magic=False;has_incant=False
    alias=r['alias']
    for tag in set(r['tags']) or {'未分类'+alias}:
     grouped[(r['role'],tag)].append(r)
     plain=tag[:-len(alias)] if alias and tag.endswith(alias) else tag
     if plain in magic_set:has_magic=True
     if plain in incant_set:has_incant=True
    if has_magic and ('法'+alias) not in set(r['tags']):grouped[(r['role'],'法'+alias)].append(r)
    if has_incant and ('祷'+alias) not in set(r['tags']):grouped[(r['role'],'祷'+alias)].append(r)
   for (role,tag),rs in sorted(grouped.items(),key=lambda x:(-len(x[1]),x[0])):
    styles.append([depth,identity,role,tag]+metrics(rs))
    style_ce.append([depth,identity,role,tag]+ce_metrics(rs))
  by_match={}
  for r in subset:
   if r['matchId'] not in by_match or r['identity']=='本人':by_match[r['matchId']]=r
  own=list(by_match.values())
  for name in sorted({r['boss'] for r in records}):
   rows=[r for r in own if r['boss']==name and not is_interrupted(r)];clean=[r for r in rows if r['matchId'] in strict]
   w=sum(r['win'] for r in rows);cw=sum(r['win'] for r in clean)
   bosses.append([depth,name,len(rows),w,rate(w,len(rows)),len(clean),cw,rate(cw,len(clean))])
  team=[r for r in subset if r['identity']=='队友']
  for role in ['全部角色']+ROLES:
   rows=team if role=='全部角色' else [r for r in team if r['role']==role]
   ce.append([depth,role,len({r['matchId'] for r in rows})]+ce_metrics(rows))
 return [
  {'name':'总览','headers':['深度','身份']+METRIC_HEADERS,'rows':totals},
  {'name':'流派胜率','headers':['深度','身份','角色','流派']+METRIC_HEADERS,'rows':styles},
  {'name':'角色胜率','headers':['深度','身份','角色']+METRIC_HEADERS,'rows':roles},
  {'name':'流派CE率','headers':['深度','身份','角色','流派','总人次','CE人次','非CE人次','未判断人次','CE率','已判断中的CE率'],'rows':style_ce},
  {'name':'夜王胜率','headers':['深度','夜王','总场次','胜场','胜率','无CE对局场次','无CE对局胜场','无CE对局胜率'],'rows':bosses},
  {'name':'角色CE率','headers':['深度','角色','对局场次','队友总人次','CE人次','非CE人次','未判断人次','CE率','已判断中的CE率'],'rows':ce},
  repeated_teammates(records)]

def repeated_teammates(records):
 rows=[]
 for depth in ['全部',1,2,3,4,5]:
  groups=collections.defaultdict(list)
  for r in records:
   if r['identity']!='队友' or (depth!='全部' and r['depth']!=depth):continue
   steam=str(r.get('steamId','')).strip();name=r.get('name','').strip()
   if steam.isdigit() and len(steam)==17:key=('已核实SteamID',steam)
   elif name:key=('同名候选',name)
   else:continue
   groups[key].append(r)
  layer=[]
  for (basis,player),rs in groups.items():
   matches=collections.defaultdict(list)
   for r in rs:matches[r['matchId']].append(r)
   n=len(matches)
   if n<2:continue
   completed=[group for group in matches.values() if not any(is_interrupted(r) for r in group)]
   wins=sum(bool(group[0]['win']) for group in completed)
   ce=sum(any(r['ceStatus']=='ce' for r in group) for group in matches.values())
   clean=sum(all(r['ceStatus']=='clean' for r in group) for group in matches.values())
   dates=sorted(r['date'] for r in rs)
   layer.append([depth,player,basis,'／'.join(sorted({r['name'] for r in rs})),n,wins,rate(wins,len(completed)),ce,clean,n-ce-clean,dates[0],dates[-1],
    '／'.join(sorted({r.get('steamName','') for r in rs if r.get('steamName')})),len(completed),n-len(completed)])
  rows.extend(sorted(layer,key=lambda r:(-r[4],r[2],r[1])))
 return {'name':'重复队友','headers':['深度','SteamID／昵称','识别依据','游戏昵称','同场次数','胜场','胜率','CE对局数','非CE对局数','未判断对局数','首次同场时间','最近同场时间','Steam昵称','有效对局数','中断对局数'],'rows':rows}

def export_workbook(records,report=None,preview_dir=None):
 with WORKBOOK_LOCK:return _export_workbook(records,report,preview_dir)

def workbook_payload(records,report):
 details=personnel_rows(records);tables=list(report['tables'])
 if details:tables.append({'name':'人员明细','headers':list(details[0]),'rows':[list(r.values()) for r in details]})
 return {'tables':tables,'notes':report['notes'],'generatedAt':report['generatedAt']}

def workbook_cache(payload):
 root=Path(__file__).resolve().parent
 digest=hashlib.sha256((root/'build_statistics_workbook.mjs').read_bytes()+json.dumps({k:v for k,v in payload.items() if k!='generatedAt'},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
 directory=Path(tempfile.gettempdir())/'nightreign-statistics-cache';directory.mkdir(exist_ok=True)
 return directory/(digest+'.xlsx')

def _export_workbook(records,report=None,preview_dir=None):
 import os
 if os.environ.get('NIGHTREIGN_PORTABLE_SESSION'):
  from portable_xlsx import export
  return export(workbook_payload(records,report or build_report(records)))
 report=report or build_report(records)
 payload_data=workbook_payload(records,report);cache=workbook_cache(payload_data)
 if not preview_dir and cache.is_file():return cache.read_bytes()
 root=Path(__file__).resolve().parent
 # Resolve the bundled Node runtime through the existing workspace junction.
 runtime_modules=root/'export-runtime/node_modules'
 if not runtime_modules.is_dir():runtime_modules=root.parent/'node_modules'
 runtime=runtime_modules.resolve().parent/'bin'/'node.exe'
 script=root/'build_statistics_workbook.mjs'
 if runtime_modules.parent==root/'export-runtime':
  script=root/'export-runtime/build_statistics_workbook.mjs';shutil.copyfile(root/'build_statistics_workbook.mjs',script)
 if not runtime.is_file():raise RuntimeError('Excel导出运行环境缺失，请修复save-lab/node_modules运行库链接')
 with tempfile.TemporaryDirectory(prefix='nightreign-statistics-') as temp:
  payload=Path(temp)/'report.json';dest=Path(temp)/'report.xlsx'
  payload.write_text(json.dumps(payload_data,ensure_ascii=False),encoding='utf8')
  command=[str(runtime),str(script),str(payload),str(dest)]
  if preview_dir:command.append(str(preview_dir))
  result=subprocess.run(command,capture_output=True,text=True,encoding='utf8',timeout=180,
   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
  if result.returncode:raise RuntimeError('Excel导出失败：'+(result.stderr or result.stdout)[-1500:])
  content=dest.read_bytes();cache.write_bytes(content)
  return content

def equipment_lines(item,weapon=False):
 if item.get('unavailable'):return '未完整解析'
 if item['empty']:return item.get('name','空槽')
 lines=[]
 if weapon:
  lines.append(item['name'])
  if item['skill']:lines.append('战技：'+item['skill'])
 lines+=item['positive']+item['negative']
 if weapon:lines+=['法术：'+s for s in item['spells']]
 return '\n'.join(lines)

def personnel_rows(records):
 result=[]
 for r in records:
  row={'记录id':r['id'],'记录时间':r['date'],'颜色':r.get('color','未知'),'夜王':r['boss'],'深度':r['depth'],
   '结果':outcome(r),'CE判断':CE_LABELS[r['ceStatus']] if r['identity']=='队友' or r['ceStatus']=='ce' else '非CE',
   '流派':'\n'.join(r['tags']),'身份':r['identity'],'昵称':r['name'],'角色':r['role']}
  for w in r['weapons']:row['武器'+str(w['slot'])]=equipment_lines(w,True)
  for q in r['relics']:row['遗物'+str(q['slot'])]=equipment_lines(q)
  row['护符']='\n'.join(t['name']+'\n'+t['text'] for t in r['talismans'])
  row['审核状态']=r['reviewStatus'];row['人工备注']=r['notes'];result.append(row)
  row['SteamID']=r.get('steamId','');row['Steam主页']=r.get('steamProfileUrl','')
  row['非法CE']='是' if r.get('illegalCe') else ''
  row['暗改CE']='是' if r.get('darkModifiedCe') and not r.get('illegalCe') else ''
  row['疑似CE（待确认）']='是' if r.get('suspectedCe') else ''
  if r.get('suspectedCe'):row['CE判断']='疑似CE'
  row['完美遗物']='是' if r.get('perfectCe') else ''
  from ce_labels import label as ce_label
  row['CE判断']=ce_label(r)
  row['遗物规则依据']='\n'.join(f"遗物{q['slot']}：{v['message']}" for q in r.get('relicAudit',{}).get('items',[]) for v in q['violations'])
  if r.get('libraryName'):row['来源库']=r['libraryName']
 return result

def csv_content(headers,rows,rate_columns=()):
 buf=io.StringIO(newline='');writer=csv.writer(buf);writer.writerow(headers)
 for row in rows:
  values=[]
  for i,v in enumerate(row):
   if i in rate_columns:v='' if v is None else f'{v:.2%}'
   if isinstance(v,str) and v.startswith(('=','+','-','@')):v="'"+v
   values.append('' if v is None else v)
  writer.writerow(values)
 return ('\ufeff'+buf.getvalue()).encode('utf8')

def export_bundle(records,backup,report=None):
 report=report if report is not None else build_report(records);out=io.BytesIO()
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('胜率与CE统计.xlsx',export_workbook(records,report))
  z.writestr('统计数据.json',json.dumps(report,ensure_ascii=False,indent=2))
  z.writestr('完整审核备份.json',json.dumps(backup,ensure_ascii=False,indent=2))
  z.writestr('统计说明.txt','\ufeff'+'生成时间：'+report['generatedAt']+'\n'+'\n'.join(report['notes']))
 return out.getvalue()
