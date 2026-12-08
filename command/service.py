"""M5 command service.

The planner only reads a filtered Observation. Execution goes through the same
M3/Battle action seam as the player, so model/rules AI cannot bypass AP,
visibility, battle submission or transaction rules.
"""
import copy
import hashlib

from campaign import control
from campaign.effects import effective_profile
import ai
from . import model


def _id(prefix, *parts):
    return prefix + '-' + hashlib.sha256('|'.join(map(str, parts)).encode()).hexdigest()[:20]


class CommandPlan(dict):
    """Small JSON-friendly plan: summary, intent and validated action previews."""


class CommandService:
    def __init__(self, host):
        self.host = host

    # ------------------------------------------------------------------
    # observation helpers
    # ------------------------------------------------------------------
    def _objectives(self, observation):
        return [o for o in self.host.scenario['objectives'] if o['cell_id'] in self.host.space.cells]

    def _contact_cells(self, observation):
        cells = set()
        for contact in observation.get('contacts') or []:
            cells.update(self.host.space.near_contact(contact))
        return cells

    def _target_for(self, observation, unit, intent='', allowed_cells=None):
        side = observation['observer_side']
        if isinstance(intent, dict):
            if intent.get('target') and intent['target'] in self.host.space.cells:
                return intent['target']
            intent = intent.get('text', '')
        intent = intent or ''
        objectives = self._objectives(observation)
        if allowed_cells:
            objectives = [o for o in objectives if o['cell_id'] in allowed_cells]
        contacts = self._contact_cells(observation)
        if allowed_cells:
            contacts = {cid for cid in contacts if cid in allowed_cells}
        priority = intent.get('priority', 'normal') if isinstance(intent, dict) else 'normal'
        aggressive = any(word in intent for word in ('进攻', '推进', '夺取', 'attack')) or priority == 'high'
        defensive = any(word in intent for word in ('防守', '守住', '迟滞', 'defend', 'hold')) or priority == 'low'
        if isinstance(intent, str) and any(word in intent for word in ('不交战', '避免交战', '保存')):
            aggressive = False
        if self._kind(unit) == 'recon' and contacts:
            return min(contacts, key=lambda cid: self._distance(unit['cell_id'], cid))
        if not objectives:
            return unit['cell_id']
        held = [o for o in objectives if observation['control'].get(o['cell_id']) == side]
        candidates = held if defensive else [o for o in objectives if observation['control'].get(o['cell_id']) != side]
        if not candidates:
            candidates = objectives
        if aggressive and contacts:
            candidates = sorted(candidates, key=lambda o: min(
                (self._distance(o['cell_id'], c) for c in contacts), default=0))
        return min(candidates, key=lambda o: self._distance(unit['cell_id'], o['cell_id']))['cell_id']

    @staticmethod
    def _kind(unit):
        equipment = unit.get('equipment') or {}
        if equipment.get('recon', 0) >= 8:
            return 'recon'
        if equipment.get('tanks', 0) >= 20:
            return 'armor'
        if equipment.get('infantry', 0) >= 20 and equipment.get('tanks', 0) < 5:
            return 'infantry'
        return 'mech'

    def _distance(self, a, b):
        cell_a, cell_b = self.host.space.cells[a], self.host.space.cells[b]
        return abs(cell_a['center_m'][0] - cell_b['center_m'][0]) / self.host.space.size + \
               abs(cell_a['center_m'][1] - cell_b['center_m'][1]) / self.host.space.size

    # ------------------------------------------------------------------
    # rules planner
    # ------------------------------------------------------------------
    def plan(self, side, intent='', mode='intent', cfg=None, usage=None, max_actions=1000):
        intent_data = intent if isinstance(intent, dict) else {'text':str(intent or '')}
        intent_text = intent_data.get('text', '')
        target_override = intent_data.get('target') or ''
        reserve_ap = int(intent_data.get('reserve_ap', 0) or 0)
        prohibitions = str(intent_data.get('prohibitions', '') or '')
        risk = str(intent_data.get('risk', 'medium') or 'medium')
        priority = str(intent_data.get('priority', 'normal') or 'normal')
        allowed_cells = [cid for cid in (intent_data.get('allowed_cells') or []) if cid in self.host.space.cells]
        avoid_battle = any(word in prohibitions for word in ('不主动交战', '不交战', '避免交战')) or risk == 'low'
        if cfg is not None and ai.available(cfg):
            try:
                candidate = model.plan(self, side, intent_data, cfg, usage or {'calls':0,'input_tokens':0,'output_tokens':0,'failures':0})
                if candidate:return candidate
            except Exception as exc:
                # Model output never bypasses rules; fall back to the deterministic planner.
                pass
        observation = self.host.state(side)
        plan = CommandPlan(side=side, mode=mode, intent=intent, summary='', actions=[], rejected=[])
        if observation['clock']['active_side'] != side:
            plan['summary'] = '当前不是本方行动阶段'
            return plan
        objectives = self._objectives(observation)
        used = set()
        # A commander with a delivered contact can order a battle. The target
        # cell is one of the delivered uncertainty cells; the authoritative
        # BattleService still checks that an enemy is actually there.
        if not avoid_battle:
            existing_battles = {battle['cell_id'] for battle in self.host.store.battle_list(side) if battle['status'] != 'resolved'}
            for contact in observation.get('contacts') or []:
                if len(plan['actions']) >= max_actions:
                    break
                near = self.host.space.near_contact(contact)
                def near_key(cell_id):
                    center = self.host.space.cells[cell_id]['center_wgs84']
                    return (center[0] - contact['position'][0]) ** 2 + (center[1] - contact['position'][1]) ** 2
                for cell_id in sorted(near, key=near_key):
                    if cell_id in existing_battles:
                        continue
                    if allowed_cells and cell_id not in allowed_cells:
                        continue
                    nearby = [u for u in observation['units']
                              if u['id'] not in used and u.get('status') not in ('destroyed', 'retreating')
                              and u.get('ap', 0) >= self.host.scenario['profile']['battle_ap']
                              and self._distance(u['cell_id'], cell_id) <= self.host.scenario['profile']['battle_range_cells']]
                    if not nearby:
                        continue
                    if target_override and cell_id != target_override:
                        continue
                    nearby = sorted(nearby, key=lambda u: self._distance(u['cell_id'], cell_id))[:3]
                    if reserve_ap and any(u['ap'] - self.host.scenario['profile']['battle_ap'] < reserve_ap for u in nearby):
                        plan['rejected'].append({'unit_id': nearby[0]['id'], 'kind': 'prepare_battle', 'reason': '保留 AP 约束'})
                        continue
                    action = {'command_id': _id('ai-battle-' + side, observation['revision'], cell_id, ','.join(u['id'] for u in nearby)),
                              'expected_revision': observation['revision'], 'kind': 'prepare_battle',
                              'unit_ids': [u['id'] for u in nearby], 'target': {'cell_id': cell_id}}
                    try:
                        preview = self.host.preview({'side': side, 'mode': 'intent', 'role': 'rules_ai'}, action)
                    except Exception as exc:
                        plan['rejected'].append({'unit_id': nearby[0]['id'], 'kind': 'prepare_battle', 'reason': str(exc)[:300]})
                        continue
                    plan['actions'].append({'action': action, 'preview': preview})
                    used.update(u['id'] for u in nearby)
                    existing_battles.add(cell_id)
                    break
        for unit in observation['units']:
            if unit['id'] in used:
                continue
            if unit.get('status') == 'destroyed' or unit.get('ap', 0) <= 0:
                continue
            if any(u for u in observation['units'] if u['id'] == unit['id'] and not any(u.get('equipment', {}).values())):
                continue
            low_supply = unit.get('ammo', 100) < 30 or unit.get('fuel', 100) < 25 or unit.get('organization', 100) < 35
            target = self._target_for(observation, unit, intent_data, allowed_cells)
            kind = 'reserve'
            try:
                autonomy_enabled = bool(self.host.store.read()['campaign'].get('settings', {}).get('autonomy', True))
            except Exception:
                autonomy_enabled = True
            if low_supply and autonomy_enabled and unit.get('authority') in ('preserve', 'mission'):
                kind = 'resupply'
            elif self._kind(unit) == 'recon':
                kind = 'recon'
            elif target == unit['cell_id']:
                kind = 'defend'
            else:
                kind = 'move'
            action = {'command_id': _id('ai-' + side, observation['revision'], unit['id'], kind),
                      'expected_revision': observation['revision'], 'kind': kind,
                      'unit_ids': [unit['id']]}
            if kind == 'move' and any(word in prohibitions for word in ('不移动', '禁止移动', '固守')):
                kind = 'defend'
            if kind == 'move':
                if allowed_cells and target not in allowed_cells:
                    plan['rejected'].append({'unit_id': unit['id'], 'kind': kind, 'reason': '意图允许区域外行动'})
                    continue
                action['target'] = {'cell_id': target}
            try:
                preview = self.host.preview({'side': side, 'mode': 'intent', 'role': 'rules_ai'}, action)
                if reserve_ap and preview.get('estimated_ap', 0) > max(0, unit['ap'] - reserve_ap):
                    plan['rejected'].append({'unit_id': unit['id'], 'kind': kind, 'reason': '保留 AP 约束'})
                    continue
                if target_override and action.get('target', {}).get('cell_id') not in (None, target_override):
                    plan['rejected'].append({'unit_id': unit['id'], 'kind': kind, 'reason': '意图限定目标外行动'})
                    continue
                plan['actions'].append({'action': action, 'preview': preview})
                if len(plan['actions']) >= max_actions:
                    break
            except Exception as exc:
                plan['rejected'].append({'unit_id': unit['id'], 'kind': kind,
                                         'reason': str(exc)[:300]})
                # Fall back to a local defensive posture if movement is illegal.
                fallback = {'command_id': _id('ai-' + side, observation['revision'], unit['id'], 'defend'),
                            'expected_revision': observation['revision'], 'kind': 'defend', 'unit_ids': [unit['id']]}
                try:
                    preview = self.host.preview({'side': side, 'mode': 'intent', 'role': 'rules_ai'}, fallback)
                    plan['actions'].append({'action': fallback, 'preview': preview})
                    if len(plan['actions']) >= max_actions:
                        break
                except Exception as exc2:
                    plan['rejected'].append({'unit_id': unit['id'], 'kind': 'defend', 'reason': str(exc2)[:300]})
        plan['summary'] = f'{side} 规则指挥官提出 {len(plan["actions"])} 个行动；' + \
                          ('全部依据已送达情报' if not plan['rejected'] else f'{len(plan["rejected"])} 个行动被规则拒绝')
        return plan

    # ------------------------------------------------------------------
    # execution
    # ------------------------------------------------------------------
    def deliver_due(self, side):
        observation = self.host.state(side)
        due = self.host.store.take_due_commands(side, observation['revision'])
        results = []
        for entry in due:
            action = copy.deepcopy(entry['action'])
            current = self.host.state(side)
            action['expected_revision'] = current['revision']
            try:
                result = self.host.submit({'side': side, 'mode': 'intent', 'role': 'rules_ai'}, action)
                results.append({'action': action, 'result': result, 'delivered': True})
            except Exception as exc:
                results.append({'action': action, 'error': str(exc)[:300], 'delivered': True})
                delay = int(self.host.scenario['profile'].get('command_delay_minutes', 20))
                self._deviation(side, action, str(exc)[:300], 'intent', 'mission',
                                reason_code=self._reason_code(str(exc)), communications='delayed',
                                minutes_delta=delay, report_delay_minutes=delay)
        return results

    def dispatch(self, plan, mode='intent', authority='mission', delay=False, role=None):
        side = plan['side']
        results = []
        for item in plan['actions']:
            action = copy.deepcopy(item['action'])
            current = self.host.state(side)
            action['expected_revision'] = current['revision']
            action['command_id'] = _id('ai-dispatch', side, current['revision'], action['unit_ids'][0], action['kind'])
            if delay:
                entry = self.host.store.enqueue_command(side, action, current['revision'] + 1)
                minutes = int(self.host.scenario['profile'].get('command_delay_minutes', 20))
                results.append({'action': action, 'queued': True, 'due_revision': entry['due_revision']})
                self._deviation(side, action, '通信延迟：命令进入待执行队列', mode, authority,
                                intent='通信延迟：命令排队，送达后重新校验 AP 与态势',
                                reason_code='communications', communications='delayed',
                                minutes_delta=minutes, report_delay_minutes=minutes)
                continue
            try:
                result = self.host.submit({'side': side, 'mode': mode, 'role': role or plan.get('role', 'rules_ai')}, action)
                results.append({'action': action, 'result': result})
                names = {'move': '机动', 'defend': '防御', 'recon': '侦察', 'resupply': '整补',
                         'hold': '待命', 'prepare_battle': '接敌', 'submit_force': '提交编组'}
                ap_spent = sum(int(ev.get('effects', {}).get('ap_spent', 0)) for ev in result.get('events', []))
                resources = {}
                for ev in result.get('events', []):
                    for key in ('ammo', 'fuel'):
                        if key in ev.get('effects', {}):
                            resources[key] = resources.get(key, 0) + int(ev['effects'][key])
                if action['kind'] == 'resupply' and mode in ('intent', 'spectator'):
                    self._deviation(side, action, '自主权：按保全命令转入整补', mode, authority,
                                    intent='自主权：按保全命令转入整补', reason_code='autonomous_resupply',
                                    ap_delta=-max(1, ap_spent), resource_delta=resources)
                elif action['kind'] == 'prepare_battle' and mode in ('intent', 'spectator'):
                    self._deviation(side, action, '已送达接触触发接敌', mode, authority,
                                    intent=f'{names.get(action["kind"], action["kind"])}：依据已送达接触主动接敌',
                                    reason_code='contact', ap_delta=-max(1, ap_spent))
            except Exception as exc:
                results.append({'action': action, 'error': str(exc)[:300]})
                self._deviation(side, action, str(exc)[:300], mode, authority,
                                reason_code=self._reason_code(str(exc)))
        return results

    @staticmethod
    def _reason_code(text):
        text = str(text or '')
        if any(word in text for word in ('补给', '燃料', '弹药')):
            return 'supply'
        if any(word in text for word in ('退却', '保全', '组织过低', '疲劳')):
            return 'preservation'
        if any(word in text for word in ('接触', '侦察')):
            return 'contact'
        if any(word in text for word in ('情报', '目标', '意图')):
            return 'intelligence'
        if any(word in text for word in ('AP', '预算', '能力', '不可用')):
            return 'capability'
        if any(word in text for word in ('通信', '延迟', '失联')):
            return 'communications'
        return 'command_not_executable'

    def _deviation(self, side, action, reason, mode, authority, intent=None, reason_code=None,
                   communications=None, known_contact_ids=None, ap_delta=0, minutes_delta=0,
                   resource_delta=None, report_delay_minutes=None):
        reason_code = reason_code or self._reason_code(reason)
        observation = self.host.state(side)
        profile = effective_profile(self.host.scenario['profile'], observation, side)
        if communications is None:
            communications = 'delayed' if profile['communications_permille'] < 1000 else 'connected'
        delay = int(self.host.scenario['profile'].get('command_delay_minutes', 20))
        if minutes_delta == 0 and communications == 'delayed':
            minutes_delta = delay
        if report_delay_minutes is None:
            report_delay_minutes = delay if communications == 'delayed' else 0
        if known_contact_ids is None:
            known_contact_ids = [contact['id'] for contact in observation.get('contacts', [])]
        item = {
            'id': _id('deviation', side, observation['revision'], action['command_id'], reason_code),
            'command_id': action['command_id'], 'intent': intent or f'AI {mode} 计划：{reason}',
            'actual_action': action.get('kind', 'hold'), 'reason_code': reason_code,
            'known_contact_ids': list(dict.fromkeys(known_contact_ids)), 'communications': communications,
            'authority': authority if authority in ('none', 'preserve', 'mission') else 'mission',
            'ap_delta': int(ap_delta), 'minutes_delta': int(minutes_delta),
            'resource_delta': {k: int(v) for k, v in (resource_delta or {}).items() if int(v)},
            'report_revision': observation['revision'], 'report_delay_minutes': int(report_delay_minutes),
        }
        try:
            self.host.store.add_deviation(side, item)
        except Exception:
            pass

    def submit_battle(self, side, battle_id):
        """Explicitly let the rules AI submit one player-visible battle."""
        state = self.host.store.read(); world = state['world']
        battle = next((item for item in world['battles'] if item['id'] == battle_id), None)
        if not battle or battle['status'] == 'resolved' or battle['submitted'][side]:
            return []
        eligible = self.host.store.rules.battles.eligible(world, side, battle, state['campaign'])
        main = eligible['forces'][:3] or [uid for uid in battle['forces'][side]
                                         if any(unit['id'] == uid for unit in world['units'])]
        if not main:
            raise ValueError('没有可用的本方主战部队')
        support = [uid for uid in eligible['support'][:1] if uid not in main]
        artillery = [uid for uid in eligible.get('artillery', [])[:1] if uid not in main + support]
        action = {'command_id': _id('auto-battle', side, world['revision'], battle_id),
                  'expected_revision': world['revision'], 'kind': 'submit_force', 'unit_ids': main,
                  'target': {'battle_id': battle_id},
                  'constraints': {'support_ids': support, 'artillery_ids': artillery}}
        return [{'battle_id': battle_id, 'result': self.host.submit({'side': side, 'mode': 'intent', 'role': 'rules_ai'}, action)}]

    def submit_pending_battles(self, side):
        results = []
        for _ in range(6):
            world = self.host.store.read()['world']
            battle = next((b for b in world['battles'] if b['status'] != 'resolved' and not b['submitted'][side]), None)
            if not battle: break
            eligible = self.host.store.rules.battles.eligible(world, side, battle, self.host.store.read()['campaign'])
            main = eligible['forces'][:3] or [uid for uid in battle['forces'][side] if any(u['id'] == uid for u in world['units'])]
            if not main: break
            support = [uid for uid in eligible['support'][:1] if uid not in main]
            artillery = [uid for uid in eligible.get('artillery', [])[:1] if uid not in main + support]
            action = {'command_id': _id('auto-battle', side, world['revision'], battle['id']),
                      'expected_revision': world['revision'], 'kind': 'submit_force', 'unit_ids': main,
                      'target': {'battle_id': battle['id']},
                      'constraints': {'support_ids': support, 'artillery_ids': artillery}}
            try:
                result = self.host.submit({'side': side, 'mode': 'intent', 'role': 'rules_ai'}, action)
                results.append({'battle_id': battle['id'], 'result': result})
            except Exception as exc:
                results.append({'battle_id': battle['id'], 'error': str(exc)[:300]})
                break
        return results

    def end_side(self, side, mode='intent'):
        victory = self.host.store.read()['campaign']['victory']
        if victory['winner'] != 'pending':
            return {'status': 'finished', 'victory': copy.deepcopy(victory)}
        observation = self.host.state(side)
        action = {'command_id': _id('ai-end', side, observation['revision']),
                  'expected_revision': observation['revision'], 'kind': 'end_side', 'unit_ids': []}
        return self.host.submit({'side': side, 'mode': mode, 'role': 'rules_ai'}, action)

    def auto_turn(self, side=None, mode='intent', max_actions=20, cfg=None, usage=None, intent=None):
        """Deliver due commands, plan, execute (or queue), then end one side."""
        observation = self.host.state(side or 'blue')
        side = side or observation['clock']['active_side']
        victory = self.host.store.read()['campaign']['victory']
        if victory['winner'] != 'pending':
            return {'side': side, 'plan': {'actions': [], 'rejected': [], 'summary': '战役已结束'},
                    'delivered': [], 'results': [], 'communications_delayed': False,
                    'end': {'status': 'finished', 'victory': copy.deepcopy(victory)}}
        self.submit_pending_battles(side)
        delivered = self.deliver_due(side) if observation['clock']['active_side'] == side else []
        observation = self.host.state(side)
        plan = self.plan(side, intent or '', mode, cfg, usage, max_actions=max_actions)
        profile = effective_profile(self.host.scenario['profile'], observation, side)
        delayed = profile['communications_permille'] < 1000
        if mode in ('intent', 'spectator'):
            for rejected in plan.get('rejected', [])[:20]:
                fake = {'command_id': _id('intent-reject', side, observation['revision'], rejected.get('unit_id', 'unknown')),
                        'kind': rejected.get('kind', 'hold')}
                reason = rejected.get('reason', '意图约束拒绝')
                self._deviation(side, fake, reason, mode, 'preserve',
                                intent='意图约束拒绝：' + reason,
                                reason_code='intent_constraint' if '意图' in reason else self._reason_code(reason))
        results = self.dispatch(plan, mode, delay=delayed, role=plan.get('role')) if plan['actions'] else []
        # A pending Battle blocks phase hand-off. The AI side always submits
        # its own force; auto-committing the defending force is an explicit
        # campaign setting because it removes player selection agency.
        results.extend(self.submit_pending_battles(side))
        other = 'red' if side == 'blue' else 'blue'
        # This rule-AI path has no interactive defender, so it must settle the
        # defence before ending the side; otherwise the phase is blocked.
        results.extend(self.submit_pending_battles(other))
        results.append({'auto_defense': other, 'reason': 'AI 回合自动提交防守编组'})
        # A battle or objective can finish the campaign before the phase
        # hand-off. Do not submit a second end_side action after victory; that
        # would raise "战役已结束" and surface as an error dialog instead of the
        # assessment screen.
        victory = self.host.store.read()['campaign']['victory']
        if victory['winner'] != 'pending':
            end = {'status': 'finished', 'victory': copy.deepcopy(victory)}
        else:
            end = self.end_side(side, mode)
        return {'side': side, 'plan': plan, 'delivered': delivered, 'results': results,
                'communications_delayed': delayed, 'end': end}


    def advisor(self, side, intent='', cfg=None, usage=None):
        """Advisor plan is read-only: previews are returned, no action is submitted."""
        plan = self.plan(side, intent, 'advisor', cfg, usage)
        plan['summary'] = '参谋方案（未执行）：' + plan['summary']
        return plan

    def mode_for(self, session_mode):
        return {'manual': 'manual', 'advisor': 'advisor', 'intent': 'intent', 'spectator': 'intent'}.get(session_mode, 'intent')
