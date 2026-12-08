> 历史交付记录：对应 0.1.0-m1，不代表当前版本。

# M1 地理模块交付与接入

2026-11-08。依据 `docs/统一开发交接.md` 和契约 `0.2.0-m0.1` 开发。**这是供 M0/M2/M3/M6 联调的首包；1989 年历史校对、正式覆盖范围和玩法接入尚未验收。** 共享链接未能读取，本轮使用本地已更新的统一交接。未修改 M0 契约、服务、主界面或用户运行数据。

## 地图与范围

- `maps/fulda-huenfeld/manifest.json`：`fulda-huenfeld / 0.1.0-m1`，非合成地理包。
- 范围提案 `[9.61, 50.52, 9.84, 50.69]`，覆盖富尔达—欣费尔德及 B27 通道，全部位于黑森州侧。**待 M0/M6 登记，不是已通过的整个富尔达战区。** 本包没有跨州高程、两德边界或过境点的已校准数据。
- 500 m 正方形规则格，EPSG:32632；实际规则覆盖为内接的 UTM 矩形，见 `rules/grid-index.json:extent_m` 和 `vector/coverage.geojson`。WGS84 bounds 是地理包络，边缘有无格区域，不能将整个包络假定为可用格。
- 规则高程、坡度和显示地形均派生自同一官方 DGM1 裁片。WCS 返回约 33 m 像元，不能声称发行包保持 1 m 精度。高程保持 DHHN2016 正常高，没有改为椭球高。
- 现代道路、水系、地表及聚落取自 OSM。具体快照日期、获取时间、原始校验值、PROJ 操作及许可写入 `sources.json`。
- `maps/m1-topology-test/` 是独立合成测试包，明确 `synthetic=true`，不作为历史证据。

## 文件与所有权

| 文件 | 用途 |
| --- | --- |
| `manifest.json`、`rules/grid.json` | 严格通过当前 M0 `MapManifest` / `Grid`，没有新增共享字段 |
| `rules/grid-index.json` | M1 sidecar v1：精确米制覆盖、分辨率、逐格坡度/地表比例、河流格、历史状态 |
| `rules/topology.json` | M1 sidecar v1：物理道路节点/边、长度、方向、道路级别、河桥与通行阻断原因 |
| `rules/crossings.json` | 道路与水系交点审计；有桥/涵洞或待核对 |
| `vector/*.geojson` | WGS84 道路、水系、地表、聚落和覆盖区；道路与规则段一一对应 |
| `terrain/source.json`、`terrain/{z}/{x}/{y}.png` | 本地 Terrarium RGB DEM，XYZ，256 像素，z10–11，EPSG:3857；可由 M2 配置 MapLibre `raster-dem` |
| `terrain/metadata.json` | 高程来源、抽稀、CRS、基准和源元数据冲突 |
| `historical/revisions.json`、`historical/coverage.geojson` | 1989 年注记与全区未校对状态；三类证据分开记录 |
| `sources.json`、`LICENSES.json` | 数据来源、处理步骤、许可、署名与已知限制 |
| `preview/map.png` | 本地静态预览，便于审查；不是 M2/M7 已集成画面的证明 |

所有 sidecar 均包含相同 `map_id/map_version`，并登记在 manifest 的 SHA-256 清单中。这些是 M1 的接口提案，交 M0 升版登记；本模块没有擅改共享 Schema。

## Python 接入（不需要 GIS 依赖）

在项目根目录：

```python
from tools.geo.service import MapGeoService

geo = MapGeoService('maps/fulda-huenfeld')
cell_id = geo.cell_at(9.675, 50.555)       # [lon, lat]；覆盖外抛 ValueError
geo.cell_center(cell_id)                 # {center_m: [x,y], center_wgs84: [lon,lat]}
geo.terrain_at(cell_id)                  # terrain/elevation_m/slope_deg/地表比例/河流格/年代状态
geo.neighbors(cell_id)                   # 可用的越野相邻格 ID
geo.road_edges(cell_id)                  # 该格内道路段，包含不可通行诊断段
geo.road_route(from_node, to_node)        # {length_m, edge_ids} 或 None
```

`MapGeoService` 对应 `campaign.GeoService` 的五个方法，不修改服务器全局。加载时复核 manifest 全部校验值、sidecar 版本、中心坐标、相邻关系和道路端点。非法经纬度、经纬颠倒、非有限数报错；未知 cell/node 报 `KeyError`。查询返回独立副本。

`road_route` 只计算物理米制最短道路路径，**AP、ZOC、天气、装备、载重、动态桥梁毁伤和情报属于 M3/M4**。`maxweight=unknown` 不是无限承载。M0 的当前 `FixtureRules` 仍明确拒绝真实地图剧本：本轮没有解除该保护。

## M3 必须保留的道路语义

