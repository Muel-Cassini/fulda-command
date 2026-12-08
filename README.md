# 富尔达指挥所 / FULDA COMMAND

本地网页战役兵棋。以 WARNO 式架空 1989 年富尔达为背景，玩家负责战役指挥，局部交战自动结算。当前默认版本为 **v0.2**：M1 真实地理底座、M3 行动点/控制区、M4 多营 Battle、M5 规则/可选模型指挥、M6 合成序章剧本包。**地图是真实地理数据；部署、装备数量、战斗参数和事件强度仍是自建软件验收数据，尚未进行历史与效能校准；没有复制 WARNO 的游戏资产或数据库。**

v0.2 采用 Army General 风格的阶段、行动点、控制区、参战编组、退却和可旋转地形地图；默认主界面使用 MapLibre 与本地 M1 地形。旧 v1 页面已移到 `archive/v1/`，默认服务不再提供旧入口，`/legacy.html` 返回 404。模块分工、接口和验收见 [v0.2 统一开发交接](docs/统一开发交接.md)，视觉与端到端验收见 [M7 v0.2 界面重做](docs/UI_设计与验收.md)。

2026-11-08：M0 契约与 API 完成，包括 Schema/fixture、版本隔离服务、事务、命令去重、阵营视图和回放。[首批交付和验证记录](docs/M0_开发与验证.md)。

M1 地理模块：`fulda-huenfeld/0.2.0-m1`，500 m、1,147 格，含地形、历史参考与修订、物理路图和离线资源。M2 已把该地图接入主界面；`GET /api/v2/maps` 与 manifest 资源由本地服务提供。[M0–M1 集成记录](docs/M0_M1_集成与验证.md)。

2026-12-05：主网页已按 `stitch_ui.zip` 的 **Fulda Command — Tactical CRT Vector System** 重做，放弃旧网页视觉。新界面是单页应用，包含实时推演、历史回放、结算大屏、剧本编辑器、总体设置，以及战报、事件导演、规则 AI、通用错误和导入校验失败窗口。字体打包在本地，不使用 Tailwind CDN、Google Fonts 或外部图标库；CSP 仍只允许同源脚本与连接。设计与浏览器验收见 [M7 界面重做](docs/UI_设计与验收.md)。

2026-12-05 评审修复：全局观察与回放改用真实控制快照，补齐 objectives/depots 与全球战斗视图；M4 资格加入 AP/疲劳/组织/路线/状态原因和独立炮兵角色，防御姿态进入结算；M5 偏差报告补齐通信、能力、情报、补给、接敌和保全原因码、影响与延迟；M6 局部事件校验真实道路格并增加规则 AI 提议；便携包支持清单/路径/校验值导入；剧本完整导出需要显式作者权限；导入失败统一进入回滚页。详细验证见 [M7 界面重做](docs/UI_设计与验收.md)。

2026-12-05 完成 v0.2 接线：`V2_HOST` 改为真实 `M3CampaignStore`，M2 MapLibre 地图接入默认 SPA；M4 实现装备/组织/疲劳/退却与多营 Battle；M5 实现规则/可选模型指挥、通信队列与有限自主权；M6 交付 `scenarios/fulda-prologue/` 与事件导演。旧 v1 页面已移到 `archive/v1/`，不再由静态服务提供。

2026-12-05 界面补齐：交战预览与 M4 执行共用距离、疲劳、组织、弹药校验；已结算交战提供独立战报对话框（胜负、永久装备损失、本方战后状态与一次性裁决）；自动推进在导航下显示阶段/行动方横幅并可暂停。全量测试增至 **200 项**。

2026-12-06 演示层：单位状态牌、事件分层卡、WARNO 式双栏交战复盘、战前/战后快照、地图参战高亮/攻击箭头与底部字幕；AI 对战实跑记录见 [docs/demo-run/README.md](docs/demo-run/README.md)。

