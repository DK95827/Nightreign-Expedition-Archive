"""Offline checks using the bundled interpreter; no installation or game input."""

import ctypes,importlib,json,os,platform,subprocess,sys,winreg

from pathlib import Path



def check(package, runtime_package=None):

 package=Path(package);errors=[];warnings=[];checks={}

 for name in ('sqlite3','tkinter','Crypto.Cipher.AES'):

  try:importlib.import_module(name);checks[name]=True

  except Exception as exc:checks[name]=False;errors.append(name+'：'+str(exc))

 app=package/'app';required=['save-lab/ce_marking.py','save-lab/team-assistant/native_paths.py','save-lab/reviewer/migration_bridge.py','save-lab/reviewer/web/ce-policy.js','save-lab/ce_labels.py','save-lab/nr_save_crypto.py','licenses/er-save-manager/LICENSE','licenses/er-save-manager/SOURCE.json','save-lab/team-assistant/bin/PeerBridge-overlay-r3.exe','save-lab/team-assistant/bin/OverlayHost-columns-r4.exe','save-lab/team-assistant/bin/PeerBridge.exe','save-lab/team-assistant/bin/Steamworks.NET.dll','save-lab/team-assistant/bin/steam_api64.dll','save-lab/manual-steam-collector/web_listener.py','save-lab/manual-steam-collector/decode_result_trace.ps1','relic-lab/data/relic-runtime.json.gz']

 required.append('save-lab/team-assistant/bin/黑夜君临出击档案-游戏连接.exe')

 required.append('save-lab/team-assistant/bin/ResultResponseReader.exe')

 required.append('save-lab/team-assistant/save_locator.py')

 required.append('save-lab/team-assistant/steam_runtime.py')

 required.append('save-lab/team-assistant/profile_links.py')

 required.append('save-lab/manual-steam-collector/data/protocol-calibration.json')

 required.remove('save-lab/team-assistant/bin/steam_api64.dll')

 checks['steamApiLocal']=(app/'save-lab/team-assistant/bin/steam_api64.dll').is_file()

 if not checks['steamApiLocal']:warnings.append('Steam连接组件会从本机游戏目录读取；请先安装黑夜君临')

 for name in required:

  checks[name]=(app/name).is_file()

  if not checks[name]:errors.append('缺少程序组件：'+name)

 try:

  with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full',0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:release=winreg.QueryValueEx(key,'Release')[0]

  checks['dotNet48']=release>=528040

 except OSError:checks['dotNet48']=False

 if not checks['dotNet48']:warnings.append('浮窗需要 Windows .NET Framework 4.8；网页可独立使用')

 system_root=Path(os.environ.get('SystemRoot',r'C:\Windows'))
 powershell=system_root/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
 event_module=system_root/'System32'/'WindowsPowerShell'/'v1.0'/'Modules'/'Microsoft.PowerShell.Diagnostics'/'Microsoft.PowerShell.Diagnostics.psd1'
 checks['windowsEventReader']=powershell.is_file() and event_module.is_file()
 if not checks['windowsEventReader']:
  # Rare layouts (or a disabled installation): keep the authoritative probe as
  # a fallback instead of paying for a PowerShell process on every startup.
  try:
   result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','if(Get-Command Get-WinEvent -ErrorAction SilentlyContinue){exit 0}else{exit 1}'],capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
   checks['windowsEventReader']=result.returncode==0
  except (OSError,subprocess.SubprocessError):checks['windowsEventReader']=False

 if not checks['windowsEventReader']:warnings.append('SteamID兼容解析需要Windows PowerShell；实时读取模式可继续使用')

 try:

  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as key:steam=Path(winreg.QueryValueEx(key,'SteamPath')[0])

  checks['steamInstalled']=(steam/'steam.exe').is_file()

 except OSError:checks['steamInstalled']=False

 if not checks['steamInstalled']:warnings.append('未发现 Steam 安装；网页可使用，实时队友检测需启动并登录 Steam')

 runtime_package=Path(runtime_package or package)

 checks['architecture']=platform.machine();checks['pythonIsBundled']=Path(sys.executable).resolve().is_relative_to(runtime_package.resolve()/'runtime/python')

 return {'ok':not errors,'errors':errors,'warnings':warnings,'checks':checks}



if __name__=='__main__':

 report=check(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent)

 print(json.dumps(report,ensure_ascii=False));sys.exit(0 if report['ok'] else 1)
