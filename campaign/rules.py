"""M3 rules. Binding is per detached transaction, never process-global state."""
import copy
import hashlib
from campaign import IntegrationPending, ObservationService
from contracts import validate, validate_observation,canonical
from contracts.service import authorize
from .profile import RULESET_ID,RULESET_VERSION
from .state import validate_scenario
from . import control, movement, logistics, turns
from .effects import effective_profile
from .space import geometry_for_states
from .battles import BattleService, defense_modifier as battle_defense_modifier


class M3ObservationService(ObservationService):
    def __init__(self,scenario,synthetic=True,integrated=False):self.scenario=scenario;self.synthetic=synthetic;self.integrated=integrated
    def observe(self,world,side):
        obs=super().observe(world,side)
        obs['objectives']=[{'id':o['id'],'cell_id':o['cell_id'],'points':o['points'],'control':obs['control'].get(o['cell_id'],'unknown')} for o in self.scenario['objectives']]
        obs['depots']=[{'side':side,'cell_id':d['cell_id']} for side in ('blue','red') for d in self.scenario['depots'][side]]
        obs['capabilities']=['m3:move','m3:hold','m3:defend','m3:recon','m3:resupply','m3:end_side','m4:prepare_battle','m4:submit_force','m5:advice','m5:ai_turn','m6:event','m7:global_observer']
        # A real installed map means the rules are integrated even when the
        # deployment itself remains explicitly synthetic.
        obs['deviations']=copy.deepcopy(list({item['id']:item for item in obs['deviations']}.values()))
        obs['integration_status']='integrated' if self.integrated else 'synthetic-fixture'
        return validate_observation(obs)

    def observe_global(self, world):
        # Read-only omniscient spectator DTO. Never returned to a normal fog-of-war session.
        obs = {k: copy.deepcopy(world[k]) for k in (
            'contract_version','revision','map_id','map_version','ruleset_id','ruleset_version','rules','clock')}
        objectives=[{'id':o['id'],'cell_id':o['cell_id'],'points':o['points'],
                     'control':world['control'].get(o['cell_id'],'unknown')} for o in self.scenario['objectives']]
        depots=[{'side':side,'cell_id':d['cell_id']} for side in ('blue','red') for d in self.scenario['depots'][side]]
        deviations={item['id']:item for side in ('blue','red') for item in world['deviations'][side]}
        obs.update(observer_side='global', units=copy.deepcopy(world['units']),
                   contacts=copy.deepcopy([c for side in ('blue','red') for c in world['contacts'][side]]),
                   control=copy.deepcopy(world['control']), events=copy.deepcopy(world['events']),
                   deviations=copy.deepcopy(list(deviations.values())),
                   objectives=objectives, depots=depots,
                   capabilities=['m3:move','m3:hold','m3:defend','m3:recon','m3:resupply','m4:prepare_battle','m4:submit_force','m5:advice','m5:ai_turn','m6:event','m7:global_observer'],
                   integration_status='integrated' if self.integrated else 'synthetic-fixture')
        return validate_observation(obs)


