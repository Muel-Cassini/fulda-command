"""Coverage for the redesigned local UI and its read-only support endpoints."""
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


class UIApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_path, cls.original_world = server.DB_PATH, server.WORLD
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:' + str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        server.DB_PATH, server.WORLD = cls.original_path, cls.original_world

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        server.DB_PATH = Path(self.temp.name) / 'campaign.sqlite3'
        server.WORLD = server.e.new_game(server.default_scenario(), {'event_rate': 0})
        server.persist(server.WORLD)
        server.SESSION_CONFIG.clear();server.SESSION_V2.clear()
        self.client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def tearDown(self):
        self.temp.cleanup()

    def request(self, path, data=None):
        request = urllib.request.Request(self.base + path,
            data=None if data is None else json.dumps(data).encode(),
            headers={'Content-Type': 'application/json'})
        return self.client.open(request, timeout=10)

    def obj(self, path, data=None):
        with self.request(path, data) as response:
            return json.load(response)

    def test_history_filters_enemy_strength_and_true_control(self):
        history = self.obj('/api/history')
        self.assertEqual(history['length'], 1)
        self.assertFalse(history['omniscient'])
        self.assertEqual(set(history['frames'][0]['strength']), {'blue'})
        self.assertNotIn('red', history['frames'][0]['alive'])
        server.WORLD['settings']['mode'] = 'spectator'
        omniscient = self.obj('/api/history?view=all&side=blue')
        self.assertTrue(omniscient['omniscient'])
        self.assertEqual(set(omniscient['frames'][0]['strength']), {'blue', 'red'})
        self.obj('/api/advance', {})
        longer = self.obj('/api/history?view=all&side=blue')
        self.assertEqual(longer['length'], 2)
        self.assertEqual(longer['frames'][-1]['turn'], 1)

    def test_history_counts_only_visible_events_adjudications_and_logs(self):
        frame = server.WORLD['history'][-1]
        frame['events'] = [
            {'id': 'public-event', 'visibility': 'public', 'title': '公开事件'},
            {'id': 'red-event', 'visibility': 'red', 'title': '华约私有事件'},
        ]
        frame['adjudications'] = [
            {'turn': 1, 'side': 'blue', 'modifier': -0.05, 'reason': '本方裁决'},
            {'turn': 1, 'side': 'red', 'modifier': 0.08, 'reason': '敌方私有裁决'},
        ]
        server.WORLD['logs'] = [
            {'id': 9901, 'turn': 0, 'step': 0, 'release': 0, 'kind': 'event', 'title': '公开日志',
             'body': '', 'visibility': 'public', 'unit': None, 'details': {}},
            {'id': 9902, 'turn': 0, 'step': 0, 'release': 0, 'kind': 'event', 'title': '华约私有日志',
             'body': '', 'visibility': 'red', 'unit': None, 'details': {}},
        ]
        frame['log_end'] = 2
        blue = self.obj('/api/history')['frames'][-1]
        self.assertEqual(blue['events'], 1)
        self.assertEqual(blue['adjudications'], 1)
        self.assertEqual(blue['logs'], 1)
        all_view = self.obj('/api/history?view=all&side=blue')
        # view=all is ignored unless the session is an omniscient spectator.
        self.assertFalse(all_view['omniscient'])
        self.assertEqual(all_view['frames'][-1]['events'], 1)
        server.WORLD['settings']['mode'] = 'spectator'
        all_view = self.obj('/api/history?view=all&side=blue')
        self.assertTrue(all_view['omniscient'])
        self.assertEqual(all_view['frames'][-1]['events'], 2)
        self.assertEqual(all_view['frames'][-1]['adjudications'], 2)
        self.assertEqual(all_view['frames'][-1]['logs'], 2)

    def test_state_reports_the_active_data_directory(self):
        state = self.obj('/api/state')
        self.assertIn('storage', state)
        self.assertTrue(state['storage']['database'].endswith('campaign.sqlite3'))
        self.assertEqual(state['storage']['data_dir'], str(server.DB_PATH.parent))
        self.assertTrue(state['storage']['v2_database'].endswith('campaign-v2.sqlite3'))

    def test_validate_collects_multiple_errors_without_replacing_campaign(self):
        before = copy.deepcopy(server.WORLD)
        broken = copy.deepcopy(server.default_scenario())
        broken['roads'][4]['b'] = 'N-09'
        broken['units'][2]['ammo'] = 125
        broken['event_library'][1]['severity'] = 0.85
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.obj('/api/validate', {'scenario': broken})
        self.assertEqual(exc.exception.code, 400)
        payload = json.load(exc.exception)
        self.assertEqual(payload['error']['code'], 'scenario_invalid')
        self.assertGreaterEqual(len(payload['error']['errors']), 3)
        paths = {item['path'] for item in payload['error']['errors']}
        self.assertIn('$.roads[4].b', paths)
        self.assertIn('$.units[2].ammo', paths)
        self.assertIn('$.event_library[1].severity', paths)
        self.assertEqual(server.WORLD['turn'], before['turn'])
        self.assertEqual(server.WORLD['scenario']['title'], before['scenario']['title'])

        valid = self.obj('/api/validate', {'scenario': server.default_scenario()})
        self.assertTrue(valid['ok'])
        self.assertEqual(valid['stats']['nodes'], 18)
        self.assertEqual(valid['stats']['units'], 18)

    def test_state_exposes_read_only_rules_for_map_sensors(self):
        state = self.obj('/api/state')
        self.assertIn('detection_km', state['scenario']['rules'])
        self.assertIn('combat_range_km', state['scenario']['rules'])

    def test_new_static_page_is_local_and_design_assets_are_served(self):
        with self.request('/') as response:
            page = response.read().decode()
            csp = response.headers['Content-Security-Policy']
        self.assertIn('FULDA COMMAND', page)
        self.assertIn('/style.css', page)
        self.assertIn('/app.js', page)
        self.assertIn('v2Map', page)
        self.assertIn('v2Nav', page)
        self.assertNotIn('cdn.tailwindcss.com', page)
        self.assertNotIn('fonts.googleapis.com', page)
        self.assertNotIn('material-symbols', page)
        self.assertNotIn('http://', page.replace('http://127.0.0.1', ''))
        self.assertIn("connect-src 'self'", csp)

        with self.request('/style.css') as response:
            css = response.read().decode()
            self.assertEqual(response.headers.get_content_type(), 'text/css')
        self.assertIn('@font-face', css)
        self.assertIn('/fonts/league-gothic-400.woff2', css)
        with self.request('/fonts/voltaire-400.woff2') as response:
            font = response.read()
            self.assertEqual(response.headers.get_content_type(), 'font/woff2')
        self.assertGreater(len(font), 1000)
        with self.assertRaises(urllib.error.HTTPError) as legacy:
            self.request('/legacy.html').read()
        self.assertEqual(legacy.exception.code, 404)
        with self.request('/map/index.js') as response:
            script = response.read().decode()
        self.assertIn('export async function mount', script)
        self.assertIn('maplibre', script.lower())
        with self.request('/app.js') as response:
            app = response.read().decode()
        self.assertIn("/api/v2/", app)
        self.assertIn("./map/index.js", app)


if __name__ == '__main__':
    unittest.main()
