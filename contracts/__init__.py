"""Versioned M0 contracts. Standard-library validation of schemas.json's subset."""
import copy
import hashlib
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
CONTRACT_VERSION = '0.2.0-m0.1'
SCHEMAS = json.loads((ROOT / 'schemas.json').read_text(encoding='utf-8'))


class ContractError(ValueError):
    pass


def _check(value, schema, path):
    if '$ref' in schema:
        return _check(value, SCHEMAS['$defs'][schema['$ref'].split('/')[-1]], path)
    kind = schema.get('type')
    valid = {'object': lambda: isinstance(value, dict),
             'array': lambda: isinstance(value, list),
             'string': lambda: isinstance(value, str),
             'integer': lambda: type(value) is int,
             'number': lambda: type(value) is int or (type(value) is float and math.isfinite(value)),
             'boolean': lambda: type(value) is bool}
    if kind and not valid[kind]():
        raise ContractError(path + ': expected ' + kind)
    if 'const' in schema and value != schema['const']:
        raise ContractError(path + ': unsupported constant/version')
    if 'enum' in schema and value not in schema['enum']:
        raise ContractError(path + ': unsupported value')
    if kind == 'object':
        props = schema.get('properties', {})
        if set(schema.get('required', [])) - set(value):
            raise ContractError(path + ': missing required fields')
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractError(path + ': keys must be strings')
            if key in props:
                _check(item, props[key], path + '.' + key)
            elif schema.get('additionalProperties') is False:
                raise ContractError(path + ': unknown field ' + key)
            elif isinstance(schema.get('additionalProperties'), dict):
                _check(item, schema['additionalProperties'], path + '.' + key)
    elif kind == 'array':
        if not schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', 100000):
            raise ContractError(path + ': invalid array length')
        if schema.get('uniqueItems') and len({canonical(x) for x in value}) != len(value):
            raise ContractError(path + ': duplicate items')
        for i, item in enumerate(value):
            _check(item, schema.get('items', {}), path + '[' + str(i) + ']')
    elif kind == 'string':
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', 100000):
            raise ContractError(path + ': invalid string length')
        if 'pattern' in schema and re.search(schema['pattern'], value) is None:
            raise ContractError(path + ': invalid string format')
    elif kind in ('integer', 'number'):
        if not schema.get('minimum', -math.inf) <= value <= schema.get('maximum', math.inf):
            raise ContractError(path + ': number outside bounds')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def validate(name, value):
    _check(value, SCHEMAS['$defs'][name], name)
    return value


def fixture(name):
    return json.loads((ROOT / 'fixtures' / (name + '.json')).read_text(encoding='utf-8'))


def validate_world(world, manifest, grid):
    validate('World', world)
    cells = {c['id'] for c in grid['cells']}
    for key in ('map_id', 'map_version'):
        if world[key] != manifest[key]:
            raise ContractError('World: installed map version mismatch')
    units = {u['id']: u for u in world['units']}
    if len(units) != len(world['units']):
        raise ContractError('World: duplicate unit IDs')
    for unit in world['units']:
        if unit['cell_id'] not in cells or unit['ap'] > unit['max_ap']:
            raise ContractError('World: invalid cell or AP budget')
    if set(world['control']) != cells:
        raise ContractError('World: control coverage mismatch')
    for side in ('blue', 'red'):
        for report in world['reports'][side]:
            if report['id'] not in units or units[report['id']]['side'] != side or report['side'] != side:
                raise ContractError('World: report identity mismatch')
            if report['cell_id'] not in cells or report['ap'] > report['max_ap']:
                raise ContractError('World: invalid reported state')
        ids = [u['id'] for u in world['reports'][side]]
        if len(ids) != len(set(ids)):
            raise ContractError('World: duplicate reports')
        if not set(world['known_control'][side]) <= cells:
            raise ContractError('World: invalid known control')
        if any(u['reported_revision'] > world['revision'] for u in world['reports'][side]):
            raise ContractError('World: future report')
    for battle in world['battles']:
        if battle['cell_id'] not in cells:
            raise ContractError('World: invalid battle cell')
        for side in ('blue', 'red'):
            assigned = battle['forces'][side] + battle['support'][side]
            if 'artillery' in battle:
                assigned = assigned + battle['artillery'][side]
            if len(assigned) != len(set(assigned)) or any(uid not in units or units[uid]['side'] != side for uid in assigned):
                raise ContractError('World: invalid battle force/artillery assignment')
    last = -1
    for frame in world['history']:
        if not last < frame['revision'] <= world['revision']:
            raise ContractError('World: invalid replay revisions')
        last = frame['revision']
        for side in ('blue', 'red'):
            obs = frame[side]
            if obs['observer_side'] != side or obs['revision'] != last:
                raise ContractError('World: replay observer/revision mismatch')
            if obs['map_id'] != world['map_id'] or obs['map_version'] != world['map_version']:
                raise ContractError('World: replay map mismatch')
            if obs['rules'] != world['rules']:
                raise ContractError('World: replay rules mismatch')
            validate_observation(obs)
            if any(u['cell_id'] not in cells or u['id'] not in units or units[u['id']]['side'] != side for u in obs['units']):
                raise ContractError('World: invalid replay unit')
        if 'global' in frame:
            glob = frame['global']
            if glob['observer_side'] != 'global' or glob['revision'] != last:
                raise ContractError('World: global replay observer/revision mismatch')
            validate_observation(glob)
            if set(glob['control']) != cells:
                raise ContractError('World: global replay must carry true control')
            if len({ev['id'] for ev in glob['events']}) != len(glob['events']):
                raise ContractError('World: duplicate global replay event')
            if any(u['cell_id'] not in cells or u['id'] not in units for u in glob['units']):
                raise ContractError('World: invalid global replay unit')
    commands = world['commands']
    if len({c['command_id'] for c in commands}) != len(commands):
        raise ContractError('World: duplicate command IDs')
    for command in commands:
        if command['result']['revision'] > world['revision']:
            raise ContractError('World: future command receipt')
        if command['result']['command_id'] != command['command_id']:
            raise ContractError('World: receipt identity mismatch')
        if any(ev['visibility'] not in ('public', command['side']) for ev in command['result']['events']):
            raise ContractError('World: private event in command receipt')
    if not world['history'] or world['history'][-1]['revision'] != world['revision']:
        raise ContractError('World: current replay frame missing')
    return world


