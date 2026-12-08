"""Deterministic least-AP pathfinding on exact road states and legal offroad edges."""
import heapq
import math
import copy

# All factors and distances are integers. AP is rounded ONCE for a whole route.
DENOMINATOR=10**24  # mm * milli-AP/km * five permille multipliers

def ceildiv(n,d): return (n+d-1)//d


def step_cost(space, step, unit, unit_profile, settings, phase):
    terrain=space.cells[step['cell_id']]['terrain']
    slope=space.details.get(step['cell_id'],{}).get('slope_deg',0)
    kind=step['kind'];road=kind in ('road','tactical');mobility=unit_profile['mobility']
    if not road and (slope>settings['max_slope_deg'][mobility] or settings['terrain_permille'].get(terrain,0)==0):return None
    terrain_factor=1000 if road else settings['terrain_permille'][terrain]
    slope_factor=1000+math.ceil(max(0,slope))*settings['slope_permille_per_degree']
    weather=settings['weather_by_phase'].get(str(phase),1000)
    fatigue=1000+math.ceil(unit['fatigue'])*settings['fatigue_permille_per_point']
    comms=settings['communications_permille']
    if kind=='tactical':
        road_factor=step.get('tactical_permille',1000)
        road_factor=road_factor*settings.get('scoped_road_permille',{}).get(step['cell_id'],1000)//1000
    else:
        road_factor=(settings.get('scoped_road_permille',{}).get(step['cell_id'],1000) if road else 1000)
        if road and settings.get('road_permille',1000) != 1000:
            road_factor=max(road_factor,settings['road_permille'])
    rate=settings['rates_milli_ap_per_km'][mobility]['road' if road else 'offroad']
    return step['length_mm']*rate*terrain_factor*slope_factor*weather*fatigue*comms*road_factor//1000


def route(space,start,target_cell,unit,unit_profile,settings,phase,occupied=(),zoc=(),target_state=None,allowed_cells=None,kinds=None,ignore_origin_occupied=False,blocked_states=()):
    if target_cell not in space.cells: raise ValueError('Unknown destination')
    occupied,zoc=set(occupied),set(zoc);origin=space.cell(start)
    distances={start:0};previous={};queue=[(0,start)]
    end=None
    while queue:
        cost,state=heapq.heappop(queue)
        if cost!=distances[state]:continue
        cid=space.cell(state)
        if (state==target_state if target_state else cid==target_cell):end=state;break
        # Entering a hostile ZOC is an allowed terminal, never a transit shortcut.
        if cid in zoc and cid!=origin:continue
        for other,step in space.graph.get(state,[]):
            if kinds is not None and step['kind'] not in kinds:continue
            if other in blocked_states:continue
            other_cell=space.cell(other)
            traversed={other_cell,step['cell_id']}
            if (traversed & occupied)-({origin} if ignore_origin_occupied else set()):continue
            if step['cell_id'] in zoc and step['cell_id']!=origin and other_cell not in zoc:continue
            if allowed_cells is not None and not traversed<=allowed_cells:continue
            if cid in zoc and other_cell in zoc and other_cell!=cid:continue
            n=step_cost(space,step,unit,unit_profile,settings,phase)
            if n is None:continue
            total=cost+n
            if total<distances.get(other,math.inf):
                distances[other]=total;previous[other]=(state,step);heapq.heappush(queue,(total,other))
    if end is None:return None
    states=[end];steps=[];cursor=end
    while cursor!=start:
        cursor,step=previous[cursor];states.append(cursor);steps.append(step)
    states.reverse();steps.reverse();cost=distances[end]
    extra=settings['disengage_ap'] if origin in zoc and target_cell!=origin else 0
    cells=[origin]
    for i,step in enumerate(steps):
        for cid in (step['cell_id'],space.cell(states[i+1])):
            if cells[-1]!=cid:cells.append(cid)
    return {'states':states,'steps':copy.deepcopy(steps),'route':cells,'cost_units':cost,'extra_ap':extra,
            'ap':ceildiv(cost,DENOMINATOR)+extra,'length_mm':sum(s['length_mm'] for s in steps)}
