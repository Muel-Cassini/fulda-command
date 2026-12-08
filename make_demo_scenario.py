#!/usr/bin/env python3
"""Build the presentation scenario `scenarios/fulda-demo/`.

The deployment is deliberately synthetic software-acceptance data. It is
tuned for a 10–15 minute live demonstration of the existing v0.2 rules, not for
historical OOB accuracy or WARNO balance.
"""
import json
from pathlib import Path

from campaign.profile import profile
from campaign.space import SpatialMap
from campaign.state import validate_scenario
from campaign.units import template

ROOT = Path(__file__).resolve().parent
MAP_ROOT = ROOT / 'maps' / 'fulda-huenfeld'
PACKAGE = ROOT / 'scenarios' / 'fulda-demo'

RULES = {
    'phases': ['morning', 'afternoon', 'evening'],
    'phase_minutes': 240,
    'ap_budget': 4,
    'hold_ap': 1,
    'ap_charge_at': 'execution',
}

# Named anchors use the real M1 map. Cell IDs are resolved at build time so a
# future map revision only needs a rebuild, never hand-edited coordinates.
ANCHORS = {
    'B01': (9.7535, 50.6687),   # west of Hünfeld; forward recon screen
    'B02': (9.7676, 50.6641),   # Hünfeld south edge; main battle force
    'B03': (9.7747, 50.6640),   # southeast; artillery-capable mech battalion
    'B04': (9.7675, 50.6596),   # south; second main force
    'B05': (9.7390, 50.6463),   # Rückers road junction
    'B06': (9.7245, 50.6194),   # Marbach corridor
    'B07': (9.6740, 50.5522),   # Fulda logistic hub
    'B08': (9.7095, 50.5610),   # Petersberg artillery reserve
    'B09': (9.6815, 50.5792),   # Niesig; tired garrison for eligibility demo
    'R01': (9.7677, 50.6686),   # Hünfeld west edge; forward Pact battalion
    'R11': (9.7677, 50.6686),   # weak remnant co-located with R01; destroyed in the demo battle
    'R02': (9.7850, 50.6730),   # Pact follow-on armor
    'R03': (9.7850, 50.6775),   # Pact follow-on armor
    'R04': (9.7750, 50.6775),   # Pact recon north
    'R05': (9.7950, 50.6730),   # Molzbach mech reserve
    'R06': (9.6685, 50.6602),   # Michelsrombach flank
    'R07': (9.7950, 50.6650),   # east armor reserve
    'R08': (9.7465, 50.6687),   # Pact recon screen
    'B10': (9.6810, 50.5600),   # phase-1 blue reinforcement
    'R09': (9.7900, 50.6700),   # phase-1 red reinforcement
    'B11': (9.6760, 50.5620),   # phase-2 blue reinforcement
    'R10': (9.8000, 50.6650),   # phase-2 red reinforcement
    'B12': (9.7790, 50.6680),   # Hünfeld southeast; extra armor
    'B13': (9.7580, 50.6640),   # west of Hünfeld; extra mech
    'R12': (9.7900, 50.6710),   # Pact artillery/mech support
    'R13': (9.7800, 50.6760),   # Pact follow-on armor
    'B14': (9.6820, 50.5640),   # phase-3 blue reinforcement
    'R14': (9.8030, 50.6680),   # phase-3 red reinforcement
    'B15': (9.6700, 50.5580),   # phase-4 blue reinforcement
    'R15': (9.8100, 50.6600),   # phase-4 red reinforcement
}