class CampaignRules:
    def __init__(self,space,scenario):
        self.space=space;self.scenario=validate_scenario(scenario,space);self.settings=self.scenario['profile']
        self.observations=M3ObservationService(self.scenario, self.scenario['synthetic'], integrated=not self.space.manifest.get('synthetic', True))
        self.battles=BattleService(self.space,self.scenario)

    def bind(self,campaign_state):return BoundCampaign(self,campaign_state)

    def context_for(self,campaign,observation):
        ids={u['id'] for u in observation['units']}
        return {'positions':{u:copy.deepcopy(campaign['reported_positions'][u]) for u in ids},
                'unit_profiles':{u:copy.deepcopy(campaign['unit_profiles'][u]) for u in ids},
                'victory':copy.deepcopy(campaign['victory'])}

    def plan(self,obs,action,context):
        validate_observation(obs);validate('Action',action)
        if (obs['map_id'],obs['map_version'])!=(self.space.manifest['map_id'],self.space.manifest['map_version']):raise ValueError('Map version mismatch')
        if (obs['ruleset_id'],obs['ruleset_version'])!=(RULESET_ID,RULESET_VERSION) or obs['rules']!=self.scenario['rules']:raise ValueError('Rules version mismatch')
        if action['expected_revision']!=obs['revision']:raise ValueError('Stale observation')
        if context['victory']['winner']!='pending':raise ValueError('战役已结束')
        if action['kind']!='submit_force' and obs['clock']['active_side']!=obs['observer_side']:raise ValueError('当前不是本方行动阶段')
        settings=effective_profile(self.settings,obs,obs['observer_side'])
        kind=action['kind'];target=action.get('target',{});ids=action['unit_ids']
        if kind in ('prepare_battle','submit_force'):
            if kind=='prepare_battle':
                if set(target)!={'cell_id'} or not ids:raise ValueError('发起交战需要目标格与本方单位')
                cell=target['cell_id']
                if cell not in self.space.cells:raise ValueError('交战目标格无效')
                known=set()
                for contact in obs['contacts']:known.update(self.space.near_contact(contact))
                if cell not in known:raise ValueError('没有已送达情报支持该地域的接战')
                known_units={u['id']:u for u in obs['units']}
                if any(uid not in known_units or not control.active(known_units[uid]) or known_units[uid]['status']=='retreating' for uid in ids):
                    raise ValueError('发起单位必须是本方仍可作战的单位')
                for uid in ids:
                    unit=known_units[uid]
                    distance=self.battles.distance_cells(unit['cell_id'],cell)
                    if distance>self.settings['battle_range_cells']:
                        raise ValueError(f'目标超出交战距离（{uid} 距目标 {distance:.1f} 格 > {self.settings["battle_range_cells"]} 格）')
                    reasons=[]
                    if unit['fatigue']>self.settings['battle_max_fatigue']:
                        reasons.append(f'疲劳过高（{round(unit["fatigue"])} > {self.settings["battle_max_fatigue"]}）')
                    if unit['organization']<self.settings['battle_min_organization']:
                        reasons.append(f'组织过低（{round(unit["organization"])} < {self.settings["battle_min_organization"]}）')
                    if unit['ammo']<self.settings['battle_min_ammo']:
                        reasons.append(f'弹药不足（{unit["ammo"]} < {self.settings["battle_min_ammo"]}）')
                    if reasons:
                        raise ValueError(f'发起部队 {uid} 不合格：'+'；'.join(reasons))
                cost=self.settings['battle_ap']
            else:
                if set(target)!={'battle_id'} or not ids:raise ValueError('提交编组需要交战 ID 与本方部队')
                # Observation does not carry full battle state; the authoritative
                # store checks submission state. Preview only needs a bounded cost.
                cost=0
            reserve=action.get('constraints',{}).get('reserve_ap',0)
            if kind=='prepare_battle' and any(known_units[uid]['ap']-cost<reserve for uid in ids):raise ValueError('已报告 AP 不足或不满足预留约束')
            return self._preview(obs,action,cost,[],['交战结果由规则结算；敌对编组不会在提交前公开']),{}
        if kind=='end_side':
            if ids or target:raise ValueError('end_side 不指定单位或目标')
            return self._preview(obs,action,0,[],[]),{}
        known={u['id']:u for u in obs['units']}
        if not ids or any(uid not in known for uid in ids):raise ValueError('行动无法依据本方已知单位执行')
        units=[known[uid] for uid in ids]
        if any(not control.active(u) or u['status']=='retreating' for u in units):raise ValueError('部队当前不能接受此行动')
        reserve=action.get('constraints',{}).get('reserve_ap',0);plans={};risks=[]
        if kind=='move':
            if len(ids)!=1 or set(target)!={'cell_id'} or target['cell_id'] not in self.space.cells:raise ValueError('移动需要一个本方单位与已安装地图格')
            u=units[0];uid=u['id'];destination=target['cell_id']
            if destination==u['cell_id']:raise ValueError('目的地应与当前位置不同')
            occupied,zoc=control.known_zones(self.space,obs)
            p=context['unit_profiles'][uid];start=self.space.position(context['positions'][uid],u['cell_id'])
            found=movement.route(self.space,start,destination,u,p,settings,obs['clock']['phase_index'],occupied,zoc)
            if not found:raise ValueError('按已知条件没有可用路线')
            cost=max(self.settings['contact_probe_ap'],found['ap']);found['ap']=cost;plans[uid]=found
            fuel=cost*self.settings['fuel_per_move_ap'][p['mobility']]
            if u['fuel']<fuel:raise ValueError('已报告燃料不足')
            risks=['仅依据已送达情报；接敌可能中断，按实际执行路段扣点', '预览为规则格序列；精确道路端口路径保存在 M3 查询结果中']
            route_cells=found['route']
        else:
            if target:raise ValueError('此行动不接受目标')
            cost={'hold':obs['rules']['hold_ap'],'defend':self.settings['defend_ap'],'recon':self.settings['recon_ap'],'resupply':self.settings['resupply_ap']}[kind]
            route_cells=[]
            if kind=='resupply':
                for u in units:
                    if not logistics.supply_route(self.space,self.scenario,obs,context,u,planning=True):raise ValueError('按已知条件补给线未连通')
                risks=['补给按执行时的连通性与库存结算，不保证满额送达']
        if any(u['ap']-cost<reserve for u in units):raise ValueError('已报告 AP 不足或不满足预留约束')
        return self._preview(obs,action,cost,route_cells,risks),plans

    @staticmethod
    def _preview(obs,action,ap,route,risks):
        return validate('Preview',dict(command_id=action['command_id'],revision=obs['revision'],executable=True,estimated_ap=ap,route=route,known_risks=risks,requires_approval=False))

    def _event(self,world,action,kind,side,scope,summary,effects=None,index=0):
        identity=f"{world['seed']}|{action['command_id']}|{kind}|{side}|{index}"
        return validate('GameEvent',dict(id='m3-'+hashlib.sha256(identity.encode()).hexdigest()[:24],kind=kind,
            clock=copy.deepcopy(world['clock']),scope=list(dict.fromkeys(scope)),visibility=side,
            release_revision=world['revision']+1,expires_phase=world['clock']['phase_index']+1,
            effects=effects or {},caused_by=action['command_id'],summary=summary))

    def _learn(self,world,side,cells):
        for cid in cells:world['known_control'][side][cid]=world['control'][cid]

    def _contact(self,world,side,cid):
        identity=f"{world['seed']}|{side}|{cid}"
        row={'id':'contact-'+hashlib.sha256(identity.encode()).hexdigest()[:20],
             'position':copy.deepcopy(self.space.cells[cid]['center_wgs84']),
             'uncertainty_m':self.space.size*1.5,'reported_revision':world['revision']+1}
        world['contacts'][side]=[c for c in world['contacts'][side] if c['id']!=row['id']]+[row]

    def path_geometry(self,states):
        return geometry_for_states(self.space,states)

    def _move(self,world,campaign,action,unit,planned):
        uid=unit['id'];side=unit['side'];other='red' if side=='blue' else 'blue';p=campaign['unit_profiles'][uid]
        true_start=self.space.position(campaign['positions'][uid],unit['cell_id'])
        if true_start!=planned['states'][0]:raise ValueError('部队报告位置已变化；请等待新报告')
        phase=world['clock']['phase_index'];occupied,zoc=control.zones(self.space,world['units'],other,self.settings)
        settings=effective_profile(self.settings,world,side)
        costs=[movement.step_cost(self.space,s,unit,p,settings,phase) for s in planned['steps']]
        if any(c is None for c in costs):raise ValueError('执行条件已变化')
        full_ap=max(self.settings['contact_probe_ap'],movement.ceildiv(sum(costs),movement.DENOMINATOR)+planned['extra_ap'])
        reserve=action.get('constraints',{}).get('reserve_ap',0);fuel_rate=self.settings['fuel_per_move_ap'][p['mobility']]
        if unit['ap']-full_ap<reserve or unit['fuel']<full_ap*fuel_rate:raise ValueError('执行节点预算不足；请等待新报告')
        current=true_start;done=[];weight=0;interrupted=None;origin=unit['cell_id']
        for n,step in enumerate(planned['steps']):
            candidate=planned['states'][n+1];dest=self.space.cell(candidate);traversed={step['cell_id'],dest}
            if traversed&occupied:
                interrupted=step['cell_id'] if step['cell_id'] in occupied else dest;break
            if step['cell_id'] in zoc and step['cell_id']!=origin and dest not in zoc:
                interrupted=step['cell_id'];break
            if self.space.cell(current) in zoc and dest in zoc and dest!=self.space.cell(current):
                interrupted=dest;break
            current=candidate;done.append(step);weight+=costs[n]
            if dest in zoc and dest!=origin:interrupted=dest;break
        cost=max(self.settings['contact_probe_ap'],movement.ceildiv(weight,movement.DENOMINATOR)+(planned['extra_ap'] if done else 0))
        if cost>full_ap:raise ValueError('中断成本配置超出预览预算')
        unit['ap']-=cost;unit['fuel']-=cost*fuel_rate;unit['fatigue']=min(100,unit['fatigue']+cost*self.settings['move_fatigue_per_ap'])
        unit['cell_id']=self.space.cell(current);campaign['positions'][uid]=self.space.anchor(current)
        traversed=[origin]+[s['cell_id'] for s in done]+[unit['cell_id']]
        for cid in traversed:
            if cid not in occupied:world['control'][cid]=side
        self._learn(world,side,control.visible_cells(self.space,unit['cell_id']))
        if interrupted:self._contact(world,side,interrupted)
        summary='机动因接触中断；位置与费用按实际执行更新' if interrupted else '机动已完成'
        event=self._event(world,action,'move-interrupted' if interrupted else 'move',side,[origin,unit['cell_id']],summary,{'ap_spent':cost,'distance_m':sum(s['length_mm'] for s in done)/1000})
        states=planned['states'][:len(done)+1]
        campaign['movements'][event['id']]={'side':side,'revision':world['revision']+1,'states':list(states),
            'geometry':self.path_geometry(states),'road_edge_ids':[s['edge_id'] for s in done if s['kind']=='road'],
            'ap_spent':cost,'distance_m':event['effects']['distance_m']}
        return event

    def apply(self,world,campaign,actor,action):
        authorize(actor);obs=self.observations.observe(world,actor['side'])
        quote,plans=self.plan(obs,action,self.context_for(campaign,obs))
        kind=action['kind'];side=actor['side'];events=[]
        if kind=='end_side':return self.end(world,campaign,actor,action)
        if kind=='prepare_battle':
            battle=self.battles.prepare(world,campaign,actor,action)
            for uid in action['unit_ids']:
                unit=next(u for u in world['units'] if u['id']==uid)
                unit['ap']-=quote['estimated_ap']
            turns.reports(world,campaign,(side,))
            events.append(self._event(world,action,'battle-prepared',side,[battle['cell_id']],
                '交战已建立；双方提交编组后结算',{'ap_spent':quote['estimated_ap']}))
            return {'status':'executed','events':events}
        if kind=='submit_force':
            battle=self.battles.submit(world,campaign,actor,action)
            if battle['status']=='resolved':
                if battle['result']['winner'] in ('blue','red'):
                    loser='red' if battle['result']['winner']=='blue' else 'blue'
                    retreats={}
                    for uid in battle['forces'][loser]+battle['support'][loser]+(battle.get('artillery') or {}).get(loser,[]):
                        unit=next((u for u in world['units'] if u['id']==uid),None)
                        if not unit or not control.active(unit):continue
                        options=self.retreat_options(world,campaign,uid,battle['id'])
                        if options:retreats[uid]=self.space.cell(options[0]['states'][-1])
                    self.apply_battle_spatial(world,campaign,battle['id'],retreats)
                turns.reports(world,campaign)
                events.append(self._event(world,action,'battle-resolved','public',[battle['cell_id']],
                    '交战结算完成；胜负与装备损失已记录'))
            else:
                turns.reports(world,campaign,(side,))
                events.append(self._event(world,action,'battle-submitted',side,[battle['cell_id']],
                    '本方编组已提交；等待对方完成'))
            return {'status':'executed','events':events}
        selected=[next(u for u in world['units'] if u['id']==uid) for uid in action['unit_ids']]
        if any(u['side']!=side or not control.active(u) or u['ap']-quote['estimated_ap']<action.get('constraints',{}).get('reserve_ap',0) for u in selected):raise ValueError('执行节点条件不满足')
        assigned={uid for b in world['battles'] if b['status']!='resolved' for group in ('forces','support') for row in b[group].values() for uid in row}
        if assigned&set(action['unit_ids']):raise ValueError('部队正在参与尚未结束的交战')
        for i,u in enumerate(selected):
            uid=u['id'];activity=campaign['activity'][uid]
            if kind not in activity:activity.append(kind);activity.sort()
            campaign['stances'][uid]='rest' if kind=='hold' else 'defend' if kind=='defend' else 'ready'
            if kind=='move':events.append(self._move(world,campaign,action,u,plans[uid]));continue
            u['ap']-=quote['estimated_ap'];summary='部队开始休整' if kind=='hold' else '部队进入防御阵地'
            effects={'ap_spent':quote['estimated_ap']}
            if kind=='recon':
                area=control.visible_cells(self.space,u['cell_id'],self.settings['recon_radius_cells'])
                self._learn(world,side,area)
                world['contacts'][side]=[c for c in world['contacts'][side] if not (self.space.near_contact(c)&area)]
                for enemy in world['units']:
                    if enemy['side']!=side and control.active(enemy) and enemy['cell_id'] in area:self._contact(world,side,enemy['cell_id'])
                summary='侦察报告已送达；接触仍保留位置误差'
            elif kind=='resupply':
                connected=logistics.supply_route(self.space,self.scenario,world,campaign,u)
                delivered={}
                for resource in ('ammo','fuel'):
                    amount=min(campaign['unit_profiles'][uid][resource+'_capacity']-u[resource],world['stocks'][side][resource]) if connected else 0
                    world['stocks'][side][resource]-=amount;u[resource]+=amount;delivered[resource]=amount
                effects.update(delivered);summary='补给作业完成；以实际送达数量为准'
            events.append(self._event(world,action,kind,side,[u['cell_id']],summary,effects,i))
        turns.reports(world,campaign,(side,))
        return {'status':'executed','events':events}

    def end(self,world,campaign,actor,action):
        side=actor['side']
        if world['clock']['active_side']!=side:raise ValueError('当前不是本方行动阶段')
        if any(b['status']!='resolved' for b in world['battles']):raise ValueError('仍有交战等待完成')
        order=self.settings['side_order'];events=[]
        if side==order[0]:world['clock']['active_side']=order[1]
        else:
            scored=turns.finish_phase(self.space,self.scenario,world,campaign)
            for i,(owner,cid,points) in enumerate(scored):events.append(self._event(world,action,'objective',owner,[cid],'本阶段目标得分',{'points':points},i))
            if campaign['victory']['winner']=='pending':
                world['clock']['phase_index']+=1;phase=world['clock']['phase_index']
                world['clock']['day']=1+phase//len(world['rules']['phases']);world['clock']['active_side']=order[0]
                notes=turns.start_phase(self.space,self.scenario,world,campaign)
                for i,(owner,cid,kind) in enumerate(notes):events.append(self._event(world,action,kind,owner,[cid],'增援到达' if kind=='reinforcement_arrived' else '增援到达受阻',index=i))
            else:
                winner=campaign['victory']['winner'];events.append(self._event(world,action,'victory','public',[],'战役结束：'+winner))
        turns.reports(world,campaign)
        events.append(self._event(world,action,'phase','public',[],'行动方交接；模拟时间只随双方阶段结束而推进'))
        return {'status':'executed','events':events}

    def retreat_options(self,world,campaign,uid,battle_id=None):
        u=next(u for u in world['units'] if u['id']==uid);other='red' if u['side']=='blue' else 'blue'
        if not control.active(u):return []
        reacted=set()
        if battle_id is not None:
            b=next((b for b in world['battles'] if b['id']==battle_id),None)
            side_units=b['forces'][u['side']]+b['support'][u['side']]+(b.get('artillery') or {}).get(u['side'],[])
            if not b or b['status']!='resolved' or b['result']['winner']!=other or uid not in side_units:raise ValueError('Invalid retreat battle context')
            reacted=set(b['forces'][other]+b['support'][other]+(b.get('artillery') or {}).get(other,[]))
        occupied,_=control.zones(self.space,world['units'],other,self.settings)
        _,zoc=control.zones(self.space,[e for e in world['units'] if e['id'] not in reacted],other,self.settings)
        blocked_states={self.space.position(campaign['positions'][e['id']],e['cell_id']) for e in world['units'] if e['side']==other and control.active(e)}
        start=self.space.position(campaign['positions'][uid],u['cell_id']);result=[]
        for cid in self.space.adjacent[u['cell_id']]:
            if cid in occupied|zoc:continue
            found=movement.route(self.space,start,cid,u,campaign['unit_profiles'][uid],effective_profile(self.settings,world,u['side']),world['clock']['phase_index'],occupied,zoc,ignore_origin_occupied=battle_id is not None,blocked_states=blocked_states)
            if found and found['ap']<=self.settings['retreat_ap_limit']:result.append(found)
        return sorted(result,key=lambda r:(world['control'][self.space.cell(r['states'][-1])]!=u['side'],r['cost_units'],r['states']))

    @staticmethod
    def defense_modifier(world,campaign,uid):
        return battle_defense_modifier(world,campaign,uid)

    def apply_battle_spatial(self,world,campaign,battle_id,retreats):
        """M4 server-only composition hook; equipment/losses are not recomputed."""
        fingerprint=hashlib.sha256(canonical({'battle_id':battle_id,'retreats':retreats}).encode()).hexdigest()
        if battle_id in campaign['battle_results_applied']:
            if campaign['battle_results_applied'][battle_id]!=fingerprint:raise ValueError('Battle spatial result conflict')
            return False
        battle=next((b for b in world['battles'] if b['id']==battle_id),None)
        if not battle or battle['status']!='resolved' or battle['result']['winner'] not in ('blue','red'):raise ValueError('A resolved decisive M4 battle is required')
        loser='red' if battle['result']['winner']=='blue' else 'blue'
        eligible=set(battle['forces'][loser]+battle['support'][loser]+(battle.get('artillery') or {}).get(loser,[]));plans={}
        if not set(retreats)<=eligible:raise ValueError('Invalid retreat participant')
        for uid,cid in retreats.items():
            candidates=self.retreat_options(world,campaign,uid,battle_id=battle_id)
            found=next((r for r in candidates if self.space.cell(r['states'][-1])==cid),None)
            if not found:raise ValueError('Invalid retreat destination')
            plans[uid]=found
        for uid,found in plans.items():
            u=next(u for u in world['units'] if u['id']==uid);end=found['states'][-1]
            u.update(cell_id=self.space.cell(end),ap=0,status='disordered',fatigue=min(100,u['fatigue']+self.settings['retreat_fatigue']),organization=max(0,u['organization']-self.settings['retreat_organization_loss']))
            campaign['positions'][uid]=self.space.anchor(end);campaign['stances'][uid]='ready'
        winner=battle['result']['winner'];cid=battle['cell_id']
        if any(control.active(u) and u['side']==winner and u['cell_id']==cid for u in world['units']) and not any(control.active(u) and u['side']==loser and u['cell_id']==cid for u in world['units']):
            world['control'][cid]=winner
            for side in ('blue','red'):world['known_control'][side][cid]=winner
        # A resolved battle clears the stale uncertainty envelope at the battle
        # cell; otherwise the winner's next move can be blocked by a contact that
        # no longer represents an enemy at that location.
        for side in ('blue','red'):
            world['contacts'][side]=[contact for contact in world['contacts'][side]
                                     if cid not in self.space.near_contact(contact)]
        campaign['battle_results_applied'][battle_id]=fingerprint;turns.reports(world,campaign)
        return True


