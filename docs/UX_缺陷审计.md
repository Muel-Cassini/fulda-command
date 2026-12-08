# v0.2 界面交互缺陷审计

日期：2026-12-05。范围：`static/index.html`、`static/app.js`、`static/style.css`、`server.py`、`campaign/`、`command/` 以及现有文档。

状态：**只审计，不修改代码。** 本轮使用本地 Chromium headless + DevTools Protocol 复现了自动推进、设置页入口、事件列表、会话切换和已结算交战等场景；其余条目来自代码路径核对。

> **2026-12-05 修复轮：** P0/P1 中的自动推进、底部状态条、设置页导入/事件、AI 代打、事件可读性、陈旧状态、hash 路由、AI 清除复选框和编辑器目标删除/阵营编辑已处理；详细修复清单见 [修复记录](修复记录.md)。本文件保留原始审计证据和尚未处理的低优先级项。

严重度：

- **P0**：阻断主要流程，或导致错误被重复执行。
- **P1**：主要入口失效、信息错误或状态污染，用户会明显遇到。
- **P2**：明显的体验/一致性问题，有绕行方式。
- **P3**：细节、可访问性或可维护性问题。

## 1. 用户已提出的四点，均确认

### 1.1 P0 自动推进没有可用的取消按钮

**现象**

点击“自动推进”后，顶部会出现带“暂停自动推进”的横幅，但 `loading` 全屏遮罩同时出现并覆盖它。用 DevTools 命中测试：暂停按钮中心点的最上层元素是 `#v2Loading`，不是按钮本身。

**代码路径**

- `static/app.js:49` `loading()` 显示 `#v2Loading`
- `static/app.js:460` `toggleAuto()` 启动 `runAuto()`
- `static/app.js:436` `stopAuto()` 只清除 `S.auto`，没有中止正在进行的请求
- `static/app.js:443` `runAuto()` 中 `S.autoTimer` 从未被赋值，`stopAuto()` 的 `clearTimeout` 是死代码
- `static/style.css:515` `.loading{position:fixed;inset:0;z-index:75}`，横幅没有更高层级

**影响**

AI 回合/FX 请求通常持续数秒，这段时间用户只能等待；报错对话框出现后横幅更不可达。

**预期**

暂停/取消控件必须位于遮罩之上，或把进度提示改成不遮断界面的底部状态条；取消应停止后续循环，并明确标记当前请求“完成后停止”或可中止。

### 1.2 P0 自动推进遇到错误不会停止，反而反复重试

**复现**

1. 准备一场交战但不提交本方编组。
2. 点击“自动推进”。
3. 页面弹出“仍有交战等待完成”。
4. 不关闭对话框，等待数秒：`S.auto` 仍为 `true`，`S.autoStep` 从 2 继续增加到 3、4、6……错误对话框保持打开。

**根因**

`endSide()`（`static/app.js:554`）和 `aiTurn()`（`static/app.js:566`）内部 `catch` 只调用 `showError()`，不重新抛出；`runAuto()` 的 `try/catch` 永远收不到错误，于是按 1 秒间隔继续下一轮。

**影响**

服务端被重复请求，错误不断覆盖/重复显示，自动推进无法通过界面停止；这正是“取消按钮不可用”之外更严重的自动推进缺陷。

**预期**

自动循环必须能识别一次失败并停止；错误只需提示一次；对于“未结算交战”这类可行动原因，应提供跳转到该交战/自动提交的明确动作，而不是重复提交结束阶段。

### 1.3 P1 无法选择“AI 自动交战/自动防守”

**现象**

- 直接指挥模式下，玩家准备交战后必须自己选择主战/支援/炮兵并提交；此时点“自动推进”会因“仍有交战等待完成”失败。
- 界面没有“让 AI 自动提交本方编组”“自动防守”“自动结算这场交战”的开关。
- 文档/代码注释提到这是一个显式战役设置，但实际不存在。

**代码路径**