UNIT_SPECS = [
    # id, side, name, template, fatigue, organization, ammo, fuel, authority, competence, equipment factor
    ('B01', 'blue', '第 11 骑兵侦察营', 'recon', 8, 92, 80, 85, 'preserve', .85, 1.0),
    ('B02', 'blue', '第 21 装甲营', 'armor', 10, 90, 80, 85, 'mission', .80, 1.0),
    ('B03', 'blue', '第 31 机械化营', 'mech', 14, 88, 75, 80, 'preserve', .75, 1.0),
    ('B04', 'blue', '第 41 步兵营', 'infantry', 18, 84, 70, 75, 'preserve', .70, .9),
    ('B05', 'blue', '第 12 骑兵侦察营', 'recon', 16, 80, 78, 82, 'preserve', .70, .85),
    ('B06', 'blue', '第 33 机械化营', 'mech', 12, 86, 76, 80, 'preserve', .70, .85),
    ('B07', 'blue', '第 51 装甲营', 'armor', 22, 88, 78, 82, 'preserve', .80, .8),
    ('B08', 'blue', '第 5 炮兵营', 'mech', 0, 96, 100, 95, 'preserve', .75, 1.0),
    ('B09', 'blue', '第 42 步兵营（疲惫）', 'infantry', 94, 14, 3, 25, 'preserve', .55, .5),
    ('R01', 'red', '第 51 摩步营（前卫）', 'mech', 10, 86, 78, 80, 'mission', .68, .7),
    ('R02', 'red', '第 61 坦克营', 'armor', 8, 92, 85, 85, 'mission', .75, .8),
    ('R03', 'red', '第 62 坦克营', 'armor', 12, 90, 82, 82, 'mission', .70, .75),
    ('R04', 'red', '第 71 侦察营', 'recon', 6, 88, 82, 85, 'preserve', .65, .8),
    ('R05', 'red', '第 53 摩步营', 'mech', 14, 86, 78, 80, 'mission', .65, .8),
    ('R06', 'red', '第 39 摩步营', 'mech', 10, 90, 80, 82, 'mission', .70, .7),
    ('R07', 'red', '第 41 坦克营', 'armor', 16, 88, 82, 84, 'mission', .70, .8),
    ('R08', 'red', '第 72 侦察营', 'recon', 4, 90, 84, 86, 'preserve', .60, .8),
    ('B12', 'blue', '第 22 装甲营', 'armor', 12, 88, 80, 85, 'preserve', .80, 1.0),
    ('B13', 'blue', '第 43 机械化营', 'mech', 16, 84, 75, 80, 'preserve', .70, .9),
    ('R12', 'red', '第 43 炮兵营', 'mech', 12, 86, 80, 82, 'mission', .65, .9),
    ('R13', 'red', '第 74 坦克营', 'armor', 32, 70, 70, 70, 'mission', .50, .30),
    ('R11', 'red', '第 99 警戒连（残部）', 'infantry', 35, 50, 30, 40, 'preserve', .40, 0.0),
]

REINFORCEMENT_SPECS = [
    # phase, id, side, name, template, anchor key, equipment factor
    (1, 'B10', 'blue', '第 1-32 装甲营（增援）', 'armor', 'B10', 1.0),
    (1, 'R09', 'red', '第 39 摩步营（增援）', 'mech', 'R09', 1.0),
    (2, 'B11', 'blue', '第 2-66 装甲营（增援）', 'armor', 'B11', 1.0),
    (2, 'R10', 'red', '第 41 坦克营（增援）', 'armor', 'R10', 1.0),
    (3, 'B14', 'blue', '第 2-11 装甲营（第三波）', 'armor', 'B14', 1.0),
    (3, 'R14', 'red', '第 55 摩步营（第三波）', 'mech', 'R14', 1.0),
    (4, 'B15', 'blue', '第 3-22 机械化营（第四波）', 'mech', 'B15', 1.0),
    (4, 'R15', 'red', '第 77 坦克营（第四波）', 'armor', 'R15', 1.0),
]

OBJECTIVES = [
    ('OBJ-FULDA', 'B07', 4),
    ('OBJ-PETERSBERG', 'B08', 3),
    ('OBJ-NIESIG', 'B09', 3),
    ('OBJ-MARBACH', 'B06', 2),
    ('OBJ-HUENFELD', 'R01', 5),
    ('OBJ-MICHELSROMBACH', 'R06', 2),
]

DEPOTS = {
    'blue': ['B07', 'B08'],
    'red': ['R01', 'R05'],
}