class BoundCampaign:
    """M0-signature adapter over a caller-owned, detached M3 state object.

    The integrating store MUST persist this object atomically with World.
    """
    def __init__(self,rules,campaign):self.rules,self.campaign=rules,campaign
    def quote_action(self,observation,action):return self.rules.plan(observation,action,self.rules.context_for(self.campaign,observation))[0]
    def route_view(self,observation,action):
        preview,plans=self.rules.plan(observation,action,self.rules.context_for(self.campaign,observation))
        if action['kind']!='move':raise ValueError('Route view requires a move action')
        path=plans[action['unit_ids'][0]]
        return {'format':'fulda-m3-route-view','version':1,'command_id':action['command_id'],'revision':observation['revision'],
            'map_id':observation['map_id'],'map_version':observation['map_version'],'estimated_ap':preview['estimated_ap'],
            'geometry':self.rules.path_geometry(path['states']),'road_edge_ids':[s['edge_id'] for s in path['steps'] if s['kind']=='road'],
            'known_risks':preview['known_risks']}
    def apply_action(self,world,actor,action):
        w,c=copy.deepcopy(world),copy.deepcopy(self.campaign)
        outcome=validate('MutationOutcome',self.rules.apply(w,c,actor,action))
        world.clear();world.update(w);self.campaign.clear();self.campaign.update(c)
        return outcome
    def end_side(self,world,actor):
        action={'command_id':'m3-end-'+str(world['revision'])+'-'+actor['side'],'expected_revision':world['revision'],'kind':'end_side','unit_ids':[]}
        return self.apply_action(world,actor,action)
    def start_phase(self,world):
        before=self.campaign['phase_started']
        turns.start_phase(self.rules.space,self.rules.scenario,world,self.campaign)
        if before!=self.campaign['phase_started']:turns.reports(world,self.campaign)
        return {'status':'executed','events':[]}
