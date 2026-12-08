import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from contracts import ContractError, load_map
from tools.geo.coordinates import to_utm32, to_wgs84
from tools.geo.service import MapGeoService
from tools.geo.synthetic import make_synthetic
from tools.geo.history import apply_history

ROOT=Path(__file__).resolve().parents[1]


class CoordinatesTests(unittest.TestCase):
    def test_independent_proj_reference_points(self):
        # Reference values from pyproj 3.6.1, EPSG:4326 -> 32632, always_xy.
        for lon,lat,x,y in [(9.675,50.555,547815.888405351,5600558.6156950295),
                            (9.765,50.671,554058.1601091063,5613519.042033431),
                            (9.71169,50.58949,550378.1248327488,5604417.983288495)]:
            actual=to_utm32(lon,lat)
            self.assertAlmostEqual(actual[0],x,places=3)
            self.assertAlmostEqual(actual[1],y,places=3)
            back=to_wgs84(x,y)
            self.assertAlmostEqual(back[0],lon,places=7)
            self.assertAlmostEqual(back[1],lat,places=7)

    def test_axis_and_nonfinite_input_rejected(self):
        for point in [(50.55,9.67),(float('nan'),50.55),(9.67,float('inf')),(True,50.55)]:
            with self.assertRaises(ValueError):
                to_utm32(*point)


class TopologyTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        make_synthetic(self.root)
        self.geo=MapGeoService(self.root)

    def test_bridge_route_and_unbridged_crossing(self):
        route=self.geo.road_route('b0','b3')
        self.assertEqual(route['length_m'],1000)
        self.assertEqual(route['edge_ids'],['bridge-0','bridge-1','bridge-2'])
        self.assertIsNone(self.geo.road_route('u0','u1'))

    def test_overpass_does_not_form_junction(self):
        self.assertIsNotNone(self.geo.road_route('over-a','over-b'))
        self.assertIsNone(self.geo.road_route('over-a','under-a'))

    def test_gap_not_joined_by_cell_or_nearby_coordinates(self):
        self.assertIsNone(self.geo.road_route('dead-a','dead-d'))
        self.assertIsNotNone(self.geo.road_route('dead-c','dead-d'))
        self.assertIsNone(self.geo.road_route('dead-d','dead-c'))

    def test_major_river_cells_have_no_offroad_bypass(self):
        for cell in self.geo.index['river_cells']:
            self.assertEqual(self.geo.neighbors(cell),[])
            self.assertTrue(self.geo.terrain_at(cell)['major_river_cell'])

    def test_cell_position_roundtrip_and_boundary(self):
        for cell in self.geo.cells.values():
            self.assertEqual(self.geo.cell_at(*cell['center_wgs84']),cell['id'])
        with self.assertRaises(ValueError):
            self.geo.cell_at(*to_wgs84(547900,5600500))
        self.assertIsNone(self.geo._id_at(549500,5600500))
        self.assertEqual(self.geo._id_at(548000,5600000),'c-548000-5600000')

    def test_query_results_are_detached(self):
        key=next(iter(self.geo.cells))
        center=self.geo.cell_center(key)
        center['center_m'][0]=0
        edges=self.geo.road_edges(key)
        edges.clear()
        self.assertNotEqual(self.geo.cell_center(key)['center_m'][0],0)
        self.assertTrue(self.geo.road_edges(key))

    def mutate(self,name,change,rehash=True):
        path=self.root/name
        value=json.loads(path.read_text());change(value)
        path.write_text(json.dumps(value))
        if rehash:
            mp=self.root/'manifest.json'; m=json.loads(mp.read_text())
            m['files'][name]=hashlib.sha256(path.read_bytes()).hexdigest()
            mp.write_text(json.dumps(m))

    def test_checksum_rejects_tampered_topology(self):
        self.mutate('rules/topology.json',lambda t:t['edges'].clear(),rehash=False)
        with self.assertRaises(ContractError): MapGeoService(self.root)

    def test_sidecar_version_mismatch_rejected(self):
        self.mutate('rules/topology.json',lambda t:t.update(map_version='other'))
        with self.assertRaises(ContractError): MapGeoService(self.root)

    def test_road_endpoint_reference_rejected(self):
        self.mutate('rules/topology.json',lambda t:t['edges'][0].update(to_node='missing'))
        with self.assertRaises(ContractError): MapGeoService(self.root)

    def test_coordinate_disagreement_rejected(self):
        self.mutate('rules/grid.json',lambda t:t['cells'][0].update(center_wgs84=[9.70,50.55]))
        with self.assertRaises(ContractError): MapGeoService(self.root)

    def test_historical_closure_is_explicit_and_does_not_mutate_source(self):
        document={'entries':[dict(id='test-1989',classification='fictional_setting',
                     operation='close_roads',object_ids=['bridge-1'],source='synthetic test',
                     confidence='not_applicable',uncertainty='fixture, not historical data')]}
        result=apply_history(self.geo.topology,document)
        self.assertFalse(next(e for e in result['edges'] if e['id']=='bridge-1')['passable'])
        self.assertTrue(next(e for e in self.geo.topology['edges'] if e['id']=='bridge-1')['passable'])
        document['entries'][0]['object_ids']=['missing-road']
        with self.assertRaises(ValueError): apply_history(self.geo.topology,document)


class RealPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.geo=MapGeoService(ROOT/'maps/fulda-huenfeld')

    def test_real_package_and_landmarks(self):
        self.assertFalse(self.geo.manifest['synthetic'])
        self.assertGreater(len(self.geo.cells),500)
        for point in [(9.675,50.555),(9.765,50.671),(9.71169,50.58949),(9.7498,50.64872)]:
            self.assertIsNotNone(self.geo.cell_at(*point))

    def test_rendered_roads_match_rule_segments(self):
        display=json.loads((self.geo.root/'vector/roads.geojson').read_text())
        rendered={f['id']:f for f in display['features']}
        self.assertEqual(set(rendered),{e['id'] for e in self.geo.topology['edges'] if e['historical_visible']})
        for edge in self.geo.topology['edges']:
            if not edge['historical_visible']:
                self.assertFalse(edge['passable'])
                continue
            path=rendered[edge['id']]['geometry']['coordinates']
            for lonlat,key in zip(path,('from_node','to_node')):
                xy=to_utm32(*lonlat); expected=self.geo.topology['nodes'][edge[key]]['position_m']
                self.assertLess(((xy[0]-expected[0])**2+(xy[1]-expected[1])**2)**.5,.03)

    def test_historical_unknowns_are_explicit(self):
        history=json.loads((self.geo.root/'historical/revisions.json').read_text())
        self.assertTrue(history['review_complete'])
        self.assertFalse(history['exact_1989_reconstruction'])
        self.assertFalse(history['all_features_manually_verified'])
        self.assertEqual({e['classification'] for e in history['entries']},
                         {'confirmed_source','reasonable_estimate','fictional_setting'})
        self.assertTrue(all(self.geo.terrain_at(c)['historical_status']=='reasonable_estimate' for c in self.geo.cells))


if __name__=='__main__':
    unittest.main()