2026-12-05 交互修复：自动推进暂停与错误停止、底部状态条、设置页导入/事件导演、AI 代打、事件卡片与回放事件列表、陈旧编组/预览清理、hash 路由、模型清除复选框和编辑器目标删除/阵营编辑；新增移动与战后退却方向箭头。详见 [修复记录](docs/修复记录.md)。

v0.2 的 M3 规则在 `campaign/`：阶段与 AP、道路/越野机动、控制区、接敌中断、补给、休整、增援和强制退却，版本 `m3-campaign / 0.1.0-m3`。M4/M5/M6 与主界面接入已完成；合成部署与数值仍是软件验收数据，不代表历史 OOB。

## 启动

需要 Python 3.9 或更高版本，无需 pip、npm 或额外依赖。

- macOS：双击本目录的 `启动指挥所.command`，随后在浏览器游玩。保留终端窗口，关闭窗口或按 Ctrl+C 停止服务。
- 命令行：在本目录运行 `python3 server.py --open`。也可以手动打开 `http://127.0.0.1:8765`。
- 端口冲突：`python3 server.py --port 8766 --open`。
- 独立存档目录：`python3 server.py --data-dir /你的目录 --port 8766`。
- 演示剧本：双击 `启动演示.command`，或 `python3 server.py --scenario scenarios/fulda-demo --data-dir .runtime/pre-demo --port 8767 --open`。
- 自定义 v2 剧本包：`--scenario` 可指向含 `scenario.json` 的目录或 `scenario.json` 本身；不传时仍使用 `scenarios/fulda-prologue/`。不同剧本请使用独立 `--data-dir`，同一数据目录不能混装两个剧本。

服务只监听 `127.0.0.1`。同一服务的浏览器标签页共享一个本地战役；这是单人本地版本。

## 演示剧本

`scenarios/fulda-demo/` 是面向课程展示/答辩的 20–25 分钟合成剧本“富尔达 · 1989 · 许恩费尔德走廊”：北约侦察、多营交战、主战/支援/炮兵编组、战后状态、进入目标格、阶段交接、双方增援和多阶段推进、单位消灭/溃退/占点演示，累计 60 分胜利。完整讲解稿、时间轴和故障备用方案见 [演示剧本与讲解](docs/演示剧本与讲解.md)。

### 《缺口》富尔达篇

`scenarios/fulda-gap/` 是小说《缺口》富尔达篇（序至第五部）的本地 AI 对战演示：24 个初始单位、14 个增援、7 个目标、最多 8 阶段，使用真实 M1 地图，不接任何模型 API。启动 `启动小说演示.command` 或：

```bash
python3 server.py --scenario scenarios/fulda-gap --data-dir .runtime/novel-gap --port 8769 --open
```

右侧“演示幕表”读取剧本包内的 `narrative.json`，随阶段显示固定幕表；完整讲稿见 [单位交战与增援演示剧本](docs/单位交战与增援演示剧本.md)。固定的是人物/幕表，单位装备损失由本地规则 AI 演示性推演，不是历史 OOB。

现有 `fulda-demo` 演示剧本有 22 个初始单位、8 个增援、最多 6 阶段；显式设置 `battle_destroy_equipment: 2`，用于展示败方残部被消灭；默认规则为 0。剧本包包含完整 `scenario.json` 和 rules/formations/reinforcements/events/sources sidecar；`python3 make_demo_scenario.py` 可根据当前 M1 地图重新生成并校验。演示使用独立数据目录，不覆盖日常战役。界面截图见 [`docs/screenshots/v2-demo-live.png`](docs/screenshots/v2-demo-live.png)；AI 对战实跑记录、逐步截图和最终 75:10 结果见 [`docs/demo-run/README.md`](docs/demo-run/README.md)。

## 已实现

