"""M5 command planner, advisor read-only policy and communications queue."""
import copy
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from campaign.fixtures import demo_scenario, demo_space
from campaign.host import M3Host
from campaign.units import template


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.space = demo_space()
        self.scenario = demo_scenario(self.space)
        for unit in self.scenario['units']:
            unit['equipment'] = template('armor' if unit['side'] == 'red' else 'recon')
            unit['ap'] = 4
        self.host = M3Host('.', Path(self.temp.name) / 'm3.sqlite', space=self.space, scenario=self.scenario)

    def tearDown(self):
        self.temp.cleanup()

    def test_advisor_plan_is_read_only_and_has_previews(self):
        before = self.host.state('blue')['revision']
        plan = self.host.commands.advisor('blue', '守住目标')
        self.assertEqual(self.host.state('blue')['revision'], before)
        self.assertGreaterEqual(len(plan['actions']), 1)
        self.assertTrue(all('preview' in item for item in plan['actions']))
        self.assertIn('未执行', plan['summary'])

    def test_auto_turn_executes_actions_and_ends_side(self):
        result = self.host.commands.auto_turn('blue')
        self.assertEqual(result['side'], 'blue')
        self.assertFalse(result['communications_delayed'])
        self.assertEqual(self.host.state('blue')['clock']['active_side'], 'red')
        self.assertTrue(result['results'])
        self.assertIn('status', result['end'])

    def test_auto_turn_can_prepare_submit_and_resolve_a_battle(self):
        scenario = copy.deepcopy(self.scenario)
        scenario['units'][0]['cell_id'] = 'c-548500-5601000'
        scenario['units'][2]['cell_id'] = 'c-549000-5601000'
        scenario['positions']['blue-1'] = {'kind': 'offroad'}
        scenario['positions']['red-1'] = {'kind': 'offroad'}
        host = M3Host('.', Path(self.temp.name) / 'battle.sqlite', space=self.space, scenario=scenario)
        world = host.store.read()['world']
        host.store.submit({'side': 'blue', 'mode': 'manual', 'role': 'player'},
                          {'command_id': 'recon-before-ai', 'expected_revision': world['revision'],
                           'kind': 'recon', 'unit_ids': ['blue-1']})
        result = host.commands.auto_turn('blue', 'intent')
        battles = host.store.read()['world']['battles']
        self.assertTrue(battles)
        self.assertTrue(any(b['status'] == 'resolved' for b in battles))
        self.assertTrue(any(item.get('action', {}).get('kind') == 'prepare_battle' for item in result['results']))

    def test_low_communications_queues_actions_persistently(self):
        self.scenario['profile']['communications_permille'] = 800
        # Reinitialize with the lower communications profile.
        self.host = M3Host('.', Path(self.temp.name) / 'low.sqlite', space=self.space, scenario=self.scenario)
        result = self.host.commands.auto_turn('blue')
        self.assertTrue(result['communications_delayed'])
        self.assertTrue(any(item.get('queued') for item in result['results']))
        queued = self.host.store.pending_commands('blue')
        self.assertTrue(queued)
        # A new host instance reads the queue from the same SQLite state.
        reopened = M3Host('.', Path(self.temp.name) / 'low.sqlite', space=self.space, scenario=self.scenario)
        self.assertTrue(reopened.store.pending_commands('blue'))

    def test_intent_risk_changes_battle_willingness(self):
        scenario = copy.deepcopy(self.scenario)
        scenario['units'][0]['cell_id'] = 'c-548500-5601000'
        scenario['units'][2]['cell_id'] = 'c-549000-5601000'
        scenario['positions']['blue-1'] = {'kind': 'offroad'}
        scenario['positions']['red-1'] = {'kind': 'offroad'}
        host = M3Host('.', Path(self.temp.name) / 'risk.sqlite', space=self.space, scenario=scenario)
        world = host.store.read()['world']
        host.store.submit({'side': 'blue', 'mode': 'manual', 'role': 'player'},
                          {'command_id': 'recon-risk', 'expected_revision': world['revision'],
                           'kind': 'recon', 'unit_ids': ['blue-1']})
        low = host.commands.plan('blue', {'risk': 'low', 'target': scenario['units'][2]['cell_id']})
        high = host.commands.plan('blue', {'risk': 'high', 'target': scenario['units'][2]['cell_id']})
        self.assertFalse(any(item['action']['kind'] == 'prepare_battle' for item in low['actions']))
        self.assertTrue(any(item['action']['kind'] == 'prepare_battle' for item in high['actions']))
        banned = host.commands.plan('blue', {'risk': 'high', 'prohibitions': '不主动交战', 'target': scenario['units'][2]['cell_id']})
        self.assertFalse(any(item['action']['kind'] == 'prepare_battle' for item in banned['actions']))
        reserved = host.commands.plan('blue', {'risk': 'high', 'reserve_ap': 4, 'target': scenario['units'][2]['cell_id']})
        self.assertFalse(any(item['action']['kind'] == 'prepare_battle' for item in reserved['actions']))
        wrong_target = host.commands.plan('blue', {'risk': 'high', 'target': scenario['units'][1]['cell_id']})
        self.assertFalse(any(item['action']['kind'] == 'prepare_battle' for item in wrong_target['actions']))
        fake = {'summary':'model battle','actions':[{'unit_id':'blue-1','kind':'prepare_battle','target':scenario['units'][2]['cell_id']}]}
        with patch('command.service.ai.available', return_value=True), patch('command.model.ai.call', return_value=fake):
            model_low = host.commands.plan('blue', {'risk':'low'}, cfg={'base_url':'http://local','model':'x','enabled':True})
        self.assertFalse(any(item['action']['kind'] == 'prepare_battle' for item in model_low['actions']))
        with patch('command.service.ai.available', return_value=True), patch('command.model.ai.call', return_value=fake):
            model_wrong = host.commands.plan('blue', {'risk':'high','target':scenario['units'][1]['cell_id']}, cfg={'base_url':'http://local','model':'x','enabled':True})
        self.assertFalse(any(item['action']['kind'] == 'prepare_battle' for item in model_wrong['actions']))
        move_fake = {'summary':'model move','actions':[{'unit_id':'blue-1','kind':'move','target':scenario['units'][2]['cell_id']}]}
        with patch('command.service.ai.available', return_value=True), patch('command.model.ai.call', return_value=move_fake):
            model_no_move = host.commands.plan('blue', {'risk':'high','prohibitions':'不移动'}, cfg={'base_url':'http://local','model':'x','enabled':True})
        self.assertFalse(any(item['action']['kind'] == 'move' for item in model_no_move['actions']))
        with patch('command.service.ai.available', return_value=True), patch('command.model.ai.call', return_value=move_fake):
            model_reserve = host.commands.plan('blue', {'risk':'high','reserve_ap':4}, cfg={'base_url':'http://local','model':'x','enabled':True})
        self.assertFalse(any(item['action']['kind'] == 'move' for item in model_reserve['actions']))

    def test_structured_intent_constrains_plan_and_records_rejection(self):
        state = self.host.state('blue')
        target = state['objectives'][0]['cell_id']
        plan = self.host.commands.plan('blue', {'text':'守住目标','target':target,'reserve_ap':0,'risk':'low'})
        self.assertTrue(plan['actions'])
        for item in plan['actions']:
            cell = item['action'].get('target', {}).get('cell_id')
            self.assertIn(cell, (None, target))
        blocked = self.host.commands.plan('blue', {'text':'只在目标格','target':target,'reserve_ap':4,'risk':'low'})
        self.assertTrue(all(item['action'].get('target', {}).get('cell_id') in (None, target) for item in blocked['actions']))
        self.assertGreaterEqual(len(blocked.get('rejected', [])), 1)

    def test_model_plan_is_validated_and_falls_back(self):
        usage = {'calls':0,'input_tokens':0,'output_tokens':0,'failures':0}
        fake = {'summary':'模型建议侦察','actions':[{'unit_id':'blue-1','kind':'recon'}]}
        with patch('command.service.ai.available', return_value=True), \
             patch('command.model.ai.call', return_value=fake):
            plan = self.host.commands.plan('blue', '', cfg={'base_url':'http://local','model':'x','enabled':True}, usage=usage)
        self.assertEqual(plan['role'], 'model_ai')
        self.assertTrue(plan['actions'])
        self.assertIn(plan['actions'][0]['action']['kind'], ('recon','hold','defend','move','resupply'))
        bad = {'summary':'非法单位','actions':[{'unit_id':'not-a-unit','kind':'move','target':'c-0'}]}
        with patch('command.service.ai.available', return_value=True), \
             patch('command.model.ai.call', return_value=bad):
            fallback = self.host.commands.plan('blue', '', cfg={'base_url':'http://local','model':'x','enabled':True}, usage=usage)
        self.assertTrue(fallback['actions'])
        self.assertNotEqual(fallback.get('role'), 'model_ai')

    def test_autonomous_resupply_records_deviation(self):
        with self.host.store.transaction() as db:
            state = self.host.store.read(db)
            unit = state['world']['units'][0]
            unit['ammo'] = 5
            unit['fuel'] = 5
            unit['organization'] = 20
            unit['authority'] = 'preserve'
            state['world']['reports']['blue'] = [dict(u) for u in state['world']['units'] if u['side'] == 'blue']
            self.host.store.write(db, state)
        plan = self.host.commands.plan('blue')
        self.assertTrue(plan['actions'])
        kinds = [item['action']['kind'] for item in plan['actions']]
        self.assertIn('resupply', kinds)
        result = self.host.commands.auto_turn('blue')
        self.assertTrue(result['results'])
        deviations = self.host.state('blue')['deviations']
        self.assertTrue(any('整补' in item.get('intent', '') or '保全' in item.get('intent', '')
                            for item in deviations))
        item = next(item for item in deviations if item['reason_code'] == 'autonomous_resupply')
        self.assertLessEqual(item['ap_delta'], 0)
        self.assertTrue(item['known_contact_ids'] == [] or isinstance(item['known_contact_ids'], list))
        self.assertIn(item['communications'], ('connected', 'delayed'))

    def test_communications_and_capability_deviations_are_structured(self):
        self.scenario['profile']['communications_permille'] = 800
        host = M3Host('.', Path(self.temp.name) / 'structured.sqlite', space=self.space, scenario=self.scenario)
        result = host.commands.auto_turn('blue')
        self.assertTrue(result['communications_delayed'])
        deviations = host.state('blue')['deviations']
        delayed = [item for item in deviations if item['reason_code'] == 'communications']
        self.assertTrue(delayed)
        self.assertEqual(delayed[0]['communications'], 'delayed')
        self.assertGreater(delayed[0]['minutes_delta'], 0)
        self.assertEqual(delayed[0]['report_delay_minutes'], delayed[0]['minutes_delta'])
        self.assertIsInstance(delayed[0]['known_contact_ids'], list)
        host.commands._deviation('blue', {'command_id':'cap-check','kind':'move'}, 'AP 不足，无法移动',
                                 'intent', 'preserve')
        capability = [item for item in host.state('blue')['deviations'] if item['command_id'] == 'cap-check']
        self.assertTrue(capability)
        self.assertEqual(capability[0]['reason_code'], 'capability')
        self.assertEqual(capability[0]['actual_action'], 'move')
        self.assertIn(capability[0]['authority'], ('none', 'preserve', 'mission'))

    def test_intent_allowed_area_constrains_targets(self):
        state = self.host.state('blue')
        target = state['objectives'][0]['cell_id']
        intent = {'text':'只在授权区域','target':target,'priority':'high','allowed_cells':[target],'risk':'medium'}
        plan = self.host.commands.plan('blue', intent)
        self.assertEqual(plan['intent']['priority'], 'high')
        for item in plan['actions']:
            cell = item['action'].get('target', {}).get('cell_id')
            self.assertIn(cell, (None, target))



if __name__ == '__main__':
    unittest.main()
