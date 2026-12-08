# M2 验证记录

2026-11-08。M2 `0.1.0-m2`，地图 `fulda-huenfeld/0.2.0-m1`，M0 世界/行动契约 `0.2.0-m0.1`。本轮交付独立地图组件与只读联调页；原主界面、真实战役规则和剧本没有被替换。

## 实际检查

| 检查 | 本轮结果 |
| --- | --- |
| Python 项目完整回归 | 94 项收集，87 通过，7 项可选 GIS 检查跳过；12.407 秒 |
| Node 前端数据/样式/资源检查 | 21 项全部通过；Node 24.22.1 |
| 浏览器组件检查 | 14 项全部通过；最终 SDK errors 为空、画布 1 个 |
| 窄屏 | 390×844；页面 scrollWidth=390，无横向溢出；地图 390×350；相机按钮高 44 px |
| 依赖与 fixture | 固定 npm 6.17.0 的 SHA-512 校验；发布文件 SHA-256；共享 Observation fixture 与 M0 原件字节相同 |
| M1 原交付 | 原归档 73 个成员与当前工作区全部逐字节相同 |
| 共享区域 | server、契约、campaign、原主 UI、主 README/交接文档的开工前后 SHA-256 相同 |
| CSP 补丁 | 仅生成给 M0 的补丁；在临时副本 dry-run 通过，未应用于共享 server.py |

Node 检查包括：1,147 个 M1 中心与同一投影公式对照、只读副本、原始敌方单位/World 拒绝、接触隐私字段、版本错误、未知格、延迟与过期效果过滤、控制边界不依赖真实敌军、过期预览拒绝、仅登记的同源资源、历史排除道路不进入渲染、四张参考图及无远端 glyph/sprite、资源哈希失败、DEM NoData 外延保持有效像素原值。合成演示的两个 Observation 帧及 Preview 还调用了实际 M0 Python Schema 验证，避免各自发明状态枚举或事件字段。

浏览器检查覆盖真实包/SDK、俯视完整战区、只选本方、过期预览、拒绝 World、拒绝真实敌方单位、观察版本不符、换阵营清除残留、保存帧、事件去重/跳过/忽略伪造 scope、四分历史图、地形/遮罩/NoData、销毁/换图及 SDK 无错误。销毁后画布和 DEM 登记缓存都归零，重新挂载后只有一个画布。

另通过真实 UI 点击地图棋子、规则格与缩放控件，确认选择、坐标/地表摘要和缩放响应；俯视参考图叠加与四图接缝已人工查看。窄屏复核检查了按缩放缩小的棋子、按钮与字幕；M0 当前只读局入口能显示合成地图、蓝方 r0 及一个本方 fixture 单位，且演示专用按钮禁用。

## 性能实测

本机 macOS 26.7.1 / arm64；Codex 内置浏览器 Chromium 156；GPU `ANGLE (Apple, ANGLE Metal Renderer: Apple M5, Unspecified Version)`；10 个逻辑 CPU。浏览器 UA 的 Intel/10_15_7 是兼容字符串，不据此推断真实硬件。

CSS 地图视口 1006×463，DPR 2；1,147 格、38,102 条历史配置显示道路、9 个本方合成棋子和 2 个粗略接触。真实地形 1.25 倍、倾角 52°、历史参考图关闭，连续 5 秒旋转 60°。

实际得到 **306 个地图 render 帧，60 fps**；p95 帧间隔 **18.2 ms**。这是地图 render 事件实测，不是后台空转的 requestAnimationFrame 计数。相机位置、zoom/pitch/bearing 和完整环境在机器 JSON 中保存。该单机短测试达到本轮建议 30 fps 目标；不保证其他设备、历史参考全开或最终 M7 布局/正式剧本的帧率。

## 离线与表现边界

本次组件检查记录 50 个 HTTP 资源请求，外部 origin 为 0，模型或战役提交请求为 0。SDK、Worker、矢量、地形、参考图都来自本机；CSP 禁止外部脚本和连接，本地字体不请求远端字形。已在该策略下反复重载验证。未切断系统网络，也没有把关闭本地 HTTP 服务后仍可加载网页写成结论；玩家仍需要运行本地服务。

透明 DEM 像素在 M2 内存中作最近有效 RGB 外延，防止透明黑色产生伪峭壁；有效源像素不改写，规则高程仍来自 M1。高程样本只用于验证 SDK 确实读到地形，不作新的测绘精度结论。初次发现的边缘条带、相机 maxBounds 过紧导致的总览裁切和重复图标注册已经修复并复验。

历史年代/估计边界沿用 M1。橙色虚线是已报告控制边界，接触是误差区域，历史参考红线是行政界；没有从敌军真实位置重建战线。支援范围/交战点的 GeoJSON 表现适配有版本校验，但演示值均为合成。当前 cell route 只是格心示意，移动表现只消费已提交可见事件并提示报告位置更新；精确道路动画和正式支援规则仍需 M3/M4/M0 数据契约。

M0 合入 CSP 补丁、M7 主界面调用、M3/M4/M6 正式玩法及最终产品浏览器验收仍待对应模块集成。本轮没有解除真实剧本的 integration_pending。测试使用临时数据库/端口，未访问用户 .runtime、未调用付费模型、未提交 GitHub 或部署。

## 复现与交付

```bash
node --test static/map/tests.mjs
PYTHONPYCACHEPREFIX=/tmp/fulda-m2-check python3 -m unittest discover -s tests -v
PYTHONPYCACHEPREFIX=/tmp/fulda-m2-check python3 static/map/dev_server.py --port 8872 --data-dir /tmp/fulda-m2-state --qa-dir /tmp/fulda-m2-qa
```

本机测试 Node 位于 `/Users/angelina/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node`；运行网页无需 Node/npm。打开启动器输出地址，展开“联调检查”，先运行组件检查，再测量帧率。QA 端点仅存在于显式开发进程。

接入说明：[README.md](README.md)。机器记录、完整日志、当前地图 PNG 与归档校验值分别为 `.deliverables/m2-verification.json`、`m2-browser-verification.json`、`m2-model-tests.log`、`m2-runtime-tests.log`、`m2-map-preview.png`、`m2-delivery.json`。
