"""Build the 《缺口》 Fulda-arc presentation scenario.

This is a local, rule-AI-only scenario package.  It uses the installed M1 map
and the existing M3/M4 contracts; no model or external API is required.
"""
from pathlib import Path
import json

from campaign.profile import profile
from campaign.space import SpatialMap
from campaign.state import validate_scenario
from make_demo_scenario import RULES, equipment, nearest_free_cell

ROOT = Path(__file__).resolve().parent
MAP_ROOT = ROOT / 'maps' / 'fulda-huenfeld'
PACKAGE = ROOT / 'scenarios' / 'fulda-gap'

# The anchors are strategic-place approximations on the installed Fulda-Hünfeld
# slice.  Point Alpha/Rasdorf is represented near the eastern map edge; the
# northern map has no Weser/Elbe geography and is intentionally outside this
# Fulda-arc scenario.
ANCHORS = {
    'B01': (9.755, 50.664),   # 1-11 ACR screen west of Hünfeld
    'B02': (9.762, 50.666),   # 3./PzBtl 143, 322
    'B03': (9.752, 50.660),   # 2./PzBtl 143
    'B04': (9.730, 50.640),   # 1./PzBtl 143, corridor bridge
    'B05': (9.720, 50.640),   # PzGrenBtl 142
    'B06': (9.700, 50.620),   # PzGrenBtl 141, A7 corridor
    'B07': (9.720, 50.678),   # 3-11 ACR, Kirchheim triangle
    'B08': (9.675, 50.560),   # 1-11 ACR, Fulda
    'B09': (9.690, 50.555),   # PzArtBtl 145
    'B10': (9.685, 50.565),   # PzPiBtl 143
    'B11': (9.680, 50.555),   # TACP/HQ
    'B12': (9.700, 50.580),   # PzBtl 144, Künzell
    'R01': (9.782, 50.668),   # 79 GTD/1, Point Alpha axis
    'R02': (9.792, 50.665),   # 79 GTD/2
    'R03': (9.778, 50.660),   # 79 GTD/3
    'R04': (9.735, 50.680),   # 39 GMRD/1
    'R05': (9.790, 50.685),   # 39 GMRD/2
    'R06': (9.830, 50.650),   # 57 GMRD/1
    'R07': (9.752, 50.645),   # 57 GMRD/2
    'R08': (9.825, 50.690),   # 8 Gds Army artillery
    'R09': (9.835, 50.640),   # OMG tank division
    'R10': (9.775, 50.675),   # 79 GTD recon
    'R11': (9.730, 50.600),   # 39 GMRD/3
    'R12': (9.695, 50.570),   # 57 GMRD/3
    'B13': (9.700, 50.570),   # B13 reinforcement
    'R13': (9.780, 50.685),   # R13 reinforcement
    'B14': (9.690, 50.600),   # B14 reinforcement
    'R14': (9.800, 50.690),   # R14 reinforcement
    'B15': (9.685, 50.575),   # B15 reinforcement
    'R15': (9.790, 50.675),   # R15 reinforcement
    'B16': (9.710, 50.570),   # B16 reinforcement
    'R16': (9.780, 50.660),   # R16 reinforcement
    'B17': (9.680, 50.560),   # B17 artillery reinforcement
    'R17': (9.800, 50.680),   # R17 artillery reinforcement
    'B18': (9.675, 50.550),   # B18 engineer reinforcement
    'R18': (9.770, 50.650),   # R18 reinforcement
    'B19': (9.700, 50.560),   # B19 reinforcement
    'R19': (9.810, 50.660),   # R19 reinforcement
}

