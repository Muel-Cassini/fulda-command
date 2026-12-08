"""Standalone M3 transaction host. Its save is intentionally not an M0 v2 Save.

M0 may reuse this host or persist its private campaign envelope alongside World;
installing CampaignRules alone in the old host would lose road-port state.
"""
import copy
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
from contracts import CONTRACT_VERSION,canonical,validate,validate_observation
from contracts.service import APIError,authorize,check_revision
from .profile import RULESET_ID,RULESET_VERSION
from .state import DEFAULT_SETTINGS, validate_scenario,validate_state
from .rules import CampaignRules
from .control import visible_cells
from .director import make_event


def new_state(space,scenario,revision=0):
    scenario=validate_scenario(scenario,space);units=copy.deepcopy(scenario['units'])
    for u in units:u['reported_revision']=revision
    sides=('blue','red');control={cid:'neutral' for cid in space.cells}
    for u in units:
        if control[u['cell_id']] not in ('neutral',u['side']):raise ValueError('Opposing initial units in one cell')
        control[u['cell_id']]=u['side']
    world=dict(contract_version=CONTRACT_VERSION,seed=scenario['seed'],revision=revision,
        map_id=scenario['map_id'],map_version=scenario['map_version'],ruleset_id=RULESET_ID,ruleset_version=RULESET_VERSION,
        rules=copy.deepcopy(scenario['rules']),clock={'day':1,'phase_index':0,'active_side':scenario['profile']['side_order'][0]},units=units,
        reports={s:[copy.deepcopy(u) for u in units if u['side']==s] for s in sides},contacts={s:[] for s in sides},
        control=control,known_control={s:{} for s in sides},pending_commands=[],battles=[],events=[],
        deviations={s:[] for s in sides},stocks={s:{'ammo':300,'fuel':300} for s in sides},scores={s:0 for s in sides},commands=[],history=[])
    for u in units:
        for cid in visible_cells(space,u['cell_id']):world['known_control'][u['side']][cid]=control[cid]
    campaign={'positions':copy.deepcopy(scenario['positions']),'reported_positions':copy.deepcopy(scenario['positions']),
        'unit_profiles':copy.deepcopy(scenario['unit_profiles']),'stances':{u['id']:'ready' for u in units},
        'activity':{u['id']:[] for u in units},'phase_started':0,'reinforcements_arrived':[],
        'battle_results_applied':{},'victory':{'winner':'pending','reason':''},'movements':{},'command_queue':[],'settings':dict(DEFAULT_SETTINGS),'adjudication':None}
    state={'format':'fulda-m3-save','version':1,'scenario':scenario,'world':world,'campaign':campaign}
    rules=CampaignRules(space,scenario);record_frame(world,rules)
    return validate_state(state,space)


def record_frame(world,rules):
    world['history'].append({'revision':world['revision'],
                             **{s:rules.observations.observe(world,s) for s in ('blue','red')},
                             'global':rules.observations.observe_global(world)})


