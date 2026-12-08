"""M6 event director for the M3/M4 campaign.

Only bounded, auditable numeric effects understood by M3's effective_profile
are accepted. The director never creates units, changes ownership or reveals
hidden enemy state.
"""
import copy
import hashlib

from contracts import validate

EVENT_KINDS = {
    'weather': ('m3_weather_permille', '全战区机动成本修正'),
    'comms': ('m3_communications_permille', '通信协调效率修正'),
    'road': ('m3_road_permille', '道路通行效率修正'),
    'bridge': ('m3_road_permille', '桥梁/道路通行效率修正'),
}


def make_event(world, data, side=None, space=None):
    kind = data.get('kind')
    if kind not in EVENT_KINDS:
        raise ValueError('事件类型必须是 weather/comms/road/bridge')
    effect_key, label = EVENT_KINDS[kind]
    scope = list(dict.fromkeys(data.get('scope') or []))
    if scope and effect_key != 'm3_road_permille':
        raise ValueError('只有道路/桥梁事件支持局部范围')
    if space is not None:
        road_cells = getattr(space, 'road_cells', set())
        for cid in scope:
            if not isinstance(cid, str) or cid not in space.cells:
                raise ValueError('事件作用范围引用了未知格：' + str(cid))
            if cid not in road_cells:
                raise ValueError('事件作用范围必须是真实道路格：' + cid)
    target_side = data.get('side') or side
    if target_side not in ('blue', 'red'):
        raise ValueError('事件影响阵营无效')
    duration = int(data.get('duration', 1))
    if not 1 <= duration <= 12:
        raise ValueError('事件持续回合必须为 1–12')
    severity = int(data.get('severity', 1200))
    if not 100 <= severity <= 2000:
        raise ValueError('事件强度必须为 100–2000 千分比')
    visibility = data.get('visibility', 'public')
    if visibility == 'side':
        visibility = target_side
    if visibility not in ('public', 'blue', 'red'):
        raise ValueError('事件可见性无效')
    identity = f"{world['seed']}|{world['revision']}|{kind}|{target_side}|{data.get('title','')}|{severity}"
    event = {
        'id': 'event-' + hashlib.sha256(identity.encode()).hexdigest()[:24],
        'kind': effect_key,
        'clock': copy.deepcopy(world['clock']),
        'scope': scope,
        'visibility': visibility,
        'release_revision': world['revision'] + 1,
        'expires_phase': world['clock']['phase_index'] + duration,
        'effects': {effect_key: severity},
        'caused_by': 'director-' + hashlib.sha256(identity.encode()).hexdigest()[:16],
        'summary': str(data.get('title') or label)[:1000],
    }
    return validate('GameEvent', event)