UNIT_SPECS = [
    # id, side, name, template, fatigue, organization, ammo, fuel, authority, competence, equipment factor
    ('B01', 'blue', '1-11 ACR（M1A1）', 'armor', 12, 88, 82, 86, 'mission', .82, .9),
    ('B02', 'blue', '3./PzBtl 143（322 车）', 'armor', 10, 92, 84, 88, 'mission', .88, 1.0),
    ('B03', 'blue', '2./PzBtl 143', 'armor', 14, 88, 80, 84, 'preserve', .78, .9),
    ('B04', 'blue', '1./PzBtl 143', 'armor', 18, 84, 78, 82, 'preserve', .74, .85),
    ('B05', 'blue', 'PzGrenBtl 142', 'mech', 16, 86, 76, 80, 'preserve', .70, .9),
    ('B06', 'blue', 'PzGrenBtl 141', 'mech', 18, 82, 74, 78, 'preserve', .68, .85),
    ('B07', 'blue', '3-11 ACR（M1A1）', 'armor', 10, 90, 82, 88, 'mission', .80, .9),
    ('B08', 'blue', '1-11 ACR（Fulda）', 'armor', 22, 86, 80, 84, 'preserve', .76, .85),
    ('B09', 'blue', 'PzArtBtl 145', 'mech', 0, 94, 100, 94, 'preserve', .74, 1.0),
    ('B10', 'blue', 'PzPiBtl 143', 'mech', 8, 88, 76, 84, 'preserve', .70, .75),
    ('B11', 'blue', 'TACP / 营部', 'recon', 4, 92, 84, 90, 'preserve', .80, .65),
    ('B12', 'blue', 'PzBtl 144', 'armor', 20, 82, 76, 80, 'preserve', .70, .8),
    ('R01', 'red', '79 GTD / 1st Bn（T-80）', 'armor', 8, 92, 86, 88, 'mission', .74, 1.0),
    ('R02', 'red', '79 GTD / 2nd Bn', 'armor', 10, 90, 84, 86, 'mission', .72, .95),
    ('R03', 'red', '79 GTD / 3rd Bn', 'armor', 12, 88, 82, 84, 'mission', .70, .9),
    ('R04', 'red', '39 GMRD / 1st Bn（BMP）', 'mech', 12, 88, 82, 82, 'mission', .68, .95),
    ('R05', 'red', '39 GMRD / 2nd Bn', 'mech', 14, 86, 80, 80, 'mission', .66, .9),
    ('R06', 'red', '57 GMRD / 1st Bn', 'mech', 16, 86, 80, 82, 'mission', .65, .9),
    ('R07', 'red', '57 GMRD / 2nd Bn', 'mech', 18, 84, 78, 80, 'mission', .64, .85),
    ('R08', 'red', '8 Gds Army / 炮兵', 'mech', 0, 94, 100, 92, 'preserve', .70, 1.0),
    ('R09', 'red', 'OMG / 加强坦克营', 'armor', 6, 94, 88, 90, 'mission', .76, 1.0),
    ('R10', 'red', '79 GTD / 侦察营', 'recon', 6, 88, 84, 88, 'preserve', .64, .9),
    ('R11', 'red', '39 GMRD / 3rd Bn', 'mech', 20, 82, 76, 78, 'mission', .62, .8),
    ('R12', 'red', '57 GMRD / 3rd Bn', 'mech', 22, 80, 74, 76, 'mission', .60, .8),
]

REINFORCEMENT_SPECS = [
    (1, 'B13', 'blue', 'PzBtl 144（增援）', 'armor', 'B13', 1.0),
    (1, 'R13', 'red', '39 GMRD（增援）', 'mech', 'R13', 1.0),
    (2, 'B14', 'blue', 'PzGrenBtl 141（增援）', 'mech', 'B14', 1.0),
    (2, 'R14', 'red', '57 GMRD（增援）', 'mech', 'R14', 1.0),
    (3, 'B15', 'blue', 'PzBtl 143（补充）', 'armor', 'B15', 1.0),
    (3, 'R15', 'red', '79 GTD（第二梯队）', 'armor', 'R15', 1.0),
    (4, 'B16', 'blue', '3-11 ACR（增援）', 'armor', 'B16', 1.0),
    (4, 'R16', 'red', 'OMG（第二梯队）', 'armor', 'R16', 1.0),
    (5, 'B17', 'blue', 'PzArtBtl 145（增援）', 'mech', 'B17', 1.0),
    (5, 'R17', 'red', '8 Gds Army（炮兵增援）', 'mech', 'R17', 1.0),
    (6, 'B18', 'blue', 'PzPiBtl 143（增援）', 'mech', 'B18', 1.0),
    (6, 'R18', 'red', '39 GMRD（第三梯队）', 'mech', 'R18', 1.0),
    (7, 'B19', 'blue', 'PzGrenBtl 142（增援）', 'mech', 'B19', 1.0),
    (7, 'R19', 'red', '57 GMRD（第三梯队）', 'mech', 'R19', 1.0),
]

