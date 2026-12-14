# 黑夜君临 · 出击档案 v1.1.0-beta.1

- 启动即进入战果记录。主窗口包含统计、判别规则、数据管理、设置与关于。
- 点击浮窗标题或同场次数复用主窗口。归档后自动更新，手动“刷新”保留当前筛选。
- 修复出击前 Ping 字号过小。库操作并入顶栏，左侧滚动条对应全部筛选结果。默认缩放 80%，Ctrl + 鼠标滚轮可调整。连接游戏时复用当前 Steam 会话的日志设置，减少 Steam 窗口抢焦点。
- 修复深层目录中 SteamID 同步启动时路径过长的问题，待同步列表显示可定位的账号匹配异常。
- 每库保留最近两份有效自动备份。启动时检查战果库，损坏时提示恢复。导入不再保存游戏存档原件。
- 打开主窗口前统一申请授权。进入 SteamID 同步自动开始读取，换档后点击“刷新待同步列表”。
- 主窗口在前台时默认暂时隐藏浮窗，可在设置中关闭。浮窗和主窗口共用 Steam 主页打开方式。战后隐藏 Ping 和连接质量。
- 浮窗第一行按流派、CE 判断、游戏时长、Ping、连接质量排列。第二行按 Steam 昵称、同场次数、历史 CE、疑似组队、玩家标注排列。两行独立伸缩。
- 设置中可修改关闭窗口时的行为。默认关闭到托盘，右键托盘图标可退出程序。

## 使用
下载 windows-x64.zip，完整解压后双击 NEA 内的“黑夜君临·出击档案.exe”。独立窗口需要 Microsoft Edge WebView2 Runtime，缺少时回退到旧面板和浏览器。首次启动会在 NEA 下生成“用户数据”。升级前请从托盘完全退出，将原“用户数据”复制至新解压的 NEA 下，与“程序文件”并列。也可在“数据管理 → 从其他版本导入数据”选择来源程序的 NEA 目录或“用户数据”文件夹。来源数据保持不变。当前程序已有的数据将被整体替换，替换前的副本保留 3 天，到期后下次启动时自动清理。导入存档时，主窗口默认打开当前账号的存档目录。

公开版不含个人记录、API Key 和外部 Omnitreign 解码程序。公开版新开局无法通过该组件自动对应颜色。可在「设置 → 游戏与存档」核对两名已连接队友并手动对应，或在战后使用 SteamID 同步。CE 标签仅为工具推断或人工标记，请勿用于公开指控。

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

仓库地址：https://github.com/DK95827/Nightreign-Expedition-Archive

## 许可与致谢

自行编写的代码采用根目录 `LICENSE.txt` 中的 MIT 许可。第三方组件保留各自许可和版权；游戏参数、文本与商标不由本项目的 MIT 许可授权。

Steam连接识别、ETW测量和浮窗文字绘制参考或改编自 [SteamP2PInfo](https://github.com/tremwil/SteamP2PInfo) 及 Nightreign Edition（MIT）；存档编解码采用 [ER Save Manager](https://github.com/Hapfel1/er-save-manager) 的 MIT 历史提交中的最小子集。完整来源、提交号和许可见 `app/THIRD_PARTY_NOTICES.txt` 和 `app/licenses/`。

公开包不附带 Valve 的 `steam_api64.dll`；连接时从用户本机安装的游戏目录读取。软件与游戏开发商、发行商及 Valve 无关联。
