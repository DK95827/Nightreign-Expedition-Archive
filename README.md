# 黑夜君临 · 出击档案（NEA）

黑夜君临 · 出击档案（Nightreign Expedition Archive）是为《艾尔登法环 黑夜君临》玩家制作的 Windows 战果记录、配装分析、玩家标注与游戏内队友浮窗工具。

本工具：[下载 v1.2.5 Windows x64](https://github.com/DK95827/Nightreign-Expedition-Archive/releases/download/v1.2.5/Nightreign-Expedition-Archive-v1.2.5-windows-x64.zip) · 必要依赖：[安装 Npcap](https://npcap.com/#download)

## 游戏内浮窗

![游戏内浮窗示例](docs/overlay-preview.png)

游戏右上角会显示当前队友的信息：

- **顶部标题**：进行中对局／最近一场，点击后在主窗口打开本场对局的详细战果。
- **左侧色条**：对应游戏内队友颜色（蓝／绿／红）。
- **流派判定**：根据当前遗物与装备自动判定的流派，判定规则可自行修改。
- **本场 CE 判断**：自动判断，可手动更改，判定规则可自行修改。
- **游戏时长**：队友的《黑夜君临》Steam 总游玩时长。
- **Ping**：当前联机延迟（ms）。
- **连接质量**：联机网络稳定性指标（0～1，越接近 1 越稳定）。
- **Steam 昵称**：可点击，点击后打开该玩家的 Steam 主页。
- **同场次数（`N场`）**：可点击，点击后在主窗口列出与该玩家共同出击过的历史对局。
- **历史 CE 标记**：该 Steam 账号在历史记录中曾出现过的最强 CE 标记。
- **组队**：根据 Steam 好友关系标注疑似组队。
- **玩家标注**：你曾为该 Steam 账号写下的个人标注。

## 核心功能

- **战果记录与配装查看**：自动读取游戏存档并归档对局，方便查看。
- **自动识别流派与 CE**：内置可编辑的流派判别规则与有效词条规则，区分非法 CE、暗改 CE、完美遗物与疑似 CE，每颗遗物均可查看判定依据。
- **玩家标记库与同场统计**：按 SteamID 关联玩家，跨对局共享玩家标注，支持一键查看与某位玩家的全部同场历史。
- **批量存档导入与 SteamID 补全**：支持多选 `.sl2` / `.sl2.bak` 或递归扫描整个目录，导入对局记录与 SteamID。

## 第一次使用

1. 前往 [Npcap 官方下载页](https://npcap.com/#download) 安装 Npcap。
2. 在 [Releases](https://github.com/DK95827/Nightreign-Expedition-Archive/releases/latest) 下载本工具。
3. 将压缩包完整解压到**非系统受保护目录**（避免 C:\Program Files\），双击目录内的 `黑夜君临·出击档案.exe` 。
4. 前往 [Steam Web API Key 申请页](https://steamcommunity.com/dev/apikey) 免费申请 Steam Web API Key，复制后粘贴到 **设置 → Steam 与网络 → Steam Web API Key**（自动保存）。
5. 导入存档。
6. 保持 NEA 运行，出击！

## 致谢与声明

- 本工具已获授权内置 [Omnitreign](https://github.com/Smiunion/Omnitreign) 解码组件，Omnitreign 是 Smillick 为《艾尔登法环 黑夜君临》玩家制作的 Windows 对局录制与复盘工具，感谢 Smillick 及项目贡献者。
- 部分代码改编自 [SteamP2PInfo](https://github.com/tremwil/SteamP2PInfo)（MIT）与 [ER Save Manager](https://github.com/Hapfel1/er-save-manager) 的 MIT 历史版本。
- 本工具不会修改游戏文件或存档，也不自动操作游戏。
- 本工具为非官方社区项目，与 FromSoftware、发行商及 Valve 无任何隶属关系；CE 标签仅来自规则推断或用户标注，可能误判或漏判，不代表官方认定，请勿据此挂人或攻击其他玩家。
