"""M4 multi-unit Battle state machine.

The module is deliberately rules-only: it mutates the detached World/Campaign
inside the caller's transaction and never persists or calls the network.
"""
import copy
import hashlib
import math
import random

from contracts import validate
from . import control, movement
from .effects import effective_profile
from .units import effective_power, apply_losses, loss_plan, total_equipment
from .profile import RULESET_VERSION


class BattleError(ValueError):
    pass


ROLES = {
    'main': {'label': '主战', 'enabled': True, 'reason': '装甲、机械化或步兵机动部队'},
    'support': {'label': '辅助', 'enabled': True, 'reason': '侦察、反坦克、防空或工兵分队'},
    'artillery': {'label': '炮兵', 'enabled': True, 'reason': '营属/旅属炮兵火力支援'},
    'aviation': {'label': '航空', 'enabled': False,
                 'reason': '完整航空任务与空域裁决后置，本切片不开放航空编组入口'},
    'engineer': {'label': '工兵', 'enabled': False,
                 'reason': '专用工兵任务后置；工兵效果仅由辅助角色抽象表示'},
}


def _distance_cells(space, a, b):
    return abs(space.cells[a]['center_m'][0] - space.cells[b]['center_m'][0]) / space.size + \
           abs(space.cells[a]['center_m'][1] - space.cells[b]['center_m'][1]) / space.size


def _battle_snapshot(unit, side, role):
    return {'id': unit['id'], 'side': side, 'role': role,
            'equipment': total_equipment(unit),
            'organization': round(float(unit.get('organization', 100)), 1),
            'fatigue': round(float(unit.get('fatigue', 0)), 1),
            'ammo': int(unit.get('ammo', 0)), 'status': unit.get('status', 'ready')}


def _unit(world, uid):
    return next((u for u in world['units'] if u['id'] == uid), None)


def _active_units(world, side):
    return [u for u in world['units'] if u['side'] == side and control.active(u)]


def _assigned(world, exclude_battle=None):
    result = set()
    for battle in world['battles']:
        if battle['status'] == 'resolved' or battle['id'] == exclude_battle:
            continue
        for side in ('blue', 'red'):
            result.update(battle['forces'][side])
            result.update(battle['support'][side])
            result.update((battle.get('artillery') or {}).get(side, []))
    return result


def defense_modifier(world, campaign, uid):
    """Called by Battle resolution; defence posture is an actual combat input."""
    unit = _unit(world, uid)
    if not unit:
        return 1.0
    return 1.2 if unit['status'] == 'ready' and (campaign or {}).get('stances', {}).get(uid) == 'defend' else 1.0


def role_candidates(unit):
    equipment = unit.get('equipment') or {}
    candidates = []
    if equipment.get('tanks', 0) + equipment.get('ifv', 0) + equipment.get('infantry', 0) > 0:
        candidates.append('main')
    if equipment.get('recon', 0) + equipment.get('anti_tank', 0) + equipment.get('anti_air', 0) + equipment.get('engineer', 0) > 0:
        candidates.append('support')
    if equipment.get('artillery', 0) >= 2:
        candidates.append('artillery')
    return candidates


