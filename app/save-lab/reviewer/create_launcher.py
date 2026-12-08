from pathlib import Path
import sys
root=Path(__file__).resolve().parent
exe=Path(sys.executable).with_name('pythonw.exe')
(root/'启动配装审核.cmd').write_text('@echo off\r\ncd /d "%~dp0"\r\nstart "" "'+str(exe)+'" "%~dp0server.py" --open\r\n',encoding='ascii')
(root.parent.parent/'07_配装流派审核.cmd').write_text('@echo off\r\ncd /d "%~dp0"\r\nstart "" "'+str(exe)+'" "%~dp0save-lab\\reviewer\\server.py" --open\r\n',encoding='ascii')
print('Launcher created.')
