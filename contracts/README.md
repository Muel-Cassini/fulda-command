# M0 共享契约：0.2.0-m0.1

2026-11-08。世界/行动契约保持 `0.2.0-m0.1`；新增向后兼容的 **M1 地理扩展 v1**，已接入真实地理包 `fulda-huenfeld/0.2.0-m1`。可玩 v0.2 尚未完成：完整规则、剧本、MapLibre 与界面仍待后续模块接入；hold 示例规则只用于合成联调。

## 使用

Python 3.9+，标准库，无新依赖。项目根目录执行：

```python
from contracts import fixture, validate
from campaign import ObservationService

validate('Action', fixture('action'))
validate('World', fixture('world'))
validate('Observation', fixture('observation-blue'))
```

`schemas.json` 是 JSON Schema 2020-12，可供其他语言使用。`contracts.validate` 实现该文件实际使用的关键词子集（type、const、enum、$ref、properties、required、additionalProperties、items、长度、数值区间、pattern、uniqueItems）；不会下载或解析外部 Schema。运行时再做身份、引用、地图版本、回放、AP 和装备守恒校验，不能仅靠 JSON Schema 判定一个存档合法。

## 字段与数据边界

| 类型 | 字段/规则 |
| --- | --- |
| `World` | `contract_version, seed, revision, map_id/map_version, ruleset_id/ruleset_version, rules, clock, units, reports, contacts, control, known_control, pending_commands, battles, events, deviations, stocks, scores, commands, history`；仅服务权威侧使用 |
| `Observation` | 明确白名单 DTO：版本、公开规则、时钟、`observer_side`、本方已送达的 `units`、不确定 `contacts`、已知 `control`、已送达事件和偏差、能力与集成状态；不含 World、真实敌军、库存或全量历史 |
| `Unit` | `id, side, name, formation_id, equipment, cell_id, ap/max_ap, fatigue, organization, ammo/fuel, status, commander, authority, reported_revision`；equipment 是装备 ID → 非负数量 |
| `Action` | `command_id, expected_revision, kind, unit_ids` 必填；可选 `target: {cell_id,battle_id}`、`constraints: {reserve_ap,support_ids}`；拒绝自报 side、actor、mode 等未知字段 |
| `Battle` | 位置、原因、状态、双方 forces/support/submitted、seed、规则版本、有界裁决及结果；不能直接返回浏览器 |
| `BattleView` | 自己的 forces/support/submitted、敌方是否提交；结算后公开 winner、双方 losses、本方 own_units 与有界 adjudication（side/reason/case）；不含敌方选兵、seed 和未结算私有状态 |
| `GameEvent` | ID、kind、clock、scope、visibility、release_revision、expires_phase、effects、caused_by、summary；只允许 public/blue/red，送达前不出现在视图中 |
| `Deviation` | 命令/意图、实际行动、原因码、当时已知接触、通信、授权、AP/时间/资源影响、报告 revision |
| `MutationOutcome` | `status: executed/queued/not_executed`，`events: GameEvent[]`；用于规则模块回传事务结果 |

枚举和精确约束以 Schema 为准。单位位置只接受 `cell_id`，禁止同时写入独立经纬度。外部地理坐标为 WGS84 `[lon,lat]`，bounds 为 `[west,south,east,north]`，规则长度米、AP 整数。

## API

启动仍使用 `python3 server.py --data-dir /临时目录 --port 8766`。旧 UI 和 `/api/*` 保持 v0.1 语义。v2 单独存为同一数据目录中的 `campaign-v2.sqlite3`；首次访问 v2 才创建，不迁移或覆盖 `campaign.sqlite3`。

| 请求 | 输入/输出 |
| --- | --- |
| GET `/api/v2/session` | 返回当前浏览器会话的 side/mode；默认 blue/manual |
| POST `/api/v2/session` | 严格 `{side,mode}`；本机单人用户选择操作视角；不同会话政策独立，不改变共享世界 revision |
| GET `/api/v2/state` | Observation；query 中 side/view 不覆盖会话；`?frame=0` 读取已保存阵营帧，不重算 |
| POST `/api/v2/action-preview` | Action → Preview；读取 Observation，不修改世界、AP、历史，不调用模型 |
| POST `/api/v2/actions` | Action → ActionResult 加 `replayed/current_revision`；单次原子提交 |
| GET `/api/v2/battle/<id>` | 可知交战的 BattleView；不可知 ID 和不存在 ID 返回相同 404 |
| GET `/api/v2/map-manifest` | 当前安装地图的完整 manifest；地图不嵌入 state |
| GET `/api/v2/maps` | 已安装地图目录；返回 ID/版本、范围、网格、资源前缀、GeoService 可用性；不创建战役数据库 |
| GET `/api/v2/map-manifest?map_id=fulda-huenfeld&map_version=0.2.0-m1` | 显式读取指定地图；必须同时提供单个 ID/版本；旧版不自动替换；不改变当前局或创建数据库 |
| GET `/map-assets/<map_id>/<map_version>/<path>` | 仅 manifest.files 登记、通过 SHA-256 校验的本地资源；拒绝越界、编码越界、未登记文件、坏 checksum |
| GET `/api/v2/scenario` | 公开剧本元信息，不含初始双方部署；`?full=1` 显式下载完整剧本 |
| POST `/api/v2/scenario` | `{expected_revision,payload: Scenario}` 新开 v2 局；revision 继续增加 |
| GET `/api/v2/save?full=1` | 显式下载完整 Save（**含双方私有状态**）；不带 full=1 返回 403 |
| POST `/api/v2/save` | `{expected_revision,payload: Save}` 原子恢复；失败不改变当前局，成功 revision 单调增加 |

