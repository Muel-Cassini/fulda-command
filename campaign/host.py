"""Production v2 host: M3 transactional campaign rules on the installed M1 map.

The store is the authority. HTTP handlers only translate session policy into
actors and return filtered observations/views; they never mutate World copies.
"""
import base64
import copy
import hashlib
import io
import json
import random
from pathlib import Path
import zipfile

from contracts import ContractError, canonical, validate
from contracts.maps import MapRegistry, MapUnavailable, MapVersionMismatch
from contracts.service import APIError
from .fixtures import geographic_scenario
from .space import SpatialMap
from .store import M3CampaignStore
from scenario.package import load_bundle, PACKAGE_ROOT
from .state import validate_scenario
from command import CommandService

DEFAULT_MAP_ID = 'fulda-huenfeld'

_EVENT_ALIASES = {
    'm3_weather_permille': 'weather', 'weather': 'weather',
    'm3_communications_permille': 'comms', 'communications': 'comms', 'comms': 'comms',
    'm3_road_permille': 'road', 'road': 'road',
    'bridge': 'bridge',
}


def canonical_event_kind(value):
    kind = _EVENT_ALIASES.get(str(value or '').lower())
    if not kind:
        raise ValueError('事件类型必须是 weather/comms/road/bridge（或 m3_* 旧名）')
    return kind


def normalize_events(events):
    result = []
    for item in events or []:
        if not isinstance(item, dict):
            continue
        clean = copy.deepcopy(item)
        clean['kind'] = canonical_event_kind(item.get('kind'))
        result.append(clean)
    return result