OBJECTIVES = [
    ('OBJ-ALPHA', 'R01', 4),       # Point Alpha / 7811
    ('OBJ-HUENFELD', 'R02', 5),    # corridor town (PACT-held)
    ('OBJ-BRIDGE', 'R03', 2),      # bridge / A7
    ('OBJ-FULDA', 'B08', 5),       # Fulda city
    ('OBJ-KUENZELL', 'B12', 3),    # Künzell / A7
    ('OBJ-KIRCHHEIM', 'B07', 2),   # A4/A7 triangle
    ('OBJ-A7', 'B06', 2),          # A7 corridor
]

DEPOTS = {'blue': ['B08', 'B09', 'B12'], 'red': ['R05', 'R08', 'R14']}

TACTICAL_NODES = [
    {'id': 'N-ALPHA', 'name': 'Point Alpha / 7811', 'terrain': 'hills', 'control': 'red',
     'lon': 9.810, 'lat': 50.670, 'role': '边境观察哨与高地'},
    {'id': 'N-HUENFELD', 'name': '许恩费尔德', 'terrain': 'town', 'control': 'red',
     'lon': 9.767, 'lat': 50.668, 'role': '走廊与桥梁'},
    {'id': 'N-FULDA', 'name': '富尔达', 'terrain': 'urban', 'control': 'blue',
     'lon': 9.675, 'lat': 50.560, 'role': '城防与后勤枢纽'},
    {'id': 'N-KUENZELL', 'name': '金策尔', 'terrain': 'town', 'control': 'blue',
     'lon': 9.700, 'lat': 50.580, 'role': 'A7 出口'},
    {'id': 'N-KIRCHHEIM', 'name': '基希海姆三角', 'terrain': 'hills', 'control': 'blue',
     'lon': 9.720, 'lat': 50.678, 'role': 'A4/A7 交汇'},
]

EVENT_LIBRARY = [
    {'id': 'gap-fog', 'kind': 'weather', 'title': '晨雾锁住富尔达河谷',
     'description': '能见度低，空中支援无法起飞；这是开战第一小时的真正优势。',
     'duration': 2, 'severity': 1200, 'visibility': 'public',
     'condition': {'min_phase': 0, 'max_phase': 1}, 'chance': 1.0, 'cooldown': 1, 'scope': []},
    {'id': 'gap-jamming', 'kind': 'comms', 'title': '电子压制：营连网中断',
     'description': '跳频电台被压制，命令改由传令兵送达。',
     'duration': 1, 'severity': 1250, 'visibility': 'public',
     'condition': {'min_phase': 1, 'max_phase': 5}, 'chance': .7, 'cooldown': 2, 'scope': []},
    {'id': 'gap-air-window', 'kind': 'weather', 'title': '天气窗口：A-10 进场',
     'description': '云底抬高，空中力量短暂可用；二十分钟后天气再次关闭。',
     'duration': 1, 'severity': 850, 'visibility': 'public',
     'condition': {'min_phase': 1, 'max_phase': 3}, 'chance': .6, 'cooldown': 2, 'scope': []},
    {'id': 'gap-bridge', 'kind': 'road', 'title': '许恩费尔德桥限行',
     'description': '工兵准备爆破，难民与车队争用桥面。',
     'duration': 1, 'severity': 1500, 'visibility': 'public',
     'condition': {'min_phase': 2, 'max_phase': 4}, 'chance': .8, 'cooldown': 2, 'scope': []},
    {'id': 'gap-refugees', 'kind': 'road', 'title': '难民潮堵塞 A7',
     'description': '民用车辆与掉队单位占满道路，机动速度下降。',
     'duration': 2, 'severity': 1350, 'visibility': 'public',
     'condition': {'min_phase': 2, 'max_phase': 5}, 'chance': .7, 'cooldown': 2, 'scope': []},
    {'id': 'gap-friendly-fire', 'kind': 'comms', 'title': '误击报告：7811 高地',
     'description': '空中支援与地面识别冲突；报告与访谈对同一辆坦克给出不同结论。',
     'duration': 1, 'severity': 1100, 'visibility': 'public',
     'condition': {'min_phase': 5, 'max_phase': 7}, 'chance': .5, 'cooldown': 2, 'scope': []},
]

