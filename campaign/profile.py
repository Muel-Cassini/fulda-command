"""Versioned M3 game settings, not claims about WARNO or historical performance."""
import copy

RULESET_ID = 'm3-campaign'
RULESET_VERSION = '0.1.0-m3'
DEFAULT = {
    'side_order': ['blue', 'red'],
    'rates_milli_ap_per_km': {'tracked': {'road': 500, 'offroad': 1600},
                            'wheeled': {'road': 400, 'offroad': 2200},
                            'foot': {'road': 1400, 'offroad': 1800}},
    'terrain_permille': {'plain': 1000, 'forest': 1600, 'town': 1400,
                        'urban': 1800, 'hills': 1500, 'water': 0},
    'max_slope_deg': {'tracked': 35, 'wheeled': 22, 'foot': 45},
    'slope_permille_per_degree': 20,
    'fatigue_permille_per_point': 4,
    'weather_by_phase': {}, 'communications_permille': 1000,
    'zoc_min_organization': 25, 'zoc_max_fatigue': 85,
    'disengage_ap': 1, 'contact_probe_ap': 1,
    'battle_ap': 1, 'battle_range_cells': 2, 'battle_support_cells': 2, 'battle_artillery_cells': 3,
    'battle_main_ap': 1, 'battle_support_ap': 1, 'battle_artillery_ap': 1,
    'battle_max_fatigue': 90, 'battle_min_organization': 20, 'battle_min_ammo': 5,
    'battle_support_power_permille': 180, 'battle_artillery_power_permille': 320,
    'command_delay_minutes': 20,
    'battle_loss_permille': 160, 'battle_destroy_equipment': 0, 'battle_retreat_organization': 12,
    'fuel_per_move_ap': {'tracked': 5, 'wheeled': 4, 'foot': 0},
    'move_fatigue_per_ap': 3, 'resupply_ap': 1, 'defend_ap': 1,
    'recon_ap': 1, 'recon_radius_cells': 2,
    'rest_fatigue_recovery': 16, 'reserve_fatigue_recovery': 8,
    'active_fatigue_recovery': 2, 'rest_organization_recovery': 12,
    'reserve_organization_recovery': 6, 'active_organization_recovery': 2,
    'recovery_supply_required': True, 'supply_through_neutral': True,
    'retreat_ap_limit': 3, 'retreat_fatigue': 12,
    'retreat_organization_loss': 15,
    'score_to_win': 10, 'max_phases': 12,
}


def profile(changes=None):
    result = copy.deepcopy(DEFAULT)
    for key, value in (changes or {}).items():
        if key not in result:
            raise ValueError('Unknown M3 rule setting: ' + key)
        result[key] = copy.deepcopy(value)
    if sorted(result['side_order']) != ['blue', 'red']:
        raise ValueError('side_order must contain blue and red once')
    for k, value in result.items():
        if isinstance(DEFAULT[k], bool):
            if type(value) is not bool: raise ValueError('Boolean setting: ' + k)
        elif type(DEFAULT[k]) is int:
            if type(value) is not int or not 0 <= value <= 100000:
                raise ValueError('Invalid integer setting: ' + k)
    for group in ('rates_milli_ap_per_km', 'fuel_per_move_ap', 'max_slope_deg'):
        if set(result[group]) != {'tracked', 'wheeled', 'foot'}:
            raise ValueError('Mobility settings incomplete')
    for mobility, rates in result['rates_milli_ap_per_km'].items():
        if set(rates) != {'road', 'offroad'} or any(type(v) is not int or v <= 0 for v in rates.values()):
            raise ValueError('Invalid movement rates')
    for values in (result['terrain_permille'], result['max_slope_deg'], result['fuel_per_move_ap']):
        if any(type(v) is not int or not 0 <= v <= 10000 for v in values.values()):
            raise ValueError('Invalid movement factors')
    if set(result['terrain_permille']) != set(DEFAULT['terrain_permille']):
        raise ValueError('Terrain settings incomplete')
    if not 100 <= result['communications_permille'] <= 10000:
        raise ValueError('Invalid communications multiplier')
    if result['contact_probe_ap'] < 1 or result['max_phases'] < 1 or result['score_to_win'] < 1:
        raise ValueError('Invalid contact or victory configuration')
    for phase, multiplier in result['weather_by_phase'].items():
        if not str(phase).isdigit() or type(multiplier) is not int or not 100 <= multiplier <= 10000:
            raise ValueError('Invalid phase weather multiplier')
    return result