class M3CampaignStore:
    def __init__(self,path,space,scenario):
        self.path=Path(path);self.space=space;self.scenario=validate_scenario(scenario,space)
        self.space.set_tactical_network(self.scenario.get('tactical_nodes',[]),self.scenario.get('tactical_roads',[]))
        self.rules=CampaignRules(space,self.scenario)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS campaign_m3 (id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)')
            if db.execute('SELECT 1 FROM campaign_m3 WHERE id=1').fetchone() is None:self.write(db,new_state(space,self.scenario))

    @contextmanager
    def transaction(self):
        db=sqlite3.connect(self.path,timeout=5,isolation_level=None)
        try:
            db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except Exception:db.rollback();raise
        finally:db.close()

    def read(self,db=None):
        if db is None:
            with sqlite3.connect(self.path) as db:return self.read(db)
        row=db.execute('SELECT data FROM campaign_m3 WHERE id=1').fetchone()
        if row is None:raise ValueError('M3 state missing')
        result=validate_state(json.loads(row[0]),self.space)
        if result['scenario']!=self.scenario:raise ValueError('Installed M3 scenario differs from persisted version')
        return result

    def write(self,db,state):
        validate_state(state,self.space)
        if state['scenario']!=self.scenario:raise ValueError('Scenario configuration drift')
        db.execute('INSERT OR REPLACE INTO campaign_m3 VALUES (1,?)',(canonical(state),))

    def observation(self,side,frame=None):
        if side not in ('blue','red','global'):raise ValueError('Invalid observer')
        world=self.read()['world']
        if frame is not None:
            if type(frame) is not int or not 0<=frame<len(world['history']):raise ValueError('Invalid replay frame')
            source=world['history'][frame]
            if side != 'global':return copy.deepcopy(source[side])
            if 'global' in source:return copy.deepcopy(source['global'])
            # Legacy frames predate the stored global snapshot. Reconstruct as
            # much as possible without inventing true control, and de-duplicate
            # public events that both side views report.
            obs=copy.deepcopy(source['blue'])
            obs['observer_side']='global'
            obs['units']=copy.deepcopy(source['blue']['units'])+copy.deepcopy(source['red']['units'])
            obs['contacts']=copy.deepcopy(source['blue']['contacts'])+copy.deepcopy(source['red']['contacts'])
            obs['control']=copy.deepcopy({**source['blue']['control'],**source['red']['control']})
            events={ev['id']:ev for ev in source['blue']['events']+source['red']['events']}
            obs['events']=copy.deepcopy(list(events.values()))
            deviations={d['id']:d for d in source['blue']['deviations']+source['red']['deviations']}
            obs['deviations']=copy.deepcopy(list(deviations.values()))
            obs['objectives']=[{'id':o['id'],'cell_id':o['cell_id'],'points':o['points'],
                               'control':obs['control'].get(o['cell_id'],'unknown')}
                              for o in self.scenario['objectives']]
            obs['depots']=[{'side':side,'cell_id':d['cell_id']} for side in ('blue','red') for d in self.scenario['depots'][side]]
            return validate_observation(obs)
        if side == 'global':return self.rules.observations.observe_global(world)
        return self.rules.observations.observe(world,side)

    def preview(self,actor,action):
        authorize(actor);validate('Action',action);state=self.read();world=state['world'];check_revision(world,action['expected_revision'])
        return self.rules.bind(state['campaign']).quote_action(self.rules.observations.observe(world,actor['side']),action)

    def submit(self,actor,action):
        authorize(actor);validate('Action',action);fingerprint=hashlib.sha256(canonical(action).encode()).hexdigest()
        with self.transaction() as db:
            state=self.read(db);world=state['world'];old=next((r for r in world['commands'] if r['command_id']==action['command_id']),None)
            if old:
                if old['fingerprint']!=fingerprint or old['side']!=actor['side']:raise APIError('command_conflict','command_id 已用于其他行动',409)
                return {**copy.deepcopy(old['result']),'replayed':True,'current_revision':world['revision']}
            check_revision(world,action['expected_revision'])
            outcome=self.rules.bind(state['campaign']).apply_action(world,actor,action)
            world['events'].extend(copy.deepcopy(outcome['events']));world['revision']+=1
            emitted={ev['id'] for ev in outcome['events']}
            result=validate('ActionResult',{'ok':True,'command_id':action['command_id'],'revision':world['revision'],'status':outcome['status'],
                'events':[ev for ev in self.rules.observations.visible_events(world,actor['side']) if ev['id'] in emitted]})
            world['commands'].append({'command_id':action['command_id'],'side':actor['side'],'fingerprint':fingerprint,'result':copy.deepcopy(result)})
            record_frame(world,self.rules);self.write(db,state)
            return {**result,'replayed':False,'current_revision':world['revision']}

    def enqueue_command(self,side,action,due_revision):
        if side not in ('blue','red'):raise ValueError('Invalid side')
        if type(due_revision) is not int or due_revision<0:raise ValueError('Invalid due revision')
        validate('Action',action)
        with self.transaction() as db:
            state=self.read(db);entry={'id':'queue-'+hashlib.sha256(canonical(action).encode()).hexdigest()[:24],
                'side':side,'due_revision':due_revision,'action':copy.deepcopy(action)}
            state['campaign']['command_queue'].append(entry);self.write(db,state)
            return entry

    def take_due_commands(self,side,revision):
        if side not in ('blue','red'):raise ValueError('Invalid side')
        with self.transaction() as db:
            state=self.read(db);queue=state['campaign']['command_queue']
            due=[e for e in queue if e['side']==side and e['due_revision']<=revision]
            if not due:return []
            state['campaign']['command_queue']=[e for e in queue if e not in due]
            self.write(db,state)
            return copy.deepcopy(due)

    def pending_commands(self,side=None):
        queue=self.read()['campaign']['command_queue']
        return [copy.deepcopy(e) for e in queue if side is None or e['side']==side]

    def add_event(self,data,side=None):
        with self.transaction() as db:
            state=self.read(db);world=state['world']
            event=make_event(world,data,side,self.space)
            if any(e['id']==event['id'] for e in world['events']):return event
            world['events'].append(event);world['revision']+=1
            record_frame(world,self.rules);self.write(db,state)
            return event

    def add_deviation(self,side,item):
        if side not in ('blue','red'):raise ValueError('Invalid observer')
        validate('Deviation',item)
        with self.transaction() as db:
            state=self.read(db);world=state['world']
            item=copy.deepcopy(item);item['report_revision']=min(item['report_revision'],world['revision'])
            bucket=world['deviations'][side]
            # The same command/reason can be evaluated on a later revision. Keep
            # the persisted feed one-row-per-ID; duplicates would invalidate the
            # global Observation DTO.
            if any(existing['id']==item['id'] for existing in bucket):
                bucket[:]=[item if existing['id']==item['id'] else existing for existing in bucket]
            else:
                bucket.append(item)
            self.write(db,state)
            return item

    def set_adjudication(self,expected_revision,record):
        if not isinstance(record,dict) or set(record)!={'side','modifier','reason','case'}:
            raise APIError('invalid_request','裁决记录字段无效',400)
        with self.transaction() as db:
            state=self.read(db);check_revision(state['world'],expected_revision)
            state['campaign']['adjudication']=copy.deepcopy(record)
            self.write(db,state)
            return {'adjudication':copy.deepcopy(record),'revision':state['world']['revision']}

    def reset(self,expected_revision):
        """Start the installed scenario again while keeping the chosen settings."""
        with self.transaction() as db:
            state=self.read(db);check_revision(state['world'],expected_revision)
            revision=max(state['world']['revision']+1,1)
            fresh=new_state(self.space,self.scenario,revision)
            fresh['campaign']['settings']=copy.deepcopy(state['campaign'].get('settings',DEFAULT_SETTINGS))
            self.write(db,fresh)
            return {'ok':True,'revision':revision,'scenario_id':self.scenario['id']}

    def update_settings(self,expected_revision,payload):
        if not isinstance(payload,dict) or set(payload)-{'difficulty','difficulty_side','autonomy','event_rate'}:
            raise APIError('invalid_request','设置字段无效',400)
        with self.transaction() as db:
            state=self.read(db);check_revision(state['world'],expected_revision)
            current=state['campaign'].setdefault('settings',dict(DEFAULT_SETTINGS))
            current.update(payload)
            self.write(db,state)
            return {'settings':dict(current),'seed':state['scenario']['seed'],'revision':state['world']['revision']}

    def battle_view(self,side,battle_id):
        if side not in ('blue','red'):raise ValueError('Invalid observer')
        state=self.read();battle=next((b for b in state['world']['battles'] if b['id']==battle_id),None)
        if not battle:raise APIError('battle_unavailable','当前报告中没有该交战',404)
        own={u['id'] for u in state['world']['reports'][side]}
        if not own.intersection(battle['forces'][side]+battle['support'][side]+(battle.get('artillery') or {}).get(side,[])):
            raise APIError('battle_unavailable','当前报告中没有该交战',404)
        return self.rules.battles.view(state['world'],side,battle)

    def battle_list(self,side):
        if side not in ('blue','red'):raise ValueError('Invalid observer')
        return self.rules.battles.list_views(self.read()['world'],side)

    def battle_list_global(self):
        state=self.read()
        return self.rules.battles.list_global_views(state['world'])

    def install_scenario(self,expected_revision,scenario):
        candidate=validate_scenario(scenario,self.space)
        with self.transaction() as db:
            old=self.read(db);check_revision(old['world'],expected_revision)
            new_scenario=candidate;state=new_state(self.space,new_scenario,max(old['world']['revision']+1,1))
            old_scenario,old_rules=self.scenario,self.rules
            self.scenario=new_scenario
            self.space.set_tactical_network(new_scenario.get('tactical_nodes',[]),new_scenario.get('tactical_roads',[]))
            self.rules=CampaignRules(self.space,new_scenario)
            try:self.write(db,state)
            except Exception:
                self.scenario,self.rules=old_scenario,old_rules
                self.space.set_tactical_network(old_scenario.get('tactical_nodes',[]),old_scenario.get('tactical_roads',[]))
                raise
            return {'ok':True,'revision':state['world']['revision'],'scenario_id':new_scenario['id']}

    def install_package(self,expected_revision,payload):
        candidate=copy.deepcopy(payload)
        if candidate.get('format')!='fulda-m3-save' or candidate.get('version')!=1:
            raise ValueError('需要 fulda-m3-save v1')
        with self.transaction() as db:
            old=self.read(db);check_revision(old['world'],expected_revision)
            validate_state(candidate,self.space)
            old_scenario,old_rules=self.scenario,self.rules
            if candidate['scenario']!=self.scenario:
                # Permit a complete v2/M6 package install only when the caller
                # explicitly uses install_package; the scenario replaces the
                # installed M3 profile atomically with the save.
                self.scenario=validate_scenario(candidate['scenario'],self.space)
                self.space.set_tactical_network(self.scenario.get('tactical_nodes',[]),self.scenario.get('tactical_roads',[]))
                self.rules=CampaignRules(self.space,self.scenario)
            candidate['world']['revision']=max(old['world']['revision'],candidate['world']['revision'])+1
            try:
                record_frame(candidate['world'],self.rules);self.write(db,candidate)
            except Exception:
                self.scenario,self.rules=old_scenario,old_rules;raise
            return {'ok':True,'revision':candidate['world']['revision']}

    def route_view(self,actor,action):
        authorize(actor);validate('Action',action);state=self.read();world=state['world'];check_revision(world,action['expected_revision'])
        return self.rules.bind(state['campaign']).route_view(self.rules.observations.observe(world,actor['side']),action)

    def movement_views(self,side,event_ids=None,frame=None):
        if side not in ('blue','red'):raise ValueError('Invalid observer')
        state=self.read();world=state['world']
        if frame is None:obs=self.rules.observations.observe(world,side)
        else:
            if type(frame) is not int or not 0<=frame<len(world['history']):raise ValueError('Invalid replay frame')
            obs=world['history'][frame][side]
        delivered={e['id'] for e in obs['events']}
        if event_ids is not None:delivered&=set(event_ids)
        return [{'format':'fulda-m3-movement-view','version':1,'map_id':world['map_id'],'map_version':world['map_version'],'event_id':eid,**copy.deepcopy(entry)} for eid,entry in state['campaign']['movements'].items()
                if eid in delivered and entry['side']==side and entry['revision']<=obs['revision']]

    def install_save(self,expected_revision,payload):
        candidate=copy.deepcopy(payload)
        with self.transaction() as db:
            old=self.read(db);check_revision(old['world'],expected_revision)
            validate_state(candidate,self.space)
            if candidate['scenario']!=self.scenario:raise ValueError('Map/rules/scenario do not match installed M3 version')
            candidate['world']['revision']=max(old['world']['revision'],candidate['world']['revision'])+1
            record_frame(candidate['world'],self.rules);self.write(db,candidate)
            return {'ok':True,'revision':candidate['world']['revision']}

    def compose_battle(self,expected_revision,battle_id,retreats,resolve=None):
        """Trusted M4 seam: optional pure loss calculation + spatial changes in ONE commit.

        This is not a browser endpoint. The callback must not do I/O or persist.
        """
        with self.transaction() as db:
            state=self.read(db);world,campaign=state['world'],state['campaign']
            if battle_id in campaign['battle_results_applied']:
                self.rules.apply_battle_spatial(world,campaign,battle_id,retreats)
                return {'revision':world['revision'],'replayed':True,'events':[]}
            check_revision(world,expected_revision)
            if resolve is not None:resolve(world,battle_id)
            self.rules.apply_battle_spatial(world,campaign,battle_id,retreats)
            action={'command_id':'m3-battle-'+hashlib.sha256(battle_id.encode()).hexdigest()[:24]}
            battle=next(b for b in world['battles'] if b['id']==battle_id)
            events=[self.rules._event(world,action,'battle-spatial',side,[battle['cell_id']],
                '战后位置与控制变化已记录') for side in ('blue','red') if battle['forces'][side] or battle['support'][side]]
            world['events'].extend(events);world['revision']+=1;record_frame(world,self.rules);self.write(db,state)
            return {'revision':world['revision'],'replayed':False,'events':events}
