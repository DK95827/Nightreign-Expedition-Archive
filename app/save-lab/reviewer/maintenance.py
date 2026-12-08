"""Command-line access to the running local review program."""
from pathlib import Path
import argparse,json,urllib.request,urllib.parse,urllib.error

def main():
 parser=argparse.ArgumentParser(description='黑夜君临：增量导入存档、导出当前统计。请先启动配装审核。')
 parser.add_argument('--url',default='http://127.0.0.1:8769')
 sub=parser.add_subparsers(dest='command',required=True)
 imp=sub.add_parser('import',help='导入一份或多份存档，也可指定备份文件夹');imp.add_argument('paths',nargs='+',type=Path)
 exp=sub.add_parser('export',help='导出统计、人员明细和审核备份ZIP');exp.add_argument('output',type=Path)
 args=parser.parse_args()
 try:
  if args.command=='import':
   files=[]
   for path in args.paths:
    if path.is_dir():files.extend(sorted(p for p in path.rglob('*') if p.is_file() and p.suffix.lower() in ('.sl2','.bak')))
    else:files.append(path)
   if not files:raise ValueError('没有找到.sl2或.bak存档')
   failed=False
   for path in dict.fromkeys(files):
    try:
     if path.stat().st_size>32_000_000:raise ValueError('存档超过32MB上限')
     req=urllib.request.Request(args.url+'/api/import-save',data=path.read_bytes(),headers={'Content-Type':'application/octet-stream','X-Save-Name':urllib.parse.quote(path.name)})
     with urllib.request.urlopen(req,timeout=180) as f:report=json.load(f)
     print(path.name,json.dumps(report,ensure_ascii=False))
    except (OSError,ValueError) as e:
     failed=True
     if isinstance(e,urllib.error.HTTPError):detail=e.read().decode('utf8',errors='replace');e.close()
     else:detail=str(e)
     print(path,'失败：'+detail)
   if failed:raise SystemExit(1)
  else:
   with urllib.request.urlopen(args.url+'/api/statistics-bundle',timeout=180) as f:body=f.read()
   if body[:2]!=b'PK':raise ValueError('服务没有返回ZIP文件')
   args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes(body);print('已导出：',args.output.resolve())
 except (OSError,ValueError) as e:parser.exit(1,'操作失败：'+str(e)+'；请确认本地配装审核已启动。\n')

if __name__=='__main__':main()