class M3Host:
    def __init__(self, project_root, db_path, map_id=DEFAULT_MAP_ID, map_version=None, scenario_path=None, space=None, scenario=None):
        self.project_root = Path(project_root)
        self.event_library_path = Path(db_path).parent / 'events.json'
        self.maps = MapRegistry(self.project_root)
        self.map_id = map_id
        if space is not None:
            self.space = space
            self.map_id = space.manifest['map_id']
            self.map_version = space.manifest['map_version']
            self.map_root = None
            self.package_root = None
            self.scenario = scenario or geographic_scenario(space)
            self._package_scenario_digest = None
            loaded = self._read_event_file()
            self.event_library = loaded if loaded is not None else []
            self.store = M3CampaignStore(Path(db_path), self.space, self.scenario)
            self.commands = CommandService(self)
            return
        if map_version is None:
            entry = next((item for item in self.maps.catalog() if item['map_id'] == map_id), None)
            if entry is None:
                raise MapUnavailable('没有已安装的 v0.2 地图')
            map_version = entry['map_version']
        self.map_version = map_version
        map_root, manifest, grid = self.maps.package(self.map_id, self.map_version)
        self.map_root = Path(map_root)
        self.space = SpatialMap.from_package(self.map_root)
        if scenario_path is None:
            scenario_path = PACKAGE_ROOT / 'scenario.json'
        package_root = Path(scenario_path).parent if scenario_path and Path(scenario_path).exists() else None
        self.package_root = package_root
        if package_root:
            self.scenario, sidecars = load_bundle(package_root, self.space)
            package_events = normalize_events(sidecars.get('events.json', {}).get('events', []))
            self._package_scenario_digest = hashlib.sha256(canonical(self.scenario).encode()).hexdigest()
        else:
            self.scenario = geographic_scenario(self.space)
            self._package_scenario_digest = None
            package_events = []
        loaded_events = self._read_event_file()
        self.event_library = loaded_events if loaded_events is not None else package_events
        self.store = M3CampaignStore(Path(db_path), self.space, self.scenario)
        self.commands = CommandService(self)

    # -- state / views -------------------------------------------------
    @property
    def revision(self):
        return self.store.read()['world']['revision']

    def state(self, side, frame=None):
        return self.store.observation(side, frame)

    def preview(self, actor, action):
        return self.store.preview(actor, action)

    def submit(self, actor, action):
        return self.store.submit(actor, action)

    def battle_list(self, side):
        return self.store.battle_list(side)

    def battle_list_global(self):
        return self.store.battle_list_global()

    def _read_event_file(self):
        if not self.event_library_path.exists():
            return None
        try:
            return normalize_events(json.loads(self.event_library_path.read_text(encoding='utf-8')).get('events', []))
        except Exception:
            return []

    def settings(self):
        state = self.store.read()
        return {'settings': dict(state['campaign'].get('settings', {})), 'seed': state['scenario']['seed'],
                'revision': state['world']['revision'], 'event_library': self.event_library,
                'pending_adjudication': copy.deepcopy(state['campaign'].get('adjudication'))}

    def reset(self, expected_revision):
        return self.store.reset(expected_revision)

    def update_settings(self, expected_revision, payload):
        return self.store.update_settings(expected_revision, payload)

    def portable_package(self):
        if not self.package_root or not self.map_root:
            raise APIError('map_unavailable', '便携包需要安装的 M1 地图与 M6 剧本包', 404)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('scenario/scenario.json', json.dumps(self.scenario, ensure_ascii=False, indent=2) + '\n')
            archive.writestr('scenario/rules.json', json.dumps({'rules': self.scenario['rules'], 'profile': self.scenario['profile']}, ensure_ascii=False, indent=2) + '\n')
            archive.writestr('scenario/reinforcements.json', json.dumps({'reinforcements': self.scenario['reinforcements']}, ensure_ascii=False, indent=2) + '\n')
            archive.writestr('scenario/events.json', json.dumps({'events': self.event_library}, ensure_ascii=False, indent=2) + '\n')
            formations = {}
            for unit in self.scenario['units']:
                formations.setdefault(unit['formation_id'], {'id': unit['formation_id'], 'name': unit['name'],
                                                              'side': unit['side'], 'equipment_template': unit['equipment']})
            archive.writestr('scenario/formations.json', json.dumps({'formations': formations}, ensure_ascii=False, indent=2) + '\n')
            sources = {'scenario': self.scenario['id'], 'synthetic': self.scenario.get('synthetic', True),
                       'map': {'map_id': self.scenario['map_id'], 'map_version': self.scenario['map_version']},
                       'scenario_title': self.scenario.get('title'),
                       'note': 'portable package generated from the currently installed scenario/map metadata'}
            digest = hashlib.sha256(canonical(self.scenario).encode()).hexdigest()
            inherited = []
            source_mode = 'regenerated'
            if self.package_root and self._package_scenario_digest == digest:
                source_path = self.package_root / 'sources.json'
                if source_path.exists():
                    try:
                        source_data = json.loads(source_path.read_text(encoding='utf-8'))
                        inherited = source_data.get('inherited_sources', source_data.get('sources', []))
                        source_mode = 'package'
                    except Exception:
                        inherited = []
            sources['source_mode'] = source_mode
            sources['inherited_sources'] = inherited
            if source_mode == 'regenerated':
                sources['note'] += '; 当前场景内容已偏离原 sidecar，旧来源未被继承'
            archive.writestr('scenario/sources.json', json.dumps(sources, ensure_ascii=False, indent=2) + '\n')
            manifest_path = self.map_root / 'manifest.json'
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            archive.write(manifest_path, 'map/manifest.json')
            for name, digest in manifest.get('files', {}).items():
                path = self.map_root / name
                if path.exists():
                    archive.write(path, 'map/' + name)
            archive.writestr('README.txt', 'FULDA COMMAND v0.2 portable package\n'
                             'map=' + self.map_id + '/' + self.map_version + '\n'
                             'scenario=' + str(self.scenario.get('id')) + '\n'
                             'synthetic deployment: not a historical OOB\n')
        return buffer.getvalue()

    @staticmethod
    def _safe_zip_name(name):
        if not name or name.startswith('/') or '\\' in name or '\x00' in name:
            raise ContractError('package path: unsafe entry')
        if any(part in ('', '.', '..') for part in name.split('/')):
            raise ContractError('package path: traversal is forbidden')

    def import_portable_package(self, expected_revision, raw):
        if not isinstance(raw, (bytes, bytearray)) or not raw:
            raise APIError('invalid_package', '便携包内容为空', 400)
        try:
            archive = zipfile.ZipFile(io.BytesIO(bytes(raw)))
        except zipfile.BadZipFile as exc:
            raise APIError('invalid_package', '便携包不是有效 ZIP', 400) from exc
        with archive:
            infos = archive.infolist()
            if len(infos) > 5000:
                raise ContractError('package: too many entries')
            if sum(info.file_size for info in infos) > 220_000_000:
                raise ContractError('package: uncompressed size limit exceeded')
            names = set()
            for info in infos:
                self._safe_zip_name(info.filename)
                names.add(info.filename)
            for required in ('map/manifest.json', 'scenario/scenario.json'):
                if required not in names:
                    raise ContractError('package: missing ' + required)
            manifest = json.loads(archive.read('map/manifest.json'))
            validate('MapManifest', manifest)
            if manifest['map_id'] != self.map_id or manifest['map_version'] != self.map_version:
                raise APIError('map_unavailable', '便携包地图与当前安装地图不一致', 422)
            installed_files = (self.space.manifest or {}).get('files', {})
            for name, digest in manifest['files'].items():
                member = 'map/' + name
                if member not in names:
                    raise ContractError('map/' + name + ': missing from package')
                payload = archive.read(member)
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise ContractError('map/' + name + ': checksum mismatch')
                if installed_files.get(name) != digest:
                    raise ContractError('map/' + name + ': package map does not match the installed map')
            scenario = json.loads(archive.read('scenario/scenario.json'))
            scenario = validate_scenario(scenario, self.space)
            if 'scenario/rules.json' in names:
                sidecar = json.loads(archive.read('scenario/rules.json'))
                if sidecar.get('rules') not in (None, scenario['rules']):
                    raise ContractError('scenario/rules.json: rules differ from scenario.json')
            events = []
            if 'scenario/events.json' in names:
                sidecar = json.loads(archive.read('scenario/events.json'))
                events = self._clean_event_library(sidecar.get('events', []))
            result = self.store.install_scenario(expected_revision, scenario)
            self._reload_metadata()
            if events:
                self._write_event_library(events)
            return {**result, 'package': {'scenario_id': scenario['id'], 'map_id': manifest['map_id'],
                                          'map_version': manifest['map_version'], 'events': len(events),
                                          'files': len(manifest['files'])}}

    def _clean_event(self, item, index):
        if not isinstance(item, dict):
            raise ContractError(f'events[{index}]: event must be an object')
        try:
            kind = canonical_event_kind(item.get('kind'))
        except ValueError as exc:
            raise ContractError(f'events[{index}].kind: {exc}') from exc
        title = str(item.get('title', ''))[:200]
        if not title:
            raise ContractError(f'events[{index}].title: event title required')
        duration = int(item.get('duration', 1)); severity = int(item.get('severity', 1200))
        chance = float(item.get('chance', 1.0)); cooldown = int(item.get('cooldown', 0))
        if not 1 <= duration <= 12 or not 100 <= severity <= 2000 or not 0 <= chance <= 1 or not 0 <= cooldown <= 99:
            raise ContractError(f'events[{index}]: duration/severity/chance/cooldown out of range')
        scope = []
        for cid in item.get('scope') or []:
            cid = str(cid)
            if cid not in self.space.cells:
                raise ContractError(f'events[{index}].scope: unknown cell {cid}')
            if cid not in self.space.road_cells:
                raise ContractError(f'events[{index}].scope: {cid} is not a real road cell')
            scope.append(cid)
        if scope and kind not in ('road', 'bridge'):
            raise ContractError(f'events[{index}].scope: only road/bridge events accept a local scope')
        return {'id': str(item.get('id') or 'event-' + str(index + 1))[:80],
                'kind': kind, 'title': title,
                'description': str(item.get('description', ''))[:600],
                'duration': duration, 'severity': severity,
                'visibility': item.get('visibility', 'public') if item.get('visibility') in ('public', 'side') else 'public',
                'condition': copy.deepcopy(item.get('condition') or {}), 'chance': chance,
                'cooldown': cooldown, 'scope': scope}

    def _clean_event_library(self, events):
        if not isinstance(events, list):
            raise ContractError('events: array required')
        clean = [self._clean_event(item, index) for index, item in enumerate(events[:200])]
        ids = [event['id'] for event in clean]
        if len(ids) != len(set(ids)):
            raise ContractError('events: duplicate event IDs')
        return clean

    def _write_event_library(self, clean):
        self.event_library_path.parent.mkdir(parents=True, exist_ok=True)
        self.event_library_path.write_text(json.dumps({'events': clean}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        self.event_library = copy.deepcopy(clean)

    def update_event_library(self, payload):
        if not isinstance(payload, dict) or set(payload) != {'events'} or not isinstance(payload['events'], list):
            raise APIError('invalid_request', '事件库必须是 events 数组', 400)
        if not self.package_root:
            raise APIError('integration_pending', '当前剧本没有可写 sidecar 包', 501)
        clean = self._clean_event_library(payload['events'])
        self._write_event_library(clean)
        return {'ok': True, 'events': copy.deepcopy(clean)}

    def propose_event(self, side=None, prompt=''):
        """Rules-AI event proposal. It is never applied implicitly."""
        state = self.store.read(); world = state['world']
        phase = world['clock']['phase_index']; side = side or 'blue'
        prompt = str(prompt or '').lower()
        candidates = []
        for template in self.event_library:
            condition = template.get('condition') or {}
            if condition.get('min_phase') is not None and phase < int(condition['min_phase']):
                continue
            if condition.get('max_phase') is not None and phase > int(condition['max_phase']):
                continue
            if condition.get('side') and condition['side'] not in (side, 'both'):
                continue
            if prompt and prompt not in (template.get('title', '') + ' ' + template.get('description', '') + ' ' + template.get('kind', '')).lower():
                continue
            candidates.append(template)
        rng = random.Random(state['scenario']['seed'] * 313 + world['revision'] * 23 + (1 if side == 'red' else 0))
        if candidates:
            template = candidates[int(rng.random() * len(candidates)) % len(candidates)]
            data = {key: template[key] for key in ('title', 'description', 'duration', 'severity', 'visibility', 'scope') if key in template}
            data['kind'] = canonical_event_kind(template.get('kind'))
            rationale = '规则导演依据当前阶段与事件条件提议；需要玩家确认后才会注入。'
        else:
            data = {'kind': 'weather', 'title': '战场天气变化', 'description': '规则导演在事件库无匹配项时提议的通用天气影响。',
                    'duration': 1, 'severity': 1100, 'visibility': 'public', 'scope': []}
            rationale = '当前事件库没有满足阶段/关键词条件的条目，退回通用天气提议。'
        clean = self._clean_event(data, 0)
        return {'proposal': clean, 'rationale': rationale, 'revision': world['revision'], 'source': 'rules_ai'}

    def adjudicate(self, payload):
        if not isinstance(payload, dict) or set(payload) - {'modifier','reason','case','side'}:
            raise APIError('invalid_request', '裁决字段无效', 400)
        modifier = float(payload.get('modifier', 0.0))
        if not -0.1 <= modifier <= 0.1:
            raise APIError('invalid_request', '混合裁决只允许 -10%..10% 的下一场战斗损失修正', 400)
        reason = str(payload.get('reason', ''))[:800]
        if not reason:
            raise APIError('invalid_request', '裁决必须记录依据', 400)
        side = payload.get('side', 'blue')
        if side not in ('blue', 'red'):
            raise APIError('invalid_request', '裁决目标阵营无效', 400)
        record = {'side': side, 'modifier': modifier, 'reason': reason, 'case': str(payload.get('case', ''))[:800]}
        result = self.store.set_adjudication(self.revision, record)
        return {**result, 'adjudication': record}

    def maybe_event(self, side=None):
        if not self.event_library:
            return None
        state = self.store.read(); settings = state['campaign'].get('settings', {})
        rate = float(settings.get('event_rate', 0.0))
        if rate <= 0:
            return None
        rng = random.Random(state['scenario']['seed'] * 131 + state['world']['revision'] * 17)
        if rng.random() > rate:
            return None
        phase = state['world']['clock']['phase_index']
        candidates = []
        for template in self.event_library:
            if float(template.get('chance', 1.0)) <= 0:
                continue
            condition = template.get('condition') or {}
            if condition.get('min_phase') is not None and phase < int(condition['min_phase']):
                continue
            if condition.get('max_phase') is not None and phase > int(condition['max_phase']):
                continue
            if condition.get('side') and condition['side'] not in (side, 'both'):
                continue
            cooldown = int(template.get('cooldown', 0) or 0)
            if cooldown:
                last = [e for e in state['world']['events'] if e.get('summary') == template.get('title')]
                if last and phase - last[-1]['clock']['phase_index'] < cooldown:
                    continue
            candidates.append(template)
        if not candidates:
            return None
        template = candidates[int(rng.random() * len(candidates)) % len(candidates)]
        if rng.random() > float(template.get('chance', 1.0)):
            return None
        kind = canonical_event_kind(template.get('kind'))
        if kind == 'bridge':
            kind = 'road'
        data = {key: template[key] for key in ('title', 'description', 'duration', 'severity', 'visibility', 'scope') if key in template}
        data['kind'] = kind
        return self.store.add_event(data, side or 'blue')

    def battle_view(self, side, battle_id):
        return self.store.battle_view(side, battle_id)

    def battle_eligible(self, side, battle_id):
        state = self.store.read(); battle = next((b for b in state['world']['battles'] if b['id'] == battle_id), None)
        if not battle:
            raise APIError('battle_unavailable', '当前没有该交战', 404)
        own = {u['id'] for u in state['world']['reports'][side]}
        if not own.intersection(battle['forces'][side] + battle['support'][side] + (battle.get('artillery') or {}).get(side, [])):
            raise APIError('battle_unavailable', '当前报告中没有该交战', 404)
        return self.store.rules.battles.eligible(state['world'], side, battle, state['campaign'])

    def route_view(self, actor, action):
        return self.store.route_view(actor, action)

    def movement_views(self, side, event_ids=None, frame=None):
        return self.store.movement_views(side, event_ids, frame)

    def narrative(self):
        """Read the optional local presentation script sidecar."""
        if not self.package_root:
            return None
        path = self.package_root / 'narrative.json'
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return None

    def scenario_payload(self):
        return copy.deepcopy(self.store.read()['scenario'])

    def save_payload(self):
        return copy.deepcopy(self.store.read())

    def install_scenario(self, expected_revision, payload):
        if not isinstance(payload, dict) or payload.get('format') != 'fulda-m3-scenario' or payload.get('version') != 1:
            raise APIError('version_mismatch', 'v2 入口需要 fulda-m3-scenario v1', 422)
        if not isinstance(payload, dict) or payload.get('map_id') != self.map_id or payload.get('map_version') != self.map_version:
            raise APIError('map_unavailable', '剧本引用的地图与当前安装版本不一致', 422)
        try:
            result = self.store.install_scenario(expected_revision, payload)
            self._reload_metadata()
            return result
        except APIError:
            raise
        except ValueError as exc:
            raise APIError('invalid_scenario', str(exc), 400) from exc

    def _reload_metadata(self):
        state = self.store.read()
        self.scenario = copy.deepcopy(state['scenario'])
        loaded_events = self._read_event_file()
        self.event_library = loaded_events if loaded_events is not None else []
        if loaded_events is None and self.package_root:
            try:
                package_scenario = json.loads((self.package_root / 'scenario.json').read_text(encoding='utf-8'))
                if package_scenario.get('id') == self.scenario.get('id'):
                    self.event_library = normalize_events(load_bundle(self.package_root, self.space)[1].get('events.json', {}).get('events', []))
            except Exception:
                self.event_library = []

    def install_save(self, expected_revision, payload):
        try:
            if not isinstance(payload, dict) or payload.get('format') != 'fulda-m3-save' or payload.get('version') != 1:
                raise APIError('version_mismatch', 'v2 入口需要 fulda-m3-save v1', 422)
            scenario = payload.get('scenario') if isinstance(payload, dict) else None
            if not isinstance(scenario, dict) or scenario.get('map_id') != self.map_id or scenario.get('map_version') != self.map_version:
                raise APIError('map_unavailable', '存档引用的地图与当前安装版本不一致', 422)
            result = self.store.install_package(expected_revision, payload)
            self._reload_metadata()
            return result
        except APIError:
            raise
        except ValueError as exc:
            raise APIError('invalid_save', str(exc), 400) from exc

    def history(self, side):
        state = self.store.read()
        world = state['world']
        frames = []
        for index, frame in enumerate(world['history']):
            obs = self.store.observation('global', index) if side == 'global' else frame[side]
            control = {'blue': 0, 'red': 0, 'neutral': 0, 'unknown': 0}
            for value in obs['control'].values():
                control[value] = control.get(value, 0) + 1
            units = obs['units']
            frames.append({
                'index': index, 'revision': frame['revision'],
                'day': obs['clock']['day'], 'phase_index': obs['clock']['phase_index'],
                'active_side': obs['clock']['active_side'],
                'control': control,
                'ap': sum(u['ap'] for u in units),
                'units': len(units), 'ready': sum(1 for u in units if u['status'] == 'ready'),
                'disordered': sum(1 for u in units if u['status'] == 'disordered'),
                'retreating': sum(1 for u in units if u['status'] == 'retreating'),
                'destroyed': sum(1 for u in units if u['status'] == 'destroyed'),
                'events': len(obs['events']), 'deviations': len(obs['deviations']),
            })
        return {'side': side, 'revision': world['revision'], 'scores': copy.deepcopy(world['scores']),
                'victory': copy.deepcopy(state['campaign']['victory']), 'frames': frames}

    def validate_scenario_payload(self, payload):
        if not isinstance(payload, dict):
            raise ContractError('Scenario: object required')
        known = {'format','version','id','title','synthetic','seed','map_id','map_version','rules','profile','units','positions','unit_profiles','depots','objectives','reinforcements','tactical_nodes','tactical_roads'}
        extra = sorted(set(payload) - known)
        if extra:
            raise ContractError('Scenario.' + extra[0] + ': unknown field')
        for index, unit in enumerate(payload.get('units', [])):
            if isinstance(unit, dict) and unit.get('cell_id') not in self.space.cells:
                raise ContractError(f'Scenario.units[{index}].cell_id: unknown cell')
        candidate = validate_scenario(payload, self.space)
        return {'ok': True, 'scenario': candidate,
                'stats': {'units': len(candidate['units']), 'objectives': len(candidate['objectives']),
                          'map_id': candidate['map_id'], 'map_version': candidate['map_version'],
                          'reinforcements': len(candidate['reinforcements'])}}

    def map_manifest(self):
        return {'map_id': self.map_id, 'map_version': self.map_version,
                'manifest': copy.deepcopy(self.space.manifest),
                'asset_base': '/map-assets/' + self.map_id + '/' + self.map_version + '/'}
