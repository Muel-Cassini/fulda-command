# 《缺口》富尔达篇演示剧本

这是 `fulda-gap-1989` 剧本包，改编自小说《缺口》的富尔达篇（序至第五部）。
使用真实 `fulda-huenfeld/0.2.0-m1` 地图；人物、部队番号、装备和事件为演示用合成数据，
不是 1989 年历史 OOB，也不是 WARNO 数值复刻。

## 启动

```bash
python3 server.py --scenario scenarios/fulda-gap \
  --data-dir .runtime/novel-gap --port 8769 --open
```

或双击项目根目录的 `启动小说演示.command`。不需要任何模型 API；双方由本地规则 AI 推进。

## 演示重点

- 单位交战：主战/支援/炮兵编组，战前→战后兵力、组织、疲劳、弹药。
- 增援到达：阶段 1–7 的 B13–B19 / R13–R19。
- 占点：OBJ-ALPHA、OBJ-HUENFELD、OBJ-BRIDGE、OBJ-FULDA、OBJ-KUENZELL、OBJ-KIRCHHEIM、OBJ-A7 的控制与积分。

## 幕表

- 00 战前态势：24 个初始单位进入富尔达走廊
- 01 第一次多营交战：B01/B02/B03 对 R01/R03/R10
- 02 第一波增援：B13/R13，许恩费尔德与桥头
- 03 第二波增援：B14/R14，A7 与金策尔
- 04 第三波增援：B15/R15，富尔达外围
- 05 第四波增援：B16/R16 与炮兵
- 06 后续梯队：B18/R18、B19/R19
- 07 收束：清点单位、增援和目标分

固定幕表与字幕见 `narrative.json`；完整讲解稿见 `docs/单位交战与增援演示剧本.md`。
