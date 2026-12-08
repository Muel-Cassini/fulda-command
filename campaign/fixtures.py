"""Clearly synthetic M3 acceptance theatre; no historical OOB or WARNO constants."""
import copy
import hashlib
import json
import math
from pathlib import Path
from contracts import fixture
from tools.geo.coordinates import to_wgs84
from .space import SpatialMap
from .profile import profile


def demo_space():
    xmin,ymin,size=548000,5600000,500
    cells=[];details={};river=[];nodes={};edges=[]
    key=lambda x,y:f'c-{xmin+x*size}-{ymin+y*size}'
    for y in range(5):
        for x in range(7):
            cid=key(x,y);centre=[xmin+x*size+250,ymin+y*size+250];neighbors=[]
            if x!=3:
                for dx,dy in [(-1,0),(1,0),(0,-1),(0,1)]:
                    if 0<=x+dx<7 and 0<=y+dy<5 and x+dx!=3:neighbors.append(key(x+dx,y+dy))
            else:river.append(cid)
            terrain='forest' if (x,y)==(1,3) else 'hills' if (x,y)==(5,3) else 'plain'
            cells.append(dict(id=cid,center_m=centre,center_wgs84=list(to_wgs84(*centre)),terrain=terrain,elevation_m=250,neighbors=neighbors))
            details[cid]={'slope_deg':0,'major_river_cell':x==3}
    # Continuous road along the middle row, including the sole bridge.
    for i in range(15):nodes['n'+str(i)]={'position_m':[xmin+i*250,ymin+1250]}
    for i in range(14):
        owner=min(6,i//2);edges.append(dict(id='road-'+str(i),from_node='n'+str(i),to_node='n'+str(i+1),cell_id=key(owner,2),length_m=250,passable=True,direction='both',bridge=owner==3,blocked_reasons=[],historical_visible=True))
    m=dict(format='fulda-map',version=1,map_id='m3-demo',map_version='0.1.0',synthetic=True,bounds=[9.67,50.53,9.74,50.59],cell_size_m=500,geographic_crs='EPSG:4326',rules_crs='EPSG:32632',vertical_datum='Synthetic 250 m',coordinate_derivation='Synthetic UTM32 grid',terrain_codes=['plain','forest','hills'],grid_path='rules/grid.json',files={})
    return SpatialMap(m,{'cells':cells},{'nodes':nodes,'edges':edges},{'river_cells':river,'terrain_details':details})


def demo_scenario(space=None):
    space=space or demo_space();key=lambda x,y:f'c-{548000+x*500}-{5600000+y*500}'
    positions={};profiles={};units=[]
    for uid,side,x,y in [('blue-1','blue',1,2),('blue-reserve','blue',0,0),('red-1','red',5,2),('red-reserve','red',6,4)]:
        u=copy.deepcopy(fixture('unit'));u.update(id=uid,name=uid,side=side,cell_id=key(x,y),fatigue=50,organization=65)
        u['commander']['id']='commander-'+uid;u['formation_id']='formation-'+uid
        units.append(u);positions[uid]={'kind':'offroad'};profiles[uid]={'mobility':'tracked','ammo_capacity':100,'fuel_capacity':100}
    reserve=copy.deepcopy(units[1]);reserve.update(id='blue-reinforcement',name='合成增援营',cell_id=key(0,1),fatigue=0,organization=100)
    reserve['commander']['id']='commander-blue-reinforcement';reserve['formation_id']='formation-blue-reinforcement'
    return dict(format='fulda-m3-scenario',version=1,id='m3-both-sides-demo',title='M3 双方阶段合成验收',synthetic=True,
        map_id=space.manifest['map_id'],map_version=space.manifest['map_version'],seed=1989,
        rules={'phases':['morning','afternoon','evening'],'phase_minutes':240,'ap_budget':4,'hold_ap':1,'ap_charge_at':'execution'},
        profile=profile({'score_to_win':20}),units=units,unit_profiles=profiles,positions=positions,
        depots={'blue':[{'cell_id':key(0,0),'anchor':{'kind':'offroad'}}],'red':[{'cell_id':key(6,4),'anchor':{'kind':'offroad'}}]},
        objectives=[{'id':'bridge','cell_id':key(3,2),'points':2}],
        reinforcements=[{'phase':1,'unit':reserve,'profile':copy.deepcopy(profiles['blue-1']),'anchor':{'kind':'offroad'}}])


def geographic_scenario(space):
    """Synthetic deployments on the installed M1 map; no historical unit claim."""
    scenario=demo_scenario()
    usable=[c for c in space.cells.values() if c['id'] not in space.river_cells and c['neighbors'] and space.details.get(c['id'],{}).get('slope_deg',0)<5 and c['terrain']=='plain']
    def nearest(lon,lat):return min(usable,key=lambda c:(c['center_wgs84'][0]-lon)**2+(c['center_wgs84'][1]-lat)**2)
    blue,red=nearest(9.695,50.555),nearest(9.75,50.65)
    for u in scenario['units']:u['cell_id']=blue['id'] if u['side']=='blue' else red['id']
    scenario.update(id='m3-real-geography-demo',title='M1 实地图与 M3 合成部队规则联调',map_id=space.manifest['map_id'],map_version=space.manifest['map_version'])
    scenario['depots']={'blue':[{'cell_id':blue['id'],'anchor':{'kind':'offroad'}}],'red':[{'cell_id':red['id'],'anchor':{'kind':'offroad'}}]}
    scenario['reinforcements'][0]['unit']['cell_id']=blue['id']
    scenario['objectives']=[{'id':'geo-objective','cell_id':blue['id'],'points':1}]
    return scenario