- `command/service.py:375-382` 注释称 auto-committing 是 explicit campaign setting，但代码无条件 `submit_pending_battles(other)`
- `campaign/state.py:9` 的 `DEFAULT_SETTINGS` 只有 `difficulty / difficulty_side / autonomy / event_rate`
- `campaign/state.py:82` 还会主动删除 `auto_defense`
- `static/app.js:897` 的设置页没有对应控件

**影响**

“自动推进”和“AI 对战”的边界不透明：玩家不知道谁会替自己提交编组；当自动推进卡在未结算交战时，也没有可选的 AI 自动处理路径。

**预期**

明确二选一：要么在设置中提供“AI 自动提交防守/自动结算”开关并显示当前状态，要么在自动推进遇到未结算交战时弹出可操作提示（进入编组/交给 AI/停止自动推进），不能只报错。

### 1.4 P1 事件发生不明晰

**复现**

注入一个 weather 事件或触发自动事件后，右侧“事件与偏差”显示类似：

```text
m3_weather_permille
phase 3
审计用雷暴
```

再等待阶段推进，会看到 `phase`、`objective`、`recon`、`battle-prepared` 等内部事件混在一起；三个“本阶段目标得分”无法区分是哪一个目标。

**具体缺失**

- 直接显示内部 `kind`：`m3_weather_permille`、`m3_road_permille`、`phase`、`objective`、`battle-prepared`、`recon`，没有面向玩家的中文分类。
- 只显示 `expires_phase`，不显示发生的日/阶段、持续时间、作用范围、可见性、效果数值。
- 没有“生效中/已过期”状态；旧事件会一直留在列表里。
- 自动事件没有 toast、没有横幅、没有地图标记；`endSide` 忽略服务端返回的 `result.auto_event`（`static/app.js:562`）。
- 地图叠加只处理 objective/depot/battle（`static/app.js:399`），事件 scope 不会显示在地图上。
- 回放审计只有“事件 / 偏差 10 / 0”这样的计数，没有事件明细或时间线（见 3.5）。

**预期**

事件应有面向玩家的标题/类别、发生时刻、持续阶段、作用地域、效果强度、来源（自动/手动/AI 提议）、是否生效；自动事件应在提交阶段结果时立即提示，并能在回放中按帧查看。

## 2. 同类“阻断式反馈/不可取消”问题

### 2.1 P1 全屏 loading 遮罩阻断所有常规操作

`loading()` 除了启动，还用于：

- 结束本方行动（`static/app.js:556`）
- AI 行动方（`static/app.js:568`）
- 提交行动/结算（`static/app.js:543`）
- 参谋方案（`static/app.js:529`）
- 提交全部参谋建议（`static/app.js:529`）
- 切换会话（`static/app.js:475`）
- 校验/安装剧本（`static/app.js:874`）
- 保存并测试模型（`static/app.js:940`）

这些操作期间整个页面不可点击，没有进度、队列、剩余步骤或取消。建议把“进度/结果”迁移到界面底部的状态条，并保留地图、单位列表和取消入口。

### 2.2 P1 错误对话框会压住整个界面，且自动推进循环会重复弹出

`showError()` 使用 `showModal()`（`static/app.js:51-55`），自动推进出错时仍继续循环（1.2）。同一错误被反复显示，取消按钮在横幅里但被 dialog 遮挡。地图 WebGL 不可用时也会直接弹出错误对话框，没有“仅用列表/表格继续”的降级路径。

### 2.3 P2 自动推进达到 40 步后静默停止

`runAuto()` 的 `steps < 40` 达到上限后只调用 `stopAuto()`，没有提示“已达上限”，用户无法判断是完成、暂停还是失败。

### 2.4 P2 自动推进与手动操作/模态窗口没有互斥

自动推进运行期间，用户仍可在两次步骤之间点击行动、打开事件导演/文件/帮助/AI 设置。`openFiles`、`openEvents`、`openAdjudication`、`openAi`、`openHelp` 都不会暂停自动推进；`applySession`、`toggleGlobal` 也不停止自动推进。可能出现自动请求与手动请求交错、状态回写顺序不确定。

## 3. 设置、导入和事件入口不一致

### 3.1 P1 设置页“导入”按钮实际不可用

