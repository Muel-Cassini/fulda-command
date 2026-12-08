"""M0/M1 seams: registry, API discovery, version pinning and independent assets."""
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from contracts import ContractError, fixture
from contracts.maps import MapRegistry, MapUnavailable, MapVersionMismatch
from contracts.service import APIError, CampaignStore
from tools.geo.synthetic import make_synthetic
import server

ROOT = Path(__file__).resolve().parents[1]
MAP_ID, MAP_VERSION = 'fulda-huenfeld', '0.2.0-m1'


class RegistryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.map_root = self.root / 'maps' / 'm1-topology-test'
        make_synthetic(self.map_root)
        self.registry = MapRegistry(self.root)

    def rewrite(self, name, change, rehash=True):
        path = self.map_root / name
        data = json.loads(path.read_text());change(data)
        path.write_text(json.dumps(data))
        if rehash:
            mp = self.map_root / 'manifest.json'
            manifest = json.loads(mp.read_text())
            manifest['files'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
            mp.write_text(json.dumps(manifest))

    def test_registered_service_keeps_bridge_ports_and_disconnections(self):
        geo = self.registry.geo_service('m1-topology-test', '0.1.0')
        self.assertEqual(geo.road_route('b0', 'b3')['length_m'], 1000)
        self.assertIsNone(geo.road_route('u0', 'u1'))
        self.assertIsNone(geo.road_route('over-a', 'under-a'))
        self.assertIsNone(geo.road_route('dead-a', 'dead-d'))
        self.assertIs(geo, self.registry.geo_service('m1-topology-test', '0.1.0'))

    def test_package_results_are_detached_and_stale_versions_rejected(self):
        _, manifest, grid = self.registry.package('m1-topology-test', '0.1.0')
        manifest['files'].clear();grid['cells'].clear()
        _, again, cells = self.registry.package('m1-topology-test', '0.1.0')
        self.assertTrue(again['files']);self.assertEqual(len(cells['cells']), 9)
        with self.assertRaises(MapVersionMismatch):
            self.registry.package('m1-topology-test', 'old-version')
        with self.assertRaises(ContractError):self.registry.package('../m1-topology-test', '0.1.0')

    def test_cached_package_revalidates_changed_file_checksums(self):
        self.registry.package('m1-topology-test', '0.1.0')
        self.rewrite('rules/topology.json', lambda t: t['edges'].clear(), rehash=False)
        with self.assertRaises(MapUnavailable):self.registry.package('m1-topology-test', '0.1.0')

    def test_rehashed_sidecar_still_requires_schema_and_physical_validity(self):
        self.registry.package('m1-topology-test', '0.1.0')
        self.rewrite('rules/grid-index.json', lambda t: t.update(version=True))
        with self.assertRaises(MapUnavailable):self.registry.package('m1-topology-test', '0.1.0')
        self.rewrite('rules/grid-index.json', lambda t: t.update(version=1))
        self.rewrite('rules/topology.json', lambda t: t['edges'][0].update(historical_visible=False, passable=True))
        with self.assertRaises(MapUnavailable):self.registry.package('m1-topology-test', '0.1.0')

    def test_real_geography_available_without_unlocking_fixture_rules(self):
        registry = server.MAPS
        summaries = {m['map_id']: m for m in registry.catalog()}
        summary = summaries[MAP_ID]
        self.assertEqual(summary['map_version'], MAP_VERSION)
        self.assertEqual(summary['cell_size_m'], 500)
        self.assertTrue(summary['geo_available']);self.assertFalse(summary['campaign_ready'])
        geo = registry.geo_service(MAP_ID, MAP_VERSION)
        self.assertEqual(len(geo.cells), 1147)
        cell = geo.cell_at(9.675, 50.555)
        self.assertEqual(geo.cell_at(*geo.cell_center(cell)['center_wgs84']), cell)
        store = CampaignStore(self.root / 'test.sqlite3', ROOT, maps=registry)
        before = store.read()
        scenario = fixture('scenario');scenario.update(map_id=MAP_ID, map_version=MAP_VERSION)
        with self.assertRaises((APIError, ValueError)):
            store.install({'expected_revision': 0, 'payload': scenario}, 'scenario')
        self.assertEqual(store.read(), before)


class MapAPIIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_db = server.DB_PATH
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:' + str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        server.DB_PATH = cls.original_db

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        server.DB_PATH = Path(self.temp.name) / 'campaign.sqlite3'

    def request(self, path):
        return urllib.request.urlopen(self.base + path, timeout=20)

    def obj(self, path):
        with self.request(path) as response:return json.load(response)

    def selector(self, version=MAP_VERSION):
        return '/api/v2/map-manifest?map_id=' + MAP_ID + '&map_version=' + version

    def test_catalog_and_selected_manifest_leave_database_absent(self):
        maps = {m['map_id']: m for m in self.obj('/api/v2/maps')['maps']}
        self.assertEqual(maps[MAP_ID]['asset_base'], '/map-assets/' + MAP_ID + '/' + MAP_VERSION + '/')
        manifest = self.obj(self.selector())
        self.assertEqual(manifest['map_id'], MAP_ID)
        self.assertEqual(manifest['map_version'], MAP_VERSION)
        self.assertFalse(list(Path(self.temp.name).iterdir()))

    def test_current_manifest_stays_with_active_world(self):
        self.obj(self.selector())
        current = self.obj('/api/v2/map-manifest')
        self.assertEqual(current['map_id'], 'fulda-huenfeld')
        self.assertEqual(self.obj('/api/v2/state')['revision'], 0)

    def test_old_map_versions_and_ambiguous_selectors_fail_clearly(self):
        for path, status, code in ((self.selector('0.1.0-m1'), 422, 'map_version_mismatch'),
                                  ('/api/v2/map-manifest?map_id=' + MAP_ID, 400, 'invalid_request'),
                                  (self.selector() + '&map_id=' + MAP_ID, 400, 'invalid_request')):
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as exc:
                self.request(path)
            self.assertEqual(exc.exception.code, status)
            self.assertEqual(json.load(exc.exception)['error']['code'], code)
        self.assertFalse(list(Path(self.temp.name).iterdir()))

    def test_real_history_terrain_license_and_excluded_audit_assets(self):
        manifest = self.obj(self.selector())
        prefix = '/map-assets/' + MAP_ID + '/' + MAP_VERSION + '/'
        paths = [('historical/reference-0-0.webp', 'image/webp'),
                 ('terrain/10/539/344.png', 'image/png'),
                 ('LICENSES.json', 'application/json'),
                 ('historical/excluded-roads.geojson', 'application/geo+json')]
        for name, mime in paths:
            with self.subTest(name=name), self.request(prefix + name) as response:
                self.assertTrue(response.headers['Content-Type'].startswith(mime))
                self.assertEqual(hashlib.sha256(response.read()).hexdigest(), manifest['files'][name])
        self.assertFalse(list(Path(self.temp.name).iterdir()))


if __name__ == '__main__':unittest.main()
