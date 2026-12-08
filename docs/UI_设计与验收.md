# M7 v0.2 界面重做与端到端验收

更新日期：2026-12-05。对应实现：`static/index.html`、`static/style.css`、`static/app.js`、`static/map/`，以及 `server.py`、`campaign/host.py`、`campaign/battles.py`、`command/`、`scenario/`。

## 1. 当前结论

主页面现在运行 **v0.2**：M3 行动点/阶段/控制区/补给/退却规则，M4 多营 Battle，M5 规则与可选模型指挥，M6 合成序章剧本包与事件导演，M2 的本地 MapLibre 地图底座。旧 v1 页面已移出 `static/` 到 `archive/v1/`，静态服务返回 404；v2 浏览器回归不包含 v1 页面。v1 数据仍由独立 API 读取，迁移边界见 [V1 存档迁移](V1_存档迁移.md)。

2026-12-05 评审修复：全局观察补齐 objectives/depots，回放保存并返回真实控制、单次事件和双方战斗；M4 资格/原因/成本、独立炮兵与防御姿态进入结算；M5 结构化偏差和意图优先级/允许区域；M6 局部事件真实道路格校验与规则 AI 提议；便携 ZIP 导入校验；剧本完整导出要求作者权限；失败导入进入专用回滚页；战术道路进入剧本层寻路。

设计仍以 `stitch_ui.zip` 的 **Fulda Command — Tactical CRT Vector System** 为视觉基线：深色磷光、1px 发丝线、冰青/华约橙、League Gothic / Voltaire / Source Code Pro、方角、无投影、无玻璃拟态。字体全部本地打包，不请求 Tailwind CDN、Google Fonts 或外部图标库。

**诚实边界：** 地图是真实 M1 地理底座；但剧本部署、装备数量、战斗参数和事件强度是为软件验收编写的合成数据，不是历史 OOB，也不是 WARNO 数值复刻。M4 当前支持主战/辅助/炮兵编组、装备损失、组织/疲劳、防御姿态、退却与地域控制，不含完整航空、工兵任务、炮兵弹道或国家级经济外交；航空/专用工兵入口在编组界面禁用并说明。

## 2. 架构接线

### 2.1 服务端

- `server.py` 的 v2 入口不再使用 `FixtureRules`。`V2_HOST` 惰性创建 `campaign.host.M3Host`。
- `M3Host` 用 `M3CampaignStore` 持久化 World + M3 私有 campaign；每个请求都是独立事务，端口、AP、阶段、增援、退却、Battle 结果和命令队列都在同一 SQLite 状态中。
- `GET /api/v2/state`、`POST /api/v2/action-preview`、`POST /api/v2/actions` 走 M3 真实规则；合法行动由 `CampaignRules.plan/apply` 校验。
- `POST /api/v2/actions` 的 `prepare_battle` / `submit_force` 走 M4；玩家提交后，服务端用规则 AI 自动提交对方编组，双方提交后立即结算。
- `POST /api/v2/actions` 的 `end_side` 在 manual/advisor 模式下自动运行对方规则 AI，并完成阶段交接。
- `GET /api/v2/battles`、`GET /api/v2/battle/<id>` 输出观察方过滤后的 BattleView；spectator 的 `?view=all` 返回双方战斗矩阵。
- `POST /api/v2/route-view`、`GET /api/v2/movement-views` 登记 M3 路线与运动视图。
- `POST /api/v2/advice` 生成只读参谋方案；`POST /api/v2/ai-turn` 运行当前行动方的规则/模型指挥官。
- `POST /api/v2/event` 走 M6 事件导演，接受天气/通信/道路（桥梁同道路）的有界数值效果，局部范围必须是真实道路格；`POST /api/v2/event/propose` 返回未注入的规则 AI 提议；`POST /api/v2/adjudicate` 写入带 side/reason/case 的待应用裁决，只在下一次 Battle 结算时消费并清空。
- `GET /api/v2/history` 输出观察方历史摘要；`POST /api/v2/scenario/validate` 只校验不安装；`/api/v2/scenario`、`/api/v2/save` 使用 `fulda-m3-scenario v1` / `fulda-m3-save v1`；完整剧本导出需要 spectator 或显式 `POST /api/v2/authoring` 确认，便携 ZIP 由 `POST /api/v2/package/import` 校验清单/路径/校验值。
- CSP 已允许 MapLibre 同源 Worker 和 `blob:` 图片；仍禁止外部脚本和外部连接。

### 2.2 M4

`campaign/units.py` 提供透明装备组件与战力摘要；`campaign/battles.py` 实现：

- 目标格/距离/已知接触检查；
- 主战/辅助/炮兵资格，检查 AP、疲劳、组织、弹药、距离与路线，并公开不合格原因和投入成本；
- 双方 `submit_force`、重复提交拒绝；
- 装备损失、组织/疲劳变化、退却与地域控制回写；防御姿态经 `defense_modifier` 进入战力；
- 观察方 BattleView 不暴露对方私有编组；航空/专用工兵入口禁用并说明。

