"""M6 prologue package, event director and package/save installation."""
import copy
import json
import tempfile
from pathlib import Path
import unittest

from campaign.effects import effective_profile
from campaign.fixtures import demo_scenario, demo_space
from campaign.host import M3Host
from campaign.space import SpatialMap
from scenario.package import PACKAGE_ROOT, build_fulda_prologue, load_bundle, load_package, write_package


class ScenarioPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.space = SpatialMap.from_package(Path('maps/fulda-huenfeld'))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp.cleanup()

    def test_prologue_package_is_complete_and_synthetic(self):
        scenario = load_package(PACKAGE_ROOT, self.space)
        self.assertEqual(scenario['format'], 'fulda-m3-scenario')
        self.assertTrue(scenario['synthetic'])
        self.assertEqual(len(scenario['units']), 18)
        self.assertGreaterEqual(len(scenario['objectives']), 4)
        self.assertGreaterEqual(len(scenario['reinforcements']), 2)
        self.assertEqual({r['unit']['side'] for r in scenario['reinforcements']}, {'blue', 'red'})
        for name in ('rules.json', 'formations.json', 'reinforcements.json', 'events.json', 'sources.json'):
            self.assertTrue((PACKAGE_ROOT / name).is_file(), name)
        sources = json.loads((PACKAGE_ROOT / 'sources.json').read_text())
        self.assertIn('synthetic', sources)
        self.assertEqual(sources['map']['map_id'], 'fulda-huenfeld')
        bundle, sidecars = load_bundle(PACKAGE_ROOT, self.space)
        self.assertEqual(bundle['id'], scenario['id'])
        self.assertEqual(len(sidecars['events.json']['events']), 3)
        self.assertEqual(len(sidecars['reinforcements.json']['reinforcements']), 2)

    def test_build_is_deterministic_and_can_be_written(self):
        first = build_fulda_prologue(self.space)
        again = build_fulda_prologue(self.space)
        self.assertEqual(first, again)
        target = Path(self.temp.name) / 'package'
        write_package(target, first)
        loaded = load_package(target, self.space)
        self.assertEqual(loaded, first)
        self.assertTrue((target / 'rules.json').is_file())

    def test_default_host_loads_sidecars_and_can_auto_event(self):
        from pathlib import Path
        from scenario.package import PACKAGE_ROOT
        host = M3Host(Path(__file__).resolve().parents[1], Path(self.temp.name) / 'default-host.sqlite',
                      scenario_path=PACKAGE_ROOT / 'scenario.json')
        self.assertEqual(len(host.event_library), 3)
        self.assertTrue(host.scenario['id'].startswith('fulda-prologue'))
        self.assertEqual(host.state('blue')['map_id'], 'fulda-huenfeld')
        self.assertIn('settings', host.settings())
        changed = copy.deepcopy(host.scenario); changed['objectives'][0]['points'] = 9; changed['title'] = '安装后的标题'; changed['units'][0]['name'] = '安装后的单位'
        host.install_scenario(host.revision, changed)
        self.assertEqual(host.scenario['objectives'][0]['points'], 9)
        self.assertEqual(host.store.read()['scenario']['objectives'][0]['points'], 9)
        self.assertEqual(host.scenario['title'], '安装后的标题')
        import io, zipfile
        archive_before = zipfile.ZipFile(io.BytesIO(host.portable_package()))
        sources_before = json.loads(archive_before.read('scenario/sources.json'))
        self.assertEqual(sources_before['source_mode'], 'regenerated')
        self.assertEqual(sources_before['inherited_sources'], [])
        host.update_settings(host.revision, {'event_rate': 1.0})
        event = host.maybe_event('blue')
        self.assertIsNotNone(event)
        self.assertTrue(any(e['id'] == event['id'] for e in host.state('blue')['events']))
        archive = zipfile.ZipFile(io.BytesIO(host.portable_package()))
        self.assertIn('map/manifest.json', archive.namelist())
        self.assertIn('scenario/events.json', archive.namelist())
        packed_scenario = json.loads(archive.read('scenario/scenario.json'))
        self.assertEqual(packed_scenario['title'], host.scenario['title'])
        packed_formations = json.loads(archive.read('scenario/formations.json'))['formations']
        self.assertEqual(next(iter(packed_formations.values()))['name'], '安装后的单位')
        packed_events = json.loads(archive.read('scenario/events.json'))['events']
        self.assertEqual(packed_events, host.event_library)
        packed_sources = json.loads(archive.read('scenario/sources.json'))
        self.assertEqual(packed_sources.get('source_mode'), 'regenerated')
        self.assertEqual(packed_sources.get('inherited_sources'), [])
        self.assertEqual(packed_sources['scenario'], host.scenario['id'])

    def test_host_installs_scenario_and_full_save(self):
        scenario = load_package(PACKAGE_ROOT, self.space)
        host = M3Host('.', Path(self.temp.name) / 'package.sqlite', space=self.space, scenario=scenario)
        self.assertEqual(len(host.state('blue')['units']), 9)
        save = host.save_payload()
        self.assertEqual(save['format'], 'fulda-m3-save')
        self.assertEqual(save['scenario']['id'], scenario['id'])
        installed = host.install_save(0, save)
        self.assertEqual(installed['revision'], 1)

    def test_event_library_sidecar_can_be_updated(self):
        target = Path(self.temp.name) / 'editable-package'
        write_package(target, load_package(PACKAGE_ROOT, self.space))
        host = M3Host(Path(__file__).resolve().parents[1], Path(self.temp.name) / 'editable.sqlite',
                      scenario_path=target / 'scenario.json')
        defaults = host.settings()['event_library']
        normalized = host.update_event_library({'events': defaults})
        self.assertEqual({e['kind'] for e in normalized['events']}, {'weather', 'comms', 'road'})
        reloaded = M3Host(Path(__file__).resolve().parents[1], Path(self.temp.name) / 'editable-reload.sqlite',
                          scenario_path=target / 'scenario.json')
        self.assertEqual({e['kind'] for e in reloaded.settings()['event_library']}, {'weather', 'comms', 'road'})
        result = host.update_event_library({'events': [{'id':'edited','kind':'road','title':'编辑事件','description':'',
                                                         'duration':1,'severity':1100,'visibility':'public'}]})
        self.assertEqual(result['events'][0]['title'], '编辑事件')
        self.assertEqual(json.loads(host.event_library_path.read_text())['events'][0]['title'], '编辑事件')
        self.assertEqual(host.settings()['event_library'][0]['title'], '编辑事件')
        with self.assertRaises(Exception):
            host.update_event_library({'events': [{'kind':'weather','title':'坏事件','duration':99,'severity':99999}]})
        conditioned = host.update_event_library({'events': [{'kind':'weather','title':'条件事件','chance':0.5,
                                                               'cooldown':2,'condition':{'min_phase':1},'scope':[]}]})
        self.assertEqual(conditioned['events'][0]['cooldown'], 2)
        self.assertEqual(conditioned['events'][0]['condition']['min_phase'], 1)
        host.update_event_library({'events': [{'id':'bridge','kind':'bridge','title':'桥梁事件','duration':1,
                                               'severity':1100,'visibility':'public'}]})
        host.update_settings(host.revision, {'event_rate': 1.0})
        auto = host.maybe_event('blue')
        self.assertIn('m3_road_permille', auto['effects'])
        host.update_event_library({'events': []})
        self.assertEqual(host.settings()['event_library'], [])
        reopened = M3Host(Path(__file__).resolve().parents[1], Path(self.temp.name) / 'editable.sqlite',
                          scenario_path=target / 'scenario.json')
        self.assertEqual(reopened.settings()['event_library'], [])

    def test_event_director_is_bounded_and_side_filtered(self):
        scenario = load_package(PACKAGE_ROOT, self.space)
        host = M3Host('.', Path(self.temp.name) / 'event.sqlite', space=self.space, scenario=scenario)
        before = host.state('blue')['revision']
        event = host.store.add_event({'kind': 'weather', 'title': '测试雷暴', 'duration': 1,
                                      'severity': 1200, 'visibility': 'public'}, 'blue')
        self.assertEqual(event['effects']['m3_weather_permille'], 1200)
        self.assertEqual(event['release_revision'], before + 1)
        blue = host.state('blue')
        self.assertTrue(any(ev['id'] == event['id'] for ev in blue['events']))
        profile = effective_profile(host.scenario['profile'], blue, 'blue')
        self.assertEqual(profile['weather_by_phase'].get(str(blue['clock']['phase_index'])), 1200)
        road = host.store.add_event({'kind': 'road', 'title': '道路限行', 'duration': 1,
                                      'severity': 1150, 'visibility': 'public'}, 'blue')
        scoped_cell = host.scenario['objectives'][0]['cell_id']
        scoped = host.store.add_event({'kind': 'road', 'title': '局部道路', 'duration': 1, 'severity': 900,
                                       'visibility': 'public', 'scope': [scoped_cell]}, 'blue')
        self.assertEqual(effective_profile(host.scenario['profile'], host.state('blue'), 'blue')['scoped_road_permille'][scoped_cell], 900)
        self.assertEqual(road['effects']['m3_road_permille'], 1150)
        self.assertEqual(effective_profile(host.scenario['profile'], host.state('blue'), 'blue')['road_permille'], 1150)
        with self.assertRaises(ValueError):
            host.store.add_event({'kind': 'weather', 'severity': 9999}, 'blue')
        with self.assertRaises(ValueError):
            host.store.add_event({'kind': 'supply', 'severity': 1200}, 'blue')

    def test_event_scope_rejects_unknown_and_non_road_cells(self):
        scenario = load_package(PACKAGE_ROOT, self.space)
        host = M3Host('.', Path(self.temp.name) / 'scope.sqlite', space=self.space, scenario=scenario)
        road_cell = sorted(self.space.road_cells)[0]
        non_road = next(cid for cid in self.space.cells if cid not in self.space.road_cells)
        with self.assertRaises(ValueError):
            host.store.add_event({'kind':'road','title':'未知格','duration':1,'severity':1100,'scope':['not-a-real-cell']}, 'blue')
        with self.assertRaises(ValueError):
            host.store.add_event({'kind':'road','title':'非道路','duration':1,'severity':1100,'scope':[non_road]}, 'blue')
        event = host.store.add_event({'kind':'road','title':'真实道路','duration':1,'severity':1100,'scope':[road_cell]}, 'blue')
        self.assertEqual(event['scope'], [road_cell])
        with self.assertRaises(ValueError):
            host.update_event_library({'events':[{'kind':'road','title':'未知格','scope':['not-a-real-cell']}]})
        with self.assertRaises(ValueError):
            host.update_event_library({'events':[{'kind':'road','title':'非道路','scope':[non_road]}]})

    def test_ai_event_proposal_is_read_only_and_then_applicable(self):
        scenario = load_package(PACKAGE_ROOT, self.space)
        host = M3Host('.', Path(self.temp.name) / 'proposal.sqlite', space=self.space, scenario=scenario)
        before = host.state('blue')['events']
        proposal = host.propose_event('blue')
        self.assertIn('proposal', proposal)
        self.assertTrue(proposal['rationale'])
        self.assertEqual(host.state('blue')['events'], before)
        data = {key: proposal['proposal'][key] for key in ('kind','title','description','duration','severity','visibility','scope')}
        event = host.store.add_event(data, 'blue')
        self.assertIn(event['id'], [e['id'] for e in host.state('blue')['events']])

    def test_portable_package_import_validates_manifest_and_paths(self):
        scenario = load_package(PACKAGE_ROOT, self.space)
        source = M3Host(Path(__file__).resolve().parents[1], Path(self.temp.name) / 'source.sqlite',
                        scenario_path=PACKAGE_ROOT / 'scenario.json')
        packed = source.portable_package()
        target = M3Host(Path(__file__).resolve().parents[1], Path(self.temp.name) / 'target.sqlite',
                        scenario_path=PACKAGE_ROOT / 'scenario.json')
        result = target.import_portable_package(0, packed)
        self.assertEqual(result['package']['scenario_id'], scenario['id'])
        self.assertGreater(result['package']['files'], 20)
        self.assertEqual(target.store.read()['world']['revision'], 1)
        before = target.store.read()['world']['revision']
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(packed)) as original:
            names = original.namelist()
            with io.BytesIO() as buffer:
                with zipfile.ZipFile(buffer, 'w') as rebuilt:
                    for name in names:
                        data = original.read(name)
                        if name == 'map/rules/grid.json':
                            data += b' '
                        rebuilt.writestr(name, data)
                corrupted = buffer.getvalue()
        with self.assertRaises(Exception):
            target.import_portable_package(before, corrupted)
        self.assertEqual(target.store.read()['world']['revision'], before)
        with io.BytesIO() as buffer:
            with zipfile.ZipFile(buffer, 'w') as unsafe:
                unsafe.writestr('../escape.json', b'{}')
            with self.assertRaises(Exception):
                target.import_portable_package(before, buffer.getvalue())
        self.assertEqual(target.store.read()['world']['revision'], before)



if __name__ == '__main__':
    unittest.main()