class BattleService:
    def __init__(self, space, scenario, retreat_options=None):
        self.space = space
        self.scenario = scenario
        self.settings = scenario['profile']
        self.retreat_options = retreat_options

    # ------------------------------------------------------------------
    # costs and readiness
    # ------------------------------------------------------------------
    def costs(self):
        return {'main': self.settings['battle_main_ap'],
                'support': self.settings['battle_support_ap'],
                'artillery': self.settings['battle_artillery_ap'],
                'prepare': self.settings['battle_ap']}

    def _readiness_reasons(self, unit, cost):
        reasons = []
        if unit['status'] == 'destroyed':
            reasons.append('单位已摧毁')
        elif unit['status'] == 'retreating':
            reasons.append('单位正在退却，不能参战')
        if unit['ap'] < cost:
            reasons.append(f'AP 不足（需要 {cost}，当前 {unit["ap"]}）')
        if unit['fatigue'] > self.settings['battle_max_fatigue']:
            reasons.append(f'疲劳过高（{round(unit["fatigue"])} > {self.settings["battle_max_fatigue"]}）')
        if unit['organization'] < self.settings['battle_min_organization']:
            reasons.append(f'组织过低（{round(unit["organization"])} < {self.settings["battle_min_organization"]}）')
        if unit['ammo'] < self.settings['battle_min_ammo']:
            reasons.append(f'弹药不足（{unit["ammo"]} < {self.settings["battle_min_ammo"]}）')
        return reasons

    def _route_reasons(self, world, campaign, unit, battle, side, settings):
        if not campaign:
            return []
        if unit['id'] not in campaign.get('positions', {}):
            return ['缺少权威位置，无法校验参战路线']
        other = 'red' if side == 'blue' else 'blue'
        occupied, zoc = control.zones(self.space, world['units'], other, settings)
        occupied = occupied - {battle['cell_id']}
        # Eligibility checks a physically passable approach; entering an enemy
        # ZOC remains an execution risk handled by movement, not a hard ban on
        # supporting a battle that is already adjacent.
        zoc = set()
        try:
            start = self.space.position(campaign['positions'][unit['id']], unit['cell_id'])
            found = movement.route(self.space, start, battle['cell_id'], unit,
                                   campaign['unit_profiles'][unit['id']], settings,
                                   world['clock']['phase_index'], occupied, zoc)
        except (ValueError, KeyError):
            return ['没有可通行路线抵达交战格']
        return [] if found else ['没有可通行路线抵达交战格']

    def _role_limits(self):
        return {'main': self.settings['battle_range_cells'],
                'support': self.settings['battle_range_cells'] + self.settings['battle_support_cells'],
                'artillery': self.settings['battle_range_cells'] + self.settings['battle_artillery_cells']}

    def distance_cells(self, a, b):
        """Grid distance shared with M3 previews so a quote matches execution."""
        return _distance_cells(self.space, a, b)

    # ------------------------------------------------------------------
    # preparation and eligibility
    # ------------------------------------------------------------------
    def prepare(self, world, campaign, actor, action):
        side = actor['side']
        other = 'red' if side == 'blue' else 'blue'
        target = (action.get('target') or {})
        cell_id = target.get('cell_id')
        if not cell_id or cell_id not in self.space.cells:
            raise BattleError('发起交战需要一个有效的目标格')
        ids = list(dict.fromkeys(action.get('unit_ids') or []))
        if not ids:
            raise BattleError('发起交战至少需要一个本方单位')
        units = [_unit(world, uid) for uid in ids]
        if any(u is None or u['side'] != side or not control.active(u) for u in units):
            raise BattleError('参战单位必须是本方仍可作战的单位')
        if any(u['status'] == 'retreating' for u in units):
            raise BattleError('退却中的部队不能发起交战')
        already = _assigned(world)
        if already & set(ids):
            raise BattleError('部队正在参与尚未结束的交战')
        if any(_distance_cells(self.space, u['cell_id'], cell_id) > self.settings['battle_range_cells'] for u in units):
            raise BattleError('目标超出交战距离')
        settings = effective_profile(self.settings, world, side)
        probe = {'id': '__prepare__', 'cell_id': cell_id}
        for unit in units:
            reasons = self._readiness_reasons(unit, self.settings['battle_ap'])
            reasons += self._route_reasons(world, campaign, unit, probe, side, settings)
            if reasons:
                raise BattleError(f'发起部队 {unit["id"]} 不合格：' + '；'.join(reasons))
        defenders = [u for u in _active_units(world, other) if u['cell_id'] == cell_id]
        if not defenders:
            raise BattleError('目标格没有已知可交战的敌军')
        # M3's observation contract is enforced by CampaignRules.plan before
        # this authoritative mutation; no unreported enemy position is used.
        identity = f"{world['seed']}|{world['revision']}|{side}|{cell_id}|{','.join(sorted(ids))}"
        battle_id = 'battle-' + hashlib.sha256(identity.encode()).hexdigest()[:24]
        if any(b['id'] == battle_id for b in world['battles']):
            raise BattleError('同一交战已存在')
        battle = validate('Battle', {
            'id': battle_id, 'cell_id': cell_id,
            'reason': action.get('reason', '玩家发起交战'),
            'status': 'preparing',
            'forces': {side: ids, other: [u['id'] for u in defenders]},
            'support': {'blue': [], 'red': []},
            'artillery': {'blue': [], 'red': []},
            'submitted': {'blue': False, 'red': False},
            'seed': (world['seed'] * 7919 + len(world['battles']) + world['revision'] * 31) % 2147483647,
            'ruleset_version': RULESET_VERSION,
            'adjudication': {'modifier': 0.0, 'reason': ''},
            'result': {'winner': 'pending', 'losses': {'blue': {}, 'red': {}}},
        })
        world['battles'].append(battle)
        return battle

    def eligible(self, world, side, battle, campaign=None):
        """Return role options plus the reasons each unavailable unit cannot join."""
        options = {'forces': [], 'support': [], 'artillery': [],
                   'costs': self.costs(), 'roles': copy.deepcopy(ROLES), 'unavailable': []}
        if side not in ('blue', 'red'):
            raise BattleError('观察阵营无效')
        settings = effective_profile(self.settings, world, side)
        other = 'red' if side == 'blue' else 'blue'
        assigned = _assigned(world, battle['id'])
        limits = self._role_limits()
        known_selected = {
            'forces': set(battle['forces'][side]),
            'support': set(battle['support'][side]),
            'artillery': set((battle.get('artillery') or {}).get(side, [])),
        }
        for unit in _active_units(world, side):
            uid = unit['id']
            selected = next((role for role in ('forces', 'support', 'artillery')
                             if uid in known_selected[role]), None)
            if selected and not battle['submitted'][side]:
                options[selected].append(uid)
                continue
            if uid in assigned:
                options['unavailable'].append({'unit_id': uid, 'role': 'all',
                                               'reasons': ['已编入其它未结算交战'],
                                               'roles': {}})
                continue
            distance = _distance_cells(self.space, unit['cell_id'], battle['cell_id'])
            candidates = role_candidates(unit)
            role_reasons = {}
            for role in candidates:
                reasons = self._readiness_reasons(unit, self.settings[f'battle_{role}_ap'])
                if distance > limits[role]:
                    reasons.append(f'距离超出{ROLES[role]["label"]}范围（{distance:.1f} > {limits[role]}）')
                if not reasons:
                    reasons += self._route_reasons(world, campaign, unit, battle, side, settings)
                role_reasons[role] = reasons
                if not reasons:
                    options[{'main': 'forces', 'support': 'support', 'artillery': 'artillery'}[role]].append(uid)
            if not any(not reasons for reasons in role_reasons.values()):
                reasons = sorted({reason for values in role_reasons.values() for reason in values})
                if not candidates:
                    reasons.append('单位没有可用的参战角色')
                options['unavailable'].append({'unit_id': uid, 'role': 'all',
                                               'reasons': reasons, 'roles': role_reasons})
        return options

    # ------------------------------------------------------------------
    # submission / resolution
    # ------------------------------------------------------------------
    def submit(self, world, campaign, actor, action):
        side = actor['side']
        battle_id = (action.get('target') or {}).get('battle_id')
        battle = next((b for b in world['battles'] if b['id'] == battle_id), None)
        if not battle:
            raise BattleError('交战不存在')
        if battle['status'] == 'resolved':
            raise BattleError('交战已经结算')
        if battle['submitted'][side]:
            raise BattleError('本方已经提交过参战编组')
        options = self.eligible(world, side, battle, campaign)
        main = list(dict.fromkeys(action.get('unit_ids') or []))
        support = list(dict.fromkeys((action.get('constraints') or {}).get('support_ids') or []))
        artillery = list(dict.fromkeys((action.get('constraints') or {}).get('artillery_ids') or []))
        if not main:
            raise BattleError('至少需要一支主战部队')
        unavailable = {row['unit_id']: row['reasons'] for row in options['unavailable']}
        for role, ids, key in (('主战', main, 'forces'), ('支援', support, 'support'), ('炮兵', artillery, 'artillery')):
            for uid in ids:
                if uid not in options[key]:
                    reason = '；'.join(unavailable.get(uid) or [f'不在可{role}范围'])
                    raise BattleError(f'{role}部队 {uid} 不可用：{reason}')
        if set(main) & (set(support) | set(artillery)) or set(support) & set(artillery):
            raise BattleError('同一部队不能同时承担两个参战角色')
        battle['forces'][side] = main
        battle['support'][side] = support
        battle.setdefault('artillery', {'blue': [], 'red': []})
        battle['artillery'][side] = artillery
        battle['submitted'][side] = True
        battle['status'] = 'submitted'
        if battle['submitted']['blue'] and battle['submitted']['red']:
            battle['status'] = 'locked'
            self.resolve(world, campaign, battle)
        return battle

    def auto_submit(self, world, campaign, side, battle):
        options = self.eligible(world, side, battle, campaign)
        if not options['forces']:
            return None
        main = options['forces'][:3]
        support = [uid for uid in options['support'][:1] if uid not in main]
        artillery = [uid for uid in options['artillery'][:1] if uid not in main + support]
        actor = {'side': side, 'mode': 'intent', 'role': 'rules_ai'}
        action = {'command_id': f'auto-{battle["id"][-12:]}-{side}', 'expected_revision': world['revision'],
                  'kind': 'submit_force', 'unit_ids': main, 'target': {'battle_id': battle['id']},
                  'constraints': {'support_ids': support, 'artillery_ids': artillery}}
        return self.submit(world, campaign, actor, action)

    def resolve(self, world, campaign, battle):
        if battle['status'] == 'resolved':
            return battle
        terrain = self.space.cells[battle['cell_id']]['terrain']
        rng = random.Random(battle['seed'] + world['revision'] * 17)
        powers = {}
        stances = {'blue': [], 'red': []}
        for side in ('blue', 'red'):
            units = [_unit(world, uid) for uid in battle['forces'][side]]
            support_units = [_unit(world, uid) for uid in battle['support'][side]]
            artillery_units = [_unit(world, uid) for uid in (battle.get('artillery') or {}).get(side, [])]
            active_units = [u for u in units + support_units + artillery_units if u]
            for unit in active_units:
                stances[side].append(campaign.get('stances', {}).get(unit['id'], 'ready'))

            def contribution(unit, weight):
                if not unit:
                    return 0.0
                stance = campaign.get('stances', {}).get(unit['id'], 'ready')
                cap = campaign.get('unit_profiles', {}).get(unit['id'], {}).get('ammo_capacity', 100)
                return effective_power(unit, terrain, stance, ammo_capacity=cap) * \
                    defense_modifier(world, campaign, unit['id']) * weight

            base = sum(contribution(u, 1.0) for u in units if u)
            support = sum(contribution(u, self.settings['battle_support_power_permille'] / 1000.0)
                          for u in support_units if u)
            artillery = sum(contribution(u, self.settings['battle_artillery_power_permille'] / 1000.0)
                            for u in artillery_units if u)
            powers[side] = max(0.0, base + support + artillery) * rng.uniform(.92, 1.08)
        blue, red = powers['blue'], powers['red']
        if blue <= 0 and red <= 0:
            winner = 'draw'
        elif blue <= 0:
            winner = 'red'
        elif red <= 0:
            winner = 'blue'
        elif blue >= red * 1.06:
            winner = 'blue'
        elif red >= blue * 1.06:
            winner = 'red'
        else:
            winner = 'draw'
        # Capture pre-combat unit cards for the WARNO-style after-action view.
        snapshots = {'before': {}, 'after': {}}
        for side in ('blue', 'red'):
            for role, ids in (('forces', battle['forces'][side]), ('support', battle['support'][side]),
                              ('artillery', (battle.get('artillery') or {}).get(side, []))):
                for uid in ids:
                    unit = _unit(world, uid)
                    if unit:
                        snapshots['before'][uid] = _battle_snapshot(unit, side, role)
        losses = {'blue': {}, 'red': {}}
        difficulty = campaign.get('settings', {}).get('difficulty', 'standard')
        difficulty_factor = {'tutorial': 0.75, 'standard': 1.0, 'hard': 1.25}.get(difficulty, 1.0)
        difficulty_side = campaign.get('settings', {}).get('difficulty_side', 'blue')
        pending_adjudication = campaign.get('adjudication')
        adjudication_side = pending_adjudication.get('side') if pending_adjudication else None
        adjudication_modifier = float(pending_adjudication.get('modifier', 0.0)) if pending_adjudication else 0.0
        for side in ('blue', 'red'):
            own = [_unit(world, uid) for uid in
                   battle['forces'][side] + battle['support'][side] + (battle.get('artillery') or {}).get(side, [])]
            enemy_power = powers['red' if side == 'blue' else 'blue']
            own_power = max(1.0, powers[side])
            ratio = max(.25, min(2.5, enemy_power / own_power))
            for unit in own:
                if not unit or not control.active(unit):
                    continue
                side_modifier = adjudication_modifier if adjudication_side == side else 0.0
                side_difficulty = difficulty_factor if side == difficulty_side else 1.0
                budget = int(round(total_equipment(unit) * self.settings['battle_loss_permille'] / 1000 * ratio * side_difficulty * (1 + side_modifier) * rng.uniform(.75, 1.25)))
                budget = min(budget, total_equipment(unit))
                plan = loss_plan(unit, budget)
                actual = apply_losses(unit, plan, organization_loss=6 + 10 * ratio, fatigue_gain=7 + 9 * ratio)
                for component, count in actual.items():
                    losses[side][component] = losses[side].get(component, 0) + count
                if unit['id'] in battle['support'][side]:
                    unit['ap'] = max(0, unit['ap'] - 1)
                    unit['ammo'] = max(0, int(unit.get('ammo', 0)) - max(2, int(round(5 * ratio))))
                if unit['id'] in (battle.get('artillery') or {}).get(side, []):
                    unit['ap'] = max(0, unit['ap'] - 1)
                    unit['ammo'] = max(0, int(unit.get('ammo', 0)) - max(3, int(round(9 * ratio))))
                if unit['id'] in battle['forces'][side]:
                    unit['ap'] = max(0, unit['ap'] - 1)
                    unit['ammo'] = max(0, int(unit.get('ammo', 0)) - max(4, int(round(12 * ratio))))
                if unit['status'] != 'destroyed' and unit['organization'] < 30:
                    unit['status'] = 'disordered'
                # A losing remnant below the scenario threshold is removed
                # rather than left as a zero-strength ghost unit. Default 0 keeps
                # existing rules unchanged; the demo scenario opts in.
                threshold = int(self.settings.get('battle_destroy_equipment', 0) or 0)
                if threshold and winner in ('blue', 'red') and side != winner and control.active(unit) and total_equipment(unit) <= threshold:
                    for component, amount in list(unit['equipment'].items()):
                        amount = max(0, int(amount))
                        if amount:
                            losses[side][component] = losses[side].get(component, 0) + amount
                            unit['equipment'][component] = 0
                    unit['status'] = 'destroyed'
                    unit['ap'] = 0
            if winner == 'draw':
                # Both sides exhaust a little extra organization; no territorial change.
                for unit in own:
                    if unit and control.active(unit):
                        unit['organization'] = max(0, unit['organization'] - 3)
        battle['result'] = {'winner': winner, 'losses': losses,
                            'power': {side: round(powers[side], 2) for side in ('blue', 'red')},
                            'stances': stances}
        battle['status'] = 'resolved'
        battle['submitted'] = {'blue': True, 'red': True}
        battle['adjudication'] = {'modifier': adjudication_modifier,
                                   'reason': (pending_adjudication.get('reason') if pending_adjudication else '规则结算；装备损失、组织、疲劳与弹药消耗均由程序计算'),
                                   'side': adjudication_side or '',
                                   'case': (pending_adjudication.get('case') if pending_adjudication else '')}
        if pending_adjudication:
            campaign['adjudication'] = None
        # A defeated side must either retreat or become disordered/destroyed.
        if winner in ('blue', 'red'):
            loser = 'red' if winner == 'blue' else 'blue'
            for unit in [u for u in world['units'] if u['id'] in battle['forces'][loser] + battle['support'][loser] + (battle.get('artillery') or {}).get(loser, [])]:
                if control.active(unit):
                    unit['status'] = 'retreating'
        for uid, before in snapshots['before'].items():
            unit = _unit(world, uid)
            if unit:
                snapshots['after'][uid] = _battle_snapshot(unit, before['side'], before['role'])
        battle['result']['snapshots'] = snapshots
        return battle

    # ------------------------------------------------------------------
    # views
    # ------------------------------------------------------------------
    def view(self, world, side, battle):
        known = {u['id'] for u in world['reports'][side]}
        own_units = []
        for uid in battle['forces'][side] + battle['support'][side] + (battle.get('artillery') or {}).get(side, []):
            if uid not in known:
                continue
            unit = _unit(world, uid)
            if unit:
                own_units.append({'id': uid, 'organization': round(float(unit.get('organization', 100)), 1),
                                  'fatigue': round(float(unit.get('fatigue', 0)), 1),
                                  'ammo': int(unit.get('ammo', 0)), 'status': unit.get('status', 'ready')})
        result = battle.get('result') or {}
        losses = result.get('losses') if isinstance(result, dict) else None
        destroyed = {'blue': 0, 'red': 0}
        for battle_side in ('blue', 'red'):
            for uid in battle['forces'][battle_side] + battle['support'][battle_side] + (battle.get('artillery') or {}).get(battle_side, []):
                unit = _unit(world, uid)
                if unit and unit.get('status') == 'destroyed':
                    destroyed[battle_side] += 1
        own_ids = set(battle['forces'][side] + battle['support'][side] + (battle.get('artillery') or {}).get(side, []))
        raw_snapshots = (battle.get('result') or {}).get('snapshots') or {}
        own_snapshots = {'before': {uid: copy.deepcopy(item) for uid, item in (raw_snapshots.get('before') or {}).items() if uid in own_ids},
                         'after': {uid: copy.deepcopy(item) for uid, item in (raw_snapshots.get('after') or {}).items() if uid in own_ids}}
        return validate('BattleView', {
            'id': battle['id'], 'cell_id': battle['cell_id'], 'status': battle['status'],
            'own_forces': [uid for uid in battle['forces'][side] if uid in known],
            'own_support': [uid for uid in battle['support'][side] if uid in known],
            'own_artillery': [uid for uid in (battle.get('artillery') or {}).get(side, []) if uid in known],
            'own_submitted': battle['submitted'][side],
            'enemy_submitted': battle['submitted'][other_side(side)],
            'winner': result.get('winner', 'pending'),
            'losses': losses or {'blue': {}, 'red': {}},
            'own_units': own_units,
            'snapshots': own_snapshots,
            'destroyed': destroyed,
            'adjudication': battle.get('adjudication') or {'modifier': 0.0, 'reason': ''},
        })

    def list_views(self, world, side):
        result = []
        for battle in world['battles']:
            own = battle['forces'][side] + battle['support'][side] + (battle.get('artillery') or {}).get(side, [])
            if any(uid in {u['id'] for u in world['reports'][side]} for uid in own):
                result.append(self.view(world, side, battle))
        return result

    def global_view(self, world, battle):
        """Omniscient read-only battle matrix for an authorized spectator."""
        result = battle.get('result') or {}
        return {
            'id': battle['id'], 'cell_id': battle['cell_id'], 'status': battle['status'],
            'reason': battle['reason'], 'seed': battle['seed'],
            'blue_forces': list(battle['forces']['blue']), 'red_forces': list(battle['forces']['red']),
            'blue_support': list(battle['support']['blue']), 'red_support': list(battle['support']['red']),
            'blue_artillery': list((battle.get('artillery') or {}).get('blue', [])),
            'red_artillery': list((battle.get('artillery') or {}).get('red', [])),
            'submitted': copy.deepcopy(battle['submitted']),
            'winner': result.get('winner', 'pending'),
            'losses': copy.deepcopy(result.get('losses') or {'blue': {}, 'red': {}}),
            'power': copy.deepcopy(result.get('power') or {}),
            'stances': copy.deepcopy(result.get('stances') or {}),
            'snapshots': copy.deepcopy(result.get('snapshots') or {'before': {}, 'after': {}}),
            'destroyed': {'blue': sum(1 for uid in battle['forces']['blue'] + battle['support']['blue'] + (battle.get('artillery') or {}).get('blue', []) if (_unit(world, uid) or {}).get('status') == 'destroyed'),
                          'red': sum(1 for uid in battle['forces']['red'] + battle['support']['red'] + (battle.get('artillery') or {}).get('red', []) if (_unit(world, uid) or {}).get('status') == 'destroyed')},
            'adjudication': copy.deepcopy(battle.get('adjudication') or {'modifier': 0.0, 'reason': ''}),
        }

    def list_global_views(self, world):
        return [self.global_view(world, battle) for battle in world['battles']]


def other_side(side):
    return 'red' if side == 'blue' else 'blue'