TACTICAL_NODES = [
    {'id': 'N-FULDA', 'name': '富尔达', 'terrain': 'urban', 'control': 'blue',
     'lon': 9.6762, 'lat': 50.5515, 'role': 'NATO 后勤枢纽'},
    {'id': 'N-PETERSBERG', 'name': '彼得斯贝格', 'terrain': 'hills', 'control': 'blue',
     'lon': 9.7123, 'lat': 50.5602, 'role': 'NATO 前沿阵地'},
    {'id': 'N-RUECKERS', 'name': '吕克斯', 'terrain': 'town', 'control': 'blue',
     'lon': 9.7433, 'lat': 50.6444, 'role': 'B27 公路交叉'},
    {'id': 'N-HUENFELD', 'name': '许恩费尔德', 'terrain': 'town', 'control': 'red',
     'lon': 9.7664, 'lat': 50.6731, 'role': 'PACT 突破轴线'},
    {'id': 'N-MICHELSROMBACH', 'name': '米歇尔斯罗姆巴赫', 'terrain': 'town', 'control': 'red',
     'lon': 9.6639, 'lat': 50.6610, 'role': '西北翼掩护'},
]

EVENT_LIBRARY = [
    {
        'id': 'demo-weather-morning-fog', 'kind': 'weather',
        'title': '晨雾笼罩富尔达走廊', 'description': '能见度下降，全战区机动成本上升；适合展示天气对 AP 的实时影响。',
        'duration': 2, 'severity': 1150, 'visibility': 'public',
        'condition': {'min_phase': 0, 'max_phase': 2}, 'chance': .45, 'cooldown': 2, 'scope': [],
    },
    {
        'id': 'demo-comms-jamming', 'kind': 'comms',
        'title': '华约定向电子压制', 'description': '通信协调效率下降，命令与报告出现延迟；用于展示 M5 指挥摩擦。',
        'duration': 1, 'severity': 1250, 'visibility': 'public',
        'condition': {'min_phase': 1, 'max_phase': 2}, 'chance': .35, 'cooldown': 2, 'scope': [],
    },
    {
        'id': 'demo-road-b27-works', 'kind': 'road',
        'title': 'B27 道路施工与拥堵', 'description': 'Hünfeld 西侧道路限行，轮式与履带道路机动成本上升。',
        'duration': 2, 'severity': 1250, 'visibility': 'public',
        'condition': {'min_phase': 0, 'max_phase': 2}, 'chance': .30, 'cooldown': 2,
        'scope': ['c-552000-5613500'],
    },
    {
        'id': 'demo-bridge-rueckers', 'kind': 'bridge',
        'title': '吕克斯公路桥限行', 'description': '桥梁承载检查导致重装部队绕行，用于展示局部道路事件必须引用真实道路格。',
        'duration': 1, 'severity': 1400, 'visibility': 'public',
        'condition': {'min_phase': 1, 'max_phase': 2}, 'chance': .20, 'cooldown': 2,
        'scope': ['c-550500-5610500'],
    },
]


def nearest_free_cell(space, lon, lat, used):
    candidates = [cell for cell in space.cells.values()
                  if cell['id'] not in used and cell['id'] not in space.river_cells
                  and cell['terrain'] != 'water']
    return min(candidates, key=lambda cell: (cell['center_wgs84'][0] - lon) ** 2 +
               (cell['center_wgs84'][1] - lat) ** 2)['id']


def equipment(kind, factor=1.0):
    return {key: max(0, int(round(value * factor))) for key, value in template(kind).items()}


def build(space):
    used = set()
    cells = {}
    for uid, (lon, lat) in ANCHORS.items():
        cid = nearest_free_cell(space, lon, lat, used)
        used.add(cid)
        cells[uid] = cid
    # R11 is the weak remnant holding the same forward cell as R01.
    cells['R11'] = cells['R01']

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
    for item in units:
        if item['id'] == 'R11':
            item['equipment'] = {'tanks': 1, 'ifv': 0, 'infantry': 0, 'artillery': 0, 'recon': 0, 'anti_tank': 0}
            item['name'] = '第 99 警戒连（残部）'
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
        'id': 'fulda-demo-huenfeld-1989',
        'title': '富尔达 · 1989 · 许恩费尔德走廊（演示）',
        'synthetic': True,
        'map_id': space.manifest['map_id'], 'map_version': space.manifest['map_version'],
        'seed': 1989,
        'rules': dict(RULES),
        'profile': profile({'score_to_win': 60, 'max_phases': 6, 'battle_loss_permille': 140, 'battle_destroy_equipment': 2}),
        'units': units, 'unit_profiles': profiles, 'positions': positions,
        'depots': {side: [{'cell_id': cells[key], 'anchor': {'kind': 'offroad'}} for key in keys]
                   for side, keys in DEPOTS.items()},
        'objectives': [{'id': oid, 'cell_id': cells[key], 'points': points}
                       for oid, key, points in OBJECTIVES],
        'reinforcements': reinforcements,
        'tactical_nodes': TACTICAL_NODES,
        'tactical_roads': [],
    }
    scenario = validate_scenario(scenario, space)
    # A local event scope is only valid when it names a real road cell.
    for event in EVENT_LIBRARY:
        for cell_id in event['scope']:
            if cell_id not in space.road_cells:
                raise ValueError(f'event {event["id"]} scope is not a road cell: {cell_id}')
    return scenario


