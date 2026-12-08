"""M4 unit/equipment model.

The values are small, transparent software-acceptance parameters. They are not
historical tables and do not reproduce WARNO's internal equipment database.
"""
import copy

# Components are intentionally abstract. Scenario data supplies the actual
# counts; these templates are used only by the synthetic Fulda prologue builder.
EQUIPMENT_TEMPLATES = {
    'armor': {'tanks': 31, 'ifv': 10, 'infantry': 4, 'artillery': 0, 'recon': 2, 'anti_tank': 6},
    'mech': {'tanks': 10, 'ifv': 30, 'infantry': 12, 'artillery': 2, 'recon': 2, 'anti_tank': 6},
    'infantry': {'tanks': 0, 'ifv': 6, 'infantry': 40, 'artillery': 2, 'recon': 1, 'anti_tank': 8},
    'recon': {'tanks': 6, 'ifv': 8, 'infantry': 8, 'artillery': 0, 'recon': 12, 'anti_tank': 3},
}

# Weight of each component in the abstract combat power calculation.
COMPONENT_WEIGHT = {
    'tanks': 1.35, 'ifv': .75, 'infantry': .55,
    'artillery': 1.1, 'recon': .45, 'anti_tank': .7,
}

# Loss priority when a formation takes casualties. Recon/anti-tank support is
# deliberately easier to preserve than the manoeuvre core.
LOSS_ORDER = ('tanks', 'ifv', 'infantry', 'artillery', 'anti_tank', 'recon')

ROLE_NAMES = {'armor':'装甲营','mech':'机械化营','infantry':'步兵营','recon':'侦察营'}


def template(kind):
    if kind not in EQUIPMENT_TEMPLATES:
        raise ValueError('Unknown unit kind: ' + str(kind))
    return copy.deepcopy(EQUIPMENT_TEMPLATES[kind])


def total_equipment(unit):
    return sum(max(0, int(v)) for v in (unit.get('equipment') or {}).values())


def power(unit, terrain='plain', stance='ready', support=0.0, ammo_capacity=100):
    """Return a bounded 0..100 combat power summary.

    This is a rule calculation for the prototype, not a prediction of real
    attrition. Equipment is weighted, then modified by organization, fatigue,
    supply, posture/terrain and support.
    """
    equipment = unit.get('equipment') or {}
    raw = sum(max(0, int(equipment.get(k, 0))) * w for k, w in COMPONENT_WEIGHT.items())
    # 100 equipment points is roughly a full battalion slice in this prototype.
    base = min(100.0, raw / 1.15)
    org = max(0.0, min(1.0, float(unit.get('organization', 100)) / 100.0))
    fatigue = max(0.0, min(1.0, float(unit.get('fatigue', 0)) / 100.0))
    ammo = max(0.0, min(1.0, float(unit.get('ammo', 100)) / max(1.0, float(ammo_capacity or 100))))
    status_factor = 0.55 if unit.get('status') == 'disordered' else 0.25 if unit.get('status') == 'retreating' else 1.0
    terrain_factor = {'urban': 1.25, 'town': 1.15, 'forest': 1.10, 'hills': 1.08, 'plain': 1.0}.get(terrain, 1.0)
    stance_factor = 1.15 if stance == 'defend' else 1.0
    # Ammunition is part of readiness, not a cosmetic resource: an empty
    # magazine can still defend at close range but cannot sustain full power.
    ammo_factor = 0.35 + 0.65 * ammo
    value = base * (0.35 + 0.65 * org) * (1.0 - 0.25 * fatigue) * status_factor * terrain_factor * stance_factor * ammo_factor
    return round(max(0.0, min(100.0, value + support * 100.0)), 1)


def effective_power(unit, terrain='plain', stance='ready', support=0.0, ammo_capacity=100):
    return power(unit, terrain, stance, support, ammo_capacity)


def apply_losses(unit, equipment_losses, organization_loss=0.0, fatigue_gain=0.0):
    """Apply permanent equipment losses and temporary state changes in place."""
    losses = {}
    for component, amount in (equipment_losses or {}).items():
        if component not in unit.get('equipment', {}):
            continue
        amount = max(0, int(amount))
        available = max(0, int(unit['equipment'].get(component, 0)))
        actual = min(available, amount)
        if actual:
            unit['equipment'][component] = available - actual
            losses[component] = actual
    unit['organization'] = max(0.0, min(100.0, float(unit.get('organization', 100)) - float(organization_loss)))
    unit['fatigue'] = max(0.0, min(100.0, float(unit.get('fatigue', 0)) + float(fatigue_gain)))
    if total_equipment(unit) <= 0:
        unit['status'] = 'destroyed'
        unit['ap'] = 0
    elif unit.get('status') != 'destroyed' and unit.get('status') != 'retreating':
        unit['status'] = 'disordered' if unit.get('organization', 100) < 35 else unit.get('status', 'ready')
    return losses


def loss_plan(unit, requested_total):
    """Distribute a loss budget across equipment components deterministically."""
    remaining = max(0, int(requested_total))
    result = {}
    for component in LOSS_ORDER:
        if remaining <= 0:
            break
        available = max(0, int((unit.get('equipment') or {}).get(component, 0)))
        if available <= 0:
            continue
        take = min(available, remaining)
        result[component] = take
        remaining -= take
    return result


def summary(unit):
    equipment = unit.get('equipment') or {}
    return {
        'equipment_total': total_equipment(unit),
        'components': {k: int(v) for k, v in sorted(equipment.items())},
        'power': effective_power(unit),
        'status': unit.get('status', 'ready'),
    }