设置页“数据”区有“导入”按钮（`static/app.js:917`），点击可选择文件，但 `importPayload()` 开头是：

```js
if (S.view !== 'live') { toast('回放/评估视图为只读，不能导入', true); return; }
```

设置页的 `S.view === 'settings'`，因此必然拒绝。实测：选择文件后 toast 为“回放/评估视图为只读，不能导入”，文件对话框仍打开，导入没有发生。

**预期**

设置页要么允许导入，要么隐藏/禁用该按钮并写明“只能在实时推演导入”；当前是“入口可见、操作必失败、文案还指向错误视图”。

### 3.2 P1 设置页“事件导演”注入必然失败

设置页按钮 `v2SettingsEvents` 打开事件对话框；提交时 `injectEvent()` 同样检查 `S.view !== 'live'`（`static/app.js:998`），实测 toast“回放/评估视图为只读”，对话框关闭，事件未注入。

**预期**

与 3.1 相同：允许设置页注入，或在设置页不提供该入口。

### 3.3 P2 顶部“剧本与存档”在非实时视图仍可打开，但导入失败

顶部 `v2FilesBtn` 没有像事件按钮一样在 replay/assessment/editor/settings 禁用。文件对话框可以打开、导出可用，但导入会走 3.1 的拒绝路径，并显示“回放/评估视图”而不是“当前视图”。用户容易误以为导入文件本身有问题。

### 3.4 P2 模型设置对话框的“清除已保存 Key”不会复位

`openAi()`（`static/app.js:927`）重置了 Base/Model/Key，但没有重置 `v2AiClear`。实测：

1. 打开规则 AI 对话框，勾选“清除已保存 Key”。
2. 关闭对话框。
3. 再次打开：复选框仍为勾选状态。

下一次点“保存”会再次清空 Key，属于高风险误操作。应在每次打开时复位，或明确保留并显示“将清除 Key”的持续状态。

### 3.5 P2 事件导演表单不会复位

`openEvents()`（`static/app.js:967`）只刷新模板下拉和提示，不重置 kind/title/duration/severity/visibility/scope。上一次注入的事件值会留在下一次打开的表单中；如果用户直接提交，可能重复注入旧事件。

### 3.6 P2 “事件强度 %”实际是自动事件触发概率

设置页字段 `v2SettingEventRate` 的标签是“事件强度 %”（`static/app.js:910`），保存时除以 100 写入 `event_rate`。服务端 `host.maybe_event` 用它作为“本阶段是否尝试触发事件”的概率，不是事件 `severity`。真正的强度在事件导演里叫“强度 100–2000‰”。

**影响**

用户以为在调“事件有多强”，实际在调“事件多常发生”；两个概念冲突。应改名为“自动事件触发概率”或拆成两个设置。

### 3.7 P2 “校验并安装”在确认前就保存事件库

`validateEditor(install=true)` 的顺序是：

1. `applyEditorTables()`
2. `POST /api/v2/events/library`
3. `POST /api/v2/scenario/validate`
4. `confirmV2(...)`
5. 安装

如果用户在确认框点“取消”，事件库已经被写入。应把事件库保存放到确认之后，或与剧本安装放进同一事务。

## 4. 事件与回放的信息缺口

### 4.1 P1 事件列表把内部规则日志当作战场事件展示

`renderEvents()`（`static/app.js:344`）直接渲染 `state.events` 的 `kind`。实际会出现：

- `phase`（行动方交接）
- `objective`（目标得分）
- `recon`（侦察报告）
- `battle-prepared`（交战建立）
- `m3_weather_permille` / `m3_road_permille`（导演事件效果键）

这些不是同一层级的信息，却混在“事件与偏差”同一列表里。

### 4.2 P1 事件卡片缺少时间、作用域、效果和状态

卡片只有：

```text
kind        phase N
summary
```

没有日/阶段时钟、没有 `clock`、没有 `duration`、没有 `scope` 格、没有 `effects` 数值、没有 `visibility`、没有“生效中/已过期”。因此“发生了什么、在哪、影响了什么、现在还有效吗”都无法从界面回答。

