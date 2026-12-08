"""A friendly outer EXE and docs; implementation files remain in one subfolder."""
from pathlib import Path
import os,shutil,subprocess

EXE='黑夜君临·出击档案.exe'

def package_path(folder):
 folder=Path(folder).resolve()
 return folder/'程序文件' if (folder/'程序文件/package.json').is_file() else folder

def wrap(raw,output,source=None):
 raw=package_path(raw);output=Path(output).resolve();internal=output/'程序文件'
 if raw!=internal:
  if output.exists():raise ValueError('输出目录已存在，不覆盖正在使用的程序：'+str(output))
  if (raw/'data/workspace').exists():raise ValueError('不能把个人工作数据打入公开用户包')
  output.mkdir(parents=True);shutil.copytree(raw,internal)
 source=Path(source).resolve() if source else Path(__file__).resolve().parent
 if source.is_file():source=source.parent
 compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
 subprocess.run([str(compiler),'/nologo','/codepage:65001','/target:winexe','/platform:x64','/reference:System.Windows.Forms.dll','/out:'+str(output/EXE),'/win32icon:'+str(internal/'app/save-lab/team-assistant/assets/app-icon.ico'),str(source/'Starter.cs')],check=True)
 subprocess.run([str(output/EXE),'--self-test'],check=True)
 docs=output/'说明';docs.mkdir(exist_ok=True)
 (docs/'开始使用.txt').write_text('黑夜君临 · 出击档案\n\n双击外面的“黑夜君临·出击档案.exe”启动，无需安装Python。\n程序组件都在“程序文件”里，不需要逐个打开。\n旧数据可从面板或网页“数据管理”中的“迁移旧版数据”按钮迁入。迁移后继续从新版的EXE启动。\n个人数据保存在：程序文件/data/workspace。关闭工具后复制整个NEA文件夹即可备份或带走。\n不要公开上传使用后的个人数据。\n',encoding='utf8')
 return output
