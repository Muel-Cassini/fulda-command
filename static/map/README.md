# M2 地图组件与 M0 / M7 交接

2026-12-05：M7 v0.2 主界面已通过 `mount` 接入该组件，使用 `fulda-huenfeld / 0.2.0-m1` 与 `/api/v2/observation` 数据；旧 v1 页面与 `static/map.js` 已移入 `archive/v1/`，不由 v0.2 静态服务提供。

2026-11-08；M2 `0.1.0-m2`。使用 `fulda-huenfeld / 0.2.0-m1` 与 M0 `0.2.0-m0.1` Observation / Preview / GameEvent。MapLibre 固定为 **6.17.0**，BSD-3-Clause，依赖和 Worker 全部在 `static/vendor/maplibre/`。本模块只做地图表现，没有接管 M3/M4 的移动、交战或支援计算。

## 本地查看

独立演示地址：`/map/demo.html`，默认显示真实地理与明确标注的合成态势；M0 共享 fixture 与当前只读局可从选择框切换。没有导入或替换用户战役。默认演示不读取 `/api/v2/state`，只有显式选择“当前局”才读取它。

当前 M0 服务的 CSP 还缺少 SDK 官方要求的图片 `blob:` 许可。交给 M0 的最小补丁在 `.deliverables/m2-server-csp.patch`，只显式添加 `worker-src 'self'` 和 `img-src blob:`；不允许外部脚本或连接。M2 没有自行修改共享 `server.py`。M0 合并后，原启动方式即可访问演示页。

未合并前，可使用 M2 自带的临时数据启动器（项目根目录）：

```bash
PYTHONPYCACHEPREFIX=/tmp/fulda-m2-pycache python3 static/map/dev_server.py --port 8872 --data-dir /tmp/fulda-m2-state
```

打开 `http://127.0.0.1:8872/map/demo.html`。浏览器 QA 可加 `--qa-dir /tmp/fulda-m2-qa` 并使用带 `?qa=1` 的启动器输出 URL。仅该显式开发进程提供 `/__m2/qa` 和 `/__m2/map-preview`，将本页检查结果/地图 PNG 保存到指定临时目录；正式组件不向这些地址写入。不要把开发服务器当作产品部署入口。

## M7 接入

宿主页先加载 `/vendor/maplibre/maplibre-gl.css`，并为地图容器提供明确高度；可选加载 `/map/map.css` 中的组件/控件样式。无需 npm 构建，也不加载 CDN、在线字体、遥测或在线底图。

```js
import {mount} from '/map/index.js';
const map = await mount(document.querySelector('#campaign-map'), {
  mapPackage: {mapId: 'fulda-huenfeld', mapVersion: '0.2.0-m1'},
  onSelect: ({unit_ids, contact_id}) => { /* 更新 M7 选择面板 */ },
  onTarget: ({cell_id, position}) => { /* 请求后端预览，禁止客户端判定 AP */ },
  onStatus: ({kind, message}) => { /* loading / ready / error */ }
});
map.setObservation(filteredObservation);
map.setSelection(['blue-bn-01']);
map.showPreview(backendPreview);  // null 清除；与当前 revision 一致
await map.playEvents(filteredObservation.events);
map.skipEvents();                // 立即结束表现，不提交任何动作
map.setObservation(savedFrame, {replay: true});
await map.setMapPackage({mapId: 'm0-synthetic', mapVersion: '0.1.0'});
map.destroy();
```

核心接口为 `mount / setObservation / setMapPackage / setSelection / showPreview / playEvents / destroy`。补充方法：`setLayerVisibility(group,bool)`、`resetCamera({oblique})`、`focusUnit(id)`、`resize()`、`skipEvents()` 和只读 `diagnostics()`。图层组为 terrain、landcover、water、roads、places、history、grid、control、contacts、units、overlays、preview、events。地图容器变化时由 SDK resize observer 处理，M7 在折叠布局时也可显式 `resize()`。

`mount` 与 `setMapPackage` 返回 Promise。加载取消或被更新请求替代时，后者返回 false；成功为 true。地图安装失败清除态势并报错，不静默选择别的版本。换图、换观察方、回放切换都会清除选择/预览/表现叠加及事件去重缓存，防止跨场景残留。`destroy` 可重复调用，取消请求、动画和等待器并移除 MapLibre 地图/画布。

## 数据与显示边界