| 功能 | 操作 |
| --- | --- |
| v0.2 实时推演 | 默认 `/` 页面：M2 MapLibre 地图、M3 行动点/阶段、控制区、本方战斗序列 |
| 移动 / 防御 / 侦察 / 整补 / 待命 | 选择部队后预览 AP 与路线，再提交 M3 事务；移动与发起交战需点击地图目标格 |
| 多营交战 | 侦察接触后选择部队“发起交战”；玩家提交主战/辅助/炮兵编组，对方规则 AI 自动提交；M4 结算装备损失、组织、疲劳、退却和控制，并列出不可用原因与投入 AP |
| 结束行动 | manual/advisor 模式结束本方后，服务端运行对方规则 AI 并完成阶段交接 |
| 参谋辅助 | `/api/v2/advice` 生成只读方案，不执行；由玩家另行提交行动 |
| AI 对战 / 意图 | 会话模式切换；`AI 行动方` 连续推进并会依据已送达接触发起/结算交战；通信延迟进入持久化队列 |
| 事件导演 | M6 天气/通信/道路事件，强度 100–2000‰、持续 1–12 阶段；局部事件引用真实道路格；规则 AI 可提议但需确认 |
| 历史回放 | M3 历史帧 + M2 地图；只读，不重算规则或调用模型 |
| 结算大屏 | 积分、胜利状态、已知控制、AP、单位状态与历史帧 |
| 剧本编辑 | 完整 M3 剧本 JSON、服务端校验、原子安装；需要显式开启作者权限 |
| 总体设置 | 地图/会话/实际存档路径、规则 AI/模型接口、M3 剧本/存档与便携 ZIP 导入导出 |
| 战役设置 | v0.2 难度（按当前观察方非对称）、随机种子、有限自主权、事件强度；混合裁决作为下一场待应用记录 |
| 自动推进 / 暂停 | 顶部“自动推进”循环双方行动方；离开实时视图自动停止 |
| 意图结构 | 意图文本、目标格、风险、保留 AP、禁止事项；低风险不主动交战，高风险允许交战，约束外行动被拒绝 |
| 目标 / 补给 | Observation 公开目标与补给站；右侧面板点击目标格，M2 显示目标/补给叠加 |
| 单位状态牌 | 单位卡显示兵种符号、READY/失序/退却/摧毁、兵力/组织/疲劳/弹药条和 AP；状态统计与“只看异常”筛选 |
| 战报 / 支援 | BattleView 返回战前/战后单位快照、胜负、双方损失、歼灭/溃退数、一次性裁决；WARNO 式双栏战报复盘 |
| 交战演示 | 新交战结算时自动暂停/聚焦并打开战报；五拍时间线、参战编组、战前→战后和退却箭头 |
| 阶段变化 | 阶段切换显示目标易手、推进/退却、装备损失、增援和积分变化 |
| 交战地图聚焦 | 战报可“在地图上查看”：聚焦交战格、突出参战单位、攻击/退却箭头，并保留底部字幕 |
| 底部字幕 | 交战结算、目标易手、阶段推进、战场事件和战役结束以字幕提示；多条字幕显示 `1/N` 计数并自动轮播，高优先级字幕可打断低优先级字幕 |
| 移动方向箭头 | 预览与已提交移动显示蓝色路径箭头；战败退却显示橙色虚线箭头，方向按实际/计划路径计算 |
| AI 代打 | 多营交战卡可让规则 AI 代为本方提交主战/支援/炮兵，适合自动演示或不愿手动编组时使用 |
| 重置战役 | 设置页“重置战役”：保留难度/自主权/事件概率，清空当前战斗、事件、增援和历史并重开已安装剧本 |
| AI 对战演示 | 设置页“AI 对战演示”：切换到 AI 对战 + 全局观察并自动推进双方，适合快速检查完整演示 |
| 单位/增援演示 | `scenarios/fulda-gap/` + 右侧“演示幕表”：单位交战、增援到达、目标占点；本地 AI 对战、无模型 API |
| 战役结束 | 达到胜利阈值后停止自动推进，底部字幕显示胜方，自动进入结算大屏；胜利后不再提交一次 `end_side` 而产生“战役已结束”错误 |
| v1 归档 | 旧页面在 `archive/v1/`，不提供服务；v1/v2 使用独立 SQLite |

