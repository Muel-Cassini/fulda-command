"""《缺口》富尔达篇演示包：本地 AI、叙事 sidecar 与基本可运行性。"""
from pathlib import Path
import tempfile
import unittest

from campaign.host import M3Host
from campaign.space import SpatialMap
from scenario.package import load_bundle

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'scenarios' / 'fulda-gap'
MAP_ROOT = ROOT / 'maps' / 'fulda-huenfeld'


class GapScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.space = SpatialMap.from_package(MAP_ROOT)

    def test_package_and_narrative_are_complete(self):
        scenario, sidecars = load_bundle(PACKAGE, self.space)
        self.assertEqual(scenario['id'], 'fulda-gap-1989')
        self.assertEqual(len(scenario['units']), 24)
        self.assertEqual(len(scenario['reinforcements']), 14)
        self.assertEqual(len(scenario['objectives']), 7)
        self.assertEqual(scenario['profile']['max_phases'], 8)
        self.assertEqual(scenario['profile']['score_to_win'], 80)
        import json
        narrative = json.loads((PACKAGE / 'narrative.json').read_text(encoding='utf-8'))
        self.assertTrue(narrative['fixed'])
        self.assertEqual(len(narrative['acts']), 8)
        self.assertTrue(narrative['finale']['text'])
        self.assertIn('B02', narrative['acts'][0]['text'] + narrative['acts'][1]['text'])
        self.assertIn('增援', narrative['finale']['text'] + narrative['acts'][-1]['text'])

    def test_local_rules_ai_can_advance_the_package(self):
        with tempfile.TemporaryDirectory() as td:
            host = M3Host(ROOT, Path(td) / 'gap.sqlite3', scenario_path=PACKAGE / 'scenario.json')
            result = host.commands.auto_turn('blue', 'intent', max_actions=2)
            self.assertEqual(result['end']['status'], 'executed')
            self.assertTrue(host.state('blue')['units'])
            self.assertIsNotNone(host.narrative())


if __name__ == '__main__':
    unittest.main()
