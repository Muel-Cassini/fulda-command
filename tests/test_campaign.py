"""M3 authority, visibility and deterministic campaign checks; disposable data only."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from campaign.fixtures import demo_space,demo_scenario
from campaign.profile import profile
from campaign.rules import CampaignRules
from campaign.space import SpatialMap
from campaign.state import validate_state,validate_scenario
from campaign.store import M3CampaignStore,new_state,record_frame
from campaign import control,logistics,movement,turns
from contracts import fixture,canonical,validate,ContractError
from contracts.service import APIError

ROOT=Path(__file__).resolve().parents[1]
BLUE={'side':'blue','mode':'manual','role':'player'}
RED={**BLUE,'side':'red'}
def cell(x,y):return f'c-{548000+x*500}-{5600000+y*500}'


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.space=demo_space();self.scenario=demo_scenario(self.space)
        self.store=M3CampaignStore(Path(self.temp.name)/'m3.sqlite',self.space,self.scenario)
    def tearDown(self):self.temp.cleanup()
    def action(self,kind='move',ids=None,target=None,**changes):
        a={'command_id':'cmd-'+str(self.store.read()['world']['revision']),'expected_revision':self.store.read()['world']['revision'],'kind':kind,'unit_ids':['blue-1'] if ids is None else ids}
        if target is not None:a['target']={'cell_id':target}
        a.update(changes);return a
    def edit(self,fn):
        with self.store.transaction() as db:
            s=self.store.read(db);fn(s);s['world']['history']=[];record_frame(s['world'],self.store.rules);self.store.write(db,s)
    def end(self,actor):return self.store.submit(actor,self.action('end_side',[]))
    def test_preview_is_pure_and_same_route_spends_same_ap(self):
        a=self.action(target=cell(3,2));before=self.store.read();quote=self.store.preview(BLUE,a)
        self.assertEqual(before,self.store.read());self.assertIn(cell(3,2),quote['route'])
        result=self.store.submit(BLUE,a);after=self.store.read()
        self.assertEqual(4-after['world']['units'][0]['ap'],quote['estimated_ap']);self.assertEqual(result['events'][0]['effects']['ap_spent'],quote['estimated_ap'])
        self.assertEqual(after['world']['units'][0]['cell_id'],cell(3,2));self.assertEqual(after['campaign']['positions']['blue-1']['kind'],'road')
    def test_insufficient_ap_and_reserve_reject_without_mutation(self):
        for reserve in (4,100):
            before=self.store.read()
            with self.assertRaises(ValueError):self.store.submit(BLUE,self.action(target=cell(3,2),constraints={'reserve_ap':reserve}))
            self.assertEqual(before,self.store.read())
    def test_actor_foreign_unknown_duplicate_and_destroyed_errors(self):
        before=self.store.read();messages=[]
        for uid in ('red-1','missing'):
            with self.assertRaises(ValueError) as caught:self.store.preview(BLUE,self.action(ids=[uid],target=cell(2,2)))
            messages.append(str(caught.exception))
        self.assertEqual(messages[0],messages[1])
        with self.assertRaises(ContractError):self.store.submit(BLUE,self.action(ids=['blue-1','blue-1'],target=cell(2,2)))
        self.assertEqual(before,self.store.read())
    def test_mutation_failure_is_atomic_even_outside_the_store(self):
        state=self.store.read();before=copy.deepcopy(state)
        with patch.object(self.store.rules,'_move',side_effect=ValueError('failure after stance/activity change')):
            with self.assertRaises(ValueError):self.store.rules.bind(state['campaign']).apply_action(state['world'],BLUE,self.action(target=cell(2,2)))
        self.assertEqual(state,before)
    def test_sql_failure_rolls_back_world_and_private_port_together(self):
        before=self.store.read();original=self.store.write
        def fail(db,state):original(db,state);raise RuntimeError('disk failure')
        with patch.object(self.store,'write',side_effect=fail),self.assertRaises(RuntimeError):self.store.submit(BLUE,self.action(target=cell(3,2)))
        self.assertEqual(before,self.store.read())
    def test_retry_and_two_connections_execute_once(self):
        a=self.action(target=cell(3,2));other=M3CampaignStore(self.store.path,self.space,self.scenario)
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda store:store.submit(BLUE,a),[self.store,other]))
        self.assertEqual(sorted(r['replayed'] for r in results),[False,True]);state=self.store.read()
        self.assertEqual(state['world']['revision'],1);self.assertEqual(len(state['world']['commands']),1)
    def test_retry_conflict_and_stale_revision_do_not_mutate(self):
        a=self.action(target=cell(3,2));self.store.submit(BLUE,a);before=self.store.read()
        for changed in ({**a,'target':{'cell_id':cell(2,2)}},{**a,'command_id':'different'}):
            with self.assertRaises(APIError) as caught:self.store.submit(BLUE,changed)
            self.assertEqual(caught.exception.status,409)
        self.assertEqual(before,self.store.read())
    def test_road_port_survives_process_restart(self):
        self.store.submit(BLUE,self.action(target=cell(3,2)))
        saved=self.store.read();self.assertEqual(saved['campaign']['positions']['blue-1']['kind'],'road')
        restarted=M3CampaignStore(self.store.path,self.space,self.scenario);self.assertEqual(saved,restarted.read())
        self.assertEqual(self.store.preview(BLUE,self.action(target=cell(4,2))),restarted.preview(BLUE,self.action(target=cell(4,2))))
    def test_only_active_side_and_authorized_modes_can_act(self):
        for actor in (RED,{**BLUE,'mode':'spectator'},{**BLUE,'mode':'intent'}):
            before=self.store.read()
            with self.assertRaises(ValueError):self.store.submit(actor,self.action('hold'))
            self.assertEqual(before,self.store.read())
    def test_two_sides_end_then_recover_once_and_arrive_once(self):
        self.store.submit(BLUE,self.action('hold',['blue-reserve']));self.end(BLUE)
        mid=self.store.read();self.assertEqual(mid['world']['clock']['phase_index'],0);self.assertEqual(mid['world']['clock']['active_side'],'red')
        a=self.action('end_side',[]);self.store.submit(RED,a);after=self.store.read()
        self.assertEqual(after['world']['clock'],{'day':1,'phase_index':1,'active_side':'blue'})
        self.assertEqual(after['campaign']['reinforcements_arrived'],['blue-reinforcement'])
        self.store.submit(RED,a);self.assertEqual(after,self.store.read())
        world,camp=copy.deepcopy(after['world']),copy.deepcopy(after['campaign']);self.assertEqual(turns.start_phase(self.space,self.scenario,world,camp),[]);self.assertEqual(world,after['world'])
    def test_rest_reserve_and_active_recovery_differ_without_equipment_creation(self):
        self.store.submit(BLUE,self.action('hold',['blue-reserve']));self.store.submit(BLUE,self.action('defend',['blue-1']));self.end(BLUE);self.end(RED)
        w=self.store.read()['world'];units={u['id']:u for u in w['units']}
        self.assertLess(units['blue-reserve']['fatigue'],units['blue-1']['fatigue'])
        self.assertLess(units['red-reserve']['fatigue'],units['blue-1']['fatigue'])
        self.assertEqual(units['blue-1']['equipment'],fixture('unit')['equipment'])
    def test_defend_has_explicit_m4_modifier_and_phase_reset(self):
        self.store.submit(BLUE,self.action('defend'));s=self.store.read()
        self.assertEqual(self.store.rules.defense_modifier(s['world'],s['campaign'],'blue-1'),1.2)
        self.end(BLUE);self.end(RED);s=self.store.read();self.assertEqual(self.store.rules.defense_modifier(s['world'],s['campaign'],'blue-1'),1)
    def test_phase_sequence_and_day_rollover(self):
        for _ in range(3):self.end(BLUE);self.end(RED)
        self.assertEqual(self.store.read()['world']['clock'],{'day':2,'phase_index':3,'active_side':'blue'})
    def test_hidden_enemy_world_changes_do_not_change_preview(self):
        obs=self.store.observation('blue');a=self.action(target=cell(3,2));base=self.store.preview(BLUE,a)
        def mutate(s):
            enemy=next(u for u in s['world']['units'] if u['id']=='red-1');enemy['name']='ENEMY-PRIVATE';enemy['cell_id']=cell(4,2)
            s['campaign']['positions']['red-1']={'kind':'offroad'}
        self.edit(mutate)
        self.assertEqual(obs,self.store.observation('blue'));self.assertEqual(base,self.store.preview(BLUE,a))
    def test_hidden_contact_interrupts_planned_route_without_hidden_reroute(self):
        a=self.action(target=cell(3,2));quote=self.store.preview(BLUE,a)
        def mutate(s):
            enemy=next(u for u in s['world']['units'] if u['id']=='red-1');enemy['name']='ENEMY-PRIVATE';enemy['cell_id']=cell(3,2)
            s['campaign']['positions']['red-1']={'kind':'road','node_id':'n6'}
        self.edit(mutate);self.assertEqual(quote,self.store.preview(BLUE,a));result=self.store.submit(BLUE,a)
        w=self.store.read()['world'];self.assertNotEqual(w['units'][0]['cell_id'],cell(3,2));self.assertIn('interrupted',result['events'][0]['kind'])
        self.assertLessEqual(result['events'][0]['effects']['ap_spent'],quote['estimated_ap']);self.assertGreaterEqual(len(w['contacts']['blue']),1)
        self.assertNotIn('ENEMY-PRIVATE',json.dumps(result));self.assertNotIn('red-1',json.dumps(self.store.observation('blue')))
    def test_contact_attempt_charges_declared_probe_not_free_information(self):
        def mutate(s):
            e=next(u for u in s['world']['units'] if u['id']=='red-1');e['cell_id']=cell(2,2);s['campaign']['positions']['red-1']={'kind':'offroad'}
        self.edit(mutate);result=self.store.submit(BLUE,self.action(target=cell(2,2)))
        self.assertEqual(result['events'][0]['effects']['ap_spent'],1);self.assertEqual(self.store.read()['world']['units'][0]['cell_id'],cell(1,2))
    def test_true_zoc_is_terminal_not_a_corridor(self):
        s=self.store.read();u=s['world']['units'][0];camp=s['campaign'];enemy=next(u for u in s['world']['units'] if u['side']=='red')
        enemy['cell_id']=cell(3,2);occupied,zoc=control.zones(self.space,s['world']['units'],'red',self.scenario['profile'])
        r=movement.route(self.space,'c:'+u['cell_id'],cell(5,2),u,camp['unit_profiles'][u['id']],self.scenario['profile'],0,occupied,zoc)
        self.assertIsNone(r)
    def test_supply_transfer_conserves_ammo_and_fuel(self):
        def mutate(s):
            u=next(u for u in s['world']['units'] if u['id']=='blue-reserve');u['ammo']=20;u['fuel']=30
            s['world']['reports']['blue']=copy.deepcopy([x for x in s['world']['units'] if x['side']=='blue'])
        self.edit(mutate);before=self.store.read();self.store.submit(BLUE,self.action('resupply',['blue-reserve']));after=self.store.read()
        for resource in ('ammo','fuel'):
            total=lambda s:s['world']['stocks']['blue'][resource]+sum(u[resource] for u in s['world']['units'] if u['side']=='blue')
            self.assertEqual(total(before),total(after))
    def test_disconnected_supply_rejects_and_enemy_zoc_blocks_authoritative_supply(self):
        s=self.store.read();u=s['world']['units'][0]
        s['world']['control'][cell(0,1)]='red';s['world']['control'][cell(1,0)]='red'
        r=logistics.supply_route(self.space,self.scenario,s['world'],s['campaign'],u);self.assertIsNone(r)
    def test_recon_reports_coarse_contacts_not_enemy_units(self):
        self.store.submit(BLUE,self.action('recon'));obs=self.store.observation('blue');validate('Observation',obs)
        self.assertTrue(all(u['side']=='blue' for u in obs['units']));self.assertNotIn('unit_profiles',obs)
    def test_known_front_depends_only_on_reported_control(self):
        obs=self.store.observation('blue');before=control.known_front(self.space,obs);obs['contacts']=[{'id':'fake','position':[9.7,50.6],'uncertainty_m':500,'reported_revision':0}]
        self.assertEqual(before,control.known_front(self.space,obs))
    def test_private_ports_and_enemy_fields_never_serialize_in_observation(self):
        obs=self.store.observation('blue');text=json.dumps(obs)
        for forbidden in ('reported_positions','unit_profiles','blue-reinforcement','red-1','stocks','battle_results_applied'):self.assertNotIn(forbidden,text)
        validate('Observation',obs)
    def test_save_import_revision_retry_and_replay_are_pure(self):
        a=self.action(target=cell(3,2));self.store.submit(BLUE,a);saved=self.store.read();self.end(BLUE)
        self.store.install_save(2,saved);self.assertEqual(self.store.read()['world']['revision'],3)
        self.assertTrue(self.store.submit(BLUE,a)['replayed']);before=self.store.read();self.store.observation('blue',0);self.assertEqual(before,self.store.read())
    def test_invalid_save_ports_profile_equipment_and_old_format_rollback(self):
        before=self.store.read()
        mutations=[lambda s:s['campaign']['positions']['blue-1'].update(kind='road',node_id='missing'),lambda s:s['world']['units'][0]['equipment'].update({'fixture-vehicle':999}),lambda s:s['campaign']['unit_profiles']['blue-1'].update(mobility='foot'),lambda s:s.update(format='fulda-save',version=2)]
        for mutate in mutations:
            bad=copy.deepcopy(before);mutate(bad)
            with self.assertRaises(ValueError):self.store.install_save(0,bad)
            self.assertEqual(before,self.store.read())
    def test_m4_unimplemented_actions_and_pending_battle_block_phase(self):
        for kind in ('prepare_battle','submit_force'):
            with self.assertRaises(ValueError):self.store.submit(BLUE,self.action(kind))
        def mutate(s):
            b=fixture('battle');b['forces']={'blue':['blue-1'],'red':['red-1']};b['cell_id']=cell(3,2);s['world']['battles']=[b]
        self.edit(mutate);before=self.store.read()
        with self.assertRaises(ValueError):self.end(BLUE)
        self.assertEqual(before,self.store.read())
    def test_score_limit_ends_only_after_both_sides(self):
        scenario=demo_scenario(self.space);scenario['profile']['max_phases']=1
        store=M3CampaignStore(Path(self.temp.name)/'limit.sqlite',self.space,scenario)
        for i,actor in enumerate((BLUE,RED)):
            store.submit(actor,{'command_id':'end'+str(i),'expected_revision':i,'kind':'end_side','unit_ids':[]})
            self.assertEqual(store.read()['campaign']['victory']['winner'],'pending' if i==0 else 'draw')
        before=store.read()
        with self.assertRaises(ValueError):store.submit(BLUE,{'command_id':'after','expected_revision':2,'kind':'end_side','unit_ids':[]})
        self.assertEqual(before,store.read())
    def test_weather_mobility_fatigue_change_costs(self):
        s=self.store.read();u=copy.deepcopy(s['world']['units'][0]);u['fatigue']=0;step={'kind':'offroad','length_mm':500000,'cell_id':cell(1,3)};cfg=profile()
        base=movement.step_cost(self.space,step,u,{'mobility':'tracked'},cfg,0)
        wet=movement.step_cost(self.space,step,u,{'mobility':'tracked'},profile({'weather_by_phase':{'0':1500}}),0)
        wheeled=movement.step_cost(self.space,step,u,{'mobility':'wheeled'},cfg,0);u['fatigue']=80
        tired=movement.step_cost(self.space,step,u,{'mobility':'tracked'},cfg,0)
        self.assertGreater(wet,base);self.assertGreater(wheeled,base);self.assertGreater(tired,base)
    def test_split_route_rounds_ap_once_and_readonly_steps(self):
        s=self.store.read();u=s['world']['units'][0];u['fatigue']=0;p=s['campaign']['unit_profiles'][u['id']]
        r=movement.route(self.space,'r:n2',cell(2,2),u,p,self.scenario['profile'],0,target_state='r:n4',kinds={'road'})
        self.assertEqual(r['ap'],1);self.assertEqual(sum(x['length_mm'] for x in r['steps']),500000)
        r['steps'][0]['length_mm']=999999;again=movement.route(self.space,'r:n2',cell(2,2),u,p,self.scenario['profile'],0,target_state='r:n4',kinds={'road'})
        self.assertEqual(again['length_mm'],500000)
    def test_invalid_rule_settings_reject(self):
        for changes in ({'max_phases':0},{'communications_permille':True},{'side_order':['blue','blue']},{'weather_by_phase':{'0':-1}},{'unknown':1}):
            with self.assertRaises(ValueError):profile(changes)

    def test_exact_route_view_is_readonly_and_has_the_same_quoted_ap(self):
        a=self.action(target=cell(3,2));before=self.store.read();view=self.store.route_view(BLUE,a);quote=self.store.preview(BLUE,a)
        self.assertEqual(view['estimated_ap'],quote['estimated_ap']);self.assertEqual(view['geometry']['type'],'LineString');self.assertTrue(view['road_edge_ids'])
        self.assertEqual(before,self.store.read());self.assertNotIn('red-1',json.dumps(view))

    def test_committed_route_replay_is_filtered_saved_and_not_recomputed(self):
        self.store.submit(BLUE,self.action(target=cell(3,2)));before=self.store.read();blue=self.store.movement_views('blue')
        self.assertEqual(len(blue),1);self.assertEqual(self.store.movement_views('red'),[]);self.assertEqual(self.store.movement_views('blue',frame=0),[])
        with patch.object(self.store.rules,'plan',side_effect=RuntimeError('must not recalculate')):
            self.assertEqual(blue,self.store.movement_views('blue',frame=1))
        blue[0]['geometry']['coordinates'][0][0]=0
        self.assertEqual(before,self.store.read())
        self.assertEqual(self.store.movement_views('blue',['unknown-event']),[])

    def test_forged_recorded_route_geometry_is_rejected_without_mutation(self):
        self.store.submit(BLUE,self.action(target=cell(3,2)));before=self.store.read();bad=copy.deepcopy(before)
        next(iter(bad['campaign']['movements'].values()))['geometry']['coordinates'][0]=[0,0]
        with self.assertRaises(ValueError):self.store.install_save(1,bad)
        self.assertEqual(before,self.store.read())


class PhysicalTopologyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.space=SpatialMap.from_package(ROOT/'maps/m1-topology-test')
        cls.u=fixture('unit');cls.u['fatigue']=0;cls.p={'mobility':'tracked'};cls.cfg=profile()
    def route(self,start,end):return movement.route(self.space,'r:'+start,self.space.node_cells[end],self.u,self.p,self.cfg,0,target_state='r:'+end,kinds={'road'})
    def test_bridge_allowed_and_unbridged_blocked(self):
        self.assertEqual(self.route('b0','b3')['length_mm'],1000000);self.assertIsNone(self.route('u0','u1'))
    def test_overpass_and_underpass_do_not_join_in_one_cell(self):self.assertIsNone(self.route('over-a','under-b'))
    def test_broken_road_and_one_way(self):
        self.assertIsNone(self.route('dead-a','dead-d'));self.assertIsNotNone(self.route('dead-c','dead-d'));self.assertIsNone(self.route('dead-d','dead-c'))
    def test_river_has_no_offroad_or_transfer_edges(self):
        for cid in self.space.river_cells:self.assertEqual(self.space.graph.get('c:'+cid),[])
        for state,steps in self.space.graph.items():
            if state.startswith('r:') and self.space.cell(state) in self.space.river_cells:self.assertTrue(all(step['kind']=='road' for _,step in steps))

    def test_nonriver_overpass_cannot_join_underpass_via_the_cell_centre(self):
        space=SpatialMap(self.space.manifest,{'cells':list(self.space.cells.values())},
                         {'nodes':self.space.nodes,'edges':self.space.edges},{'river_cells':[]})
        found=movement.route(space,'r:over-a',space.node_cells['under-b'],self.u,self.p,self.cfg,0,target_state='r:under-b')
        self.assertIsNone(found)


if __name__=='__main__':unittest.main()
