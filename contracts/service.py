"""Transactional v2 authority, independent of the v1 database and engine."""
import copy
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3

from campaign import FixtureRules, IntegrationPending, ObservationService
from contracts import (CONTRACT_VERSION, ContractError, ROOT, canonical, fixture,
                       validate, validate_world)
from contracts.maps import MapRegistry, MapUnavailable, MapVersionMismatch


class APIError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.status = code, status


def check_revision(world, expected):
    if type(expected) is not int or expected != world['revision']:
        raise APIError('revision_conflict', '局面已变化，请刷新后重新提交', 409)


def actor_for(session):
    """Session policies are server-owned; request Action cannot contain actor fields."""
    return validate('Actor', {'side': session['side'], 'mode': session['mode'], 'role': 'player'})


def authorize(actor):
    validate('Actor', actor)
    if actor['role'] == 'player' and actor['mode'] not in ('manual', 'advisor'):
        raise APIError('mode_forbidden', '当前模式不接受玩家直接行动', 403)


# Fixture/contract host only. Production v2 uses campaign.host.M3Host.
class CampaignStore:
    def __init__(self, path, project_root=None, rules=None, observations=None, maps=None):
        self.path = Path(path)
        self.project_root = Path(project_root or ROOT.parent)
        self.maps = maps if maps is not None else MapRegistry(self.project_root)
        self.rules = rules if rules is not None else FixtureRules()
        self.observations = observations if observations is not None else ObservationService()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS campaign_v2 (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
            if db.execute('SELECT 1 FROM campaign_v2 WHERE id=1').fetchone() is None:
                scenario = self.validate_scenario(fixture('scenario'))
                self.write(db, scenario, self.new_world(scenario, 0))

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=2, isolation_level=None)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def map_package(self, map_id, map_version):
        try:
            return self.maps.package(map_id, map_version)
        except MapVersionMismatch as exc:
            raise APIError('map_version_mismatch', str(exc), 422) from exc
        except MapUnavailable as exc:
            raise APIError('map_unavailable', str(exc), 422) from exc

    def validate_scenario(self, scenario):
        validate('Scenario', scenario)
        _, manifest, grid = self.map_package(scenario['map_id'], scenario['map_version'])
        ids = [u['id'] for u in scenario['units']]
        cells = {c['id'] for c in grid['cells']}
        if len(ids) != len(set(ids)) or {u['side'] for u in scenario['units']} != {'blue', 'red'}:
            raise ContractError('Scenario: unique units for both sides required')
        if any(u['cell_id'] not in cells or not u['ap'] <= u['max_ap'] <= scenario['rules']['ap_budget']
               for u in scenario['units']):
            raise ContractError('Scenario: invalid unit cell/AP budget')
        return copy.deepcopy(scenario)

    def new_world(self, scenario, revision):
        units = copy.deepcopy(scenario['units'])
        for u in units:
            u['reported_revision'] = revision
        _, _, grid = self.map_package(scenario['map_id'], scenario['map_version'])
        control = {c['id']: 'neutral' for c in grid['cells']}
        world = {k: scenario[k] for k in ('map_id', 'map_version', 'ruleset_id', 'ruleset_version', 'seed')}
        world.update(contract_version=CONTRACT_VERSION, revision=revision, rules=copy.deepcopy(scenario['rules']),
                     clock={'day': 1, 'phase_index': 0, 'active_side': 'blue'}, units=units,
                     reports={s: [copy.deepcopy(u) for u in units if u['side'] == s] for s in ('blue', 'red')},
                     contacts={'blue': [], 'red': []}, control=control,
                     known_control={'blue': copy.deepcopy(control), 'red': copy.deepcopy(control)},
                     pending_commands=[], battles=[], events=[], deviations={'blue': [], 'red': []},
                     stocks={s: {'ammo': 100, 'fuel': 100} for s in ('blue', 'red')},
                     scores={'blue': 0, 'red': 0}, commands=[], history=[])
        self.record_frame(world)
        return world

    def record_frame(self, world):
        world['history'].append({'revision': world['revision'],
                                **{s: self.observations.observe(world, s) for s in ('blue', 'red')}})

    def validate_state(self, scenario, world):
        scenario = self.validate_scenario(scenario)
        _, manifest, grid = self.map_package(world['map_id'], world['map_version'])
        validate_world(world, manifest, grid)
        for k in ('map_id', 'map_version', 'ruleset_id', 'ruleset_version', 'seed'):
            if world[k] != scenario[k]:
                raise ContractError('Save: scenario/world version or seed mismatch')
        if world['rules'] != scenario['rules']:
            raise ContractError('Save: rules configuration mismatch')
        originals = {u['id']: u for u in scenario['units']}
        if {u['id'] for u in world['units']} != set(originals):
            raise ContractError('Save: unit roster mismatch')
        for u in world['units']:
            old = originals[u['id']]
            if u['side'] != old['side'] or u['formation_id'] != old['formation_id']:
                raise ContractError('Save: unit identity mismatch')
            if any(qty > old['equipment'].get(key, 0) for key, qty in u['equipment'].items()):
                raise ContractError('Save: equipment conservation failure')
        return world

    def read(self, db=None):
        if db is None:
            with sqlite3.connect(self.path) as connection:
                return self.read(connection)
        row = db.execute('SELECT data FROM campaign_v2 WHERE id=1').fetchone()
        if row is None:
            raise APIError('state_missing', '新版存档缺失', 500)
        payload = json.loads(row[0])
        self.validate_state(payload['scenario'], payload['world'])
        return payload

    def write(self, db, scenario, world):
        self.validate_state(scenario, world)
        payload = {'format': 'fulda-save', 'version': 2, 'scenario': scenario, 'world': world}
        validate('Save', payload)
        db.execute('INSERT OR REPLACE INTO campaign_v2 VALUES (1, ?)', (canonical(payload),))

    def observation(self, side, frame=None):
        world = self.read()['world']
        if frame is not None:
            if type(frame) is not int or not 0 <= frame < len(world['history']):
                raise APIError('invalid_frame', '回放帧不存在')
            return self.observations.replay_observation(world, side, frame)
        return self.observations.observe(world, side)

    def preview(self, actor, action):
        authorize(actor)
        validate('Action', action)
        world = self.read()['world']
        check_revision(world, action['expected_revision'])
        return validate('Preview', self.rules.quote_action(self.observations.observe(world, actor['side']), action))

    def submit(self, actor, action):
        authorize(actor)
        validate('Action', action)
        fingerprint = hashlib.sha256(canonical(action).encode()).hexdigest()
        with self.transaction() as db:
            payload = self.read(db)
            world, scenario = payload['world'], payload['scenario']
            receipt = next((r for r in world['commands'] if r['command_id'] == action['command_id']), None)
            if receipt:
                if receipt['fingerprint'] != fingerprint or receipt['side'] != actor['side']:
                    raise APIError('command_conflict', 'command_id 已使用；请为新行动分配新 ID', 409)
                return {**copy.deepcopy(receipt['result']), 'replayed': True,
                        'current_revision': world['revision']}
            check_revision(world, action['expected_revision'])
            # Everything below is detached state in a single SQLite transaction.
            outcome = validate('MutationOutcome', self.rules.apply_action(world, actor, action))
            world['events'].extend(copy.deepcopy(outcome['events']))
            world['revision'] += 1
            emitted = {ev['id'] for ev in outcome['events']}
            result = {'ok': True, 'command_id': action['command_id'], 'revision': world['revision'],
                      'status': outcome['status'], 'events': [ev for ev in self.observations.visible_events(world, actor['side'])
                                                            if ev['id'] in emitted]}
            validate('ActionResult', result)
            world['commands'].append({'command_id': action['command_id'], 'side': actor['side'],
                                      'fingerprint': fingerprint, 'result': copy.deepcopy(result)})
            self.record_frame(world)
            self.write(db, scenario, world)
            return {**result, 'replayed': False, 'current_revision': world['revision']}

    def install(self, envelope, kind):
        if set(envelope) != {'expected_revision', 'payload'}:
            raise ContractError('Import: expected_revision and payload required')
        payload = envelope['payload']
        if not isinstance(payload, dict) or payload.get('version') != 2:
            raise APIError('version_mismatch', 'v2 入口仅接受 v2；v1 存档请使用旧版入口', 422)
        with self.transaction() as db:
            previous = self.read(db)
            check_revision(previous['world'], envelope['expected_revision'])
            revision = previous['world']['revision'] + 1
            if kind == 'scenario':
                scenario = self.validate_scenario(payload)
                world = self.new_world(scenario, revision)
            else:
                validate('Save', payload)
                scenario, world = copy.deepcopy(payload['scenario']), copy.deepcopy(payload['world'])
                self.validate_state(scenario, world)
                # Never reuse a revision after reload/import (prevents stale clients/ABA).
                world['revision'] = max(revision, world['revision'] + 1)
                self.record_frame(world)
            self.write(db, scenario, world)
            return {'ok': True, 'revision': world['revision']}

    def battle_view(self, side, battle_id):
        world = self.read()['world']
        known = {u['id'] for u in world['reports'][side]}
        for battle in world['battles']:
            own = battle['forces'][side] + battle['support'][side]
            if battle['id'] == battle_id and known.intersection(own):
                other = 'red' if side == 'blue' else 'blue'
                return validate('BattleView', dict(id=battle['id'], cell_id=battle['cell_id'],
                    status=battle['status'], own_forces=[u for u in battle['forces'][side] if u in known],
                    own_support=[u for u in battle['support'][side] if u in known],
                    own_submitted=battle['submitted'][side], enemy_submitted=battle['submitted'][other]))
        raise APIError('battle_unavailable', '当前报告中没有该交战', 404)