NARRATIVE = {
    'id': 'fulda-gap-1989',
    'title': '缺口 · 富尔达篇 · 单位交战与增援演示',
    'fixed': True,
    'note': '显示文本聚焦单位交战、增援到达和目标控制；小说人物结局只作背景。单位战果由本地规则 AI 推演，不接外部模型。',
    'acts': [
        {'phase': 0, 'kicker': '00 / 战前态势',
         'title': '24 个单位进入富尔达走廊',
         'text': '北约以 B02（3./PzBtl 143，322 车）为核心，B01/B07/B08 为第 11 装甲骑兵团 M1A1；华约以 R01/R02/R03（79 GTD）为第一梯队。先看 OBJ-ALPHA、OBJ-HUENFELD、OBJ-BRIDGE 三个前沿目标，确认谁控制了道路和城镇。'},
        {'phase': 1, 'kicker': '01 / 第一次多营交战',
         'title': '7811 高地：B01、B02、B03 对 R01、R03、R10',
         'text': '侦察接触后，北约在 OBJ-ALPHA 方向投入 B01 与 B02；华约以 R01、R03、R10 应战，R04 可作为支援/炮兵。打开战报看“发现—决策—射击—评估—后果”五拍，记下双方战前/战后兵力和失序单位。'},
        {'phase': 2, 'kicker': '02 / 第一波增援',
         'title': 'B13、R13 到达；许恩费尔德与桥头',
         'text': '双方第一波增援 B13（PzBtl 144）与 R13（39 GMRD）进入地图。目标转向 OBJ-HUENFELD 与 OBJ-BRIDGE：谁能把增援投入桥头，谁就能把局部胜利变成控制点。'},
        {'phase': 3, 'kicker': '03 / 第二波增援',
         'title': 'B14、R14 到达；A7 与金策尔',
         'text': 'B14（PzGrenBtl 141）与 R14（57 GMRD）到达。北约用 B04/B05 守桥，华约用 R03/R07 沿 A7 推进；看 OBJ-A7 与 OBJ-KUENZELL 的控制变化，而不是只看单场战斗胜负。'},
        {'phase': 4, 'kicker': '04 / 第三波增援',
         'title': 'B15、R15 到达；富尔达外围',
         'text': 'B15（PzBtl 143 补充）与 R15（79 GTD 第二梯队）投入。B08/B12 在富尔达外围对 R09/R12；这里要同时看 OBJ-FULDA 的积分和城防单位的组织/疲劳，判断还能不能继续占点。'},
        {'phase': 5, 'kicker': '05 / 第四波增援',
         'title': 'B16、R16 与炮兵 B17、R17',
         'text': 'B16（3-11 ACR）与 R16（OMG）进入，双方炮兵 B17/R17 也到达。目标转向 OBJ-KIRCHHEIM 与 A4/A7 交汇；观察支援/炮兵是否进入战报编组，以及增援是否被堵在道路上。'},
        {'phase': 6, 'kicker': '06 / 后续梯队',
         'title': 'B18、R18、B19、R19 全部投入',
         'text': 'B18/B19 与 R18/R19 到达，战场从单点交战变成多路交战。分别检查 B06/B09 对 R11/R12、B07/B12 对 R04/R15 的接触；看每个目标的控制方和积分，不被单个战报带偏。'},
        {'phase': 7, 'kicker': '07 / 收束',
         'title': '清点单位、增援与目标分',
         'text': '停止推进，打开结算大屏：先看积分和 7 个目标的控制方，再看双方剩余单位、失序/摧毁数量。把“谁占了多少点”与“谁赢了一场战斗”分开讲，这就是本演示的结论。'},
    ],
    'finale': {
        'kicker': '演示结算',
        'title': '积分与目标控制优先',
        'text': '按结算大屏清点：NATO/PACT 积分、7 个目标控制、双方剩余单位、增援到达数量和关键交战结果。小说人物结局只作背景；本局的具体战果以本地规则 AI 为准。',
    },
}

