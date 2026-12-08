"""M6 v2 scenario package.

The package contains a complete frozen M3 scenario plus readable sidecars for
rules, formations, reinforcements, events and sources. All unit values remain
explicitly synthetic software-acceptance data, not a historical OOB.
"""
import copy
import json
import math
from pathlib import Path

from campaign.fixtures import demo_scenario
from campaign.profile import profile
from campaign.state import validate_scenario
from campaign.units import EQUIPMENT_TEMPLATES

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT / 'scenarios' / 'fulda-prologue'
DEFAULT_V1 = ROOT / 'scenarios' / 'fulda-1989.json'

SIDE_NAMES = {'blue': '北约', 'red': '华约'}
M3_RULES = {'phases': ['morning', 'afternoon', 'evening'], 'phase_minutes': 240, 'ap_budget': 4,
            'hold_ap': 1, 'ap_charge_at': 'execution'}


def _nearest_cell(space, lon, lat, usable_only=True):
    candidates = [c for c in space.cells.values()
                  if (not usable_only or c['id'] not in space.river_cells)]
    if not candidates:
        raise ValueError('地图没有可用格')
    return min(candidates, key=lambda c: (c['center_wgs84'][0] - lon) ** 2 +
               (c['center_wgs84'][1] - lat) ** 2)


def _equipment(kind, factor=1.0):
    template = EQUIPMENT_TEMPLATES.get(kind, EQUIPMENT_TEMPLATES['infantry'])
    return {key: max(0, int(round(value * factor))) for key, value in template.items()}


def build_fulda_prologue(space, v1_path=DEFAULT_V1):
    """Build a deterministic M3 scenario on an installed M1 map.

    The deployment is derived from the v1 illustrative scenario only to keep
    the demo recognisable; it is not a historical reconstruction. Every unit
    is explicitly synthetic and the package records that provenance.
    """
    source = json.loads(Path(v1_path).read_text(encoding='utf-8'))
    if source.get('format') != 'fulda-scenario' or source.get('version') != 1:
        raise ValueError('需要 v1 fulda-scenario 作为部署来源')
    nodes = {n['id']: n for n in source['nodes']}
    cell_for_node = {}
    for node in source['nodes']:
        cell_for_node[node['id']] = _nearest_cell(space, node['lon'], node['lat'])['id']
    units, profiles, positions = [], {}, {}
    occupied = {'blue': set(), 'red': set()}
    for index, unit in enumerate(source['units']):
        node = nodes[unit['node']]
        candidates = sorted((c for c in space.cells.values() if c['id'] not in space.river_cells),
                            key=lambda c: (c['center_wgs84'][0] - node['lon']) ** 2 +
                                          (c['center_wgs84'][1] - node['lat']) ** 2)
        other = 'red' if unit['side'] == 'blue' else 'blue'
        cell_id = next((c['id'] for c in candidates if c['id'] not in occupied[other]), None)
        if cell_id is None:
            raise ValueError('地图没有足够的部署格')
        occupied[unit['side']].add(cell_id)
        equipment = _equipment(unit.get('kind', 'infantry'))
        contract = {
            'id': unit['id'], 'side': unit['side'], 'name': unit['name'],
            'formation_id': 'formation-' + unit['id'],
            'equipment': equipment, 'cell_id': cell_id, 'ap': M3_RULES['ap_budget'],
            'max_ap': M3_RULES['ap_budget'], 'fatigue': float(unit.get('fatigue', 5)),
            'organization': float(unit.get('organization', 90)),
            'ammo': int(min(100, unit.get('ammo', 80))), 'fuel': int(min(100, unit.get('fuel', 80))),
            'status': 'ready',
            'commander': {'id': 'commander-' + unit['id'],
                          'competence': float(unit.get('commander', {}).get('competence', .65))},
            'authority': 'preserve' if unit.get('autonomy', True) else 'mission',
            'reported_revision': 0,
        }
        units.append(contract)
        profiles[unit['id']] = {'mobility': 'tracked' if unit.get('kind') in ('armor', 'mech', 'recon') else 'foot',
                                'ammo_capacity': 100, 'fuel_capacity': 100}
        positions[unit['id']] = {'kind': 'offroad'}
    depots = {}
    for side in ('blue', 'red'):
        depots[side] = []
        for depot in [d for d in source.get('depots', []) if d['side'] == side][:2]:
            cid = cell_for_node[depot['node']]
            depots[side].append({'cell_id': cid, 'anchor': {'kind': 'offroad'}})
        if not depots[side]:
            # Use a friendly initial unit cell as a fallback depot.
            fallback = next(u['cell_id'] for u in units if u['side'] == side)
            depots[side].append({'cell_id': fallback, 'anchor': {'kind': 'offroad'}})
    objectives = []
    for index, objective in enumerate(source.get('objectives', [])[:10]):
        objectives.append({'id': 'obj-' + str(index + 1), 'cell_id': cell_for_node[objective['node']],
                           'points': int(objective['points'])})
    if not objectives:
        objectives = [{'id': 'obj-1', 'cell_id': units[0]['cell_id'], 'points': 1}]
    reinforcements = []
    occupied = {u['cell_id'] for u in units}
    free_cells = [c['id'] for c in space.cells.values() if c['id'] not in space.river_cells and c['id'] not in occupied]
    for side, phase, index in (('blue', 2, 1), ('red', 2, 1)):
        if not free_cells:
            break
        # Pick a rear-area cell near the side's depots; arrival still waits if occupied.
        depot_cell = depots[side][0]['cell_id']
        cell_id = min(free_cells, key=lambda cid: (space.cells[cid]['center_m'][0] - space.cells[depot_cell]['center_m'][0]) ** 2 +
                      (space.cells[cid]['center_m'][1] - space.cells[depot_cell]['center_m'][1]) ** 2)
        free_cells.remove(cell_id)
        uid = f'{side}-reinforcement-{index}'
        unit = {
            'id': uid, 'side': side, 'name': ('北约增援营' if side == 'blue' else '华约增援营'),
            'formation_id': 'formation-' + uid, 'equipment': _equipment('mech'),
            'cell_id': cell_id, 'ap': M3_RULES['ap_budget'], 'max_ap': M3_RULES['ap_budget'],
            'fatigue': 0.0, 'organization': 95.0, 'ammo': 100, 'fuel': 100, 'status': 'ready',
            'commander': {'id': 'commander-' + uid, 'competence': 0.65},
            'authority': 'preserve', 'reported_revision': 0,
        }
        unit_profile = {'mobility': 'tracked', 'ammo_capacity': 100, 'fuel_capacity': 100}
        reinforcements.append({'phase': phase, 'unit': unit, 'profile': unit_profile, 'anchor': {'kind': 'offroad'}})
    scenario = {
        'format': 'fulda-m3-scenario', 'version': 1, 'id': 'fulda-prologue-synthetic',
        'title': source.get('title', '富尔达序章') + ' · 合成部署',
        'synthetic': True, 'map_id': space.manifest['map_id'], 'map_version': space.manifest['map_version'],
        'seed': 1989, 'rules': copy.deepcopy(M3_RULES),
        'profile': profile({'score_to_win': 12, 'max_phases': 12}),
        'units': units, 'unit_profiles': profiles, 'positions': positions,
        'depots': depots, 'objectives': objectives, 'reinforcements': reinforcements,
    }
    return validate_scenario(scenario, space)