错误为 `{error:{code,message}}`。主要状态：400 invalid_request/invalid_scenario/invalid_save、403 mode_forbidden/full_export_required、404 battle_unavailable/not_found、409 revision_conflict/command_conflict、422 map_unavailable/map_version_mismatch/version_mismatch、503 storage_unavailable。501 integration_pending 只保留给显式 fixture 组合，不是默认 v2 行为。

`command_id` 在当前局内唯一。完全相同的 Action（包括原 expected_revision）由同一阵营重试时，返回原 receipt，不再运行规则或模型；此检查先于过期 revision 检查。相同 ID 不同内容或阵营拒绝。receipt 与 World 在同一 SQLite 事务中保存，服务重启和存档恢复后仍保留。新开局清空旧命令；世界 revision 不复用，过期客户端不能重新提交旧局行动。

`revision` 表示世界写入版本，不是模拟时间。导入和普通行动都推进 revision，回放和预览不推进；phase/minutes 由规则模块决定。旧 `/api/advance` 仍推进一小时，不能改作 end_side。

`contracts/service.py` 的 fixture host 仍只运行 hold/end_side 等合成动作；默认 v2 生产入口已改为 `campaign.host.M3Host`，M3/M4/M5/M6 通过该 host 提供移动、交战、建议、AI 调度和持久化通信队列。不要把 fixture host 的能力等同于默认服务能力。

## 地图与 fixture

`fixtures/map/manifest.json`：m0-synthetic/0.1.0，三格、1000m 合成规则网格，bounds `[9.66,50.54,9.70,50.56]`。显示位置使用 WGS84 数组；规则米制坐标明确为 `LOCAL:fixture-meters`，不是已测绘的 UTM。无实测高程、道路、河桥、历史依据或 MapLibre SDK。该 bounds 不能作为富尔达生产地图覆盖承诺。

manifest 版本为 fulda-map/1（与 scenario/save 的 v2 分开）；必须登记 `map_id/map_version, bounds, geographic_crs, rules_crs, vertical_datum, cell_size_m, coordinate_derivation, terrain_codes, grid_path, files`。网格暂为 JSON `{cells:[{id,center_m,center_wgs84,terrain,elevation_m,neighbors}]}`；所有资源为相对路径和 SHA-256。M1 生产包路径为 `maps/<map_id>/manifest.json`，版本不匹配明确拒绝，不使用替代地图。

地形编码采用 `plain/forest/town/urban/hills/water`。合成包的 neighbors 只表达相邻格；M1 真实地图的静态路图/河桥语义已登记在以下地理扩展中，AP/道路端口组合由 M3 接入。资源 import 当前只支持引用已安装地图的 JSON，不接收压缩包或脚本；便携资源包由 M1/M6 后续提供。

### M1 地理扩展 v1（已接入）

已登记 `fulda-huenfeld/0.2.0-m1`：WGS84 包络 `[9.61,50.52,9.84,50.69]`，权威规则区 EPSG:32632 `[543500,5597000,559000,5615500]` 米，500 m，1,147 格。包络角落可能无格，西/南边含、东/北边不含。高程保持 DHHN2016 正常高，现代源数据约 33 m 像元。1986 年修订、1988/1989 年发行的六张 TK25 为战略尺度历史修订依据，保留估计和时期差异，不声明逐地物精确复原。

新增 Schema 为 `GridIndex/RoadNode/RoadEdge/RoadTopology/HistoricalImage/HistoricalRasterSource/MapSummary`。基础 World/Observation/Action 字段未变，因此旧 fixture 与存档的 contract_version 不变。Sidecar 的未知审计字段允许保留；必需版本、坐标、长度、方向、通行布尔值和图源尺寸严格验证，另由 M1 服务验证物理引用和坐标一致性。

