"""M3 phase/M4 seam, cross-process determinism and installed M1 acceptance."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from campaign.fixtures import demo_space,demo_scenario
from campaign.store import M3CampaignStore,record_frame
from campaign.rules import CampaignRules
from campaign.effects import effective_profile
from campaign.profile import profile
from campaign.space import SpatialMap
from campaign import movement,control
from contracts import canonical,fixture

ROOT=Path(__file__).resolve().parents[1]
BLUE={'side':'blue','mode':'manual','role':'player'}
RED={**BLUE,'side':'red'}
def cell(x,y):return f'c-{548000+x*500}-{5600000+y*500}'


class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.space=demo_space();self.scenario=demo_scenario(self.space)
        self.store=M3CampaignStore(Path(self.temp.name)/'m3.sqlite',self.space,self.scenario)
    def tearDown(self):self.temp.cleanup()
    def test_global_observation_dedupes_repeated_deviation_ids(self):
        item=fixture('Deviation')
        self.store.add_deviation('blue',item)
        self.store.add_deviation('blue',item)
        self.store.add_deviation('red',item)
        obs=self.store.observation('global')
        self.assertEqual(len(obs['deviations']),1)
        side_obs=self.store.observation('blue')
        self.assertEqual(len(side_obs['deviations']),1)

    def action(self,kind='end_side',ids=None,target=None):
        r=self.store.read()['world']['revision'];a={'command_id':'compose-'+str(r),'expected_revision':r,'kind':kind,'unit_ids':[] if ids is None else ids}
        if target:a['target']={'cell_id':target}
        return a
    def edit(self,fn):
        with self.store.transaction() as db:
            s=self.store.read(db);fn(s);s['world']['history']=[];record_frame(s['world'],self.store.rules);self.store.write(db,s)
    def end_pair(self):
        self.store.submit(BLUE,self.action());self.store.submit(RED,self.action())
    def battle(self,state,resolved=False):
        b=fixture('battle');b.update(id='m3-battle',cell_id=cell(3,2),status='resolved' if resolved else 'locked')
        b['forces']={'blue':['blue-1'],'red':['red-1']};b['support']={'blue':[],'red':[]};b['result']['winner']='blue' if resolved else 'pending'
        state['world']['battles']=[b]
    def test_legal_retreats_avoid_enemy_zoc_and_are_readonly(self):
        s=self.store.read();before=copy.deepcopy(s);paths=self.store.rules.retreat_options(s['world'],s['campaign'],'red-1')
        self.assertTrue(paths);self.assertEqual(s,before)
        occupied,zoc=control.zones(self.space,s['world']['units'],'blue',self.scenario['profile'])
        self.assertTrue(all(self.space.cell(p['states'][-1]) not in occupied|zoc for p in paths))
    def test_m4_losses_and_retreat_commit_once_in_one_transaction(self):
        self.edit(self.battle);calls=[]
        def resolve(world,bid):
            calls.append(bid);b=world['battles'][0];b['status']='resolved';b['result']['winner']='blue'
            u=next(u for u in world['units'] if u['id']=='red-1');u['equipment']['fixture-vehicle']-=2
        result=self.store.compose_battle(0,'m3-battle',{'red-1':cell(6,2)},resolve)
        saved=self.store.read();u=next(u for u in saved['world']['units'] if u['id']=='red-1')
        self.assertEqual(u['cell_id'],cell(6,2));self.assertEqual(u['status'],'disordered');self.assertEqual(u['ap'],0);self.assertEqual(u['equipment']['fixture-vehicle'],8)
        again=self.store.compose_battle(0,'m3-battle',{'red-1':cell(6,2)},resolve)
        self.assertTrue(again['replayed']);self.assertEqual(calls,['m3-battle']);self.assertEqual(saved,self.store.read())
        with self.assertRaises(ValueError):self.store.compose_battle(0,'m3-battle',{'red-1':cell(5,3)},resolve)
        self.assertEqual(saved,self.store.read())
    def test_invalid_retreat_rolls_back_m4_losses_too(self):
        self.edit(self.battle);before=self.store.read()
        def resolve(world,bid):
            world['battles'][0]['status']='resolved';world['battles'][0]['result']['winner']='blue';world['units'][0]['equipment']['fixture-vehicle']=1
        with self.assertRaises(ValueError):self.store.compose_battle(0,'m3-battle',{'red-1':cell(0,0)},resolve)
        self.assertEqual(before,self.store.read())
    def test_destroyed_force_is_not_resurrected_by_a_retreat(self):
        s=self.store.read();self.battle(s,True);u=next(u for u in s['world']['units'] if u['id']=='red-1');u['status']='destroyed';u['equipment']={}
        self.assertEqual(self.store.rules.retreat_options(s['world'],s['campaign'],'red-1'),[])
        with self.assertRaises(ValueError):self.store.rules.apply_battle_spatial(s['world'],s['campaign'],'m3-battle',{'red-1':cell(6,2)})
    def test_permanent_losses_do_not_recover_with_organization(self):
        def wound(s):
            u=s['world']['units'][0];u.update(organization=40,status='disordered');u['equipment']['fixture-vehicle']=6
        self.edit(wound);self.end_pair();u=self.store.read()['world']['units'][0]
        self.assertEqual(u['equipment']['fixture-vehicle'],6);self.assertGreater(u['organization'],40);self.assertEqual(u['ap'],2)
    def test_hold_then_move_does_not_get_full_rest(self):
        self.store.submit(BLUE,self.action('hold',['blue-reserve']))
        self.store.submit(BLUE,self.action('move',['blue-reserve'],cell(0,1)));self.end_pair()
        u=next(u for u in self.store.read()['world']['units'] if u['id']=='blue-reserve');self.assertGreater(u['fatigue'],45)
    def test_reinforcement_waits_for_a_safe_reclaimed_arrival_cell(self):
        def block(s):
            e=next(u for u in s['world']['units'] if u['id']=='red-1');e['cell_id']=cell(0,1)
            s['campaign']['positions']['red-1']={'kind':'offroad'};s['world']['control'][cell(0,1)]='red'
        self.edit(block);self.end_pair();self.assertEqual(self.store.read()['campaign']['reinforcements_arrived'],[])
        def unblock(s):
            e=next(u for u in s['world']['units'] if u['id']=='red-1');e['cell_id']=cell(5,2)
            s['campaign']['positions']['red-1']={'kind':'offroad'};s['world']['control'][cell(0,1)]='blue'
        self.edit(unblock);self.end_pair();self.assertEqual(self.store.read()['campaign']['reinforcements_arrived'],['blue-reinforcement'])
    def test_public_active_effects_are_bounded_expire_and_do_not_stack(self):
        s=self.store.read();world=s['world'];event=fixture('event');event.update(scope=[],expires_phase=2,effects={'m3_weather_permille':999999})
        world['events']=[event];cfg=effective_profile(profile(),world,'blue');self.assertEqual(cfg['weather_by_phase']['0'],2000)
        world['events'].append(copy.deepcopy(event));self.assertEqual(effective_profile(profile(),world,'blue'),cfg)
        world['events'][0]['visibility']='red';world['events'][1]['release_revision']=10
        self.assertEqual(effective_profile(profile(),world,'blue')['weather_by_phase']['0'],1000)
        world['clock']['phase_index']=2;self.assertEqual(effective_profile(profile(),world,'red')['weather_by_phase']['2'],1000)
    def test_event_movement_preview_and_execution_agree(self):
        def weather(s):
            event=fixture('event');event.update(scope=[],expires_phase=2,effects={'m3_weather_permille':2000});s['world']['events']=[event]
        self.edit(weather);a=self.action('move',['blue-1'],cell(1,3));q=self.store.preview(BLUE,a)
        self.store.submit(BLUE,a);self.assertEqual(4-self.store.read()['world']['units'][0]['ap'],q['estimated_ap'])
    def test_configured_red_first_order_and_nondefault_calendar(self):
        scenario=demo_scenario(self.space);scenario['profile']['side_order']=['red','blue'];scenario['rules']['phases']=['day','night'];scenario['rules']['phase_minutes']=180
        store=M3CampaignStore(Path(self.temp.name)/'red-first.sqlite',self.space,scenario)
        for i,actor in enumerate((RED,BLUE,RED,BLUE)):
            store.submit(actor,{'command_id':'end-'+str(i),'expected_revision':i,'kind':'end_side','unit_ids':[]})
        self.assertEqual(store.read()['world']['clock'],{'active_side':'red','phase_index':2,'day':2})
    def test_objective_threshold_checks_after_the_second_side(self):
        scenario=demo_scenario(self.space);scenario['profile']['score_to_win']=2
        store=M3CampaignStore(Path(self.temp.name)/'score.sqlite',self.space,scenario)
        store.submit(BLUE,{'command_id':'move','expected_revision':0,'kind':'move','unit_ids':['blue-1'],'target':{'cell_id':cell(3,2)}})
        store.submit(BLUE,{'command_id':'end-blue','expected_revision':1,'kind':'end_side','unit_ids':[]})
        self.assertEqual(store.read()['campaign']['victory']['winner'],'pending')
        store.submit(RED,{'command_id':'end-red','expected_revision':2,'kind':'end_side','unit_ids':[]})
        self.assertEqual(store.read()['campaign']['victory']['winner'],'blue');self.assertEqual(store.read()['world']['scores']['blue'],2)
    def test_unknown_control_frontier_includes_all_directions(self):
        obs=self.store.observation('blue');obs['control']={cell(1,2):'blue'}
        self.assertEqual(len(control.known_front(self.space,obs)),4)
    def test_cross_process_seed_actions_and_save_are_identical(self):
        hashes=[]
        for value in ('1','89173'):
            output=Path(self.temp.name)/value
            env={**os.environ,'PYTHONHASHSEED':value,'PYTHONPYCACHEPREFIX':'/tmp/fulda-m3-pycache'}
            subprocess.run([sys.executable,'-m','campaign.demo','--output',str(output)],cwd=ROOT,env=env,check=True,capture_output=True)
            hashes.append(hashlib.sha256((output/'save.json').read_bytes()).hexdigest())
        self.assertEqual(hashes[0],hashes[1])

    def test_colocated_bridge_battle_retreats_without_crossing_the_winners_port(self):
        state=self.store.read();self.battle(state,True)
        for uid,node in [('blue-1','n6'),('red-1','n7')]:
            unit=next(u for u in state['world']['units'] if u['id']==uid);unit['cell_id']=cell(3,2)
            state['campaign']['positions'][uid]={'kind':'road','node_id':node}
        paths=self.store.rules.retreat_options(state['world'],state['campaign'],'red-1',battle_id='m3-battle')
        targets={self.space.cell(p['states'][-1]) for p in paths}
        self.assertIn(cell(4,2),targets);self.assertNotIn(cell(2,2),targets)
        self.store.rules.apply_battle_spatial(state['world'],state['campaign'],'m3-battle',{'red-1':cell(4,2)})
        self.assertEqual(state['world']['control'][cell(3,2)],'blue')
        self.assertEqual(state['world']['known_control']['red'][cell(3,2)],'blue')

    def test_destroyed_unit_cannot_act_and_empty_fields_do_not_grant_ap(self):
        def destroy(s):
            u=s['world']['units'][0];u.update(status='destroyed',ap=0,equipment={})
            s['world']['reports']['blue']=copy.deepcopy([u for u in s['world']['units'] if u['side']=='blue'])
        self.edit(destroy);before=self.store.read()
        with self.assertRaises(ValueError):self.store.submit(BLUE,self.action('hold',['blue-1']))
        self.assertEqual(before,self.store.read());self.end_pair();u=self.store.read()['world']['units'][0]
        self.assertEqual(u['status'],'destroyed');self.assertEqual(u['ap'],0);self.assertEqual(u['equipment'],{})

    def test_tactical_roads_change_movement_preview(self):
        def preview(with_road, name):
            space=demo_space();scenario=demo_scenario(space)
            scenario['rules']['ap_budget']=20
            for unit in scenario['units']:
                unit['ap']=20;unit['max_ap']=20
            scenario['units'][0]['cell_id']=cell(2,0);scenario['positions']['blue-1']={'kind':'offroad'}
            scenario['units'][2]['cell_id']=cell(6,4);scenario['positions']['red-1']={'kind':'offroad'}
            scenario['unit_profiles']['blue-1']={'mobility':'tracked','ammo_capacity':100,'fuel_capacity':100}
            a=space.cells[cell(2,0)]['center_wgs84'];b=space.cells[cell(4,0)]['center_wgs84']
            if with_road:
                scenario['tactical_nodes']=[
                    {'id':'tn-a','name':'A','terrain':'plain','control':'neutral','lon':a[0],'lat':a[1],'role':'tactical'},
                    {'id':'tn-b','name':'B','terrain':'plain','control':'neutral','lon':b[0],'lat':b[1],'role':'tactical'}]
                scenario['tactical_roads']=[{'id':'tr-1','a':'tn-a','b':'tn-b','coefficient':1.0}]
            store=M3CampaignStore(Path(self.temp.name)/(name+'.sqlite'),space,scenario)
            action={'command_id':'tactical','expected_revision':0,'kind':'move',
                    'unit_ids':['blue-1'],'target':{'cell_id':cell(4,0)}}
            return store.preview(BLUE,action)
        without=preview(False,'without-tactical')
        with_road=preview(True,'with-tactical')
        self.assertGreater(without['estimated_ap'],with_road['estimated_ap'])
        self.assertEqual(with_road['route'],[cell(2,0),cell(4,0)])



class InstalledM1Tests(unittest.TestCase):
    def test_installed_1989_map_can_be_priced_without_loading_gis(self):
        start=time.perf_counter();space=SpatialMap.from_package(ROOT/'maps/fulda-huenfeld')
        self.assertEqual(len(space.cells),1147);self.assertEqual(len(space.edges),43202)
        candidate=next(e for e in space.edges if e['passable'] and e.get('bridge') and e['direction'] in ('both','forward'))
        u=fixture('unit');u['fatigue']=0
        found=movement.route(space,'r:'+candidate['from_node'],space.node_cells[candidate['to_node']],u,{'mobility':'tracked'},profile(),0,target_state='r:'+candidate['to_node'],kinds={'road'})
        self.assertIsNotNone(found);self.assertGreaterEqual(found['ap'],1)
        registered={e['id']:e for e in space.edges}
        self.assertTrue(all(registered[s['edge_id']]['passable'] and registered[s['edge_id']].get('historical_visible',True) for s in found['steps']))


if __name__=='__main__':unittest.main()