1. `nodes` 是节点 ID → `{position_m: [x,y]}`。原 OSM 共享节点使用 `osm-n<ID>`；跨格端口使用 `port-w<way>-s<segment>-t<position>`。
2. `edges` 是有序源线段，`from_node/to_node`、`cell_id`、`length_m`、`direction=both/forward/backward`、`passable` 与 `blocked_reasons` 都应保留。几何共点、同格或距离很近都不会自动生成道路连接。
3. 每个路段完全位于单个规则格；跨格路段在边界端口连接。不同立交层的道路不会因为投影相交而成为路口；原始 OSM 共享节点是连接依据。
   线形顶点采用 5 m 容差简化，保留共享节点、桥段边界和距水系 5 m 内的原始路段；道路长度是该显示/规则共用简化线的米制长度。
4. **不能只按 cell_id 合并道路图**，否则同格的不连通道路、立交或道路断点会被错误打通。路线状态须保留端口连通性；若当前 World 只有 cell_id，M3 需确定进出道路策略后才能接入，不能宣称已经解决格内两岸位置问题。
5. 河流/运河经过的 500 m 格默认没有越野相邻边，桥梁只能通过道路图通行。这是保守的游戏抽象，可能过度限制河岸移动；溪流默认仍是越野地形风险，具体涉渡由 M3 决定。
6. 道路与水系实际几何相交时，明确的 road `bridge` 或 water `tunnel=culvert/yes` 才允许；未核对交点阻断。涉水点要求车辆规则。现代 OSM 桥标记不等于 1989 年桥梁或军用载重认证。
7. 单行与访问限制保留；更具体 `motor_vehicle` 可覆盖通用 `access`。条件访问暂阻断。OSM 转向限制关系未接入，M3 需处理后再声称完整道路合法性。

## M2 接入

资源根由 M0 提供：`/map-assets/fulda-huenfeld/0.1.0-m1/`。读取 `terrain/source.json` 后，将相对 tiles 逐项加该前缀，设置 `encoding: terrarium`。GeoJSON 也使用同一前缀。资源均本地，不调用外部瓦片、字体或模型。

DEM 瓦片覆盖源裁片，裁片外像元透明且 RGB 编码高度 0；MapLibre 的 DEM 解码可能不使用 alpha。M2 需要将可见地形限制到 `vector/coverage.geojson`，保持相机在战区内并遮罩外部。此边缘表现尚未在 MapLibre 中验收，不能以 PNG 预览替代。显示当前全区 `unreviewed_1989` 标记，保留 **© OpenStreetMap contributors** 链接及 ODbL 说明，并注明 HVBG 高程已经裁切和重采样。

## 1989 修订

`tools/geo/historical.json` 是构建输入。`history.apply_history` 支持 `annotate`、`rule_policy` 和显式 `close_roads`；道路关闭在规则与显示导出前统一应用。`close_roads` 目标必须是已有 edge ID 或 source way ID，未知目标或缺失来源/置信说明会终止构建。

当前**没有应用几何修正或完整历史桥梁清单**。官方市政资料的索引摘录仅支持“欣费尔德 B27 绕城线自 1986 年缓解交通”这一背景，未能下载全文，不能据此认证现代道路形状。现代高程代理标为合理估计；未核对过河点阻断标为架空游戏规则。整区道路、地表和聚落均标为未完成 1989 年校对。后续历史资料不得悄悄改写现代源数据。

官方 DGM 产品说明描述裸地且不包含桥梁；但本次 WCS `DescribeCoverage` 的 `surfaceType` 写为 `DSM`。`terrain/metadata.json` 和来源清单保留了此冲突，采用产品标识 `he_dgm1` 与官方产品说明解释，未声称已向数据供应方澄清。

## 重建与验证

玩家不需要安装这些依赖。构建环境使用 Python 3.9 和临时 venv：

```bash
python3 -m venv /tmp/fulda-m1-venv
/tmp/fulda-m1-venv/bin/pip install -r tools/geo/requirements-build.txt
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-pycache /tmp/fulda-m1-venv/bin/python tools/geo/fetch.py --cache /tmp/fulda-m1-inputs
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-pycache /tmp/fulda-m1-venv/bin/python tools/geo/build.py --cache /tmp/fulda-m1-inputs --output maps/fulda-huenfeld
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-pycache python3 -m tools.geo.synthetic maps/m1-topology-test
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-pycache python3 -m unittest discover -s tests -v
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-pycache /tmp/fulda-m1-venv/bin/python -m unittest discover -s tests -p 'test_geo*.py' -v
```

`fetch.py` 只在显式构建时联网，限制范围、单文件大小、完整性检查及缓存；不会在游戏启动或查询时自动重试/下载。现代公共数据会更新，要逐字节复现使用交付的输入快照，不能把重新联网查询等同于同一版本。离线 `build.py` 完全不联网。详见本目录 `VERIFICATION.md`。

**M0 集成清单：**登记 bounds 与 sidecar 接口；M3 确认格内端口/河流格策略；M2 验证 DEM 边缘和离线加载；M6 引用此 map_id/version 并补充 1989 校对；然后由 M0 接线并更新主交接状态。M1 本轮没有操作 Git 提交、GitHub 或部署。