def write_package(scenario, space):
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
        'sources.json': {
            'scenario': scenario['id'], 'title': scenario['title'], 'synthetic': True,
            'map': {'map_id': scenario['map_id'], 'map_version': scenario['map_version']},
            'purpose': '10–15 分钟现场演示：真实 M1 地图上的 M3/M4/M5/M6 闭环。',
            'sources': [
                {'title': 'ARMY_GENERAL_ROADMAP', 'path': 'docs/ARMY_GENERAL_ROADMAP.md',
                 'use': '战役节奏、NATO 迟滞与 PACT 突破的非对称结构'},
                {'title': '统一开发交接', 'path': 'docs/统一开发交接.md',
                 'use': 'v0.2 模块边界、行动/观察/Battle 契约'},
                {'title': 'M1 地图来源', 'path': 'maps/fulda-huenfeld/sources.json',
                 'use': '真实地理底座、历史参考与许可登记'},
            ],
            'assumptions': [
                '单位番号、装备数量、疲劳、组织与目标分数是演示用合成数据。',
                '不是 1989 年历史 OOB，也不是 WARNO 数值复刻。',
                '战术节点只用于展示剧本编辑；本包不添加战术道路捷径。',
                'battle_destroy_equipment=2 只在本演示剧本启用，用于展示被重创残部消灭；默认规则为 0。',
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


PACKAGE_README = '''# 富尔达演示剧本：许恩费尔德走廊

这是 `fulda-demo-huenfeld-1989` 剧本包，用于 20–25 分钟现场演示；包含更多初始单位、四波增援、多场交战、单位消灭、溃退和占点。地图使用真实的
`fulda-huenfeld/0.2.0-m1`，但单位、装备、分数和事件是合成验收数据，不是历史 OOB。

## 启动

```bash
python3 server.py --scenario scenarios/fulda-demo --data-dir .runtime/pre-demo --port 8767 --open
```

或双击项目根目录的 `启动演示.command`。演示使用独立数据目录，不会覆盖日常战役。

## 演示流程

1. 选择蓝方 `第 11 骑兵侦察营`，执行“侦察”，获得许恩费尔德西侧接触。
2. 选择 `第 21 装甲营`，在地图上把目标设为许恩费尔德西侧，发起交战。
3. 在“多营交战”中选择该交战：主战 `B02`，支援 `B01`，炮兵 `B03`。
4. 提交后打开战报：华约 `第 99 警戒连（残部）` 被消灭（destroyed），`第 51 摩步营` 溃退到 Hünfeld 北侧；地图上显示橙色退却箭头。
5. 再次侦察刷新接触，把 `B02` 移入目标格，完成 Hünfeld 占领；地图上显示蓝色移动箭头。
6. 结束本方行动；规则 AI 运行华约，阶段推进，第一波增援到达。
7. 再结束本方行动，积分达到 30，第三波/第四波增援陆续到达。
8. 继续结束行动：积分约 45 时仍继续；达到 60 分阈值后进入结算大屏和历史回放。

演示中 AI 可能在 Hünfeld 主战之外，继续在侦察接触、Marbach/Michelsrombach 方向形成 2–4 场小规模交战；战报会显示更多参战单位及其战前/战后变化。

详细讲解稿见 `docs/演示剧本与讲解.md`。
'''


def main():
    space = SpatialMap.from_package(MAP_ROOT)
    scenario = build(space)
    package = write_package(scenario, space)
    print('wrote', package)
    print('units', len(scenario['units']), 'objectives', len(scenario['objectives']),
          'reinforcements', len(scenario['reinforcements']), 'events', len(EVENT_LIBRARY))


if __name__ == '__main__':
    main()
