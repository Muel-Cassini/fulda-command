"""M4 multi-unit Battle, support eligibility and retreat application."""
import copy
import tempfile
from pathlib import Path
import unittest

from campaign.fixtures import demo_scenario, demo_space
from campaign.store import M3CampaignStore
from campaign.units import power, template

BLUE = {'side': 'blue', 'mode': 'manual', 'role': 'player'}
RED = {'side': 'red', 'mode': 'manual', 'role': 'player'}


class BattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.space = demo_space()
        self.scenario = demo_scenario(self.space)
        key = lambda x, y: f'c-{548000 + x * 500}-{5600000 + y * 500}'
        self.key = key
        # Adjacent blue/red companies with real M4 equipment components.
        self.scenario['units'][0]['cell_id'] = key(1, 2)   # blue-1
        self.scenario['units'][2]['cell_id'] = key(2, 2)   # red-1
        self.scenario['units'][1]['cell_id'] = key(0, 1)   # blue support
        self.scenario['units'][1]['equipment'] = template('armor')
        for unit in self.scenario['units']:
            if unit['id'] == 'blue-1':
                unit['equipment'] = template('recon')
            elif unit['id'] == 'red-1':
                unit['equipment'] = template('armor')
            unit['ap'] = 4
            unit['status'] = 'ready'
        for uid in [u['id'] for u in self.scenario['units']]:
            self.scenario['positions'][uid] = {'kind': 'offroad'}
            self.scenario['unit_profiles'][uid] = {'mobility': 'tracked', 'ammo_capacity': 100, 'fuel_capacity': 100}
        self.store = M3CampaignStore(Path(self.temp.name) / 'm3.sqlite', self.space, self.scenario)

    def tearDown(self):
        self.temp.cleanup()

    def act(self, actor, kind, ids, target=None, command='cmd', revision=None):
        world = self.store.read()['world']
        action = {'command_id': command + '-' + str(world['revision']),
                  'expected_revision': world['revision'] if revision is None else revision,
                  'kind': kind, 'unit_ids': ids}
        if target is not None:
            action['target'] = target
        return self.store.submit(actor, action)

    def prepare(self):
        self.act(BLUE, 'recon', ['blue-1'], command='recon')
        result = self.act(BLUE, 'prepare_battle', ['blue-1'], {'cell_id': self.key(2, 2)}, command='prepare')
        battle = self.store.read()['world']['battles'][0]
        return battle['id']

    def test_battle_state_machine_losses_and_retreat(self):
        battle_id = self.prepare()
        world = self.store.read()['world']
        battle = next(b for b in world['battles'] if b['id'] == battle_id)
        self.assertEqual(battle['status'], 'preparing')
        self.assertEqual(battle['forces']['blue'], ['blue-1'])
        self.assertEqual(battle['forces']['red'], ['red-1'])
        view = self.store.battle_view('blue', battle_id)
        self.assertFalse(view['enemy_submitted'])
        self.assertEqual(view['winner'], 'pending')
        self.assertIn('own_units', view)
        self.assertEqual(self.store.battle_list('blue')[0]['id'], battle_id)

        self.act(BLUE, 'submit_force', ['blue-1'], {'battle_id': battle_id}, command='submit-blue')
        self.act(RED, 'submit_force', ['red-1'], {'battle_id': battle_id}, command='submit-red')
        state = self.store.read()
        battle = next(b for b in state['world']['battles'] if b['id'] == battle_id)
        self.assertEqual(battle['status'], 'resolved')
        self.assertIn(battle['result']['winner'], ('blue', 'red', 'draw'))
        self.assertGreater(sum(battle['result']['losses']['blue'].values()) +
                           sum(battle['result']['losses']['red'].values()), 0)
        blue = next(u for u in state['world']['units'] if u['id'] == 'blue-1')
        red = next(u for u in state['world']['units'] if u['id'] == 'red-1')
        self.assertLess(sum(blue['equipment'].values()) + sum(red['equipment'].values()),
                        sum(template('recon').values()) + sum(template('armor').values()))
        self.assertIn(blue['status'], ('disordered', 'retreating', 'destroyed'))
        resolved_view = self.store.battle_view('blue', battle_id)
        self.assertIn(resolved_view['winner'], ('blue', 'red', 'draw'))
        self.assertIn('blue', resolved_view['losses'])
        self.assertTrue(resolved_view['own_units'])
        self.assertTrue(state['campaign']['battle_results_applied'])
        self.assertGreaterEqual(blue['fatigue'], 5)
        self.assertLessEqual(blue['organization'], 100)
        self.assertLess(blue['ammo'], 80)

    def test_support_eligibility_and_submission_privacy(self):
        battle_id = self.prepare()
        world = self.store.read()['world']
        battle = next(b for b in world['battles'] if b['id'] == battle_id)
        # blue support unit is two cells away from the battle cell in this demo.
        eligible = self.store.rules.battles.eligible(world, 'blue', battle)
        self.assertIn('blue-1', eligible['forces'])
        self.assertIn('blue-reserve', eligible['support'])
        action = {'command_id': 'submit-support', 'expected_revision': world['revision'],
                  'kind': 'submit_force', 'unit_ids': ['blue-1'], 'target': {'battle_id': battle_id},
                  'constraints': {'support_ids': ['blue-reserve']}}
        preview = self.store.preview(BLUE, action)
        self.assertEqual(preview['estimated_ap'], 0)
        self.store.submit(BLUE, action)
        red_view = self.store.battle_view('red', battle_id)
        # Red sees only its own submission flag and forces; not blue's private list.
        self.assertEqual(red_view['own_forces'], ['red-1'])
        self.assertNotIn('blue-1', red_view['own_forces'])
        self.assertFalse(red_view['own_submitted'])
        # Submitting the same side again is rejected rather than silently replacing forces.
        with self.assertRaises(ValueError):
            self.store.submit(BLUE, {**action, 'command_id': 'submit-again', 'expected_revision': self.store.read()['world']['revision']})

    def test_ammunition_changes_power_and_is_consumed(self):
        unit = {'equipment': template('armor'), 'organization': 90, 'fatigue': 5, 'ammo': 100, 'fuel': 100}
        empty = {**unit, 'ammo': 0}
        self.assertGreater(power(unit, ammo_capacity=100), power(empty, ammo_capacity=100))
        battle_id = self.prepare()
        before = self.store.read()['world']['units']
        before_blue = next(u for u in before if u['id'] == 'blue-1')['ammo']
        self.act(BLUE, 'submit_force', ['blue-1'], {'battle_id': battle_id}, command='ammo-blue')
        self.act(RED, 'submit_force', ['red-1'], {'battle_id': battle_id}, command='ammo-red')
        after = next(u for u in self.store.read()['world']['units'] if u['id'] == 'blue-1')['ammo']
        self.assertLess(after, before_blue)

    def test_difficulty_is_asymmetric_for_the_configured_side(self):
        def run(difficulty, name):
            store = M3CampaignStore(Path(self.temp.name) / (name + '.sqlite'), self.space, self.scenario)
            store.update_settings(store.read()['world']['revision'], {'difficulty': difficulty, 'difficulty_side': 'blue'})
            world = store.read()['world']
            store.submit(BLUE, {'command_id': 'recon-' + name, 'expected_revision': world['revision'],
                                'kind': 'recon', 'unit_ids': ['blue-1']})
            world = store.read()['world']
            store.submit(BLUE, {'command_id': 'prepare-' + name, 'expected_revision': world['revision'],
                                'kind': 'prepare_battle', 'unit_ids': ['blue-1'], 'target': {'cell_id': self.key(2, 2)}})
            battle_id = store.read()['world']['battles'][0]['id']
            world = store.read()['world']
            store.submit(BLUE, {'command_id': 'blue-' + name, 'expected_revision': world['revision'],
                                'kind': 'submit_force', 'unit_ids': ['blue-1'], 'target': {'battle_id': battle_id}})
            world = store.read()['world']
            store.submit(RED, {'command_id': 'red-' + name, 'expected_revision': world['revision'],
                               'kind': 'submit_force', 'unit_ids': ['red-1'], 'target': {'battle_id': battle_id}})
            battle = next(b for b in store.read()['world']['battles'] if b['id'] == battle_id)
            return sum(battle['result']['losses']['blue'].values()), sum(battle['result']['losses']['red'].values())
        standard_blue, standard_red = run('standard', 'standard')
        hard_blue, hard_red = run('hard', 'hard')
        self.assertGreater(hard_blue, standard_blue)
        self.assertEqual(hard_red, standard_red)

    def test_adjudication_changes_only_the_target_side_losses(self):
        def run(use_adjudication, name):
            store = M3CampaignStore(Path(self.temp.name) / (name + '.sqlite'), self.space, self.scenario)
            if use_adjudication:
                store.set_adjudication(0, {'side': 'blue', 'modifier': 0.1, 'reason': '测试', 'case': '案例'})
            world = store.read()['world']
            store.submit(BLUE, {'command_id': 'recon-' + name, 'expected_revision': world['revision'], 'kind': 'recon', 'unit_ids': ['blue-1']})
            world = store.read()['world']
            store.submit(BLUE, {'command_id': 'prepare-' + name, 'expected_revision': world['revision'], 'kind': 'prepare_battle', 'unit_ids': ['blue-1'], 'target': {'cell_id': self.key(2, 2)}})
            battle_id = store.read()['world']['battles'][0]['id']
            world = store.read()['world']
            store.submit(BLUE, {'command_id': 'blue-' + name, 'expected_revision': world['revision'], 'kind': 'submit_force', 'unit_ids': ['blue-1'], 'target': {'battle_id': battle_id}})
            world = store.read()['world']
            store.submit(RED, {'command_id': 'red-' + name, 'expected_revision': world['revision'], 'kind': 'submit_force', 'unit_ids': ['red-1'], 'target': {'battle_id': battle_id}})
            battle = next(b for b in store.read()['world']['battles'] if b['id'] == battle_id)
            return sum(battle['result']['losses']['blue'].values()), sum(battle['result']['losses']['red'].values())
        plain_blue, plain_red = run(False, 'plain-adj')
        adjusted_blue, adjusted_red = run(True, 'adjusted-adj')
        self.assertGreater(adjusted_blue, plain_blue)
        self.assertEqual(adjusted_red, plain_red)

    def test_pending_adjudication_is_consumed_and_directional(self):
        battle_id = self.prepare()
        self.store.set_adjudication(self.store.read()['world']['revision'],
                                    {'side': 'blue', 'modifier': 0.1, 'reason': '测试裁决', 'case': '跨河'})
        self.act(BLUE, 'submit_force', ['blue-1'], {'battle_id': battle_id}, command='adj-blue')
        self.act(RED, 'submit_force', ['red-1'], {'battle_id': battle_id}, command='adj-red')
        state = self.store.read()
        battle = next(b for b in state['world']['battles'] if b['id'] == battle_id)
        self.assertEqual(battle['adjudication']['side'], 'blue')
        self.assertEqual(battle['adjudication']['reason'], '测试裁决')
        self.assertIsNone(state['campaign']['adjudication'])
        view = self.store.battle_view('blue', battle_id)
        self.assertEqual(view['adjudication']['side'], 'blue')

    def test_invalid_battle_target_and_nonadjacent_force_are_rejected(self):
        self.act(BLUE, 'recon', ['blue-1'], command='recon')
        world = self.store.read()['world']
        action = {'command_id': 'bad-prepare', 'expected_revision': world['revision'],
                  'kind': 'prepare_battle', 'unit_ids': ['blue-1'], 'target': {'cell_id': self.key(6, 4)}}
        with self.assertRaises(ValueError):
            self.store.submit(BLUE, action)

    def test_preview_rejects_out_of_range_or_unready_battle(self):
        self.act(BLUE, 'recon', ['blue-1'], command='recon')
        world = self.store.read()['world']
        far = {'command_id': 'far-preview', 'expected_revision': world['revision'],
               'kind': 'prepare_battle', 'unit_ids': ['blue-reserve'], 'target': {'cell_id': self.key(2, 2)}}
        with self.assertRaises(ValueError) as far_error:
            self.store.preview(BLUE, far)
        self.assertIn('超出交战距离', str(far_error.exception))
        with self.store.transaction() as db:
            state = self.store.read(db)
            unit = next(u for u in state['world']['units'] if u['id'] == 'blue-1')
            unit['fatigue'] = 99
            report = next(u for u in state['world']['reports']['blue'] if u['id'] == 'blue-1')
            report['fatigue'] = 99
            self.store.write(db, state)
        state = self.store.read()
        close = {'command_id': 'unready-preview', 'expected_revision': state['world']['revision'],
                 'kind': 'prepare_battle', 'unit_ids': ['blue-1'], 'target': {'cell_id': self.key(2, 2)}}
        with self.assertRaises(ValueError) as unready_error:
            self.store.preview(BLUE, close)
        self.assertIn('疲劳过高', str(unready_error.exception))

    def test_eligibility_reports_ap_fatigue_organization_and_status(self):
        battle_id = self.prepare()
        with self.store.transaction() as db:
            state = self.store.read(db)
            unit = next(u for u in state['world']['units'] if u['id'] == 'blue-reserve')
            unit.update(ap=0, fatigue=99, organization=10, status='retreating')
            self.store.write(db, state)
        state = self.store.read()
        battle = next(b for b in state['world']['battles'] if b['id'] == battle_id)
        eligible = self.store.rules.battles.eligible(state['world'], 'blue', battle, state['campaign'])
        row = next(item for item in eligible['unavailable'] if item['unit_id'] == 'blue-reserve')
        text = ' '.join(row['reasons'])
        self.assertIn('AP 不足', text)
        self.assertIn('疲劳过高', text)
        self.assertIn('组织过低', text)
        self.assertIn('退却', text)
        self.assertIn('main', eligible['costs'])
        self.assertFalse(eligible['roles']['aviation']['enabled'])
        self.assertIn('航空', eligible['roles']['aviation']['reason'])
        with self.assertRaises(ValueError) as exc:
            self.submit_action(battle_id, 'blue', ['blue-1'], support=['blue-reserve'])
        self.assertIn('不可用', str(exc.exception))

    def test_artillery_is_an_independent_support_role(self):
        scenario = copy.deepcopy(self.scenario)
        scenario['units'][1]['equipment'] = template('mech')
        store = M3CampaignStore(Path(self.temp.name) / 'artillery.sqlite', self.space, scenario)
        store.submit(BLUE, {'command_id':'recon-art','expected_revision':0,'kind':'recon','unit_ids':['blue-1']})
        world = store.read()['world']
        store.submit(BLUE, {'command_id':'prepare-art','expected_revision':world['revision'],'kind':'prepare_battle',
                            'unit_ids':['blue-1'],'target':{'cell_id':self.key(2,2)}})
        state = store.read(); battle = state['world']['battles'][0]
        eligible = store.rules.battles.eligible(state['world'],'blue',battle,state['campaign'])
        self.assertIn('blue-reserve', eligible['artillery'])
        world = store.read()['world']
        store.submit(BLUE, {'command_id':'submit-art','expected_revision':world['revision'],'kind':'submit_force',
                            'unit_ids':['blue-1'],'target':{'battle_id':battle['id']},
                            'constraints':{'artillery_ids':['blue-reserve']}})
        view = store.battle_view('blue', battle['id'])
        self.assertEqual(view['own_artillery'], ['blue-reserve'])
        world = store.read()['world']
        store.submit(RED, {'command_id':'red-art','expected_revision':world['revision'],'kind':'submit_force',
                           'unit_ids':['red-1'],'target':{'battle_id':battle['id']}})
        resolved = next(b for b in store.read()['world']['battles'] if b['id']==battle['id'])
        self.assertEqual(resolved['status'],'resolved')
        self.assertIn('artillery', resolved)
        self.assertTrue(resolved['result']['power']['blue'] >= 0)

    def test_defend_stance_increases_resolved_battle_power(self):
        def run(stance, name):
            scenario = copy.deepcopy(self.scenario)
            store = M3CampaignStore(Path(self.temp.name) / (name + '.sqlite'), self.space, scenario)
            world = store.read()['world']
            store.submit(BLUE, {'command_id':'recon-'+name,'expected_revision':world['revision'],'kind':'recon','unit_ids':['blue-1']})
            world = store.read()['world']
            store.submit(BLUE, {'command_id':'stance-'+name,'expected_revision':world['revision'],'kind':stance,'unit_ids':['blue-1']})
            world = store.read()['world']
            store.submit(BLUE, {'command_id':'prep-'+name,'expected_revision':world['revision'],'kind':'prepare_battle',
                                'unit_ids':['blue-1'],'target':{'cell_id':self.key(2,2)}})
            battle_id = store.read()['world']['battles'][0]['id']
            world = store.read()['world']
            store.submit(BLUE, {'command_id':'blue-'+name,'expected_revision':world['revision'],'kind':'submit_force',
                                'unit_ids':['blue-1'],'target':{'battle_id':battle_id}})
            world = store.read()['world']
            store.submit(RED, {'command_id':'red-'+name,'expected_revision':world['revision'],'kind':'submit_force',
                               'unit_ids':['red-1'],'target':{'battle_id':battle_id}})
            battle = next(b for b in store.read()['world']['battles'] if b['id']==battle_id)
            return battle['result']['power']['blue'], battle['result']['stances']['blue']
        hold_power, hold_stances = run('hold', 'hold-stance')
        defend_power, defend_stances = run('defend', 'defend-stance')
        self.assertIn('rest', hold_stances)
        self.assertIn('defend', defend_stances)
        self.assertGreater(defend_power, hold_power)

    def submit_action(self, battle_id, side, main, support=None, artillery=None):
        state = self.store.read(); world = state['world']
        action = {'command_id':'check-'+str(world['revision']),'expected_revision':world['revision'],
                  'kind':'submit_force','unit_ids':main,'target':{'battle_id':battle_id},
                  'constraints':{'support_ids':support or [],'artillery_ids':artillery or []}}
        actor = BLUE if side == 'blue' else RED
        return self.store.submit(actor, action)



if __name__ == '__main__':
    unittest.main()
