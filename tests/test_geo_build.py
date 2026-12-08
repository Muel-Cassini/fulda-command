"""Build-only topology checks. Player/runtime test suite needs no GIS install."""
import importlib.util
import unittest

HAS_GIS=all(importlib.util.find_spec(name) is not None for name in ('shapely','pyproj','rasterio','PIL','numpy','scipy'))


@unittest.skipUnless(HAS_GIS,'GIS build dependencies are optional; install tools/geo/requirements-build.txt')
class BuilderTopologyTests(unittest.TestCase):
    def graph(self,bridge=False,culvert=False):
        from tools.geo.build import road_graph
        from shapely.geometry import LineString
        xy={1:(548250,5600250),2:(549250,5600250)}
        ways=[{'id':5,'nodes':[1,2],'tags':{'highway':'primary','bridge':'yes' if bridge else 'no'}}]
        rivers=[dict(id='river',geometry=LineString([(548750,5600000),(548750,5601500)]),
                     tags={'waterway':'river','tunnel':'culvert' if culvert else 'no'})]
        return road_graph(ways,xy,[548000,5600000,549500,5601500],500,rivers,
                          dict(map_id='test',map_version='1'))[0]

    def test_builder_splits_ports_and_authorizes_only_tagged_bridge(self):
        graph=self.graph(bridge=True)
        self.assertEqual(len(graph['edges']),3)
        self.assertEqual(sum(e['length_m'] for e in graph['edges']),1000)
        self.assertEqual(graph['edges'][0]['to_node'],graph['edges'][1]['from_node'])
        self.assertEqual(graph['edges'][1]['to_node'],graph['edges'][2]['from_node'])
        self.assertTrue(all(e['passable'] for e in graph['edges']))
        self.assertEqual(len({e['cell_id'] for e in graph['edges']}),3)

    def test_builder_missing_bridge_blocks_and_culvert_allows(self):
        blocked=[e for e in self.graph()['edges'] if not e['passable']]
        self.assertEqual(len(blocked),1)
        self.assertIn('unverified_water_crossing',blocked[0]['blocked_reasons'])
        self.assertTrue(all(e['passable'] for e in self.graph(culvert=True)['edges']))

    def test_builder_preserves_grade_separated_identity(self):
        from tools.geo.build import road_graph
        xy={1:(548600,5600250),2:(548900,5600250),3:(548750,5600100),4:(548750,5600400)}
        ways=[dict(id=10,nodes=[1,2],tags={'highway':'primary','bridge':'yes','layer':'1'}),
              dict(id=11,nodes=[3,4],tags={'highway':'secondary','layer':'0'})]
        graph,_=road_graph(ways,xy,[548000,5600000,549500,5601500],500,[],dict(map_id='test',map_version='1'))
        self.assertEqual(len(graph['nodes']),4)
        self.assertEqual(len(graph['edges']),2)
        a,b=graph['edges']
        self.assertFalse({a['from_node'],a['to_node']} & {b['from_node'],b['to_node']})

    def test_direction_access_and_specific_override(self):
        from tools.geo.build import direction,access_allowed
        self.assertEqual(direction({'highway':'motorway'}),'forward')
        self.assertEqual(direction({'highway':'primary','oneway':'-1'}),'backward')
        self.assertEqual(direction({'junction':'roundabout','oneway':'no'}),'both')
        self.assertFalse(access_allowed({'access':'private'}))
        self.assertTrue(access_allowed({'access':'no','motor_vehicle':'yes'}))
        self.assertFalse(access_allowed({'access:conditional':'yes @ (06:00-18:00)'}))

    def test_multipolygon_inner_ring_stays_a_hole(self):
        from tools.geo.build import osm_geometries
        from pyproj import Transformer
        from shapely.geometry import box
        # Identity CRS to isolate ring assembly; this is deliberately synthetic.
        points={1:(0,0),2:(4,0),3:(4,4),4:(0,4),5:(1,1),6:(3,1),7:(3,3),8:(1,3)}
        data={'elements':[dict(type='node',id=i,lon=p[0],lat=p[1]) for i,p in points.items()]+[
            dict(type='way',id=1,nodes=[1,2,3,4,1]),dict(type='way',id=2,nodes=[5,6,7,8,5]),
            dict(type='relation',id=3,tags={'type':'multipolygon','landuse':'forest'},members=[
                dict(type='way',ref=1,role='outer'),dict(type='way',ref=2,role='inner')])]}
        _,_,_,polygons,_,rejected=osm_geometries(data,Transformer.from_crs(4326,4326,always_xy=True),box(0,0,4,4))
        self.assertEqual(rejected,[])
        self.assertEqual(len(polygons),1)
        self.assertAlmostEqual(polygons[0]['geometry'].area,12)

    def test_simplification_keeps_junction_and_water_approach(self):
        from tools.geo.build import simplify_road_ways
        from shapely.geometry import LineString
        xy={1:(0,0),2:(10,1),3:(20,0),4:(30,1),5:(40,0),6:(20,20)}
        ways=[dict(id=1,nodes=[1,2,3,4,5],tags={'highway':'primary'}),
              dict(id=2,nodes=[3,6],tags={'highway':'secondary'})]
        simple=simplify_road_ways(ways,xy,5)
        self.assertEqual(simple[0]['nodes'],[1,3,5])
        protected=simplify_road_ways(ways,xy,5,[{'geometry':LineString([(11,-10),(11,10)])}])
        self.assertIn(2,protected[0]['nodes'])
        self.assertIn(3,protected[0]['nodes'])

    def test_historical_reference_panels_are_lossless_local_textures(self):
        import json
        from pathlib import Path
        from PIL import Image
        root=Path(__file__).resolve().parents[1]/'maps/fulda-huenfeld'
        source=json.loads((root/'historical/source.json').read_text())
        images=source['images'];self.assertEqual(len(images),4)
        for item in images:
            with Image.open(root/item['url']) as im:
                self.assertEqual(im.size,(item['width'],item['height']))
                self.assertLessEqual(max(im.size),4096)
                self.assertEqual(im.mode,'RGBA')
        # Adjacent image boundaries must be exactly the same shared corners.
        self.assertEqual(images[0]['coordinates'][1],images[1]['coordinates'][0])
        self.assertEqual(images[0]['coordinates'][2],images[1]['coordinates'][3])
        self.assertEqual(images[0]['coordinates'][3],images[2]['coordinates'][0])
        self.assertEqual(images[1]['coordinates'][2],images[3]['coordinates'][1])


if __name__=='__main__':
    unittest.main()