不配置 Key 也能完整游玩。离线规则 AI 可以调动双方、提出建议；离线意图模式只识别防守、侦察、进攻、整补等有限关键词。自由自然语言意图和特殊情况 AI 裁决需要模型接口。

## API Key

点击右上角“规则 AI”，启用模型并填写 **API Base URL、模型 ID、API Key**。模型 ID 应使用你的账号实际可用的名称。

支持 OpenAI 兼容的 Chat Completions 接口，提供 DeepSeek、OpenAI、OpenRouter 和 Ollama 地址预设。其他服务需要提供兼容接口；原生 Anthropic Messages 等不同协议目前未适配。Ollama 等本机服务可留空 Key。

- Key 只保存在本机服务的浏览器会话内存，不写入 SQLite、剧本、存档、前端 localStorage 或日志。刷新页面保留，服务重启后需要重新填写。
- Key 会发送给你配置的模型服务；该服务还会收到当前角色可知的游戏态势与任务。
- “保存并测试连接”会发出一次真实模型请求，可能产生费用。开发测试使用本地模拟接口，没有调用真实付费模型。
- 单局调用上限、供应商返回的 token 统计可查看。没有接入动态价格表，因此不显示美元费用。
- API 超时、拒绝、非法 JSON、不可执行命令或预算耗尽会显示原因，并回退至规则方案。测试连接失败仍计入调用次数。
- v0.2 规则 AI 按行动方阶段规划；“AI 行动方”只在需要时运行。配置模型后，模型方案仍逐条经过 `/api/v2/action-preview` 校验，失败回退规则方案；不会按每个营或地图刷新调用模型。
- 接口实现参考 [OpenAI 官方 Chat Completions 文档](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)。使用 JSON 文本响应以兼容更多服务，不依赖供应商特定工具调用格式。

## 规则与有限自主权

v0.2 按行动方阶段推进。每个阶段默认 4 AP；部队在真实 M1 道路/越野图上机动，进入敌控制区会中断，补给需要连通的后方补给站。天气/通信事件以千分比修正，同类事件取最强，不重复叠乘。阶段结束后恢复组织、疲劳、增援和得分；双方阶段结束才推进模拟时间。

M4 战斗以装备组件、组织、疲劳、弹药、地形、防御姿态和支援计算；主战、辅助与炮兵编组由双方提交，双方锁定后程序结算，结果包括装备永久损失、组织/疲劳、退却与地域控制。参战资格会检查 AP、疲劳、组织、弹药、距离和路线，并把不合格原因与投入成本返回界面；防御姿态经 `defense_modifier` 进入结算。难度只修正当前观察方的损失，不隐藏地同时放大双方。战力/装备数值是软件验收抽象，不是人员伤亡或历史效能。航空与专用工兵任务仍禁用并在编组界面标明。

M5 保留四种模式：直接指挥、参谋辅助、意图指挥、AI 对战。参谋方案只读，批准后才提交；意图/观战由规则 AI 或配置模型规划，模型输出仍逐条经过 M3/M4 校验。规则 AI 会依据已送达接触发起交战，并提交双方编组以完成结算。通信不畅时行动进入持久化 `command_queue`，下一阶段交付；有限自主权只允许在授权与补给条件下按保全命令整补，并记录偏差。偏差项包含原因码（通信/能力/情报/补给/接敌/保全等）、当时接触 ID、AP/时间/资源影响与报告延迟。意图结构包含目标、优先级、允许区域、风险、保留 AP 与禁止事项。所有模式共享同一事务规则和本方情报视图。

旧 v1 页面已移到 `archive/v1/`，不参与 v0.2 静态服务或导航。v1 与 v2 使用独立 SQLite，不能把旧存档直接解释为 v0.2 行动点存档；迁移说明见 [v1 存档迁移](docs/V1_存档迁移.md)。

