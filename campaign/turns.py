"""Phase recovery, predeclared reinforcements and deterministic objective checks."""
import copy
from .control import active,zones
from .logistics import supply_route


def reports(world,campaign,sides=('blue','red')):
    revision=world['revision']+1
    for u in world['units']:
        if u['side'] in sides:
            u['reported_revision']=revision
            campaign['reported_positions'][u['id']]=copy.deepcopy(campaign['positions'][u['id']])
    for s in sides:world['reports'][s]=[copy.deepcopy(u) for u in world['units'] if u['side']==s]


def finish_phase(space,scenario,world,campaign):
    settings=scenario['profile'];notes=[]
    for side in ('blue','red'):
        other='red' if side=='blue' else 'blue';occupied,zoc=zones(space,world['units'],other,settings)
        for objective in scenario['objectives']:
            cid=objective['cell_id']
            if world['control'][cid]==side and cid not in occupied|zoc:
                world['scores'][side]+=objective['points'];notes.append((side,cid,objective['points']))
    reached=[s for s in ('blue','red') if world['scores'][s]>=settings['score_to_win']]
    if reached:campaign['victory']={'winner':reached[0] if len(reached)==1 else 'draw','reason':'score_threshold'}
    elif world['clock']['phase_index']+1>=settings['max_phases']:
        a,b=world['scores']['blue'],world['scores']['red']
        campaign['victory']={'winner':'draw' if a==b else 'blue' if a>b else 'red','reason':'phase_limit'}
    return notes


def start_phase(space,scenario,world,campaign):
    phase=world['clock']['phase_index']
    if campaign['phase_started']==phase:return []
    if campaign['phase_started']!=phase-1:raise ValueError('Phase start must be sequential')
    settings=scenario['profile'];notes=[];snapshot=copy.deepcopy(world)
    for u in world['units']:
        uid=u['id']
        if not active(u):u['ap']=0;continue
        other='red' if u['side']=='blue' else 'blue'
        _,zoc=zones(space,snapshot['units'],other,settings)
        connected=supply_route(space,scenario,snapshot,campaign,u) is not None
        safe=u['cell_id'] not in zoc
        activities=set(campaign['activity'][uid])
        rested=bool(activities) and activities<={'hold'} and u['ap']>0
        reserve=not activities and u['ap']>0
        tier='rest' if rested else 'reserve' if reserve else 'active'
        if safe and (connected or not settings['recovery_supply_required']):
            u['fatigue']=max(0,u['fatigue']-settings[tier+'_fatigue_recovery'])
            u['organization']=min(100,u['organization']+settings[tier+'_organization_recovery'])
            if u['status']=='disordered' and u['organization']>=50:u['status']='ready'
        if u['status']=='retreating':u['status']='disordered'
        budget=min(u['max_ap'],world['rules']['ap_budget'])
        if u['fatigue']>=60:budget=max(0,budget-1)
        if u['status']=='disordered':budget//=2
        u['ap']=budget
    # An occupied arrival cell delays the scheduled unit, without revealing the blocker.
    for r in sorted(scenario['reinforcements'],key=lambda r:(r['phase'],r['unit']['id'])):
        uid=r['unit']['id'];template=r['unit'];side=template['side'];cid=template['cell_id']
        if r['phase']>phase or uid in campaign['reinforcements_arrived']:continue
        other='red' if side=='blue' else 'blue'
        occupied,zoc=zones(space,world['units'],other,settings)
        if cid in occupied|zoc or world['control'][cid] not in ('neutral',side):
            notes.append((side,cid,'reinforcement_delayed'));continue
        unit=copy.deepcopy(template);world['units'].append(unit)
        campaign['positions'][uid]=copy.deepcopy(r['anchor']);campaign['unit_profiles'][uid]=copy.deepcopy(r['profile'])
        campaign['reported_positions'][uid]=copy.deepcopy(r['anchor'])
        campaign['stances'][uid]='ready';campaign['activity'][uid]=[];campaign['reinforcements_arrived'].append(uid)
        world['control'][cid]=side;world['known_control'][side][cid]=side
        notes.append((side,cid,'reinforcement_arrived'))
    campaign['stances']={u['id']:'ready' for u in world['units']}
    campaign['activity']={u['id']:[] for u in world['units']}
    campaign['phase_started']=phase
    return notes
