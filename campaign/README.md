# M3 战役规则与 M0 交接

2026-12-05，规则版本 **`m3-campaign / 0.1.0-m3`**。M3 已加入阶段与 AP、道路/越野机动、控制区、接敌中断、补给、休整恢复、预定增援、阶段目标和强制退却。默认 v0.2 主网页已通过 `campaign.host.M3Host` 使用本规则；旧 v1 页面已移到 `archive/v1/`，不再由静态服务提供。

M3 保存真实道路端口，解决了仅存 `cell_id` 会丢失桥上位置、立交连接和后续合法路线的问题。两个完整演示分别使用 35 格合成战区和 **M1 `fulda-huenfeld/0.2.0-m1` 真实地理**；所有演示部队、部署和数值均为软件验收数据，不是历史编制或 WARNO 内部参数。

## 1. 运行与文件入口

Python 3.9+，仅标准库，运行时不需要 GIS、Node 或模型 API。项目根目录执行：

```bash
PYTHONPYCACHEPREFIX=/tmp/fulda-m3-pycache python3 -m campaign.demo --output /tmp/fulda-m3-demo
PYTHONPYCACHEPREFIX=/tmp/fulda-m3-pycache python3 -m campaign.demo --output /tmp/fulda-m3-geo-demo --map maps/fulda-huenfeld
PYTHONPYCACHEPREFIX=/tmp/fulda-m3-pycache python3 -m unittest discover -s tests -p 'test_campaign*.py' -v
```

每次演示使用新的输出目录；已有数据库会被拒绝覆盖。输出包括临时 SQLite、双方完整开发存档、蓝方 Observation、蓝方已提交路径和六条行动记录。`examples/synthetic/`、`examples/real-geography/` 保存本版验收 JSON，不包含 SQLite 或用户状态。完整 `save.json` 含双方合成私有数据，前端只接收 `observation-blue.json` 和相应过滤查询。

| 文件 | 职责 |
| --- | --- |
| `profile.py` | 版本化游戏参数与兵种机动类别 |
| `space.py`、`movement.py` | 同一米制道路/越野状态图、地面接入、精确路径及统一 AP 计费 |
| `control.py` | 权威控制区与独立的已知接触约束、可见控制边界 |
| `logistics.py` | 共用状态图的补给连通查询 |
| `turns.py` | 双方顺序、恢复、增援、计分及胜利检查 |
| `effects.py` | 已送达、有限、不可重复叠乘的事件效果 |
| `rules.py` | 行动校验、观察适配、事务内规则绑定、M4 空间结果钩子 |
| `state.py`、`store.py` | M3 私有存档验证与 SQLite 原子提交、幂等、恢复和回放 |
| `fixtures.py`、`demo.py` | 合成验收与真实 M1 地理联调 |

## 2. 契约边界与 M0 接入

`Unit / World / Observation / Action / Preview / GameEvent / ActionResult` 继续使用 **M0 `0.2.0-m0.1`**。M3 的 Observation 没有新增顶层字段；M2 当前数据适配器可以接受真实地理演示输出。合成演示的 `integration_status` 保持 `synthetic-fixture`，`capabilities` 标出实际可用的 `m3:*` 操作。

以下是 M3 自有格式，不冒充已冻结的 M0 v2 Save/Scenario：

| 格式 | 内容与用途 |
| --- | --- |
| `fulda-m3-scenario / 1` | M0 Unit/Rules 加 M3 profile、初始端口、机动类别、补给点、目标和增援模板 |
| `fulda-m3-save / 1` | `scenario + world + campaign`；World 仍符合 M0 Schema，campaign 保存私有状态 |
| `fulda-m3-route-view / 1` | 基于当前已送达情报的精确计划路径，供 M0 登记后交 M2/M7 使用 |
| `fulda-m3-movement-view / 1` | 已提交、按观察方/送达 revision 过滤的实际路径；回放直接读取 |

私有 campaign 包含实际端口、已报告端口、兵种机动类别、防御/休整姿态、阶段活动、到达增援、M4 结果指纹和已提交路径。**不能把 campaign 塞进现有 Observation，不能把完整存档发给地图。**