### 4.3 P1 目标得分事件无法区分目标

阶段结束会为每个得分目标生成 `objective` 事件，summary 都是“本阶段目标得分”，没有目标 ID、格、分数。三个连续事件看起来完全一样。

### 4.4 P1 自动事件没有即时反馈

`endSide()` 的 toast 只处理 `result.ai_turn.error/awaiting_defense`，没有读取 `result.auto_event`；`aiTurn()` 也只汇总行动数量。自动事件要等 `loadState` 后才会出现在右侧列表里，而且没有地图标记或高亮。

### 4.5 P1 回放没有事件明细或时间线

回放审计只显示“事件 / 偏差 10 / 0”的计数，没有当前帧的事件列表。`GET /api/v2/movement-views` 和地图组件的 `playEvents()` 都没有被主界面使用，因此也没有移动/交战的逐事件回放。用户无法从回放判断“这场战斗/这个事件发生在哪一步、为什么”。

### 4.6 P2 事件作用域输入是自由文本，且对所有类型都显示

事件导演的“局部道路格”输入框对所有 kind 都显示；服务端只允许 road/bridge 带 scope，其他类型会 400。用户需要手动输入真实道路格 ID，没有候选列表或地图点选，提交后只能从通用错误对话框得知失败。

## 5. 状态污染与陈旧选择

### 5.1 P1 切换会话/全局观察后，支援、炮兵、资格和参谋建议残留

实测：在蓝方设置 `support=B01`、`artillery=B03`、`advice=...`，切换到意图模式后：

- `S.support` 仍为 `['B01']`
- `S.artillery` 仍为 `['B03']`
- `S.eligible` 仍是旧值
- `S.advice` 仍存在

`applySession()`（`static/app.js:472`）只清空 `selected/target/previewAction/battleId`。`toggleGlobal()`（`static/app.js:467`）只清空 `selected`。这些残留可能被下一场交战或旧参谋按钮再次使用。

### 5.2 P1 AI 行动后预览/编组状态不清空

`aiTurn()`（`static/app.js:566`）清空了 `selected/target/battleId`，但没有清空 `S.previewAction`、`S.support`、`S.artillery`、`S.eligible`、`S.advice`。如果 AI 行动前存在预览，提交按钮可能仍指向旧的 `expected_revision`，提交时才报过期。

### 5.3 P1 点击已结算交战的“查看战报”会残留 `battleId`

点击已结算交战卡时，`static/app.js:1096-1098` 先设置 `S.battleId`，再打开战报并 `return`，没有清空或重新渲染。关闭战报后：

- `S.battleId` 仍指向已结算交战
- `renderActions()` 中 `resolved` 为真，`v2PreviewBtn` 会被禁用（`static/app.js:394-395`）
- 如果之前存在 `S.previewAction`，`v2SubmitBtn` 可能仍处于可提交状态

实测确认：打开并关闭战报后 `S.battleId` 仍为该战斗，预览按钮保持禁用。

### 5.4 P2 参谋建议可跨模式残留，且“批准全部”缺少模式检查

`renderInspector()` 只要 `S.advice` 存在就渲染“批准并提交全部建议”按钮；`submitAdvice()` 只检查 `S.advice.actions.length / S.busy / S.view`，不检查当前模式是否仍允许玩家行动。切换到观战/意图后仍可能看到旧建议按钮，点击后由服务端拒绝，或提交不该提交的动作。

### 5.5 P2 参谋建议逐条提交，失败不回滚

`submitAdvice()`（`static/app.js:526`）循环提交每条建议，每条都单独 `POST /api/v2/actions`。中途失败时，前面的动作已经写入，后面的没有执行；界面只显示一个错误，用户无法知道“已执行到第几条”。文案“批准并提交全部建议”承诺了原子性，但实现不是原子的。

### 5.6 P2 打开回放/结算/编辑器时先改 `S.view` 再请求数据

`openReplay()`/`openAssessment()`/`openEditor()` 都是先设置 `S.view`，再 `await api(...)`。请求失败时 `navigate()` 的 `.catch(showError)` 只弹错误框，没有把 `S.view` 恢复或重新 `renderAll()`，可能出现“导航状态已变、页面仍是旧内容”的不一致。

