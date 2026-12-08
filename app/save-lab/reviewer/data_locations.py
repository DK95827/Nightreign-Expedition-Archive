"""Report the actual directories users need to copy; no exports or data writes."""
import os
from pathlib import Path

def payload(module):
 root=module.PARENT_LIBRARY or module
 session=os.environ.get('NIGHTREIGN_PORTABLE_SESSION');package=os.environ.get('NIGHTREIGN_PORTABLE_PACKAGE')
 if session and package and os.environ.get('NIGHTREIGN_PORTABLE_LAYOUT')=='folder':
  return {'portable':True,'copyRoot':str(Path(os.environ.get('NIGHTREIGN_PORTABLE_VISIBLE_ROOT',str(Path(package).resolve().parent if Path(package).name=='程序文件' else Path(package).resolve())))),'instruction':'等待显示“已保存”，关闭助手和工具箱后，复制整个程序文件夹即可备份或带走，无需额外同步。',
          'locations':[{'label':'全部工作数据','path':str(Path(session).resolve())}]}
 from libraries import contexts
 from ce_library_service import select_store
 import ce_library
 select_store(root)
 locations=[{'label':m.LIBRARY_TITLE,'path':str(m.DB.parent.resolve())} for m in contexts(root)]
 locations.append({'label':'共享规则、CE玩家记录','path':str(ce_library.db_path().parent.resolve())})
 locations.append({'label':'浮窗设置与账号对应','path':str(Path(os.environ.get('NIGHTREIGN_ASSISTANT_STATE',Path(os.environ['LOCALAPPDATA'])/'NightreignTeamAssistant')).resolve())})
 if session:locations.insert(0,{'label':'旧版便携工作目录','path':str(Path(session).resolve())})
 return {'portable':bool(session),'copyRoot':None,'instruction':'关闭相关程序后，复制以下目录即可备份；恢复时放回对应位置。','locations':locations}
