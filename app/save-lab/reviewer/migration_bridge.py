"""Start the local migration dialog; close this tool only after a source is chosen."""
import hmac,json,os,subprocess,threading,time,uuid
from pathlib import Path
LOCK=threading.RLock();_wizard=None;_token=''

def start(url):
 global _wizard,_token
 root=Path(os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE',''))
 if not (root/'package.json').is_file() or not (root/'migrate_data.py').is_file():raise ValueError('请从完整便携版启动，再迁移旧数据')
 with LOCK:
  if _wizard is not None and _wizard.poll() is None:return {'started':True,'alreadyOpen':True}
  _token=uuid.uuid4().hex
  _wizard=subprocess.Popen([str(root/'runtime/python/pythonw.exe'),str(root/'migrate_data.py'),'--web-url',url,'--token',_token],cwd=root,creationflags=subprocess.CREATE_NO_WINDOW)
 return {'started':True}

def prepare(item):
 if not isinstance(item.get('token'),str) or not _token or not hmac.compare_digest(item['token'],_token):raise ValueError('迁移请求已过期，请重新打开迁移窗口')
 root=Path(os.environ['NIGHTREIGN_PORTABLE_PACKAGE'])
 path=root/'data/workspace/extra/assistant/migration-close.json';path.parent.mkdir(parents=True,exist_ok=True)
 temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps({'at':time.time(),'token':_token}),'utf8');os.replace(temporary,path)
 return {'closing':True}
