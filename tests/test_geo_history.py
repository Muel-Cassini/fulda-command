import copy
import json
from pathlib import Path
import unittest

from tools.geo.history import apply_history
from tools.geo.service import MapGeoService

ROOT=Path(__file__).resolve().parents[1]


class HistoricalPolicyTests(unittest.TestCase):
    def entry(self,kind):
        return dict(id=kind,operation=kind,classification='reasonable_estimate',object_ids=['road'],
                    source='synthetic source',confidence='medium',uncertainty='not real history')

    def test_corridor_review_preserves_physical_blocks(self):
        source={'edges':[dict(id='edge',source_way_id='road',passable=False,
                    blocked_reasons=['historical_map_support_insufficient','unverified_water_crossing'])]}
        result=apply_history(source,{'entries':[self.entry('review_corridor')]})
        self.assertFalse(result['edges'][0]['passable'])
        self.assertEqual(result['edges'][0]['blocked_reasons'],['unverified_water_crossing'])
        self.assertEqual(len(source['edges'][0]['blocked_reasons']),2)

    def test_explicit_closure_wins_independent_of_entry_order(self):
        source={'edges':[dict(id='edge',source_way_id='road',passable=True,blocked_reasons=[])]}
        close,review=self.entry('close_roads'),self.entry('review_corridor')
        for entries in ([close,review],[review,close]):
            edge=apply_history(source,{'entries':entries})['edges'][0]
            self.assertFalse(edge['passable']);self.assertFalse(edge['historical_visible'])
            self.assertEqual(edge['historical_period_status'],'estimated_absent')

    def test_missing_evidence_and_duplicate_revisions_are_rejected(self):
        source={'edges':[dict(id='edge',source_way_id='road',passable=True,blocked_reasons=[])]}
        entry=self.entry('review_corridor');entry.pop('uncertainty')
        with self.assertRaises(ValueError):apply_history(source,{'entries':[entry]})
        entry=self.entry('review_corridor')
        with self.assertRaises(ValueError):apply_history(source,{'entries':[entry,entry]})


class HistoricalPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=ROOT/'maps/fulda-huenfeld';cls.geo=MapGeoService(cls.root)

    def test_six_actual_source_epochs_not_generic_time_layer(self):
        catalog=json.loads((self.root/'historical/sources.json').read_text())
        self.assertEqual({s['sheet'] for s in catalog['sheets']},{5323,5324,5325,5423,5424,5425})
        self.assertTrue(all(s['correction_year']==1986 and s['edition_year'] in (1988,1989) for s in catalog['sheets']))
        self.assertTrue(all('zero-2-0' in s['rights'] for s in catalog['sheets']))
        source=json.loads((self.root/'historical/source.json').read_text())
        self.assertEqual(source['coverage_fraction'],1.0)
        self.assertFalse(source['exact_1989_survey'])

    def test_explicit_future_bypass_hidden_and_blocked(self):
        for identifier in ['hist-remove-b84-northern-bypass','hist-remove-b458-dipperz-bypass']:
            edges=[e for e in self.geo.topology['edges'] if e.get('historical_review_id')==identifier]
            self.assertGreater(len(edges),0)
            self.assertTrue(all(not e['historical_visible'] and not e['passable'] and e['historical_period_status']=='confirmed_absent' for e in edges))

    def test_surviving_old_road_is_restored_with_historical_identity(self):
        edges=[e for e in self.geo.topology['edges'] if e['source_way_id']=='hist-1989-osm-w1245343151']
        self.assertGreater(len(edges),0)
        self.assertTrue(all(e['highway']=='primary' and e['historical_status']=='reasonable_estimate' for e in edges))
        self.assertTrue(any(e['passable'] for e in edges))

    def test_manual_crossing_observations_do_not_claim_load_ratings(self):
        review=json.loads((self.root/'historical/crossing-review.json').read_text())
        self.assertEqual(len(review['records']),13)
        self.assertEqual(sum(r['target_year_status']=='confirmed_absent' for r in review['records']),1)
        self.assertTrue(all(r['engineering_status'].startswith('unknown') for r in review['records']))

    def test_full_render_and_exclusion_partition_has_no_hidden_fast_roads(self):
        visible=json.loads((self.root/'vector/roads.geojson').read_text())['features']
        excluded=json.loads((self.root/'historical/excluded-roads.geojson').read_text())['features']
        a,b={e['id'] for e in visible},{e['id'] for e in excluded}
        self.assertFalse(a&b)
        self.assertEqual(a|b,{e['id'] for e in self.geo.topology['edges']})
        self.assertTrue(all(not e['properties']['passable'] for e in excluded))

    def test_historical_terrain_replaces_modern_masks_with_explicit_provenance(self):
        details=self.geo.index['terrain_details']
        self.assertTrue(all(d['historical_source_sheets'] and d['historical_coverage']>=.98 for d in details.values()))
        self.assertTrue(any(abs(d['landcover_fractions']['town']-d['modern_landcover_fractions']['town'])>.2 for d in details.values()))
        self.assertTrue(all(d['historical_status']=='reasonable_estimate' for d in details.values()))

    def test_post1994_pond_not_exported_as_1989_water(self):
        water=json.loads((self.root/'vector/water.geojson').read_text())
        self.assertNotIn('osm-w23793946',{f['id'] for f in water['features']})


if __name__=='__main__':unittest.main()
