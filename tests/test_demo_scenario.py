"""Presentation scenario package and the scripted demo flow."""
import json
import tempfile
from pathlib import Path
import unittest

from campaign.host import M3Host
from scenario.package import load_bundle
from campaign.space import SpatialMap

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'scenarios' / 'fulda-demo'
BLUE = {'side': 'blue', 'mode': 'manual', 'role': 'player'}


class DemoScenarioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.space = SpatialMap.from_package(ROOT / 'maps' / 'fulda-huenfeld')
        self.host = M3Host(ROOT, Path(self.temp.name) / 'demo.sqlite3',
                           scenario_path=PACKAGE / 'scenario.json')

    def tearDown(self):
        self.temp.cleanup()

    def act(self, kind, unit_ids, target=None, constraints=None, command='demo'):
        state = self.host.state('blue')
        action = {'command_id': command + '-' + str(state['revision']),
                  'expected_revision': state['revision'], 'kind': kind, 'unit_ids': unit_ids}
        if target is not None:
            action['target'] = target
        if constraints is not None:
            action['constraints'] = constraints
        return self.host.submit(BLUE, action)

    def test_package_is_valid_and_events_use_real_road_cells(self):
        scenario, sidecars = load_bundle(PACKAGE, self.space)
        self.assertEqual(scenario['id'], 'fulda-demo-huenfeld-1989')
        self.assertEqual(len(scenario['units']), 22)
        self.assertEqual(len(scenario['objectives']), 6)
        self.assertEqual(len(scenario['reinforcements']), 8)
        self.assertEqual(scenario['profile']['score_to_win'], 60)
        self.assertEqual(scenario['profile']['max_phases'], 6)
        self.assertTrue(scenario['synthetic'])
        events = sidecars['events.json']['events']
        self.assertEqual(len(events), 4)
        for event in events:
            for cell_id in event.get('scope') or []:
                self.assertIn(cell_id, self.space.road_cells)
        self.assertEqual(len(self.host.event_library), 4)

    def test_reset_restarts_the_installed_scenario(self):
        self.host.update_settings(self.host.revision, {'difficulty': 'hard', 'autonomy': False})
        revision = self.host.revision
        self.act('recon', ['B01'], command='recon')
        result = self.host.reset(self.host.revision)
        self.assertTrue(result['ok'])
        self.assertGreater(result['revision'], revision)
        state = self.host.store.read()
        self.assertEqual(state['campaign']['settings']['difficulty'], 'hard')
        self.assertFalse(state['campaign']['settings']['autonomy'])
        self.assertEqual(state['world']['revision'], result['revision'])
        self.assertEqual(len(state['world']['contacts']['blue']), 0)
        self.assertEqual(len(state['world']['battles']), 0)
        self.assertEqual(len(state['world']['history']), 1)
        self.assertEqual({unit['id'] for unit in state['world']['units']}, {unit['id'] for unit in self.host.scenario['units']})

    def test_ai_can_submit_a_player_battle(self):
        self.act('recon', ['B01'], command='recon')
        state = self.host.state('blue')
        target = next(o for o in state['objectives'] if o['id'] == 'OBJ-HUENFELD')['cell_id']
        self.act('prepare_battle', ['B02'], {'cell_id': target}, command='prepare')
        self.host.commands.submit_pending_battles('red')
        battle = self.host.battle_list('blue')[0]
        self.assertFalse(battle['own_submitted'])
        result = self.host.commands.submit_battle('blue', battle['id'])
        self.assertTrue(result)
        view = self.host.battle_list('blue')[0]
        self.assertEqual(view['status'], 'resolved')
        self.assertEqual(view['winner'], 'blue')

    def test_presentation_flow_reaches_nato_victory(self):
        self.act('recon', ['B01'], command='recon')
        state = self.host.state('blue')
        target = next(o for o in state['objectives'] if o['id'] == 'OBJ-HUENFELD')['cell_id']
        self.assertTrue(any(target in self.space.near_contact(c) for c in state['contacts']))

        self.act('prepare_battle', ['B02'], {'cell_id': target}, command='prepare')
        self.host.commands.submit_pending_battles('red')
        battle = self.host.battle_list('blue')[0]
        self.assertFalse(battle['own_submitted'])
        self.assertTrue(battle['enemy_submitted'])
        self.act('submit_force', ['B02'], {'battle_id': battle['id']},
                 {'support_ids': ['B01'], 'artillery_ids': ['B03']}, command='submit')
        resolved = self.host.battle_list('blue')[0]
        self.assertEqual(resolved['status'], 'resolved')
        self.assertEqual(resolved['winner'], 'blue')
        self.assertEqual(resolved['destroyed']['red'], 1)
        self.assertGreater(resolved['snapshots']['before']['B02']['equipment'], resolved['snapshots']['after']['B02']['equipment'])
        global_battle = next(item for item in self.host.battle_list_global() if item['id'] == battle['id'])
        self.assertIn('R11', global_battle['snapshots']['before'])
        self.assertEqual(global_battle['snapshots']['after']['R11']['status'], 'destroyed')
        self.assertGreater(sum(resolved['losses']['blue'].values()), 0)
        self.assertGreater(sum(resolved['losses']['red'].values()), 0)
        world = self.host.store.read()['world']
        remnant = next(unit for unit in world['units'] if unit['id'] == 'R11')
        self.assertEqual(remnant['status'], 'destroyed')
        self.assertEqual(sum(remnant['equipment'].values()), 0)

        # Refresh the stale contact before advancing into the objective cell.
        self.act('recon', ['B01'], command='recon-again')
        self.act('move', ['B02'], {'cell_id': target}, command='move')
        self.assertEqual(self.host.state('blue')['control'][target], 'blue')

        self.act('end_side', [], command='end-blue-1')
        self.host.commands.auto_turn('red', 'manual', max_actions=4)
        state = self.host.state('blue')
        self.assertEqual(state['clock']['phase_index'], 1)
        scores = self.host.store.read()['world']['scores']
        self.assertEqual(scores, {'blue': 15, 'red': 2})
        self.assertEqual(self.host.store.read()['campaign']['victory']['winner'], 'pending')
        ids = {unit['id'] for unit in self.host.store.read()['world']['units']}
        self.assertIn('B10', ids)

        self.act('end_side', [], command='end-blue-2')
        self.host.commands.auto_turn('red', 'manual', max_actions=4)
        self.assertEqual(self.host.store.read()['world']['scores'], {'blue': 30, 'red': 4})
        self.assertEqual(self.host.store.read()['campaign']['victory']['winner'], 'pending')

        self.act('end_side', [], command='end-blue-3')
        self.host.commands.auto_turn('red', 'manual', max_actions=4)
        self.assertEqual(self.host.store.read()['world']['scores'], {'blue': 45, 'red': 6})
        self.assertEqual(self.host.store.read()['campaign']['victory']['winner'], 'pending')

        self.act('end_side', [], command='end-blue-4')
        self.host.commands.auto_turn('red', 'manual', max_actions=4)
        self.assertEqual(self.host.store.read()['world']['scores'], {'blue': 60, 'red': 8})
        self.assertEqual(self.host.store.read()['campaign']['victory'],
                         {'winner': 'blue', 'reason': 'score_threshold'})
        finished = self.host.commands.auto_turn('red', 'intent')
        self.assertEqual(finished['end']['status'], 'finished')
        self.assertEqual(self.host.commands.end_side('red')['status'], 'finished')


if __name__ == '__main__':
    unittest.main()
