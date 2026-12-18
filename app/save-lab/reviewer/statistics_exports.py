"""Export all selected statistics tables; optional personnel details, no backups."""
import datetime,io,json,math,zipfile
from portable_xlsx import export

def validate_tables(tables):
 if not isinstance(tables,list) or not 1<=len(tables)<=40:raise ValueError('请选择有效的统计表')
 cells=0
 for t in tables:
  if not isinstance(t,dict) or not isinstance(t.get('name'),str) or not 1<=len(t['name'])<=100 or not isinstance(t.get('headers'),list) or not 1<=len(t['headers'])<=80 or not isinstance(t.get('rows'),list) or len(t['rows'])>100000:raise ValueError('统计表格式无效')
  if any(not isinstance(h,str) or len(h)>100 for h in t['headers']):raise ValueError('统计表表头无效')
  for row in t['rows']:
   if not isinstance(row,list) or len(row)!=len(t['headers']) or any(v is not None and type(v) not in (str,int,float,bool) or isinstance(v,str) and len(v)>32767 or isinstance(v,float) and not math.isfinite(v) for v in row):raise ValueError('统计表单元格无效')
   cells+=len(row)
 if cells>3000000:raise ValueError('导出数据超过300万个单元格，请缩小时间范围')
 return tables

def complete(module,item,query):
 tables=validate_tables(item.get('tables'));workbook=export({'tables':tables})
 if item.get('format')!='zip':return workbook,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','nightreign-complete-statistics.xlsx'
 from statistics_cache import get
 from statistics_report import personnel_rows,csv_content
 from libraries import selected
 q=dict(query)
 for k in ('dateFrom','dateTo','depths'):
  if item.get(k):q[k]=[str(item[k])]
 records,report=get(module,q,ids=selected(module,q),details=True)
 who=item.get('identities',['本人','队友','合计'])
 if not isinstance(who,list) or any(x not in ('本人','队友','合计') for x in who):raise ValueError('统计身份范围无效')
 if '合计' not in who:records=[r for r in records if r['identity'] in who]
 rows=personnel_rows(records);stream=io.BytesIO()
 with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('完整统计.xlsx',workbook)
  if rows:
   for row in rows:row.pop('审核状态',None)
   headers=list(dict.fromkeys(k for row in rows for k in row));z.writestr('人员明细.csv',csv_content(headers,[[row.get(k,'') for k in headers] for row in rows]))
  z.writestr('统计说明.json',json.dumps({'generatedAt':datetime.datetime.now().isoformat(timespec='seconds'),'filters':{k:item.get(k) for k in ('dateFrom','dateTo','depths','identities','minStyle','layered')},'notes':report['notes'],'tables':tables},ensure_ascii=False,indent=2))
 return stream.getvalue(),'application/zip','nightreign-complete-statistics.zip'