### 2.3 M5

`command/service.py` 实现规则计划、参谋只读方案、意图/观战自动回合、通信延迟队列、有限自主整补偏差和通信/能力/情报/补给/接敌/保全原因码；`command/model.py` 是可选模型规划器，模型输出仍逐条走 `action-preview` 校验，失败自动回退规则方案。模型 Key 不写入 v2 存档或日志。

### 2.4 M6

`scenario/package.py` 生成并读取 `scenarios/fulda-prologue/`：完整 `scenario.json`、`rules.json`、`formations.json`、`reinforcements.json`、`events.json`、`sources.json`。序章包含双方阶段 2 增援、天气/通信/道路事件和合成部署，明确标记 `synthetic: true`；局部事件校验真实道路格，规则 AI 可提议但不会自动注入。

## 3. 五个主界面

| 路由 | 页面 | 主要能力 |
| --- | --- | --- |
| `#live` | 实时推演 | 会话阵营/模式、部队列表、AP、M2 MapLibre 地图、移动/防御/侦察/整补/待命、发起交战、交战提交、结束行动、参谋方案、AI 行动方 |
| `#replay` | 历史回放 | M3 帧滑块、M2 回放地图、控制/AP/状态/事件审计；不重算规则 |
| `#assessment` | 结算大屏 | 积分、胜利状态、已知控制、AP、单位状态和历史帧表 |
| `#editor` | 剧本编辑 | M3 完整剧本 JSON、服务端校验、原子安装 |
| `#settings` | 总体设置 | 地图/会话/存储路径、规则 AI 配置、AI 对战演示、M3 剧本/存档导入导出、重置战役 |

归档：旧页面在 `archive/v1/`，不在 `static/`；v1 API（`/api/state`、`/api/orders`、`/api/advance`）使用独立 SQLite。v0.2 主流程不依赖 v1 页面。

## 4. 关键交互

- 选中部队后移动/交战需要点击地图目标格；接触格也可以设为目标，选中部队不会被清空。移动预览显示虚线路径与方向箭头；提交后保留蓝色路径箭头；战败退却显示橙色虚线箭头。
- “预览规则结果”调用 `/api/v2/action-preview`，显示 AP、路线和风险；“提交行动”才写事务。M4 交战预览与执行共用距离/疲劳/组织/弹药校验，超出交战范围会在预览阶段给出原因，不再先报价后失败。
- 准备交战后，对方 AI 自动提交；玩家在“多营交战”选择交战并提交本方主战部队后结算，也可以点击“AI 代打”让规则 AI 代为本方选择主战/支援/炮兵并提交。已结算的交战卡打开“交战战报”对话框，展示胜负、双方装备损失、本方组织/疲劳/弹药与一次性裁决；观战全局视图展示双方编组。
- “结束本方行动”只在 manual/advisor 模式可用；它完成本方交接并运行对方规则 AI。AI 对战/意图模式使用“AI 行动方”；顶部“自动推进”可循环双方并暂停，运行时在导航下方显示当前步数、阶段与行动方横幅；暂停按钮位于非阻断的底部状态条之上。规则 AI 会依据已送达接触发起交战并提交双方编组，避免阶段被未结算战斗永久阻塞。
- 意图模式提供意图文本、目标格、风险、保留 AP、禁止事项；低风险不主动交战、高风险允许交战，约束外行动被拒绝并记录偏差。
- AI 回合没有交互式防守方，规则 AI 会自动提交防守编组并结算，避免阶段被未结算战斗卡死；这是强制收尾。
- 混合裁决窗口要求 side/reason/case/modifier，写入一次性待应用记录；设置页显示 pending。
- 回放、结算、编辑器禁用结束行动/AI 行动/事件/自动推进；设置页允许导入和事件注入；设置页的导入/事件与顶部入口使用同一服务端校验。
- 单位卡显示兵种符号、READY/失序/退却/摧毁、兵力/组织/疲劳/弹药条和 AP；顶部状态统计和“只看异常”可快速定位损失单位。
- BattleView 返回战前/战后单位快照（`snapshots.before/after`）、胜负、双方损失、歼灭/溃退数和一次性裁决；战报显示双栏编组、每单位兵力/组织/疲劳/弹药变化和摧毁/退却徽章。
- 战报新增“发现/决策/射击/评估/后果”五拍时间线；自动推进遇到新交战结算会暂停并聚焦/打开战报。
- 战报提供“在地图上查看”：聚焦交战格、突出参战单位、显示双方攻击箭头和橙色退却箭头；聚焦时只保留本场相关箭头，避免普通移动箭头堆叠。
- 阶段切换生成“阶段变化”面板：目标易手、推进/退却、装备损失、增援和积分变化；目标圆圈按控制方着色，前线/控制区加粗。
- 事件区按“当前战场事件 / 已结束 / 作战日志”分层；事件卡显示类别图标、标题、效果、阶段、范围、强度和 ACTIVE/EXPIRED。
- 右侧“演示幕表”读取剧本包 `narrative.json`，随阶段显示固定幕表；脚本包没有 narrative 时自动隐藏。
- 底部字幕提示交战结算、目标易手、阶段推进、战场事件和战役结束；多条字幕显示 `1/N` 计数并自动轮播，高优先级战斗字幕会打断低优先级阶段字幕。
- 到达胜利阈值后自动推进停止，显示“战役结束 — 胜方”字幕，并自动进入结算大屏；不会在胜利后再次提交 `end_side` 而产生“战役已结束”错误。
- 事件导演接受天气/通信/道路（桥梁同道路）强度 100–2000‰、持续 1–12 阶段；编辑器校验概率、冷却和范围，自动事件按全局概率与事件字段筛选；局部道路格必须是真实道路格，规则 AI 提议只填表、不自动注入。事件卡显示中文类别、发生时间、到期阶段、可见性、作用范围和效果，并区分 ACTIVE/EXPIRED；内部阶段/目标/侦察/交战事件在“作战日志”中紧凑显示；自动事件会合并进阶段 toast 并显示地图标记。
- 设置页“重置战役”会保留难度/自主权/事件概率，清空当前交战、事件、增援和历史并重开已安装剧本；导入校验失败不替换当前战役，JSON 语法错误也进入专用回滚页并显示路径表；完整存档导出是显式按钮。主导航使用 hash 路由（`#live/#replay/#assessment/#editor/#settings`），刷新和浏览器后退保留视图。

