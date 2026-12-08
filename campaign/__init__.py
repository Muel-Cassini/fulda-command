"""M0 service seams. FixtureRules is an integration double, NOT M3 gameplay."""
import copy
from typing import Protocol

from contracts import validate_observation


class IntegrationPending(ValueError):
    """A module has not yet installed its production service."""


class CampaignService(Protocol):
    def quote_action(self, observation: dict, action: dict) -> dict: ...
    def apply_action(self, world: dict, actor: dict, action: dict) -> dict: ...
    def end_side(self, world: dict, actor: dict) -> dict: ...
    def start_phase(self, world: dict) -> dict: ...


class GeoService(Protocol):
    def cell_at(self, lon: float, lat: float) -> str: ...
    def cell_center(self, cell_id: str) -> dict: ...
    def terrain_at(self, cell_id: str) -> dict: ...
    def neighbors(self, cell_id: str) -> list: ...
    def road_edges(self, cell_id: str) -> list: ...


class RoadGeoService(GeoService, Protocol):
    """M1 physical graph queries; callers retain distinct road ports and AP rules."""
    def road_route(self, from_node: str, to_node: str): ...


class BattleService(Protocol):
    def prepare_battle(self, world: dict, actor: dict, action: dict) -> dict: ...
    def eligible_forces(self, observation: dict, battle_id: str) -> dict: ...
    def submit_force(self, world: dict, actor: dict, action: dict) -> dict: ...
    def resolve_battle(self, world: dict, battle_id: str) -> dict: ...


class CommandService(Protocol):
    def plan(self, observation: dict, intent: dict) -> dict: ...
    def validate_plan(self, observation: dict, plan: dict) -> dict: ...
    def dispatch(self, world: dict, actor: dict, action: dict) -> list: ...
    def deliver_pending(self, world: dict) -> list: ...


class ScenarioService(Protocol):
    def validate_package(self, package: dict) -> dict: ...
    def load_scenario(self, package: dict) -> dict: ...
    def export_package(self, world: dict) -> dict: ...
    def migrate_v1(self, scenario: dict) -> dict: ...


class ObservationService:
    """Only explicit report DTOs leave the authority boundary; never World copies."""
    def visible_events(self, world, side):
        return copy.deepcopy([ev for ev in world['events']
                              if ev['visibility'] in ('public', side)
                              and ev['release_revision'] <= world['revision']])

    def observe(self, world, side):
        obs = {k: copy.deepcopy(world[k]) for k in (
            'contract_version', 'revision', 'map_id', 'map_version',
            'ruleset_id', 'ruleset_version', 'rules', 'clock')}
        obs.update(observer_side=side, units=copy.deepcopy(world['reports'][side]),
                   contacts=copy.deepcopy(world['contacts'][side]),
                   control=copy.deepcopy(world['known_control'][side]),
                   events=self.visible_events(world, side),
                   deviations=copy.deepcopy([d for d in world['deviations'][side]
                                             if d['report_revision'] <= world['revision']]),
                   capabilities=['fixture:hold', 'fixture:end_side'],
                   integration_status='synthetic-fixture')
        return validate_observation(obs)

    def replay_observation(self, world, side, frame):
        return copy.deepcopy(world['history'][frame][side])


class FixtureRules:
    """Minimal AP/turn example for contract clients; replace with M3 adapter.

    No pathfinding, recovery, combat, communications or AI is claimed here.
    """
    def quote_action(self, observation, action):
        if action['kind'] not in ('hold', 'end_side'):
            raise IntegrationPending('行动模块尚未接入；fixture 仅支持 hold / end_side')
        units = {u['id']: u for u in observation['units']}
        if observation['clock']['active_side'] != observation['observer_side']:
            raise ValueError('当前不是本方行动阶段')
        if action['kind'] == 'hold':
            if not action['unit_ids'] or any(uid not in units for uid in action['unit_ids']):
                raise ValueError('行动无法依据本方已知单位执行')
            if any(units[uid]['ap'] - 1 < action.get('constraints', {}).get('reserve_ap', 0)
                   for uid in action['unit_ids']):
                raise ValueError('已报告 AP 不足或不满足预留约束')
        elif action['unit_ids']:
            raise ValueError('end_side 不指定单位')
        if action.get('target'):
            raise ValueError('fixture 行动不接受目标')
        return dict(command_id=action['command_id'], revision=observation['revision'],
                    executable=True, estimated_ap=1 if action['kind'] == 'hold' else 0,
                    route=[], known_risks=['合成接口测试；不代表实战规则'],
                    requires_approval=False)

    def apply_action(self, world, actor, action):
        # Both preview and submission validate against the same reported knowledge.
        self.quote_action(ObservationService().observe(world, actor['side']), action)
        if action['kind'] == 'end_side':
            return self.end_side(world, actor)
        for unit in world['units']:
            if unit['id'] in action['unit_ids']:
                # Execution failure uses a generic visible reason, no private state.
                if unit['side'] != actor['side'] or unit['ap'] < 1:
                    raise ValueError('行动在执行节点未能完成；等待部队报告')
                unit['ap'] -= 1
                unit['reported_revision'] = world['revision'] + 1
        world['reports'][actor['side']] = copy.deepcopy(
            [u for u in world['units'] if u['side'] == actor['side']])
        return {'status': 'executed', 'events': []}

    def end_side(self, world, actor):
        clock = world['clock']
        if actor['side'] != clock['active_side']:
            raise ValueError('当前不是本方行动阶段')
        clock['active_side'] = 'red' if actor['side'] == 'blue' else 'blue'
        if clock['active_side'] == 'blue':
            clock['phase_index'] += 1
        return {'status': 'executed', 'events': []}

    def start_phase(self, world):
        raise IntegrationPending('阶段恢复和增援由 M3/M6 接入')
