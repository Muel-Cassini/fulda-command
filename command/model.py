"""Optional M5 model planner. Output is untrusted and validated by M3/M4."""
import json

import ai

SCHEMA = ('{"summary":"short reason","actions":[{"unit_id":"own unit id",'
          '"kind":"move|defend|recon|resupply|hold|prepare_battle",'
          '"target":"cell id (move/prepare) or battle id (submit)"}]}')


def plan(service, side, intent, cfg, usage):
    observation = service.host.state(side)
    if observation['clock']['active_side'] != side:
        return None
    context = {
        'side': side,
        'clock': observation['clock'],
        'revision': observation['revision'],
        'units': observation['units'],
        'contacts': observation['contacts'],
        'control': observation['control'],
        'events': observation['events'],
        'intent': intent,
        'map_id': observation['map_id'],
        'note': '只使用已送达 Observation；不得修改世界状态或引用未报告敌军。',
    }
    shim = {'usage': usage, 'ai_records': [], 'turn': observation['clock']['phase_index']}
    obj = ai.call(shim, cfg, 'M5 战役指挥官', context, SCHEMA)
    actions = obj.get('actions') if isinstance(obj, dict) else None
    if not isinstance(actions, list):
        raise ValueError('模型输出缺少 actions 数组')
    result = []
    rejected = []
    intent_data = intent if isinstance(intent, dict) else {'text': str(intent or '')}
    risk = str(intent_data.get('risk', 'medium') or 'medium')
    prohibitions = str(intent_data.get('prohibitions', '') or '')
    priority = str(intent_data.get('priority', 'normal') or 'normal')
    allowed_cells = [cid for cid in (intent_data.get('allowed_cells') or [])]
    avoid_battle = risk == 'low' or any(word in prohibitions for word in ('不主动交战', '不交战', '避免交战'))
    units_by_id = {u['id']: u for u in observation.get('units', [])}
    for index, item in enumerate(actions[:80]):
        if not isinstance(item, dict) or not item.get('unit_id') or item.get('kind') not in (
                'move', 'defend', 'recon', 'resupply', 'hold', 'prepare_battle'):
            rejected.append({'index': index, 'reason': '模型行动字段无效'})
            continue
        action = {'command_id': f'model-{side}-{observation["revision"]}-{index}',
                  'expected_revision': observation['revision'], 'kind': item['kind'],
                  'unit_ids': [item['unit_id']]}
        target = item.get('target')
        if item['kind'] == 'prepare_battle' and avoid_battle:
            rejected.append({'index': index, 'reason': '意图禁止主动交战'})
            continue
        if item['kind'] == 'move' and any(word in prohibitions for word in ('不移动', '禁止移动', '固守')):
            rejected.append({'index': index, 'reason': '意图禁止移动'})
            continue
        if item['kind'] in ('move', 'prepare_battle'):
            if not isinstance(target, str):
                rejected.append({'index': index, 'reason': '缺少目标格'})
                continue
            if isinstance(intent, dict) and intent.get('target') and target != intent['target']:
                rejected.append({'index': index, 'reason': '意图限定目标外行动'})
                continue
            if allowed_cells and target not in allowed_cells:
                rejected.append({'index': index, 'reason': '意图允许区域外行动'})
                continue
            action['target'] = {'cell_id': target}
        if item.get('support_ids'):
            action['constraints'] = {'support_ids': item['support_ids'][:20]}
        try:
            unit = units_by_id.get(item['unit_id'], {})
            preview = service.host.preview({'side': side, 'mode': 'intent', 'role': 'model_ai'}, action)
            reserve = int(intent_data.get('reserve_ap', 0) or 0)
            if reserve and unit.get('ap', 0) - int(preview.get('estimated_ap', 0)) < reserve:
                rejected.append({'index': index, 'reason': '保留 AP 约束'})
                continue
            result.append({'action': action, 'preview': preview})
        except Exception as exc:
            rejected.append({'index': index, 'reason': str(exc)[:300]})
    if not result:
        raise ValueError('模型没有提供通过合法行动校验的方案')
    return {'side': side, 'mode': 'intent', 'role': 'model_ai',
            'summary': str(obj.get('summary') or '模型方案，已逐条经过规则校验')[:1000],
            'actions': result, 'rejected': rejected, 'usage': usage}
