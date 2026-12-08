"""M0 contract/authority risks, using disposable databases and no model calls."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from campaign import IntegrationPending
from contracts import ContractError, ROOT, fixture, load_map, safe_asset, validate
from contracts.service import APIError, CampaignStore


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'v2.sqlite3'
        self.store = CampaignStore(self.path)
        self.actor = {'side': 'blue', 'mode': 'manual', 'role': 'player'}

    def tearDown(self):
        self.temp.cleanup()

    def action(self, **changes):
        return {**fixture('action'), **changes}

    def write_world(self, payload):
        with self.store.transaction() as db:
            self.store.write(db, payload['scenario'], payload['world'])

    def test_all_shared_fixtures_match_frozen_contract(self):
        examples = {'Scenario': 'scenario', 'World': 'world', 'Observation': 'observation-blue',
                    'Unit': 'unit', 'Action': 'action', 'Battle': 'battle',
                    'GameEvent': 'event', 'Deviation': 'deviation'}
        for schema, name in examples.items():
            with self.subTest(schema=schema):validate(schema, fixture(name))

    def test_schemas_reject_actor_spoof_bool_ap_nan_and_unknown_fields(self):
        for changes in ({'side': 'red'}, {'expected_revision': True}, {'kind': 'cheat'}):
            with self.subTest(changes=changes), self.assertRaises(ContractError):
                validate('Action', self.action(**changes))
        unit = copy.deepcopy(fixture('scenario')['units'][0])
        for value in (float('nan'), float('inf'), True):
            unit['fatigue'] = value
            with self.assertRaises(ContractError):validate('Unit', unit)

    def test_map_checksums_and_paths_fail_closed(self):
        import shutil
        root = Path(self.temp.name) / 'map'
        shutil.copytree(ROOT / 'fixtures' / 'map', root)
        load_map(root)
        for name in ('../scenario.json', '/etc/passwd', 'rules/../../scenario.json', 'rules\\grid.json'):
            with self.assertRaises(ContractError):safe_asset(root, name)
        (root / 'rules' / 'grid.json').write_text('{}')
        with self.assertRaises(ContractError):load_map(root)

    def test_preview_is_readonly_and_retry_survives_store_restart(self):
        before = self.store.read()
        quote = self.store.preview(self.actor, self.action())
        self.assertEqual(quote['estimated_ap'], 1)
        self.assertEqual(self.store.read(), before)
        result = self.store.submit(self.actor, self.action())
        retry = CampaignStore(self.path).submit(self.actor, self.action())
        self.assertEqual(result['revision'], retry['revision'])
        self.assertTrue(retry['replayed'])
        world = self.store.read()['world']
        self.assertEqual(world['units'][0]['ap'], 3)
        self.assertEqual(len(world['commands']), 1)
        self.assertEqual(len(world['history']), 2)

    def test_two_independent_store_connections_execute_once(self):
        other = CampaignStore(self.path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda s: s.submit(self.actor, self.action()), [self.store, other]))
        self.assertEqual(sorted(r['replayed'] for r in results), [False, True])
        self.assertEqual(self.store.read()['world']['revision'], 1)

    def test_conflicting_reuse_and_stale_revision_do_not_mutate(self):
        self.store.submit(self.actor, self.action())
        before = self.store.read()
        for action in (self.action(kind='end_side', unit_ids=[]), self.action(command_id='new-id')):
            with self.assertRaises(APIError) as exc:self.store.submit(self.actor, action)
            self.assertEqual(exc.exception.status, 409)
        self.assertEqual(before, self.store.read())

    def test_persistence_failure_rolls_back_even_after_sql_write(self):
        before = self.store.read()
        original = self.store.write
        def failure(db, scenario, world):
            original(db, scenario, world)
            raise RuntimeError('simulated disk failure before commit')
        with patch.object(self.store, 'write', side_effect=failure), self.assertRaises(RuntimeError):
            self.store.submit(self.actor, self.action())
        self.assertEqual(before, self.store.read())

    def test_invalid_multiunit_action_reserve_and_foreign_unit_errors(self):
        before = self.store.read()
        messages = []
        for ids in (['blue-bn-01', 'red-bn-01'], ['blue-bn-01', 'unknown-unit']):
            with self.assertRaises(ValueError) as exc:self.store.submit(self.actor, self.action(unit_ids=ids))
            messages.append(str(exc.exception))
        self.assertEqual(messages[0], messages[1])
        with self.assertRaises(ValueError):
            self.store.submit(self.actor, self.action(constraints={'reserve_ap': 4}))
        self.assertEqual(before, self.store.read())

    def test_unintegrated_actions_and_modes_are_explicit(self):
        before = self.store.read()
        with self.assertRaises(IntegrationPending):
            self.store.submit(self.actor, self.action(kind='move', target={'cell_id': 'c-1'}))
        for mode in ('intent', 'spectator'):
            with self.assertRaises(APIError) as exc:
                self.store.submit({**self.actor, 'mode': mode}, self.action())
            self.assertEqual(exc.exception.status, 403)
        self.assertEqual(before, self.store.read())

    def test_observation_uses_delivered_reports_and_filters_events_and_replay(self):
        payload = self.store.read();world = payload['world']
        world['units'][0]['ammo'] = 1  # Actual blue state changes without a delivered report.
        world['units'][1]['name'] = 'ENEMY-PRIVATE-SENTINEL'
        event = fixture('event');event['visibility'] = 'red';event['summary'] = 'RED-SECRET-EVENT'
        world['events'].append(event)
        world['history'] = [];self.store.record_frame(world);self.write_world(payload)
        for frame in (None, 0):
            obs = self.store.observation('blue', frame)
            text = json.dumps(obs)
            self.assertNotIn('ENEMY-PRIVATE-SENTINEL', text)
            self.assertNotIn('RED-SECRET-EVENT', text)
            self.assertEqual(obs['units'][0]['ammo'], 100)
            self.assertNotIn('stocks', obs)
            self.assertNotIn('pending_commands', obs)

    def test_battle_view_never_returns_enemy_selection_or_seed(self):
        payload = self.store.read();world = payload['world']
        world['battles'] = [fixture('battle')];self.write_world(payload)
        view = self.store.battle_view('blue', 'battle-fixture')
        self.assertEqual(view['own_forces'], ['blue-bn-01'])
        for forbidden in ('red-bn-01', 'seed', 'adjudication', 'losses'):
            self.assertNotIn(forbidden, json.dumps(view))

    def test_invalid_imports_leave_current_save_unchanged(self):
        before = self.store.read()
        mutations = [lambda p: p.update(version=1),
                     lambda p: p['world']['units'][0].update(cell_id='missing'),
                     lambda p: p['world']['units'][0].update(ap=-1),
                     lambda p: p['world']['units'][0]['equipment'].update({'fixture-vehicle': 11}),
                     lambda p: p['world']['reports']['blue'].append(copy.deepcopy(p['world']['units'][1])),
                     lambda p: p['world']['history'][0]['blue']['units'].append(copy.deepcopy(p['world']['units'][1])),
                     lambda p: p['world'].update(map_id='missing-map'),
                     lambda p: p['world'].update(api_key='never-accepted')]
        for mutate in mutations:
            bad = copy.deepcopy(before);mutate(bad)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.store.install({'expected_revision': 0, 'payload': bad}, 'save')
            self.assertEqual(before, self.store.read())

    def test_save_roundtrip_revision_monotonicity_and_historical_retry(self):
        self.store.submit(self.actor, self.action())
        saved = self.store.read()
        result = self.store.install({'expected_revision': 1, 'payload': saved}, 'save')
        self.assertEqual(result['revision'], 2)
        self.assertEqual(self.store.read()['world']['units'], saved['world']['units'])
        self.assertTrue(self.store.submit(self.actor, self.action())['replayed'])
        self.assertEqual(self.store.observation('blue', 0)['revision'], 0)

    def test_replay_is_pure_and_both_sides_can_end_in_fixture(self):
        for i, side in enumerate(('blue', 'red')):
            self.store.submit({**self.actor, 'side': side}, self.action(
                command_id='end-' + side, expected_revision=i, kind='end_side', unit_ids=[], constraints={}))
        before = self.store.read()
        self.assertEqual(before['world']['clock']['phase_index'], 1)
        self.store.observation('blue', 0)
        self.assertEqual(before, self.store.read())
        with self.assertRaises(APIError):self.store.observation('blue', -1)


if __name__ == '__main__':unittest.main()