PACKAGE_README = '''# 《缺口》富尔达篇演示剧本

这是 `fulda-gap-1989` 剧本包，改编自小说《缺口》的富尔达篇（序至第五部）。
使用真实 `fulda-huenfeld/0.2.0-m1` 地图；人物、部队番号、装备和事件为演示用合成数据，
不是 1989 年历史 OOB，也不是 WARNO 数值复刻。

## 启动

```bash
python3 server.py --scenario scenarios/fulda-gap \\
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
'''

def build(space):
    used = set()
    cells = {}
    for uid, (lon, lat) in ANCHORS.items():
        cid = nearest_free_cell(space, lon, lat, used)
        used.add(cid)
        cells[uid] = cid

    def unit(uid, side, name, kind, fatigue, organization, ammo, fuel, authority, competence, factor):
        return {
            'id': uid, 'side': side, 'name': name, 'formation_id': 'formation-' + uid,
            'equipment': equipment(kind, factor), 'cell_id': cells[uid], 'ap': 4, 'max_ap': 4,
            'fatigue': float(fatigue), 'organization': float(organization),
            'ammo': int(ammo), 'fuel': int(fuel), 'status': 'ready',
            'commander': {'id': 'commander-' + uid, 'competence': float(competence)},
            'authority': authority, 'reported_revision': 0,
        }

    units = [unit(*spec) for spec in UNIT_SPECS]
    profiles = {}
    for item in units:
        tanks = item['equipment'].get('tanks', 0)
        ifvs = item['equipment'].get('ifv', 0)
        profiles[item['id']] = {
            'mobility': 'foot' if tanks == 0 and ifvs <= 6 else 'tracked',
            'ammo_capacity': 100, 'fuel_capacity': 100,
        }
    positions = {item['id']: {'kind': 'offroad'} for item in units}

    reinforcements = []
    for phase, uid, side, name, kind, anchor_key, factor in REINFORCEMENT_SPECS:
        cell_id = cells[anchor_key]
        if cell_id in {item['cell_id'] for item in units}:
            cell_id = nearest_free_cell(space, space.cells[cell_id]['center_wgs84'][0],
                                       space.cells[cell_id]['center_wgs84'][1], used)
            used.add(cell_id)
        reinforcements.append({
            'phase': phase,
            'unit': {
                'id': uid, 'side': side, 'name': name, 'formation_id': 'formation-' + uid,
                'equipment': equipment(kind, factor), 'cell_id': cell_id,
                'ap': 4, 'max_ap': 4, 'fatigue': 0.0, 'organization': 95.0,
                'ammo': 100, 'fuel': 100, 'status': 'ready',
                'commander': {'id': 'commander-' + uid, 'competence': .7},
                'authority': 'preserve', 'reported_revision': 0,
            },
            'profile': {'mobility': 'tracked', 'ammo_capacity': 100, 'fuel_capacity': 100},
            'anchor': {'kind': 'offroad'},
        })

    scenario = {
        'format': 'fulda-m3-scenario', 'version': 1,
        'id': 'fulda-gap-1989',
        'title': '缺口 · 1989 · 富尔达篇（演示）',
        'synthetic': True,
        'map_id': space.manifest['map_id'], 'map_version': space.manifest['map_version'],
        'seed': 1989,
        'rules': dict(RULES),
        'profile': profile({'score_to_win': 80, 'max_phases': 8, 'battle_loss_permille': 150,
                            'battle_destroy_equipment': 2}),
        'units': units, 'unit_profiles': profiles, 'positions': positions,
        'depots': {side: [{'cell_id': cells[key], 'anchor': {'kind': 'offroad'}} for key in keys]
                   for side, keys in DEPOTS.items()},
        'objectives': [{'id': oid, 'cell_id': cells[key], 'points': points}
                       for oid, key, points in OBJECTIVES],
        'reinforcements': reinforcements,
        'tactical_nodes': TACTICAL_NODES,
        'tactical_roads': [],
    }
    return validate_scenario(scenario, space)