### 5.7 P2 `toggleGlobal()` 没有错误处理

`toggleGlobal()` 内 `await loadState()` 没有 try/catch，点击处理器也不 `.catch`。网络失败会产生未处理的 Promise rejection，且按钮状态可能停在半途。

### 5.8 P2 回放快速切帧存在竞态

`setReplayFrame()` 每次 `await api('/api/v2/state?frame=...')` 后直接写地图和标签。快速点击上一帧/下一帧时，先发出的请求可能后返回，覆盖后发出的请求，显示错误帧。没有请求序号或 AbortController。

### 5.9 P2 目标没有地图高亮

`onTarget` 只写入 `S.target` 和底部文字（`static/app.js:112`），`updateMapOverlays()` 只画 objective/depot/battle（`static/app.js:399`）。点击目标条或地图后，地图上没有目标格标记/准星/高亮；对于 `prepare_battle` 也没有路线或目标预览。

### 5.10 P2 单位列表缺少疲劳/组织/弹药等可用性摘要

`renderUnits()`（`static/app.js:210`）只显示 AP、兵种、状态和格。演示里 B09“疲惫”营在列表中与正常单位外观相同，直到打开交战编组才看到“疲劳过高/组织过低/弹药不足”。Stitch 设计的单位卡强调 STR/状态/通信；当前列表没有把“不可用原因”提前暴露。

### 5.11 P3 行动提示与选择状态矛盾

未选择任何单位时，`renderActions()`（`static/app.js:386`）仍显示“已选部队；请在地图上点击目标格”。实测 `selected=0`，提示仍是“已选部队”。应改为“先选择部队”。

## 6. 导航、路由和视觉反馈

### 6.1 P2 主导航不更新 URL hash，刷新/后退丢失视图

`navigate()`（`static/app.js:1063`）只改 `S.view` 和 DOM，不写 `location.hash`。实测点击“历史回放”后：

- `S.view = 'replay'`
- `location.hash = ''`

刷新页面会回到实时推演；浏览器后退不会回到上一个视图。文档把 `#live/#replay/#assessment/#editor/#settings` 写成路由，但用户操作没有真正产生路由。

### 6.2 P2 事件/目标没有地图标记，回放也没有逐事件动画

`updateMapOverlays()` 不处理事件 scope；`onTarget` 不画目标；`playEvents()` 和 `/api/v2/movement-views` 未被主界面调用。用户只能从右侧文字推断发生地点，回放只能看帧快照。

### 6.3 P2 地图错误的处理是阻断式

WebGL 不可用或地图资源失败时，`onStatus` 走 `showError()` 对话框，地图区域空白，没有“仅列表模式/加载提示/重试”的降级路径。地图依赖本地 WebGL；这是明确边界，但错误呈现应与“可用但受限”区分。

## 7. 编辑器能力与文案不一致

### 7.1 P2 目标只能增/改，不能删

`renderEditorSummary()` 的目标表（`static/app.js:704`）只有格和分数输入，没有删除按钮；单位、补给、事件、增援、节点、道路都有删除按钮。README 写的是“目标……增删改”，实际缺少删。

### 7.2 P2 单位/增援的阵营不可编辑，新增单位总是蓝方

单位表“阵营”列是只读文本（`static/app.js:703`）；`addEditorUnit()`（`static/app.js:722`）和 `addEditorReinforcement()`（`static/app.js:786`）都复制蓝方单位，没有阵营选择。想从编辑器添加红方单位/增援只能改 JSON。

### 7.3 P3 编辑器打开时渲染全部 1,147 个地图格

`renderEditorSummary()` 末尾把 `S.map.cells` 全量渲染成表格。对 1,147 格可以工作，但打开编辑器会明显变慢，且表格淹没结构表；更适合分页/筛选/折叠。

### 7.4 P3 `openEditor()` 失败后状态不恢复

同 5.6；`S.view='editor'` 已经设置，但 `renderAll()` 没有执行，错误框关闭后导航与内容可能不一致。