## v0.2 剧本包与 v1 兼容格式

v0.2 主入口使用 `scenarios/fulda-prologue/`：`scenario.json` 是完整 `fulda-m3-scenario` v1，另外包含 `rules.json`、`formations.json`、`reinforcements.json`、`events.json`、`sources.json`。剧本编辑页可编辑完整 JSON，`POST /api/v2/scenario/validate` 只校验，安装/导入是原子事务。`GET /api/v2/scenario?full=1` 含双方初始部署，普通玩家需在确认后开启作者权限或切到观战模式。完整存档为 `fulda-m3-save` v1，普通导出只含观察方状态，完整导出需显式 `full=1`。便携 ZIP 包 `GET /api/v2/package` / `POST /api/v2/package/import` 会校验地图清单、路径和 SHA-256，并要求本机已安装同版本地图。

序章当前是合成部署：单位和装备从 v1 示意剧本映射到真实 M1 地理格，明确标记 `synthetic: true`；不是历史 OOB。

### v1 兼容格式

`scenarios/fulda-1989.json` 仍可作为 v1 后端兼容数据读取；以下 v1 字段说明只适用于归档接口：

顶层 `format` 为 `fulda-scenario`、`version` 为 `1`。主要字段：

| 字段 | 含义 |
| --- | --- |
| `title`、`description`、`provenance`、`sources` | 名称、背景、架空设定与来源说明 |
| `start_time`、`duration_turns`、`turn_minutes` | 模拟时间、回合总数、回合长度 |
| `bounds` | `[最小经度, 最小纬度, 最大经度, 最大纬度]` |
| `nodes` | 唯一 ID、地名、经纬度、地形、初始控制方 |
| `roads` | 相邻节点 `a` / `b` 与通行系数 `quality` |
| `units` | 唯一 ID、阵营、兵种、初始节点、资源、指挥官能力与授权 |
| `objectives`、`depots`、`goals` | 计分节点、双方补给站与任务 |
| `rules` | 行军速度、交战距离、侦察距离、补给距离 |
| `event_library` | 条件、概率、冷却、持续时长、效果类型与公告范围 |

阵营为 `blue` / `red`；节点可为 `neutral`。兵种为 `armor` / `mech` / `infantry` / `recon`；地形为 `town` / `urban` / `hills` / `forest` / `plain`。

这一节描述 v1 归档格式；v2 事件导演使用 `weather/comms/road/bridge` 和 100–2000‰ 强度，局部道路/桥梁事件必须引用真实道路格。v1 的 `weather/road/comms/supply/friction` 仅用于归档接口。

存档格式为 `fulda-save`，含全部双方数据、历史和实际模型输出；导出按钮有完整数据提示。适合作者编辑和事后分析。游戏正常运行时仍按战争迷雾过滤。导入会检查版本、节点引用、单位名单、资源守恒、路径、历史帧和事件数值，失败不会替换当前战役。

## 保存与验证

每次成功操作自动保存至 `.runtime/campaign.sqlite3`，重启后恢复；`.runtime` 已忽略。导出的 JSON 才是便于备份和分享的文件。

v1 兼容入口保留 `GET /api/history`（按观察方过滤的逐回合摘要）与 `POST /api/validate`（只诊断、不替换当前战役）。

v2 首次使用时创建同数据目录的 `campaign-v2.sqlite3`，不覆盖 v1 存档。主流程：`GET /api/v2/state`、`POST /api/v2/action-preview`、`POST /api/v2/actions`、`GET /api/v2/battles`、`POST /api/v2/route-view`、`GET /api/v2/movement-views`、`POST /api/v2/battle/<id>/ai-submit`、`POST /api/v2/reset`、`GET /api/v2/history`、`POST /api/v2/advice`、`POST /api/v2/ai-turn`、`POST /api/v2/intent`、`GET/POST /api/v2/settings`、`POST /api/v2/adjudicate`、`GET /api/v2/package`、`POST /api/v2/package/import`、`POST /api/v2/event`、`POST /api/v2/event/propose`、`POST /api/v2/authoring`、`GET /api/v2/battles?view=all`、`POST /api/v2/scenario/validate`、`GET/POST /api/v2/scenario`、`GET/POST /api/v2/save`。完整存档导出需要显式 `GET /api/v2/save?full=1`，其中含双方私有状态；普通 state 和回放始终按会话阵营过滤。