```python
from campaign.space import SpatialMap
from campaign.fixtures import geographic_scenario
from campaign.store import M3CampaignStore

space = SpatialMap.from_package('maps/fulda-huenfeld')
scenario = geographic_scenario(space)  # 明确为合成部署
store = M3CampaignStore('/tmp/m3/campaign-m3.sqlite3', space, scenario)
actor = {'side': 'blue', 'mode': 'manual', 'role': 'player'}  # 来自服务会话
observation = store.observation('blue')
# preview = store.preview(actor, action)
# route = store.route_view(actor, action)
# receipt = store.submit(actor, action)
# replay = store.observation('blue', frame=0)
# committed = store.movement_views('blue', event_ids=[...], frame=1)
```

`preview/submit` 沿用 M0 Action、权限、revision 冲突和 command_id 幂等语义。相同请求重试先返回原 receipt；不同请求复用 ID 返回冲突。事务同时保存 World、端口、姿态、路径、receipt 和双方保存帧。失败回滚全部状态，重启后仍可去重。读回放和路径不运行规则、随机数或模型。

M0 可采用该独立 host，或将其私有 campaign 同 World 一起纳入正式存档版本。纯规则适配 `CampaignRules.bind(detached_campaign)` 提供 M0 签名的 `quote_action/apply_action/end_side/start_phase`，但 **不能只把旧 fixture 的规则单例换成 M3**：旧 host 不持久化私有 campaign，会丢失端口。每个事务必须绑定独立副本，成功后原子提交两部分；不得把它挂在跨请求可变全局中。

M0 已完成登记：`server.py` 的 `/api/v2/state|action-preview|actions|route-view|movement-views|scenario|save|history|battles|battle|<id>|advice|ai-turn|event` 走 `M3Host`；v1 与 fixture 入口保留兼容。M2 已接入主 SPA，CSP 已支持同源 Worker。M3 的 `integration_status` 在真实 M1 地图上为 `integrated`。

## 3. 机动、位置与情报

道路状态保存到真实节点，越野状态位于规则格中心。道路节点只按 M1 真实共享节点连接，方向、静态阻断和历史排除保持有效。离路/上路转换仅在非河流格、且有可通行地面道路连接依据的节点建立；桥面、隧道及高层道路不能通过格心上下换路。普通地面道路之间可以付越野成本转换，这不是免费拼接路口。

M1 `neighbors` 和 `river_cells` 决定越野通行；河流格没有越野或格心换路边。M1 未表达的格内细小障碍不另行猜测。桥梁军用载重、涉渡和动态毁桥仍需 M4/M6 的明确数据，软件通行不代表工程承载认证。

费用使用整数毫米和整数倍率，整条路线累计后统一向上取整，再加已知脱离控制区费用。默认基础费用如下；实际还乘地表、坡度、天气、疲劳和指挥协调倍率。

| 机动类别 | 道路 AP/km | 越野 AP/km |
| --- | --- | --- |
| tracked | 0.5 | 1.6 |
| wheeled | 0.4 | 2.2 |
| foot | 1.4 | 1.8 |

最小机动/接触尝试为 1 AP；`reserve_ap` 在预览和实际执行均检查。多单位机动因 M0 Preview 只有一条路线而明确拒绝，其他姿态/补给行动可选多单位。这里的数值均是游戏参数，燃料也是抽象资源，不代表现实油耗。

预览只读取 Observation 和本方已报告端口，不访问敌方真实单位。执行沿原计划检查真实局面，发现阻挡后中断而不暗中改走更优路线；实际费用按已走前缀和最低尝试成本计算，不会为不可执行的非法请求先扣点。接触报告使用误差区域与独立 ID，不返回敌方真实 ID、名称或装备。

控制区是就绪、组织达到阈值且疲劳未超限的部队所在格及四邻格，是战略规则抽象而非射击/视线计算。进入敌控制区后终止机动，不能把它当作穿行走廊；已知脱离另计费用。前线查询只依据已报告控制，未知格不补成敌控。