## 8. 文档与实现不一致

### 8.1 P1 `auto_defense` 被文档/代码注释描述为“显式设置”，实际没有

`command/service.py:375` 注释、M7 文档中的“AI 回合没有交互式防守方……这是强制收尾”与实际行为混在一起：代码无条件自动提交，没有开关。见 1.3。

### 8.2 P1 通信队列没有界面/观察字段

文档多次说明 M5 通信延迟进入持久化队列、可查看待执行/送达/拒绝。但 `Observation` 没有 `command_queue`，主界面也没有“待执行命令/延迟”面板；玩家只能从 `communications_delayed` 的 toast 和偏差记录间接推断。需要在观察 DTO 与右侧面板中补“队列/延迟/下一次交付”。

### 8.3 P2 README 说“自动推进可暂停”，但当前暂停不可达且错误不停止

见 1.1/1.2。文档描述的是目标行为，不是当前行为。

### 8.4 P2 设置页的导入/事件入口与文档功能表冲突

README 把“剧本/存档导入导出、事件导演”列入设置入口，但设置页的导入和事件注入实际被 `S.view !== 'live'` 拒绝。见 3.1/3.2。

### 8.5 P2 “事件强度 %”命名与后端语义不一致

见 3.6。

## 9. 可访问性与控件状态

### 9.1 P2 loading/自动推进没有可访问状态

`#v2Loading` 没有 `role="status"`/`aria-live`/`aria-busy`；自动推进横幅没有 `role="status"`。屏幕阅读器不知道“正在结算”或“自动推进第几步”。

### 9.2 P2 地图工具按钮只有 `title`，没有 `aria-label`

`v2ResetCamera`、`v2ObliqueCamera`、`v2ToggleControl` 是纯图标按钮，只有 `title`；键盘/屏幕阅读器用户难以识别。对话框关闭按钮有 `aria-label`，这两类按钮没有统一。

### 9.3 P2 禁用按钮缺少原因提示

`v2AiTurnBtn` 在玩家本方行动时被禁用，`v2EndSideBtn` 在非本方/非 live 时被禁用，但按钮没有可见原因或 tooltip。用户只能猜测“为什么不能点”。

### 9.4 P3 视图切换没有焦点管理

切换实时/回放/结算/设置后，焦点仍停在导航按钮上；对于键盘用户，需要重新 Tab 很长的路径才能进入内容区。

## 10. 建议修复顺序（本轮不执行）

| 优先级 | 项目 | 原因 |
| --- | --- | --- |
| 1 | 1.1 / 1.2 自动推进取消 + 错误停止 | 会产生重复请求和不可控循环 |
| 2 | 2.1 全屏 loading 改为底部状态条 + 取消 | 影响所有长操作 |
| 3 | 3.1 / 3.2 设置页导入与事件入口 | 入口可见但必然失败 |
| 4 | 1.3 明确 AI 自动交战/自动防守开关 | 自动推进卡死的直接原因 |
| 5 | 1.4 / 4.x 事件分类、详情、自动事件提示、回放事件线 | 用户无法理解发生了什么 |
| 6 | 5.1–5.3 清除陈旧支援/资格/预览/已结算 battleId | 可能提交错误动作 |
| 7 | 6.1 hash 路由、6.2 目标/事件地图标记 | 导航与空间反馈 |
| 8 | 7.1 / 7.2 编辑器目标删除、阵营编辑 | 文档承诺的编辑能力 |
| 9 | 9.x 可访问性 | 低风险、可独立做 |

## 11. 已确认“不是本轮 bug”的边界

- 观战/意图模式下隐藏玩家编组按钮、由 AI 接管：符合四模式设计，但需要把“谁提交编组”显示清楚。
- 回放/结算视图禁止导入：符合只读设计；问题在设置页被误判为只读。
- 不配置模型 Key 时规则 AI 仍可完成回合：符合离线优先设计。
- 地图需要 WebGL、没有完整航空/工兵任务：文档已声明；问题是错误/降级呈现，而不是能力缺失。
- 事件提议不自动注入：符合“提议需确认”的设计。