def package_sidecars(scenario, v1_path=DEFAULT_V1):
    source = json.loads(Path(v1_path).read_text(encoding='utf-8')) if Path(v1_path).exists() else {}
    formations = {}
    for unit in scenario['units']:
        formations.setdefault(unit['formation_id'], {
            'id': unit['formation_id'], 'name': unit['name'], 'side': unit['side'],
            'equipment_template': unit['equipment'],
        })
    events = [
        {'id': 'prologue-weather', 'kind': 'm3_weather_permille', 'title': '夏季雷暴锋面',
         'description': '全战区短时强对流，机动成本上升。', 'duration': 1, 'severity': 1200,
         'visibility': 'public'},
        {'id': 'prologue-comms', 'kind': 'm3_communications_permille', 'title': '定向电子干扰',
         'description': '通信协调效率下降，命令与回报延迟。', 'duration': 1, 'severity': 1200,
         'visibility': 'side'},
        {'id': 'prologue-road', 'kind': 'm3_road_permille', 'title': '桥梁检修与道路拥堵',
         'description': '道路节点限行，轮式与履带车辆道路机动成本上升。', 'duration': 1, 'severity': 1150,
         'visibility': 'public'},
    ]
    return {
        'rules.json': {'rules': scenario['rules'], 'profile': scenario['profile']},
        'formations.json': {'formations': formations},
        'reinforcements.json': {'reinforcements': scenario['reinforcements']},
        'events.json': {'events': events},
        'sources.json': {'scenario': scenario['id'], 'synthetic': True,
                         'note': '部署从 v1 示意剧本映射到 M1 真实地理格；不是历史 OOB 或 WARNO 参数。',
                         'inherited_sources': source.get('sources', []),
                         'map': {'map_id': scenario['map_id'], 'map_version': scenario['map_version']}},
    }


def write_package(root, scenario, v1_path=DEFAULT_V1):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / 'scenario.json').write_text(json.dumps(scenario, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for name, value in package_sidecars(scenario, v1_path).items():
        (root / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return root


def load_sidecars(root):
    root = Path(root)
    data = {}
    for name in ('rules.json', 'formations.json', 'reinforcements.json', 'events.json', 'sources.json'):
        path = root / name
        if path.exists():
            data[name] = json.loads(path.read_text(encoding='utf-8'))
    return data


def load_package(root, space):
    root = Path(root)
    scenario = json.loads((root / 'scenario.json').read_text(encoding='utf-8'))
    return validate_scenario(scenario, space)


def load_bundle(root, space):
    root = Path(root)
    return load_package(root, space), load_sidecars(root)
