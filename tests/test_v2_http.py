"""Real loopback coverage of the M3-backed v2 campaign and its views."""
import copy
import http.cookiejar
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import server
from campaign.fixtures import demo_scenario, demo_space
from campaign.host import M3Host
from campaign.units import template


class V2HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_path, cls.original_world = server.DB_PATH, server.WORLD
        cls.original_host = server.V2_HOST
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:' + str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        server.DB_PATH, server.WORLD = cls.original_path, cls.original_world
        server.V2_HOST = cls.original_host

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        server.DB_PATH = Path(self.temp.name) / 'campaign.sqlite3'
        server.WORLD = server.e.new_game(server.default_scenario(), {'event_rate': 0})
        server.persist(server.WORLD)
        self.space = demo_space()
        self.scenario = demo_scenario(self.space)
        server.V2_HOST = M3Host(server.ROOT, Path(self.temp.name) / 'campaign-v2.sqlite3',
                                space=self.space, scenario=self.scenario)
        server.SESSION_CONFIG.clear();server.SESSION_V2.clear()
        self.client = self.new_client()

    def tearDown(self):
        self.temp.cleanup()

    def new_client(self):
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path, data=None, client=None, origin=None):
        headers = {'Content-Type': 'application/json'}
        if origin:headers['Origin'] = origin
        request = urllib.request.Request(self.base + path,
            data=None if data is None else json.dumps(data).encode(), headers=headers)
        return (client or self.client).open(request, timeout=15)

    def obj(self, path, data=None, **kwargs):
        with self.request(path, data, **kwargs) as response:return json.load(response)

    def fails(self, path, data, status, code=None):
        with self.assertRaises(urllib.error.HTTPError) as exc:self.obj(path, data)
        self.assertEqual(exc.exception.code, status)
        payload = json.load(exc.exception)
        if code:self.assertEqual(payload['error']['code'], code)

    def action(self, kind='hold', unit='blue-1', command='cmd-hold-1', revision=0, target=None):
        action = {'command_id': command, 'expected_revision': revision, 'kind': kind, 'unit_ids': [unit]}
        if target is not None:action['target'] = target
        return action

    def test_v1_state_advance_and_v2_database_remain_independent(self):
        before = server.DB_PATH.read_bytes()
        self.obj('/api/v2/actions', self.action())
        self.assertEqual(server.DB_PATH.read_bytes(), before)
        self.assertEqual(self.obj('/api/state')['turn'], 0)
        self.obj('/api/advance', {})
        self.assertEqual(self.obj('/api/state')['turn'], 1)
        self.assertEqual(self.obj('/api/v2/state')['revision'], 1)

    def test_http_preview_duplicate_and_revision_conflict(self):
        self.obj('/api/v2/action-preview', self.action())
        self.assertEqual(self.obj('/api/v2/state')['revision'], 0)
        first = self.obj('/api/v2/actions', self.action())
        again = self.obj('/api/v2/actions', self.action())
        self.assertFalse(first['replayed']);self.assertTrue(again['replayed'])
        units = {u['id']: u for u in self.obj('/api/v2/state')['units']}
        self.assertEqual(units['blue-1']['ap'], 3)
        self.fails('/api/v2/actions', self.action(command='new-cmd'), 409, 'revision_conflict')

    def test_session_controls_side_and_mode_and_rejects_actor_spoof(self):
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.obj('/api/v2/state?side=red&view=all')
        self.assertEqual(denied.exception.code, 403)
        obs = self.obj('/api/v2/state?side=red')
        self.assertEqual(obs['observer_side'], 'blue')
        self.assertNotIn('red-1', json.dumps(obs))
        self.fails('/api/v2/actions', {**self.action(), 'side': 'red'}, 400, 'invalid_request')
        self.obj('/api/v2/session', {'side': 'blue', 'mode': 'spectator'})
        self.fails('/api/v2/actions', self.action(command='spectator-cmd'), 403, 'mode_forbidden')
        second = self.new_client()
        self.obj('/api/v2/session', {'side': 'red', 'mode': 'manual'}, client=second)
        self.assertEqual(self.obj('/api/v2/state', client=second)['observer_side'], 'red')
        self.assertEqual(self.obj('/api/v2/state')['observer_side'], 'blue')

    def test_full_exports_are_explicit_and_m3_versioned(self):
        self.fails('/api/v2/save', None, 403, 'full_export_required')
        summary = self.obj('/api/v2/scenario')
        self.assertEqual(summary['format'], 'fulda-m3-scenario')
        self.assertEqual(summary['units'], 4)
        save = self.obj('/api/v2/save?full=1')
        self.assertEqual(save['format'], 'fulda-m3-save')
        self.assertEqual(save['version'], 1)
        self.assertEqual(len(save['world']['units']), 4)
        with self.request('/api/v2/save?full=1') as response:
            self.assertIn('attachment', response.headers['Content-Disposition'])

    def test_versions_invalid_import_and_valid_roundtrip(self):
        before = self.obj('/api/v2/save?full=1')
        bad = copy.deepcopy(before);bad['world']['units'][0]['cell_id'] = 'missing'
        self.fails('/api/v2/save', {'expected_revision': 0, 'payload': bad}, 400, 'invalid_save')
        self.assertEqual(before, self.obj('/api/v2/save?full=1'))
        self.fails('/api/v2/save', {'expected_revision': 0, 'payload': {'version': 1}}, 422, 'version_mismatch')
        imported = self.obj('/api/v2/save', {'expected_revision': 0, 'payload': before})
        self.assertEqual(imported['revision'], 1)
        self.assertEqual(self.obj('/api/v2/state?frame=0')['revision'], 0)
        self.fails('/api/v2/scenario', {'expected_revision': 0, 'payload': self.scenario}, 409, 'revision_conflict')
        installed = self.obj('/api/v2/scenario', {'expected_revision': 1, 'payload': self.scenario})
        self.assertEqual(installed['scenario_id'], self.scenario['id'])
        self.assertEqual(self.obj('/api/v2/state')['revision'], 2)

    def test_missing_map_is_clear_and_actions_are_not_501(self):
        scenario = copy.deepcopy(self.scenario);scenario['map_id'] = 'not-installed'
        self.fails('/api/v2/scenario', {'expected_revision': 0, 'payload': scenario}, 422, 'map_unavailable')
        state = self.obj('/api/v2/state')
        self.assertEqual(state['revision'], 0)
        self.assertIn(state['integration_status'], ('synthetic-fixture', 'integrated'))
        self.fails('/api/v2/actions', self.action(kind='move', target={'cell_id': 'c-1'}, command='bad-move'), 400)

    def test_route_and_movement_views_roundtrip(self):
        unit = self.obj('/api/v2/state')['units'][0]
        neighbors = self.space.cells[unit['cell_id']]['neighbors']
        self.assertTrue(neighbors)
        target = neighbors[0]
        action = self.action(kind='move', target={'cell_id': target}, command='cmd-move-1')
        preview = self.obj('/api/v2/action-preview', action)
        self.assertTrue(preview['route'])
        route = self.obj('/api/v2/route-view', action)
        self.assertEqual(route['format'], 'fulda-m3-route-view')
        self.assertGreaterEqual(len(route['geometry']['coordinates']), 2)
        result = self.obj('/api/v2/actions', action)
        self.assertEqual(result['status'], 'executed')
        movements = self.obj('/api/v2/movement-views')['movements']
        self.assertTrue(movements)
        self.assertEqual(movements[0]['format'], 'fulda-m3-movement-view')

    def test_battle_list_and_view_are_observer_filtered(self):
        self.assertEqual(self.obj('/api/v2/battles')['battles'], [])
        self.fails('/api/v2/battle/unknown', None, 404, 'battle_unavailable')

    def test_v2_battle_flow_and_ai_side_after_end_side(self):
        space = demo_space()
        scenario = demo_scenario(space)
        key = lambda x, y: f'c-{548000 + x * 500}-{5600000 + y * 500}'
        scenario['units'][0]['cell_id'] = key(1, 2)
        scenario['units'][2]['cell_id'] = key(2, 2)
        for unit in scenario['units']:
            unit['equipment'] = template('recon' if unit['id'] == 'blue-1' else 'armor')
            unit['ap'] = 4
        server.V2_HOST = M3Host(server.ROOT, Path(self.temp.name) / 'battle-v2.sqlite3',
                                space=space, scenario=scenario)

        world = self.obj('/api/v2/state')
        self.obj('/api/v2/actions', {'command_id': 'recon-blue', 'expected_revision': world['revision'],
                                     'kind': 'recon', 'unit_ids': ['blue-1']})
        world = self.obj('/api/v2/state')
        self.obj('/api/v2/actions', {'command_id': 'prepare-blue', 'expected_revision': world['revision'],
                                     'kind': 'prepare_battle', 'unit_ids': ['blue-1'],
                                     'target': {'cell_id': key(2, 2)}})
        battles = self.obj('/api/v2/battles')['battles']
        self.assertEqual(len(battles), 1)
        battle_id = battles[0]['id']
        self.assertIn(self.obj('/api/v2/battle/' + battle_id)['status'], ('preparing', 'submitted'))
        self.assertTrue(self.obj('/api/v2/battle/' + battle_id)['enemy_submitted'])
        eligible = self.obj('/api/v2/battle/' + battle_id + '/eligible')['eligible']
        self.assertIn('blue-1', eligible['forces'])
        world = self.obj('/api/v2/state')
        self.obj('/api/v2/actions', {'command_id': 'submit-blue', 'expected_revision': world['revision'],
                                     'kind': 'submit_force', 'unit_ids': ['blue-1'],
                                     'target': {'battle_id': battle_id}})
        state = self.obj('/api/v2/state')
        world = server.V2_HOST.store.read()['world']
        battle = next(b for b in world['battles'] if b['id'] == battle_id)
        self.assertEqual(battle['status'], 'resolved')
        self.assertIn(battle['result']['winner'], ('blue', 'red', 'draw'))
        self.assertTrue(any(ev['kind'] == 'battle-resolved' for ev in state['events']))
        # End the player's side; the server runs the opposing rules AI and returns the phase.
        end = self.obj('/api/v2/actions', {'command_id': 'end-blue', 'expected_revision': state['revision'],
                                           'kind': 'end_side', 'unit_ids': []})
        self.assertIn('ai_turn', end)
        final = self.obj('/api/v2/state')
        self.assertEqual(final['clock']['active_side'], 'blue')
        self.assertGreaterEqual(final['clock']['phase_index'], 0)

    def test_history_events_advice_and_ai_turn(self):
        history = self.obj('/api/v2/history')
        self.assertEqual(history['side'], 'blue')
        self.assertEqual(history['frames'][0]['revision'], 0)
        self.assertEqual(self.obj('/api/v2/state')['revision'], 0)
        advice = self.obj('/api/v2/advice', {'intent': '守住目标'})
        self.assertTrue(advice['actions'])
        self.assertIn('未执行', advice['summary'])
        self.assertEqual(self.obj('/api/v2/state')['revision'], 0)
        event = self.obj('/api/v2/event', {'kind':'weather','title':'测试天气','duration':1,'severity':1200,'visibility':'public'})
        self.assertEqual(event['effects']['m3_weather_permille'], 1200)
        self.assertTrue(any(ev['id'] == event['id'] for ev in self.obj('/api/v2/state')['events']))
        self.obj('/api/v2/session', {'side':'blue','mode':'intent'})
        ai = self.obj('/api/v2/ai-turn', {})
        self.assertIn(ai['side'], ('blue', 'red'))
        self.assertGreaterEqual(self.obj('/api/v2/state')['revision'], 2)

    def test_settings_intent_and_public_objectives(self):
        settings = self.obj('/api/v2/settings')
        self.assertEqual(settings['settings']['difficulty'], 'standard')
        self.assertIn('seed', settings)
        self.obj('/api/v2/session', {'side':'red','mode':'manual'})
        self.assertEqual(self.obj('/api/v2/settings')['settings']['difficulty_side'], 'red')
        self.obj('/api/v2/session', {'side':'blue','mode':'manual'})
        with self.assertRaises(urllib.error.HTTPError) as denied_full:
            self.obj('/api/v2/scenario?full=1')
        self.assertEqual(denied_full.exception.code, 403)
        self.assertEqual(json.loads(denied_full.exception.read())['error']['code'], 'authoring_required')
        with self.assertRaises(urllib.error.HTTPError) as bad_confirm:
            self.obj('/api/v2/authoring', {'enabled': True, 'confirm': 'yes'})
        self.assertEqual(bad_confirm.exception.code, 403)
        self.obj('/api/v2/authoring', {'enabled': True, 'confirm': 'AUTHORING'})
        self.assertTrue(self.obj('/api/v2/session')['authoring'])
        self.assertTrue(self.obj('/api/v2/scenario?full=1')['units'])
        updated = self.obj('/api/v2/settings', {'expected_revision': 0,
            'payload': {'difficulty': 'hard', 'autonomy': False, 'event_rate': 1.0}})
        self.assertEqual(updated['settings']['difficulty'], 'hard')
        self.assertFalse(updated['settings']['autonomy'])
        state = self.obj('/api/v2/state')
        self.assertTrue(state['objectives'])
        self.assertTrue(state['depots'])
        target = state['objectives'][0]['cell_id']
        intent = self.obj('/api/v2/intent', {'intent': {'text': '守住目标', 'target': target,
                                                         'risk': 'low', 'reserve_ap': 1, 'prohibitions': '不主动交战',
                                                         'priority': 'high', 'allowed_cells': [target]}})
        self.assertEqual(intent['intent']['target'], target)
        self.assertEqual(intent['intent']['priority'], 'high')
        self.assertEqual(intent['intent']['allowed_cells'], [target])
        self.assertEqual(self.obj('/api/v2/session')['intent']['risk'], 'low')
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.obj('/api/v2/intent', {'intent': {'target': 'not-a-cell'}})
        self.assertEqual(exc.exception.code, 400)
        ruled = self.obj('/api/v2/adjudicate', {'modifier': 0.05, 'reason': '测试裁决', 'case': '跨河特殊情况'})
        self.assertEqual(ruled['adjudication']['modifier'], 0.05)
        self.assertEqual(self.obj('/api/v2/settings')['pending_adjudication']['side'], 'blue')
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.obj('/api/v2/adjudicate', {'modifier': 0.5, 'reason': '越界'})
        self.assertEqual(exc.exception.code, 400)
        bad = self.obj('/api/v2/scenario?full=1')
        bad['units'][0]['cell_id'] = 'not-a-cell'
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.obj('/api/v2/scenario/validate', {'scenario': bad})
        self.assertEqual(exc.exception.code, 400)
        body = json.loads(exc.exception.read())
        self.assertTrue(body['error']['message'])
        self.assertTrue(body['error']['errors'])

    def test_global_observer_is_spectator_only_and_omniscient(self):
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.obj('/api/v2/state?view=all')
        self.assertEqual(denied.exception.code, 403)
        self.obj('/api/v2/session', {'side':'blue','mode':'spectator'})
        global_state = self.obj('/api/v2/state?view=all')
        self.assertEqual(global_state['observer_side'], 'global')
        self.assertEqual({u['side'] for u in global_state['units']}, {'blue','red'})
        self.assertEqual(len(global_state['objectives']), len(self.scenario['objectives']))
        self.assertEqual(len(global_state['depots']), 2)
        self.assertEqual({d['side'] for d in global_state['depots']}, {'blue','red'})
        true_control = server.V2_HOST.store.read()['world']['control']
        self.assertEqual(global_state['control'], true_control)
        for objective in global_state['objectives']:
            self.assertEqual(objective['control'], true_control[objective['cell_id']])

        event = self.obj('/api/v2/event', {'kind':'weather','title':'全球回放事件','duration':1,
                                           'severity':1200,'visibility':'public'})
        history = self.obj('/api/v2/history?view=all')
        self.assertEqual(history['side'], 'global')
        frame = history['frames'][-1]
        self.assertEqual(sum(frame['control'].values()), len(true_control))
        replay = self.obj('/api/v2/state?view=all&frame=' + str(len(history['frames']) - 1))
        self.assertEqual(replay['observer_side'], 'global')
        self.assertEqual([ev['id'] for ev in replay['events']].count(event['id']), 1)
        self.assertEqual(replay['control'], true_control)
        self.assertTrue(replay['objectives'] and replay['depots'])
        self.assertEqual(len(replay['objectives']), len(global_state['objectives']))

    def test_global_battle_view_is_spectator_only_and_has_both_sides(self):
        key, battle_id = self.prepare_adjacent_battle()
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.obj('/api/v2/battles?view=all')
        self.assertEqual(denied.exception.code, 403)
        self.obj('/api/v2/session', {'side':'blue','mode':'spectator'})
        battles = self.obj('/api/v2/battles?view=all')
        self.assertEqual(battles['view'], 'all')
        battle = next(b for b in battles['battles'] if b['id'] == battle_id)
        self.assertEqual(battle['blue_forces'], ['blue-1'])
        self.assertEqual(battle['red_forces'], ['red-1'])
        self.assertEqual(set(battle['submitted']), {'blue','red'})
        self.assertIn('losses', battle)

    def test_battle_list_and_view_are_observer_filtered(self):
        key, battle_id = self.prepare_adjacent_battle()
        blue = self.obj('/api/v2/battles')['battles']
        self.assertEqual([b['id'] for b in blue], [battle_id])
        self.assertEqual(blue[0]['own_forces'], ['blue-1'])
        red_client = self.new_client()
        self.obj('/api/v2/session', {'side':'red','mode':'manual'}, client=red_client)
        red = self.obj('/api/v2/battles', client=red_client)['battles']
        self.assertEqual([b['id'] for b in red], [battle_id])
        self.assertEqual(red[0]['own_forces'], ['red-1'])
        self.assertNotIn('blue-1', red[0]['own_forces'])
        self.fails('/api/v2/battle/unknown', None, 404, 'battle_unavailable')

    def prepare_adjacent_battle(self):
        space = demo_space()
        scenario = demo_scenario(space)
        key = lambda x, y: f'c-{548000 + x * 500}-{5600000 + y * 500}'
        scenario['units'][0]['cell_id'] = key(1, 2)
        scenario['units'][2]['cell_id'] = key(2, 2)
        scenario['units'][1]['cell_id'] = key(0, 1)
        for unit in scenario['units']:
            unit['equipment'] = template('recon' if unit['id'] == 'blue-1' else 'armor')
            unit['ap'] = 4
        server.V2_HOST = M3Host(server.ROOT, Path(self.temp.name) / 'filtered-battle.sqlite',
                                space=space, scenario=scenario)
        world = self.obj('/api/v2/state')
        self.obj('/api/v2/actions', {'command_id': 'recon-b', 'expected_revision': world['revision'],
                                     'kind': 'recon', 'unit_ids': ['blue-1']})
        world = self.obj('/api/v2/state')
        self.obj('/api/v2/actions', {'command_id': 'prepare-b', 'expected_revision': world['revision'],
                                     'kind': 'prepare_battle', 'unit_ids': ['blue-1'],
                                     'target': {'cell_id': key(2, 2)}})
        battle_id = self.obj('/api/v2/battles')['battles'][0]['id']
        return key, battle_id

    def test_event_scope_must_reference_a_real_road_cell(self):
        road_cell = sorted(server.V2_HOST.space.road_cells)[0]
        non_road = next(cid for cid in server.V2_HOST.space.cells if cid not in server.V2_HOST.space.road_cells)
        for scope, message in (([road_cell], None), (['not-a-real-cell'], '未知格'), ([non_road], '道路格')):
            payload = {'kind':'road','title':'道路事件','duration':1,'severity':1200,'visibility':'public','scope':scope}
            if message is None:
                event = self.obj('/api/v2/event', payload)
                self.assertEqual(event['scope'], [road_cell])
            else:
                with self.assertRaises(urllib.error.HTTPError) as exc:
                    self.obj('/api/v2/event', payload)
                self.assertEqual(exc.exception.code, 400)
                body = json.loads(exc.exception.read())
                self.assertIn(message, body['error']['message'])
                self.assertTrue(body['error']['errors'])

    def test_event_proposal_is_not_applied_until_confirmed(self):
        proposal = self.obj('/api/v2/event/propose', {'prompt':'天气'})
        self.assertIn('proposal', proposal)
        self.assertNotIn(proposal['proposal']['id'], [e['id'] for e in self.obj('/api/v2/state')['events']])
        data = {k: proposal['proposal'][k] for k in ('kind','title','description','duration','severity','visibility','scope')}
        event = self.obj('/api/v2/event', data)
        self.assertIn(event['id'], [e['id'] for e in self.obj('/api/v2/state')['events']])

    def test_portable_package_import_validates_checksums_and_roundtrips(self):
        from scenario.package import PACKAGE_ROOT
        server.V2_HOST = M3Host(server.ROOT, Path(self.temp.name) / 'package.sqlite',
                                scenario_path=PACKAGE_ROOT / 'scenario.json')
        with self.request('/api/v2/package') as response:
            packed = response.read()
        self.assertTrue(packed.startswith(b'PK'))
        imported = self.obj('/api/v2/package/import', {'expected_revision': 0,
            'package_base64': __import__('base64').b64encode(packed).decode()})
        self.assertEqual(imported['package']['scenario_id'], server.V2_HOST.scenario['id'])
        self.assertGreater(imported['package']['files'], 20)
        before = server.V2_HOST.store.read()['world']['revision']
        self.fails('/api/v2/package/import', {'expected_revision': before,
            'package_base64': __import__('base64').b64encode(b'not-a-zip').decode()}, 400, 'invalid_package')
        self.assertEqual(server.V2_HOST.store.read()['world']['revision'], before)

    def test_credentials_stay_in_memory_and_cross_origin_is_rejected(self):
        self.obj('/api/config', {'api_key': 'v2-http-secret', 'enabled': False})
        self.obj('/api/v2/actions', self.action())
        self.assertNotIn('v2-http-secret', json.dumps(self.obj('/api/v2/save?full=1')))
        for p in Path(self.temp.name).glob('*.sqlite3'):
            self.assertNotIn(b'v2-http-secret', p.read_bytes())
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.request('/api/v2/actions', self.action(command='cmd-cross'), origin='https://untrusted.example')
        self.assertEqual(exc.exception.code, 403)


if __name__ == '__main__':unittest.main()
