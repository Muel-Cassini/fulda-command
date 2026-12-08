import copy
import json
from pathlib import Path
import random
import unittest
from unittest.mock import patch

import engine as e
import server
import ai

SCENARIO=json.loads((Path(__file__).resolve().parents[1]/'scenarios'/'fulda-1989.json').read_text())


class EngineTests(unittest.TestCase):
    def game(self,**settings):return e.new_game(SCENARIO,{'event_rate':0,**settings})

    def test_deterministic_campaign_and_conservation(self):
        games=[self.game(mode='spectator',seed=112),self.game(mode='spectator',seed=112)]
        cfg=ai.validate_config({})
        for w in games:
            for _ in range(12):
                if w['status']=='active':server.perform_turn(w,cfg)
                e.assert_invariants(w)
        self.assertEqual(games[0],games[1])
        self.assertTrue(any(l['kind']=='combat' for l in games[0]['logs']))

    def test_full_48_turn_campaign_save_and_replay(self):
        w=self.game(mode='spectator',event_rate=1,seed=1989)
        cfg=ai.validate_config({})
        for _ in range(48):
            if w['status']=='active':server.perform_turn(w,cfg)
            e.assert_invariants(w)
        self.assertEqual(w['status'],'finished')
        self.assertLess(len(json.dumps(w).encode()),25_000_000)
        server.validate_save(json.loads(json.dumps(w)))
        self.assertEqual(e.replay_view(w,0)['turn'],0)
        self.assertEqual(e.replay_view(w,len(w['history'])-1)['status'],'finished')
        # Also exercise the actual deadline; the autonomous battle can end early by elimination.
        deadline=self.game()
        for _ in range(48):e.advance(deadline)
        self.assertEqual(deadline['turn'],48)
        self.assertEqual(deadline['status'],'finished')

    def test_stationary_victor_captures_cleared_objective(self):
        w=self.game();u=e.unit_of(w,'R01');u.update(node='fulda',lon=e.node_of(w,'fulda')['lon'],lat=e.node_of(w,'fulda')['lat'])
        for other in w['units']:
            if other['side']=='blue' and e.distance(other,u)<1.5:other['losses']+=other['strength'];other['strength']=0
        e.update_control(w)
        self.assertEqual(w['control']['fulda'],'red')

    def test_difficulty_does_not_change_damage_with_identical_orders(self):
        a=self.game(difficulty='training');b=self.game(difficulty='hard')
        e.advance(a);e.advance(b)
        self.assertEqual(a['units'],b['units'])

    def test_malformed_historical_frame_rejected_on_import(self):
        w=self.game();w['history'][0]['reports']['B01']['route']=['missing']
        with self.assertRaises(ValueError):server.validate_save(w)

    def test_all_four_modes_run_and_manual_troops_do_not_receive_ai_orders(self):
        for mode in e.MODES:
            w=self.game(mode=mode)
            server.perform_turn(w,ai.validate_config({}))
            blue=[u for u in w['units'] if u['side']=='blue']
            self.assertEqual(any(u['order'] or u['pending'] for u in blue),mode in ('intent','spectator'))
            e.assert_invariants(w)

    def test_orders_are_atomic_and_reject_enemy(self):
        w=self.game();before=copy.deepcopy(w)
        with self.assertRaises(ValueError):e.issue(w,'blue',[dict(unit_id='B01',target='fulda',posture='move'),dict(unit_id='R01',target='fulda',posture='attack')])
        self.assertEqual(w,before)

    def test_move_costs_fuel_and_follows_roads(self):
        w=self.game();u=e.unit_of(w,'B02');start=(u['lon'],u['lat']);fuel=u['fuel']
        # Remove reserves so fuel cannot replenish during this particular check.
        for d in w['depots']:d['fuel']=0
        e.issue(w,'blue',[dict(unit_id='B02',target='fulda',posture='move')]);e.advance(w);e.advance(w)
        self.assertNotEqual((u['lon'],u['lat']),start)
        self.assertLess(u['fuel'],fuel)
        self.assertEqual(u['node'],'fulda')

    def test_comms_delay_hides_live_unit_state_until_report_delivered(self):
        w=self.game();u=e.unit_of(w,'B02');start=copy.deepcopy(w['reports']['B02'])
        e.issue(w,'blue',[dict(unit_id='B02',target='fulda',posture='move')])
        e.queue_event(w,dict(kind='comms',side='blue',duration=2,severity=.5,visibility='side'))
        e.advance(w)
        report=next(u for u in e.view(w)['units'] if u['id']=='B02')
        self.assertEqual(report['last_report_step'],start['last_report_step'])
        self.assertIsNone(u['order']);self.assertIsNotNone(u['pending'])
        e.advance(w)
        self.assertIsNotNone(u['order'])
        self.assertTrue(any(l['kind']=='deviation' and '通信' in l['details'].get('reason','') for l in e.view(w)['logs']))

    def test_no_enemy_true_state_in_briefing_or_manual_omniscience(self):
        w=self.game();obs=e.view(w,'blue',True)
        self.assertFalse(obs['omniscient'])
        self.assertTrue(all(u['side']=='blue' for u in obs['units']))
        self.assertNotIn('R07',{c['id'] for c in obs['contacts']})
        for contact in obs['contacts']:
            self.assertNotIn('strength',contact);self.assertNotIn('order',contact)
        brief=json.dumps(ai.briefing(obs),ensure_ascii=False)
        self.assertNotIn('第 63 坦克营',brief)

    def test_private_enemy_events_hidden(self):
        w=self.game();e.queue_event(w,dict(kind='supply',side='red',visibility='side',title='秘密车队'))
        e.advance(w)
        self.assertNotIn('秘密车队',json.dumps(e.view(w,'blue'),ensure_ascii=False))
        self.assertIn('秘密车队',json.dumps(e.view(w,'red'),ensure_ascii=False))

    def test_unreported_unit_loss_does_not_leak_through_order_rejection(self):
        w=self.game();u=e.unit_of(w,'B01');u.update(strength=0,losses=100,radio_until=12)
        e.issue(w,'blue',[dict(unit_id='B01',target='fulda',posture='defend')])
        self.assertIsNotNone(u['pending'])
        self.assertGreater(next(v for v in e.view(w)['units'] if v['id']=='B01')['strength'],0)
        w['step']=12;e.refresh_knowledge(w,random.Random(1))
        self.assertIsNone(u['pending'])
        self.assertEqual(next(v for v in e.view(w)['units'] if v['id']=='B01')['strength'],0)

    def test_commanders_autonomy_is_restricted_to_allowed_modes(self):
        for mode in ('manual','intent'):
            w=self.game(mode=mode);u=e.unit_of(w,'B02')
            u.update(ammo=2,fuel=2,organization=2);u['commander'].update(competence=1,initiative=1)
            e.issue(w,'blue',[dict(unit_id='B02',target='geisa',posture='attack',autonomy=True)])
            e.advance(w)
            self.assertEqual(any(l['title']=='指挥官自主调整' for l in w['logs']),mode=='intent')

    def test_supply_uses_finite_depot_stock_and_does_not_heal_strength(self):
        w=self.game();u=e.unit_of(w,'B03');u.update(ammo=0,fuel=0,strength=50,losses=50)
        before=sum(d['ammo'] for d in w['depots'] if d['side']=='blue')
        e.supply(w,u,60)
        after=sum(d['ammo'] for d in w['depots'] if d['side']=='blue')
        self.assertAlmostEqual(before-after,u['ammo']);self.assertEqual(u['strength'],50)

    def test_weather_slows_movement(self):
        a=self.game();b=self.game()
        for w in (a,b):e.issue(w,'blue',[dict(unit_id='B08',target='fulda',posture='move')])
        e.queue_event(b,dict(kind='weather',side='blue',duration=2,severity=.6))
        e.advance(a);e.advance(b)
        self.assertGreater(e.distance(e.unit_of(b,'B08'),e.node_of(b,'fulda')),e.distance(e.unit_of(a,'B08'),e.node_of(a,'fulda')))

    def test_replay_never_advances_or_calls_model(self):
        w=self.game();server.perform_turn(w,ai.validate_config({}));before=copy.deepcopy(w)
        self.assertEqual(e.replay_view(w,0)['turn'],0);self.assertEqual(w,before)

    def test_scenario_round_trip_and_invalid_references(self):
        s=e.validate_scenario(SCENARIO);self.assertEqual(e.validate_scenario(json.loads(json.dumps(s))),s)
        bad=copy.deepcopy(s);bad['units'][0]['node']='missing'
        with self.assertRaises(ValueError):e.validate_scenario(bad)
        bad=copy.deepcopy(s);bad['units'][0]['ammo']=float('nan')
        with self.assertRaises(ValueError):e.validate_scenario(bad)

    def test_save_round_trip_and_force_conservation_guard(self):
        w=self.game(mode='spectator');server.perform_turn(w,ai.validate_config({}))
        loaded=json.loads(json.dumps(w));server.validate_save(loaded);self.assertEqual(w,loaded)
        loaded['units'][0]['strength']+=2
        with self.assertRaises(ValueError):server.validate_save(loaded)

    def test_bounded_adjudication(self):
        w=self.game()
        with self.assertRaises(ValueError):e.add_adjudication(w,'blue',.8,'任意加成')
        e.add_adjudication(w,'blue',.05,'指挥协调摩擦修正')
        self.assertEqual(w['adjudications'][0]['turn'],1)
        self.assertNotEqual(w['adjudications'][0]['turn'],2)

    def test_malformed_model_orders_fall_back_without_issuing_friendly_orders(self):
        w=self.game(mode='advisor');before=copy.deepcopy(w['units'])
        cfg=ai.validate_config(dict(enabled=True,model='mock',api_key='secret'))
        with patch.object(ai,'call',return_value={'orders':[dict(unit_id='R01',target='fulda',posture='move')]}):
            orders,reason=server.plan(w,cfg,'blue',advisor=True)
        self.assertEqual(before,w['units']);self.assertTrue(orders);self.assertIn('规则',reason)

    def test_model_json_and_credentials(self):
        self.assertEqual(ai.parse_json('```json\n{"ok":true}\n```'),{'ok':True})
        with self.assertRaises(ai.AIError):ai.parse_json('not-json')
        with self.assertRaises(ValueError):ai.validate_config(dict(base_url='http://example.com/v1'))
        with self.assertRaises(ValueError):ai.validate_config(dict(base_url='https://x.example/v1?key=secret'))
        cfg=ai.validate_config({'api_key':'secret','enabled':True,'model':'mock'})
        self.assertNotIn('secret',json.dumps(ai.public_config(cfg)))


if __name__=='__main__':unittest.main()
