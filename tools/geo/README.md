# M1 地理与 1989 校对模块

当前交付：**`fulda-huenfeld / 0.2.0-m1`**，2026-11-08。

已完成有限战区的 500 m 战略尺度历史图源校对和保守修订。底图来自六张官方 TK25：1986 年修订，1988/1989 年发行。逐格地表和道路筛查使用图源，明确后建的公路从显示与规则同时排除，旧 Dipperz 通道补回。源资料确认、合理估计和游戏设定分别记录；精确 1989 全地物认证不属于本版结论。

**交给 M0 的入口：[M1 → M0 交接说明](M1_交接M0.md)。** 本轮实际验证见 [VERIFICATION.md](VERIFICATION.md)。0.1 版本记录保留在同目录带 `_v0.1` 后缀的文件，旧归档不与新版混装。

## 数据与约定

- 地理包络 `[9.61,50.52,9.84,50.69]`；实际米制覆盖 `[543500,5597000,559000,5615500]`，EPSG:32632；1,147 个 500 m 格。
- 对外位置 WGS84 `[lon,lat]`；网格中心从同一 UTM 中心派生。包络角落可能无规则格。
- 现代官方 DGM1 用于高程，发行资源约 33 m；高度保持 DHHN2016 NH。现代地表工程和源 DTM/DSM 元数据冲突保留说明。
- 显示地表来自历史图的森林色块及街区尺度估计；道路保留源节点/跨格端口。规则位置不另存独立经纬度。
- 每个资源、sidecar 与输出版本在 manifest / SHA-256 清单中，加载不联网。

## 文件入口

| 文件 | 职责 |
| --- | --- |
| `maps/fulda-huenfeld/manifest.json` | 当前地图版本和完整资源校验清单，保持 M0 地图基础 Schema |
| `rules/grid.json`、`rules/grid-index.json` | 规则格、米制覆盖、历史地表比例、现代比例审计、坡度及河流格 |
| `rules/topology.json`、`rules/crossings.json` | 权威物理道路图、跨格端口、过河诊断和历史状态 |
| `vector/roads.geojson` | 本历史配置实际显示的道路，与规则中的相同 edge ID/几何对应 |
| `historical/excluded-roads.geojson` | 未建或证据不足的现代道路审计，不作为普通道路层加载 |
| `vector/landcover.geojson`、`water.geojson`、`places.geojson` | 历史估计地表、水系代理及地名；置信和年代限制写入属性 |
| `historical/source.json` | 四块本地无损 WebP 参考图的 MapLibre image source 配置 |
| `historical/sources.json`、`revisions.json`、`review-metrics.json` | 原始版次、来源、修订、统计和估计边界 |
| `historical/crossing-review.json`、`road-restoration.json` | 13 个涉水观察位置与补回旧路的依据 |
| `terrain/source.json`、`terrain/metadata.json` | 本地 Terrarium 地形及高程基准、处理过程 |
| `sources.json`、`LICENSES.json` | 数据来源、处理、许可与署名 |
| `preview/map.png`、`preview/historical-overview.png` | 游戏规则地图预览与官方历史参考概览 |

## 无 GIS 的规则查询

```python
from tools.geo.service import MapGeoService
geo = MapGeoService('maps/fulda-huenfeld')
cell = geo.cell_at(9.675, 50.555)
geo.cell_center(cell)       # center_m / center_wgs84
geo.terrain_at(cell)        # terrain / elevation / slope / 历史证据与估计
geo.neighbors(cell)         # 越野相邻格
geo.road_edges(cell)        # 含不可通行审计段，必须检查 passable
geo.road_route(start, end)  # 道路端口间物理长度及 edge IDs；断开则 None
```

`cell_at` 覆盖外抛 ValueError；未知 cell/node 抛 KeyError。结果为副本。相同 cell 不会合并不同路口或立交。河流格越野保守阻断，过河使用道路图；军用承载、ZOC、AP、天气与动态毁桥交 M3/M4。模型不参与地图查询。

```bash
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-check python3 -S -m tools.geo.verify maps/fulda-huenfeld
```

## 构建与固定输入

玩家不用安装构建依赖。离线重建优先使用本次 `.deliverables/m1-1989-inputs.tar.gz` 的 `m1-inputs`，不要用新下载数据冒充同一版本。

```bash
python3 -m venv /tmp/fulda-m1-build
/tmp/fulda-m1-build/bin/pip install -r tools/geo/requirements-build.txt
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-check /tmp/fulda-m1-build/bin/python tools/geo/build.py --cache /tmp/m1-inputs --output /tmp/rebuilt-map
PYTHONPYCACHEPREFIX=/tmp/fulda-m1-check python3 -m tools.geo.synthetic /tmp/synthetic-map
```

只有显式资料构建时才联网：`fetch.py --cache PATH` 下载现代地理；`fetch_history.py --cache PATH` 下载六张历史图在战区内的 COG 裁片及小范围旧路几何。已冻结旧路快照若发生漂移会拒绝，提示使用发布输入，不自动更新地图版本。`build.py` 完全离线。

## 历史方法和版本化输入

- `history_sources.json`：选定图幅与真实修订/发行年；不能将网站的 1990 时段当成 1989 测绘年。
- `historical.json`：带对象 ID、来源、页码、置信和不确定性的注记、关闭、通道复核与地物排除。
- `crossing_review.json`：源图上可见的道路/水系跨越观察，保留工程参数未知状态。
- `road_restoration.json`：补回旧 B458 通道，现代农业通行限制不自动回溯为历史机动车限制。
- `historical_raster.py`：4 m 源图森林色块、建筑墨色密度、线状干扰去除及 500 m 比例；道路墨线 20 m 邻域筛查。匹配分数不表示历史正确概率；自动提取始终标为合理估计。

显式关闭优先于复核，复核保留过河、涉渡、访问等物理阻断。无源支持的现代道路从渲染层排除，同时保证不可通行。没有补造源图范围外的两德边界或过境点。

## 许可和解释边界

组合道路/规则库使用 ODbL；历史 TK25 栅格使用 DL-DE-ZERO-2.0；HIL 元数据使用 CC BY-SA 4.0。界面保留 OSM、HVBG、HIL 署名及年代说明。历史底图红线是当年的行政边界，不能显示为战线。前线继续由 M3 的观察视图决定。

本版有完整图源覆盖和可追溯战略尺度修订。1986→1989 的局部变更、细水岸整治、桥梁本体和载重、个别建筑及现代高程工程仍带不确定性。精度与置信不得从“已交付”反推为所有地物均已确认。M0 的真实剧本接线、M2 浏览器性能和 M3 端口/AP 组合验收见交接说明。