`route_view` 给出计划路线的 WGS84 几何、道路段 ID 和同一预览 AP。`movement_views` 则读取提交时保存的实际端口、几何和费用，支持指定保存帧，过滤未送达和敌方记录。M0 应登记新视图后再交 M2/M7 使用，不在现有 Preview 或 numeric effects 中偷偷嵌入新字段。

## 4. 阶段、补给、恢复和事件

默认早/午/晚，每阶段 240 抽象分钟、蓝先红后；名称、时长、AP、顺序和恢复量可配置。模拟日按阶段槽推进，不承诺连续 24 小时钟表。第一方结束只交接行动方；第二方结束才计分、推进阶段、恢复和处理增援。待完成交战阻止阶段结束。阶段开始有持久标记，重复调用不会再次恢复或生成增援。

补给与移动共用端口图，不能跨河拼格；敌军占领、控制区及敌控格阻断连通。中立格是否允许通过可配置。补给按实际连通与库存送达，从本方库存扣除，部队得到同量弹药/燃料，不自动创造资源。演示初始库存每方各 300，部队容量由模板指定。

休整后仍保留 AP、且本阶段没有其他活动，才能获得完整休整收益；未动用的预备队也比活跃部队恢复更多。先休整再机动不会套取完整收益。恢复依赖安全和补给条件，只恢复组织与疲劳；装备永久损失保持不变。失序降低预算，摧毁单位不会恢复 AP 或复活。

预定增援使用预声明模板与唯一 ID。到达点被敌占、处于敌控制区或仍属敌控时延迟，到达后不重复生成。M6 可在此基础上提供正式日程与历史来源，本轮增援只是合成样本。

M6 可通过已有 GameEvent 的 numeric effects 提供全局 `m3_weather_permille`、`m3_communications_permille`。只采用本方可见、已送达、开始且未过期、scope 为空的事件；单项限制在 500–2000，同类取最大倍率，重复不叠乘，最终倍率限制在 100–10000。1000 表示 1 倍。未知效果键保留给其他模块，局部 scope 效果不作全局套用。此钩子由 M5 的事件/通信队列组合使用；M5 的延迟队列持久化在 M3 私有 campaign 的 `command_queue`。

## 5. M4 接入与退却

M4 的选兵、Battle 状态机、装备损失与裁判由 `campaign/units.py`、`campaign/battles.py` 实现；M3 的 `prepare_battle/submit_force` 已接入，并提供只读 `retreat_options`、`defense_modifier` 与空间回写。

```python
# resolve_m4 必须是无 I/O、无持久化的规则函数；该接口只供服务端组合。
result = store.compose_battle(expected_revision, battle_id,
                              retreats={'losing-unit-id': 'destination-cell'},
                              resolve=resolve_m4)
```

M4 损失回写和 M3 退却在同一事务里完成。非法目的地使两者一起回滚；相同结果重试不再扣装备，不同结果复用同一 battle_id 会冲突。M3 不重新计算 M4 损失。

退却依然沿真实道路/越野图，只接受相邻、非敌占且符合预算的目的地。已结算胜方参与部队的本次反应不在强制退却中重复投射控制区，其他敌军控制区仍阻断；敌军实际占据的道路端口也不能穿过。这个例外只用于已解决交战的败方，不向普通移动开放。无合法退路不会被伪造出目的地，也不会由 M3 擅自抹掉装备，后续处置交 M4。

合法退却设为失序、AP 清零并增加疲劳、损失组织；只有胜方实际占据、且无败方残留的交战格才回写控制。阶段恢复、输送和战后位移均保持装备数量守恒边界。

## 6. 交付与后续组合

M0 接收时核对 `.deliverables/m3-delivery.json`，安装本模块自有路径、运行 [验证记录](VERIFICATION.md) 中的命令，再登记 M3 保存格式和过滤路径接口。M4 使用同一寻路/补给/退却查询；M5 接命令与通信；M6 替换合成模板；M7 将正式规则态势接到 M2。

M4/M5/M6 已交付首轮集成；完整历史编制、航空/炮兵/工兵全任务和最终历史校准仍属后续工作。本轮没有上传 GitHub 或部署。