运行全部自动测试：

```bash
PYTHONPYCACHEPREFIX=.runtime/pycache python3 -m unittest discover -s tests -v
```

全量测试：**200 项，7 项跳过**。测试覆盖 v1 完整战役、M3 行动点/控制区/阶段、M4 Battle/资格/炮兵/防御姿态/退却、M5 规则/模型计划/通信队列/结构化偏差、M6 剧本包/事件范围/便携包导入、演示剧本的完整胜利流程、v2 HTTP 主流程、全局观察与回放、战争迷雾和凭据不落盘。`tests/browser/v2_flow.py` 覆盖 v0.2 主界面、失败导入回滚页、回放只读、战斗结果/编组/角色、目标/补给、设置和观战 AI；浏览器测试是可选 Playwright 依赖，基础 `python3` 环境未安装 Playwright。

结构：`engine.py` 为 v1 纯规则；`ai.py` 为模型适配；`server.py` 为本地服务与 v2 路由；`campaign/` 为 M3/M4；`command/` 为 M5；`scenario/`、`scenarios/fulda-prologue/` 与 `scenarios/fulda-demo/` 为 M6（后者为演示包，`make_demo_scenario.py` 可重建）；`static/index.html`、`app.js`、`style.css` 为 v0.2 Stitch 主界面；`static/map/` 与 `static/vendor/maplibre/` 为 M2；`archive/v1/` 保存旧 v1 页面，不属于 v0.2 静态服务。

## 当前边界

- 主界面已切到 v0.2；旧 v1 文件不再从页面导航进入。M3/M4 的历史编制、战斗与补给参数尚未校准，序章部署明确标记为合成数据。
- v0.2 聚焦陆上战役；M4 已有独立炮兵角色，但尚无完整航空任务、炮兵弹道/防空/工兵任务、无线电网络拓扑或国家层外交经济；航空与专用工兵入口在编组界面禁用并说明。
- M2 历史参考图层没有全部进入主界面；M5 通信队列是阶段级持久化队列，不是物理无线电网仿真。
- AI 对战/意图观战支持全局观察：仅 spectator 可请求 `view=all`，实时、回放、历史、战斗和全局战斗视图返回双方全知只读状态；全局回放保存当时真实控制，不合并双方已知控制。普通模式仍严格按本方迷雾过滤。
- v0.2 编辑器支持标题/回合上限/胜利分、单位、目标、补给、增援、事件库和战术节点/道路的增删改与 JSON 校验；M1 实际路网仍来自地图包，剧本战术节点会映射到最近真实格，战术道路以受系数约束的机动边进入预览/执行寻路，但不改写地图包几何。
- 内置剧本离线可用；**尚未接入自动互联网资料搜索**。模型不会因配置了聊天 API Key 就自动浏览网页。
- 事件在模拟时间节点生效；网页自动推进是连续触发回合，不是物理世界实时运行。
- 真实模型效果需使用你的服务、Key 和模型进一步验证；已经验证兼容协议、失败回退及本地模拟模型链路。

背景参考：[WARNO 官方介绍](https://eugensystems.com/games/warno/)。架构研究参考：[DIRECTIVE](https://github.com/cubes321/directive)、[WarGames](https://github.com/NoblerWorks-HQ/WarGames)、[Sandkasten](https://github.com/lerugray/sandkasten)。本项目代码独立编写，未复制这些仓库的源代码。