def write_package(scenario):
    PACKAGE.mkdir(parents=True, exist_ok=True)
    formations = {}
    for item in scenario['units'] + [r['unit'] for r in scenario['reinforcements']]:
        formations.setdefault(item['formation_id'], {
            'id': item['formation_id'], 'name': item['name'], 'side': item['side'],
            'equipment_template': item['equipment'],
        })
    files = {
        'scenario.json': scenario,
        'rules.json': {'rules': scenario['rules'], 'profile': scenario['profile']},
        'formations.json': {'formations': formations},
        'reinforcements.json': {'reinforcements': scenario['reinforcements']},
        'events.json': {'events': EVENT_LIBRARY},
        'narrative.json': NARRATIVE,
        'sources.json': {
            'scenario': scenario['id'], 'title': scenario['title'], 'synthetic': True,
            'map': {'map_id': scenario['map_id'], 'map_version': scenario['map_version']},
            'purpose': '《缺口》富尔达篇的本地 AI 对战演示；无外部模型/API。',
            'sources': [
                {'title': '小说《缺口》设定总纲 v0.4', 'path': '小说-缺口/00_设定总纲.md',
                 'use': '人物、时间线、五部结构、固定生死与史家框架'},
                {'title': '考据备忘 01', 'path': '小说-缺口/01_考据备忘.md',
                 'use': '1989 年富尔达地理、第 11 装甲骑兵团、第 143 装甲营、苏军序列'},
                {'title': '战斗语法样章 v3', 'path': '小说-缺口/02_战斗语法样章.md',
                 'use': '五拍+受击、语言与感官细节'},
                {'title': '分章总表 v1', 'path': '小说-缺口/03_分章.md',
                 'use': '五部 81 章的幕表与固定节点'},
                {'title': 'M1 地图来源', 'path': 'maps/fulda-huenfeld/sources.json',
                 'use': '真实地理底座与历史参考'},
            ],
            'assumptions': [
                'Point Alpha/Rasdorf 在当前地图东缘作战略近似；地图不覆盖北德平原。',
                '单位番号、装备数量、疲劳、组织与目标分数是演示用合成数据，不是历史 OOB。',
                '人物生死/误击/富尔达失守按小说幕表固定；具体装备损失由本地规则 AI 推演。',
                '本包只覆盖富尔达篇（序至第五部），不包含第七、八部北德平原。',
            ],
        },
        'README.md': PACKAGE_README,
    }
    for name, value in files.items():
        path = PACKAGE / name
        if name.endswith('.md'):
            path.write_text(value, encoding='utf-8')
        else:
            path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return PACKAGE


def main():
    space = SpatialMap.from_package(MAP_ROOT)
    scenario = build(space)
    package = write_package(scenario)
    print('wrote', package)
    print('units', len(scenario['units']), 'objectives', len(scenario['objectives']),
          'reinforcements', len(scenario['reinforcements']))


if __name__ == '__main__':
    main()
