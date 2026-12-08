# 黑夜君临 · 出击档案

Nightreign Expedition Archive · v1.0.0-beta.1 公开测试版 · Windows x64

项目仓库：[https://github.com/DK95827/Nightreign-Expedition-Archive](https://github.com/DK95827/Nightreign-Expedition-Archive)

本工具用于保存与查看战果、配装和玩家标注，提供出击前账号信息、浮窗、局内配装判定及战后自动归档。

## 普通用户

下载 Release 中的 `Nightreign-Expedition-Archive-v1.0.0-beta.1-windows-x64.zip`，完整解压，双击外层“黑夜君临·出击档案.exe”。不要下载本源码 ZIP 来直接运行。

便携版自带 Python，不需要另装 Python。浮窗需要 Windows .NET Framework 4.8；连接游戏、SteamID 同步及网络指标需要管理员权限。网页可独立使用。默认优先读取当前 Steam 账号的 `NR0000.sl2`，仅在主存档不存在时使用 `.sl2.bak`；也可关闭自动切换并固定手选路径。

数据保存在工具目录的 `程序文件/data/workspace/`。关闭工具后，复制整个文件夹即可备份或带到另一电脑。不要将使用后的数据目录上传至 GitHub。

## 从旧版迁入数据

启动新版EXE，在面板或网页“数据管理”点击“迁移旧版数据”，选择旧版完整程序目录。取消选择不会退出工具；选定后工具会保存退出，迁移完成自动打开新版。

只复制用户记录、规则与设置，不带入旧程序、日志或缓存；旧目录保留，新版已有数据会先留副本。可直接选择包含“程序文件”的旧用户包外层目录。

## 用户包目录

```
NEA/
  黑夜君临·出击档案.exe
  说明/
  程序文件/
```

个人数据在“程序文件/data/workspace”。默认沿用作者的显示和快捷键偏好；自动识别流派及四类自动标注默认全开。设置不包含作者的账号、存档路径、API Key或战果。

面板的五个自动开关与网页共用设置。网页在流派条件页控制流派识别，内部检查页控制非法/暗改，有效词条页控制完美遗物/疑似。人工标签不会因关闭自动功能被删除。

## 功能

- 多库管理、存档导入、SteamID 同步、玩家账号与共用标注。
- 出击前显示已连接玩家信息，开局后对应配装，完整战果自动归档。
- 可编辑的流派、有效词条和遗物规则，网页显示有效数。
- 可拖动浮窗、透明度和显示项目设置、键盘及手柄快捷键、Ping 与连接质量。
- 角色、流派、夜王、深度及时间统计，Excel 导出。

“完美遗物”是独立标签；同一条记录同时检出暗改且带有完美遗物标签时显示“完美CE”；非法CE优先。规则匹配可能误判或漏判，不代表官方作弊认定。

## 源码与构建

源码版不包含 Python 运行时、编译后的本项目辅助程序或用户数据。`app/` 包含程序源文件、界面、资源、参数和第三方许可。源码目前利用同版本便携版提供经过校验的 Python 运行时及第三方二进制依赖，构建脚本会重新编译本项目当前使用的 C# 辅助程序。它不从本机个人工作目录取数据。

需要 Python 3.12、Windows PowerShell、.NET Framework 4.8 的 C# 编译器，以及已解压的同版本公开便携包。

```powershell
python tools/build_release.py --runtime-package "..\NEA" --output "..\Nightreign-Expedition-Archive-build"
```

输出位置必须是不存在的新目录。脚本校验便携包文件、验证空数据库种子，只复制清单中的运行文件，覆盖为当前源码并重新编译；不会复制 `data/workspace/`。输出完整便携目录后即可启动。兼容性辅助组件和第三方 DLL 来自同版本便携包。

修改 Python/网页代码后重新构建即可。使用本机 Python 进行开发时，安装 `requirements.txt` 中依赖；Tkinter 随 Windows Python 提供。

部分独立测试：

```powershell
$env:PYTHONPATH="app/save-lab;app/save-lab/reviewer;app/save-lab/team-assistant"
python -m unittest discover -s tests
```

## 发布状态与限制

当前为公开测试版。离线解析、便携目录及相关回归已检查；连续真实联机、Steam账号切换和网吧换机仍需使用验证，不标为稳定版。程序只读游戏存档，不替换或修改游戏文件，也不自动操作游戏。

仓库地址确定后，在 `app/save-lab/team-assistant/app_info.json` 的 `github` 字段填写地址，再重新构建。

## 许可与致谢

自行编写的代码采用根目录 `LICENSE.txt` 中的 MIT 许可。第三方组件保留各自许可和版权；游戏参数、文本与商标不由本项目的 MIT 许可授权。

Steam连接识别、ETW测量和浮窗文字绘制参考或改编自 [SteamP2PInfo](https://github.com/tremwil/SteamP2PInfo) 及 Nightreign Edition（MIT）；存档编解码采用 [ER Save Manager](https://github.com/Hapfel1/er-save-manager) 的 MIT 历史提交中的最小子集。完整来源、提交号和许可见 `app/THIRD_PARTY_NOTICES.txt` 和 `app/licenses/`。

公开包不附带 Valve 的 `steam_api64.dll`；连接时从用户本机安装的游戏目录读取。软件与游戏开发商、发行商及 Valve 无关联。
