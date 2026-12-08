"""M3-owned save envelope. World/Observation/Action remain frozen M0 DTOs."""
import copy
from contracts import validate, validate_world
from .profile import profile, RULESET_ID, RULESET_VERSION
from .space import geometry_for_states

SCENARIO_KEYS={'format','version','id','title','synthetic','map_id','map_version','seed','rules','profile','units','unit_profiles','positions','depots','objectives','reinforcements','tactical_nodes','tactical_roads'}
CAMPAIGN_KEYS={'positions','reported_positions','unit_profiles','stances','activity','phase_started','reinforcements_arrived','battle_results_applied','victory','movements','command_queue','settings','adjudication'}
DEFAULT_SETTINGS={'difficulty':'standard','difficulty_side':'blue','autonomy':True,'event_rate':0.5}


def unit_profile(value):
    if set(value)!={'mobility','ammo_capacity','fuel_capacity'} or value['mobility'] not in ('tracked','wheeled','foot'):
        raise ValueError('Invalid unit mobility profile')
    if any(type(value[k]) is not int or not 0<=value[k]<=1000000 for k in ('ammo_capacity','fuel_capacity')):
        raise ValueError('Invalid supply capacity')
    return copy.deepcopy(value)


def validate_scenario(value,space):
    if isinstance(value, dict):
        value = copy.deepcopy(value)
        value.setdefault('tactical_nodes', [])
        value.setdefault('tactical_roads', [])
    if set(value)!=SCENARIO_KEYS or value['format']!='fulda-m3-scenario' or type(value['version']) is not int or value['version']!=1:
        raise ValueError('Expected M3 scenario v1, not an M0/v1 scenario')
    v=copy.deepcopy(value);validate('ID',v['id']);validate('Rules',v['rules'])
    if type(v['synthetic']) is not bool or type(v['seed']) is not int or not 0<=v['seed']<=2147483647:raise ValueError('Invalid scenario identity')
    if any(v[k]!=space.manifest[k] for k in ('map_id','map_version')):raise ValueError('Map version mismatch')
    v['profile']=profile(v['profile'])
    templates={}
    def check(u,p,a):
        validate('Unit',u);unit_profile(p)
        if u['id'] in templates or u['ap']>u['max_ap'] or u['max_ap']>v['rules']['ap_budget']:raise ValueError('Duplicate unit or invalid AP')
        if u['ammo']>p['ammo_capacity'] or u['fuel']>p['fuel_capacity']:raise ValueError('Supply exceeds capacity')
        space.position(a,u['cell_id']);templates[u['id']]=u
    ids={u['id'] for u in v['units']}
    if not 1<=len(ids)<=1000 or set(v['unit_profiles'])!=ids or set(v['positions'])!=ids:raise ValueError('Unit profile/position coverage')
    for u in v['units']:check(u,v['unit_profiles'][u['id']],v['positions'][u['id']])
    if {u['side'] for u in v['units']}!={'blue','red'}:raise ValueError('Both sides required')
    for r in v['reinforcements']:
        if set(r)!={'phase','unit','profile','anchor'} or type(r['phase']) is not int or r['phase']<1:raise ValueError('Invalid reinforcement schedule')
        check(r['unit'],r['profile'],r['anchor'])
    if len(templates)>1000:raise ValueError('Too many units')
    if set(v['depots'])!={'blue','red'}:raise ValueError('Depot sides')
    for depots in v['depots'].values():
        for d in depots:
            if set(d)!={'cell_id','anchor'}:raise ValueError('Invalid depot')
            space.position(d['anchor'],d['cell_id'])
    seen=set()
    for o in v['objectives']:
        if set(o)!={'id','cell_id','points'} or o['id'] in seen or o['cell_id'] not in space.cells or type(o['points']) is not int or not 1<=o['points']<=1000:raise ValueError('Invalid objective')
        validate('ID',o['id']);seen.add(o['id'])
    node_ids=set()
    for n in v['tactical_nodes']:
        if set(n)!={'id','name','terrain','control','lon','lat','role'} or n['id'] in node_ids or n['terrain'] not in ('plain','forest','town','urban','hills','water') or n['control'] not in ('blue','red','neutral') or not isinstance(n['lon'],(int,float)) or not isinstance(n['lat'],(int,float)):
            raise ValueError('Invalid tactical node')
        west,south,east,north=space.manifest['bounds']
        if not west <= n['lon'] <= east or not south <= n['lat'] <= north:
            raise ValueError('Tactical node coordinate outside the installed map')
        node_ids.add(n['id'])
    road_ids=set()
    for r in v['tactical_roads']:
        if set(r)!={'id','a','b','coefficient'} or r['id'] in road_ids or r['a'] not in node_ids or r['b'] not in node_ids or r['a']==r['b'] or not isinstance(r['coefficient'],(int,float)) or not 0.1<=r['coefficient']<=5:
            raise ValueError('Invalid tactical road')
        road_ids.add(r['id'])
    return v