- 只接受 M0 白名单 Observation。拒绝 World 顶层字段、真实敌方 units、接触中的额外私有字段和不匹配的地图版本。棋子只用 `grid.cells[].center_wgs84`，不读取客户端另存的真实单位经纬度。
- 已知控制填色及虚线只来自 `Observation.control`；unknown 不被填成敌方。橙色虚线是已报告控制边界，点线是已知范围边缘，均不声称是实时战线。接触只显示送达位置与误差圈，不用它反推真实敌军/前线。
- `showPreview` 接收现有 M0 Preview。当前 route 是 cell ID 列表，因此线只连格心，**不表示道路端口间的精确路径**；可执行标记、AP 和风险只能来自后端。切换 revision 后清除过期预览。M3 后续需经 M0 登记道路几何视图，才能增加沿道路的精确预览。
- `playEvents` 只使用当前 Observation 中已送达、未过期的同 ID 事件；调用者伪造的 scope/effects 不采用。重复 ID 不重播。scope 只表示事件区域，不被冒充为有序移动路线。当前移动表现为旧/新已报告位置提示，交战为可知区域脉冲；没有规则重算或客户端掷骰。动画可跳过，并尊重 reduced-motion。
- M0 目前没有冻结支援范围 DTO 或交战路线动画字段。M2 另提供**表现适配接口** `showOverlays({revision,features})`：只接收调用方已过滤的 GeoJSON，kind 限于 support（线/面）、battle（点）、historical-boundary（线/面）。它是 M2 内部渲染格式，不是新增共享业务契约，不计算半径、参战资格或可见性。M7 应待 M4/M0 提供正式过滤结果后使用；当前演示圈/交战点全部是合成示例。
- 当前正式玩法仍为 `integration_pending`。真实地图演示不安装剧本，不把 M0 fixture 的 hold/end_side 伪装成生产规则。

## 历史图、地形和依赖

显示道路只加载 M1 `vector/roads.geojson`，不会将 `historical/excluded-roads.geojson` 审计层当成普通路网。地表、水系、聚落按 M1 来源与置信显示。四张历史参考图是 MapLibre image sources，按原四角配准、独立开关；其红色行政线不是两德边界或当前战线。

历史图年代为 1986 修订、1988/1989 发行；保留 1989 战略估计说明。高程是现代 DGM1 约 33 m、DHHN2016 NH，视觉夸张 1.25 倍，不改变规则高程。DEM 与阴影使用不同 source，实际规则覆盖外加遮罩、地图相机限制在有限战区附近；透明边缘不作为已测绘地形。M2 的 `fulda-dem:` 内部协议只接受 manifest 登记的同源瓦片，核对 SHA-256 后在内存中将 NoData 透明像素用最近有效像素的 RGB 外延，避免 GPU 把透明黑色解码为 -32768 m 峭壁；原有效像素逐字节保留，原 M1 PNG 与规则高程不改写。全空瓦片仅用全区平均高程作遮罩后的显示兜底，不形成测绘数据。缓存有引用计数，换图/销毁后释放。没有扩展 M1 数据范围。

依赖下载自 [npm 官方仓库固定版本](https://registry.npmjs.org/maplibre-gl/6.17.0)，核对 npm SHA-512 后复制发布文件，保存逐文件 SHA-256 与完整许可证。仅把 `.mjs` 扩展名改为 `.js`，字节不变，以兼容当前 M0 静态 MIME 路由。显式设置同源 Worker URL 并附版本号；字体由设备本地字体渲染，未设置远端 glyphs/sprite。方案依据 [MapLibre 官方 ESM / CSP 文档](https://maplibre.org/maplibre-gl-js/docs/) 与[本地字体示例](https://maplibre.org/maplibre-gl-js/docs/examples/style-labels-with-local-fonts/)。

OSM / HVBG / HIL 署名在地图控件与页脚保留；数据的 ODbL、DL-DE-ZERO-2.0 和 CC BY-SA 4.0 分别沿用 M1 `LICENSES.json`。本模块未复制 WARNO 资产，棋子使用本地生成的简单军用符号。

## M0 集成清单

1. 合入 M2 自有路径及最小 CSP 补丁；原 v0.1 主界面保持兼容，M7 通过组件 API 接入。
2. 保留完整 vendor 目录/许可与 M1 地图版本；不把 SDK 改回在线 URL。
3. 将会话过滤后的 Observation、Preview、已提交可见事件传给组件；回放显式设置 replay。
4. M4/M0 冻结可见支援范围/交战位置，M3/M0 冻结道路路线表现数据后，M7 再替换当前合成或格心表现。
5. 在最终 M7 布局与真实剧本规模下复测窄屏、地形边缘、显存、帧率及换局生命周期。M2 的独立演示通过不等于最终产品组合通过。

验证结果见 [VERIFICATION.md](VERIFICATION.md)。固定源码/依赖归档及校验值见 `.deliverables/m2-delivery.json`。没有修改共享契约、server、主 UI、M1 包或用户 `.runtime`，未上传 GitHub、未部署。
