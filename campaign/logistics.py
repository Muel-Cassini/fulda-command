"""Supply queries use the same port graph; no cell-ID joins across rivers."""
from .control import zones,known_zones
from .movement import route
from .effects import effective_profile


def supply_route(space,scenario,world_or_observation,campaign,unit,planning=False):
    side=unit['side'];settings=effective_profile(scenario['profile'],world_or_observation,side);other='red' if side=='blue' else 'blue'
    occupied,zoc=known_zones(space,world_or_observation) if planning else zones(space,world_or_observation['units'],other,settings)
    if unit['cell_id'] in occupied or unit['cell_id'] in zoc:return None
    control=world_or_observation['control']
    allowed={cid for cid in space.cells if control.get(cid,'unknown')==side or (settings['supply_through_neutral'] and control.get(cid,'unknown')=='neutral')}
    if unit['cell_id'] not in allowed:return None
    end=space.position(campaign['positions'][unit['id']],unit['cell_id'])
    truck={**unit,'fatigue':0};p={'mobility':'wheeled'};best=None
    for depot in scenario['depots'][side]:
        if depot['cell_id'] not in allowed or depot['cell_id'] in zoc|occupied:continue
        start=space.position(depot['anchor'],depot['cell_id'])
        candidate=route(space,start,unit['cell_id'],truck,p,settings,world_or_observation['clock']['phase_index'],occupied,zoc,target_state=end,allowed_cells=allowed)
        if candidate and (best is None or (candidate['cost_units'],candidate['states'])<(best['cost_units'],best['states'])):best=candidate
    return best