def validate_state(state,space):
    if set(state)!={'format','version','scenario','world','campaign'} or state['format']!='fulda-m3-save' or type(state['version']) is not int or state['version']!=1:raise ValueError('Expected M3 save envelope')
    scenario=validate_scenario(state['scenario'],space)
    # Profile defaults may grow between compatible rule versions; persist the
    # normalised copy so old local saves keep loading without losing fields.
    state['scenario']=copy.deepcopy(scenario)
    world=state['world'];campaign=state['campaign']
    campaign.setdefault('command_queue',[])
    campaign.setdefault('settings',dict(DEFAULT_SETTINGS))
    for _key, _value in DEFAULT_SETTINGS.items():
        campaign['settings'].setdefault(_key, _value)
    campaign['settings'].pop('adjudication_modifier', None)
    campaign['settings'].pop('auto_defense', None)
    campaign.setdefault('adjudication',None)
    if set(campaign)!=CAMPAIGN_KEYS:raise ValueError('Invalid M3 private state fields')
    if not isinstance(campaign['command_queue'],list):raise ValueError('Invalid command queue')
    pending_adjudication=campaign['adjudication']
    if pending_adjudication is not None:
        if set(pending_adjudication)!={'side','modifier','reason','case'} or pending_adjudication['side'] not in ('blue','red') or not isinstance(pending_adjudication['modifier'],(int,float)) or not -0.1<=pending_adjudication['modifier']<=0.1 or not isinstance(pending_adjudication['reason'],str) or not isinstance(pending_adjudication['case'],str):raise ValueError('Invalid pending adjudication')
    st=campaign['settings']
    if set(st)!={'difficulty','difficulty_side','autonomy','event_rate'} or st['difficulty'] not in ('tutorial','standard','hard') or st['difficulty_side'] not in ('blue','red') or type(st['autonomy']) is not bool or not isinstance(st['event_rate'],(int,float)) or not 0<=st['event_rate']<=1:raise ValueError('Invalid campaign settings')
    queued_ids=set()
    for entry in campaign['command_queue']:
        if set(entry)!={'id','side','due_revision','action'} or entry['side'] not in ('blue','red') or type(entry['due_revision']) is not int or entry['due_revision']<0 or entry['id'] in queued_ids:raise ValueError('Invalid queued command')
        queued_ids.add(entry['id']);validate('Action',entry['action'])
    validate_world(world,space.manifest,{'cells':list(space.cells.values())})
    if (world['ruleset_id'],world['ruleset_version'])!=(RULESET_ID,RULESET_VERSION):raise ValueError('M3 ruleset version mismatch')
    if world['seed']!=scenario['seed'] or world['rules']!=scenario['rules']:raise ValueError('Scenario/world configuration mismatch')
    phase=world['clock']['phase_index']
    if type(campaign['phase_started']) is not int or campaign['phase_started']!=phase or world['clock']['day']!=1+phase//len(world['rules']['phases']):raise ValueError('Inconsistent phase clock')
    initial={u['id']:(u,scenario['unit_profiles'][u['id']]) for u in scenario['units']}
    arrivals=campaign['reinforcements_arrived']
    if not isinstance(arrivals,list) or len(set(arrivals))!=len(arrivals):raise ValueError('Duplicate reinforcement arrival')
    scheduled={r['unit']['id']:r for r in scenario['reinforcements']}
    for uid in arrivals:
        if uid not in scheduled or scheduled[uid]['phase']>phase:raise ValueError('Unscheduled reinforcement')
        r=scheduled[uid];initial[uid]=(r['unit'],r['profile'])
    ids={u['id'] for u in world['units']}
    if ids!=set(initial) or any(set(campaign[k])!=ids for k in ('positions','reported_positions','unit_profiles','stances','activity')):raise ValueError('Private state roster mismatch')
    for u in world['units']:
        original,p=initial[u['id']]
        if u['side']!=original['side'] or u['formation_id']!=original['formation_id'] or u['max_ap']!=original['max_ap']:raise ValueError('Unit identity changed')
        if campaign['unit_profiles'][u['id']]!=p:raise ValueError('Unit profile drift')
        if any(qty>original['equipment'].get(k,0) for k,qty in u['equipment'].items()):raise ValueError('Permanent equipment cannot regenerate')
        if u['ammo']>p['ammo_capacity'] or u['fuel']>p['fuel_capacity']:raise ValueError('Supply capacity exceeded')
        space.position(campaign['positions'][u['id']],u['cell_id'])
        if campaign['stances'][u['id']] not in ('ready','rest','defend'):raise ValueError('Unknown stance')
        activity=campaign['activity'][u['id']]
        if not isinstance(activity,list) or len(activity)!=len(set(activity)) or not set(activity)<={'move','hold','defend','recon','resupply'}:raise ValueError('Invalid phase activity')
    applied=campaign['battle_results_applied'];battles={b['id']:b for b in world['battles']}
    for rows in world['reports'].values():
        for report in rows:space.position(campaign['reported_positions'][report['id']],report['cell_id'])
    if not isinstance(applied,dict) or any(b not in battles or battles[b]['status']!='resolved' or not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest) for b,digest in applied.items()):raise ValueError('Invalid battle application ledger')
    events={e['id']:e for e in world['events']}
    if not isinstance(campaign['movements'],dict):raise ValueError('Invalid movement archive')
    for eid,entry in campaign['movements'].items():
        if set(entry)!={'side','revision','states','geometry','road_edge_ids','ap_spent','distance_m'} or eid not in events:raise ValueError('Invalid committed route')
        event=events[eid]
        if entry['side']!=event['visibility'] or entry['side'] not in ('blue','red') or type(entry['revision']) is not int or entry['revision']!=event['release_revision'] or entry['revision']>world['revision'] or event['kind'] not in ('move','move-interrupted'):raise ValueError('Invalid route delivery')
        states=entry['states']
        if not isinstance(states,list) or not states or any(s not in space.graph for s in states):raise ValueError('Invalid route ports')
        if not isinstance(entry['road_edge_ids'],list):raise ValueError('Invalid route road references')
        cursor=0;distance=0
        for a,b in zip(states,states[1:]):
            candidates=[step for other,step in space.graph[a] if other==b]
            if a.startswith('r:') and b.startswith('r:'):
                candidates=[step for step in candidates if cursor<len(entry['road_edge_ids']) and step.get('edge_id')==entry['road_edge_ids'][cursor]];cursor+=1
            if not candidates:raise ValueError('Route jumps between disconnected ports')
            distance+=candidates[0]['length_mm']
        if cursor!=len(entry['road_edge_ids']) or distance/1000!=entry['distance_m']:raise ValueError('Route length/road mismatch')
        if type(entry['ap_spent']) is not int or entry['ap_spent']<1 or entry['ap_spent']!=event['effects'].get('ap_spent') or entry['distance_m']!=event['effects'].get('distance_m'):raise ValueError('Route/receipt mismatch')
        if entry['geometry']!=geometry_for_states(space,states):raise ValueError('Route geometry differs from recorded ports')
    v=campaign['victory']
    if set(v)!={'winner','reason'} or v['winner'] not in ('pending','blue','red','draw') or not isinstance(v['reason'],str):raise ValueError('Invalid victory state')
    return state