| 资源 | 已登记语义 |
| --- | --- |
| `rules/grid-index.json` / v1 | extent_m、500 m 分辨率、river_cells、逐格坡度/历史与现代地表比例；同地图 ID/版本 |
| `rules/topology.json` / v1 | 稳定 node/edge ID；from_node/to_node/cell_id/length_m/direction/passable/blocked_reasons；节点 position_m；审计字段可扩展 |
| `rules/crossings.json` / v1 | 涉水路段的规则诊断；不能将观察位置数量当成独立桥数量或承载认证 |
| `historical/source.json` / fulda-historical-raster v1 | 本地 image sources：images[].id/type/url/coordinates/width/height；图源时期与 attribution；四分 WebP，不超过 4096 像素 |
| `terrain/source.json` | 本地 Terrarium XYZ，256px，z10–11；需按实际覆盖遮罩处理边缘 |
| `sources.json` / `LICENSES.json` | 来源、处理、许可、署名及已知限制；随资源路由提供 |

GeoService 接入：

```python
from contracts.maps import MapRegistry
maps = MapRegistry()  # 也可复用 server.MAPS / CampaignStore.maps
geo = maps.geo_service('fulda-huenfeld', '0.2.0-m1')
cell = geo.cell_at(9.675, 50.555)
geo.terrain_at(cell)
```

返回 M1 `MapGeoService`，实现原五个 GeoService 方法及 RoadGeoService 的 `road_route`。结果副本、覆盖外 ValueError、未知对象 KeyError 保持 M1 原语义。**同格不等于道路互通**；M3 必须保存/选择道路端口，检查 passable 和方向，不能自行用 cell 合并路图。隐藏历史道路始终不能通行；河流格无越野邻接，桥通过物理路图端口。道路查询仅给米制物理路线，不给 AP、ZOC 或兵种合法性。

`MapRegistry` 与战役 SQLite 独立，按 manifest/资源文件变更失效缓存并重验完整 SHA-256；资源响应再验证所发字节哈希。M1 模块和地图原文件保持交付内容。当前目录的 `campaign_ready=false` 表示尚无生产规则/剧本组合，读取真实 manifest 不会将正在运行的合成局替换为真实地图。M1 原交接与限制见 `tools/geo/M1_交接M0.md`；本轮集成验证见 `docs/M0_M1_集成与验证.md`。

`fixtures/` 包含 scenario/action/unit/world/observation-blue/battle/event/deviation 示例。world 是供权威规则侧测试的完整数据，前端只加载 observation-blue 和公开地图，不能用完整 World 创建普通玩家视图。

## 模块接入

`campaign/__init__.py` 提供 CampaignService、GeoService、BattleService、CommandService、ScenarioService 的 Protocol，以及 ObservationService 的已实现默认过滤器。Protocol 只定义接口，不代表已存在模块实现。`ScenarioService.migrate_v1` 为显式转换的预留接口，当前未提供转换；v1 存档继续使用旧规则，v2 入口明确拒绝 v1。

默认服务组合点是 `server.V2_HOST`（`campaign.host.M3Host`，内部为 `M3CampaignStore` + M3/M4/M5/M6 适配器）。`contracts.service.CampaignStore` 与 `FixtureRules` 只保留为契约 fixture/兼容测试；不再作为默认主流程。M3/M4/M5 通过 `M3Host` 组合，HTTP 层不自行实现规则。

CampaignService 方法语义：

- `quote_action(observation, action) -> Preview`：只访问已过滤 DTO，无副作用；未知情报不能作为保证。
- `apply_action(world, actor, action) -> MutationOutcome`：World 为事务内独立副本；可修改规则状态，返回待提交事件。不要写全局、revision、commands、history 或数据库，不自行调用 persist。事务失败后所有状态修改回滚。
- `end_side(world, actor) -> MutationOutcome`、`start_phase(world) -> MutationOutcome`：由 apply_action/规则组合调用，不能绕过 M0 直接公开为无幂等入口。
- 事件由 M0 追加，M0 递增 revision、生成双阵营历史、过滤当前命令可见事件、写 receipt，最后一次提交；队列命令返回 queued，实际执行时才扣 AP。外部模型调用必须在去重后进行；若将来需要跨事务调用，必须另外实现 durable outbox，不能声称 SQLite 能回滚已发出的网络请求。

ObservationService：`observe(world,side)`、`visible_events(world,side)`、`replay_observation(world,side,frame_index)`。自定义实现仍须符合 Observation Schema 和敌我/送达过滤要求，回放只能读取保存的视图。完整历史存在服务端，state 不返回敌方历史。

## 验证

```bash
PYTHONPYCACHEPREFIX=/tmp/fulda-m0-pycache python3 -m unittest discover -s tests -v
```

测试使用临时 SQLite、本机随机端口和原有本地模拟模型，不读取用户战役、不发付费模型请求。实际结果及边界见 `docs/M0_开发与验证.md`。