## 5. 测试

```bash
PYTHONPYCACHEPREFIX=.runtime/pycache python3 -m unittest discover -s tests -v
# 200 tests, 7 skipped, OK

python3 tests/browser/v2_flow.py   # v0.2 主界面 8 项（需可选 Playwright）
```

浏览器回归需要可选依赖：

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
```

v0.2 浏览器回归覆盖：M1 地图加载、M3 观察/目标、失败导入回滚页、侦察、发起交战、对方自动提交、Battle 战报/编组/角色、结束行动→对方 AI→阶段推进、移动预览/提交、意图持久化、观战全局目标/补给/战斗、回放只读、结算大屏、剧本校验、设置与真实数据目录。演示剧本 `scenarios/fulda-demo/` 另有单元回归 `tests/test_demo_scenario.py`，覆盖包校验、真实道路事件范围、侦察→交战（含单位消灭/溃退）→移动/占点→多阶段胜利流程。基础 `python3` 环境未安装 Playwright；浏览器回归需按 [tests/browser/README.md](../tests/browser/README.md) 建可选 venv，不能把未运行环境当作已验证。

本轮新增 UI 变更（交战预览一致性、战报对话框、自动推进横幅、结算目标/战损表）使用本地 Chromium headless + DevTools 协议抽查：实时地图、回放、结算、设置、事件/规则 AI/帮助对话框均可打开，无页面异常；已结算交战可打开战报对话框，自动推进横幅可显示和暂停。未重新安装 Playwright，因此 `tests/browser/v2_flow.py` 本轮没有重跑；它仍需在具备 Playwright 的环境执行。

截图见 `docs/screenshots/`，当前主界面由 `v2-*.png` 表示，演示剧本使用 `v2-demo-live.png`，移动/退却箭头见 `v2-move-arrow.png` / `v2-retreat-arrow.png`；A+B+底部字幕的 AI 对战实跑截图见 [docs/demo-run/README.md](../docs/demo-run/README.md)。旧 v1 图仅作历史归档。

## 6. 仍然明确的边界

- 序章部署、装备数量、损失参数和事件强度是合成验收数据，不是历史 OOB；M4 不包含完整航空、炮兵弹道、工兵或国家经济外交。
- M5 模型规划只有在配置了可用模型时才启用；规则 AI 始终可完成回合。通信队列是服务端持久化的阶段级队列，不是无线电网络拓扑仿真。
- M2 历史参考图层没有全部放进主界面；当前主界面使用地形/道路/控制/单位/接触/目标/补给层。
- AI 对战/意图观战提供全局观察：仅 spectator 可请求 `view=all`，实时、回放、历史和评估显示双方全知只读状态；普通模式仍按本方迷雾过滤。
- 编辑器支持全部单位（名称/格/AP）、目标、补给、增援、事件库（含概率/冷却/范围）、战术节点和战术道路的增删改并写回 JSON；事件库保存到数据目录。战术节点映射到最近 M1 真实格，战术道路以受系数约束的剧本层机动边进入预览/执行寻路；不改写 M1 地图包几何。
- M6 只交付一个合成序章包，不代表整个富尔达战役资料库完成。