def validate_observation(obs):
    validate('Observation', obs)
    side = obs['observer_side']
    if side not in ('blue', 'red', 'global'):
        raise ContractError('Observation: invalid observer side')
    if side != 'global' and any(u['side'] != side for u in obs['units']):
        raise ContractError('Observation: enemy unit state forbidden')
    if side != 'global' and any(ev['visibility'] not in ('public', side) for ev in obs['events']):
        raise ContractError('Observation: private enemy event forbidden')
    if len({ev['id'] for ev in obs['events']}) != len(obs['events']):
        raise ContractError('Observation: duplicate event ID')
    if len({d['id'] for d in obs['deviations']}) != len(obs['deviations']):
        raise ContractError('Observation: duplicate deviation ID')
    for contact in obs['contacts']:
        lon, lat = contact['position']
        if not -180 <= lon <= 180 or not -90 <= lat <= 90 or contact['reported_revision'] > obs['revision']:
            raise ContractError('Observation: invalid contact coordinates/report')
    if any(u['reported_revision'] > obs['revision'] or u['ap'] > u['max_ap'] for u in obs['units']):
        raise ContractError('Observation: invalid reported unit')
    if any(ev['release_revision'] > obs['revision'] for ev in obs['events']):
        raise ContractError('Observation: undelivered event forbidden')
    if any(d['report_revision'] > obs['revision'] for d in obs['deviations']):
        raise ContractError('Observation: undelivered deviation forbidden')
    return obs


def safe_asset(root, name):
    """No archive extraction or executable import; only manifest-listed files."""
    if not name or '\\' in name or any(p in ('', '.', '..') for p in name.split('/')):
        raise ContractError('Map: invalid resource path')
    root = Path(root).resolve()
    path = (root / name).resolve()
    if root not in path.parents or not path.is_file():
        raise ContractError('Map: missing resource')
    return path


def load_map(root):
    root = Path(root)
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    validate('MapManifest', manifest)
    west,south,east,north = manifest['bounds']
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ContractError('Map: invalid WGS84 bounds')
    for name, digest in manifest['files'].items():
        if hashlib.sha256(safe_asset(root, name).read_bytes()).hexdigest() != digest:
            raise ContractError('Map: checksum mismatch')
    if manifest['grid_path'] not in manifest['files']:
        raise ContractError('Map: grid missing from manifest')
    grid = json.loads(safe_asset(root, manifest['grid_path']).read_text(encoding='utf-8'))
    validate('Grid', grid)
    cells = {c['id'] for c in grid['cells']}
    if len(cells) != len(grid['cells']):
        raise ContractError('Map: duplicate cells')
    for cell in grid['cells']:
        if not set(cell['neighbors']) <= cells:
            raise ContractError('Map: invalid neighbor reference')
        lon,lat=cell['center_wgs84']
        if not west <= lon <= east or not south <= lat <= north:
            raise ContractError('Map: cell outside declared bounds')
    return copy.deepcopy(manifest), grid
