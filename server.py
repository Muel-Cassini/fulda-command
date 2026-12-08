#!/usr/bin/env python3
"""Local-only HTTP application. Python 3.9+, no package installation required."""
import argparse
import base64
import copy
import datetime as dt
import hashlib
import http.cookies
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit, unquote

import ai
import engine as e
from campaign import IntegrationPending
from campaign.host import M3Host
from contracts import ContractError, safe_asset, validate
from contracts.service import APIError, actor_for
from contracts.maps import MapRegistry, MapUnavailable, MapVersionMismatch

ROOT=Path(__file__).resolve().parent
LOCK=threading.RLock()
SESSION_CONFIG={}
SESSION_V2={}
SESSION_V2_USAGE={}
V2_HOST=None
V2_SCENARIO_PATH=None
DB_PATH=ROOT/'.runtime'/'campaign.sqlite3'
MAPS=MapRegistry(ROOT)


def v2_host():
    global V2_HOST
    if V2_HOST is None:
        V2_HOST = M3Host(ROOT, DB_PATH.parent / 'campaign-v2.sqlite3', scenario_path=V2_SCENARIO_PATH)
    return V2_HOST


def default_scenario():
    return json.loads((ROOT/'scenarios'/'fulda-1989.json').read_text(encoding='utf-8'))


def diagnose_scenario(data):
    """Collect the most useful scenario errors instead of stopping at the first one.

    The authoritative normalisation still happens in ``engine.validate_scenario``;
    this helper only feeds the editor's validation table and never mutates data.
    """
    errors=[]
    def bad(path,label,message):errors.append({'path':path,'label':label,'message':message})
    if not isinstance(data,dict):
        bad('$','顶层结构','剧本必须是 JSON 对象');return errors
    if data.get('format')!='fulda-scenario':bad('$.format','格式标识','format 必须为 fulda-scenario')
    if data.get('version')!=1:bad('$.version','版本兼容','version 必须为 1（当前 v1 剧本格式）')
    try:dt.datetime.fromisoformat(str(data.get('start_time','')))
    except ValueError:bad('$.start_time','起始时间','start_time 需要可解析的 ISO 日期时间，例如 1989-06-20T05:00:00')
    duration=data.get('duration_turns')
    if isinstance(duration,bool) or not isinstance(duration,int) or not 1<=duration<=240:bad('$.duration_turns','回合总数','回合总数必须为 1–240 的整数')
    minutes=data.get('turn_minutes')
    if isinstance(minutes,bool) or not isinstance(minutes,int) or not 10<=minutes<=120 or minutes%10:bad('$.turn_minutes','回合时长','回合时长必须为 10–120 且为 10 的倍数')
    bounds=data.get('bounds')
    if not isinstance(bounds,list) or len(bounds)!=4 or any(isinstance(v,bool) or not isinstance(v,(int,float)) for v in bounds):
        bad('$.bounds','地图边界','bounds 需要四个数值 [西,南,东,北]；后续坐标检查将跳过')
        bounds=None
    elif bounds[0]>=bounds[2] or bounds[1]>=bounds[3]:bad('$.bounds','地图边界','地图边界顺序错误：西<东 且 南<北')
    nodes=data.get('nodes') if isinstance(data.get('nodes'),list) else []
    if not 2<=len(nodes)<=150:bad('$.nodes','节点数量','nodes 需要 2–150 个战术节点')
    node_ids=set()
    for i,n in enumerate(nodes):
        path=f'$.nodes[{i}]';label='节点定义'
        if not isinstance(n,dict):bad(path,label,'节点必须是对象');continue
        nid=n.get('id')
        if not isinstance(nid,str) or not nid.strip():bad(path+'.id',label,'节点 ID 不能为空')
        elif nid in node_ids:bad(path+'.id',label,f'节点 ID “{nid}” 重复')
        else:node_ids.add(nid)
        if n.get('terrain') not in ('town','urban','hills','forest','plain'):bad(path+'.terrain',label,'地形必须为 town / urban / hills / forest / plain')
        if n.get('control') not in ('blue','red','neutral'):bad(path+'.control',label,'初始控制方必须为 blue / red / neutral')
        lon,lat=n.get('lon'),n.get('lat')
        if isinstance(lon,bool) or not isinstance(lon,(int,float)) or not -180<=lon<=180:bad(path+'.lon',label,'经度必须为 -180–180 的数值')
        if isinstance(lat,bool) or not isinstance(lat,(int,float)) or not -85<=lat<=85:bad(path+'.lat',label,'纬度必须为 -85–85 的数值')
        if bounds and isinstance(lon,(int,float)) and not isinstance(lon,bool) and not bounds[0]<=lon<=bounds[2]:bad(path+'.lon',label,'节点经度超出地图边界')
        if bounds and isinstance(lat,(int,float)) and not isinstance(lat,bool) and not bounds[1]<=lat<=bounds[3]:bad(path+'.lat',label,'节点纬度超出地图边界')
    if not node_ids and nodes:bad('$.nodes','节点引用','没有可用的节点 ID，后续引用检查将跳过')
    roads=data.get('roads') if isinstance(data.get('roads'),list) else []
    if not 1<=len(roads)<=600:bad('$.roads','路网数量','roads 需要 1–600 条道路')
    for i,r in enumerate(roads):
        path=f'$.roads[{i}]'
        if not isinstance(r,dict):bad(path,'道路定义','道路必须是对象');continue
        if r.get('a') not in node_ids:bad(path+'.a','节点引用',f'道路端点 “{r.get("a")}” 未在 nodes 中定义')
        if r.get('b') not in node_ids:bad(path+'.b','节点引用',f'道路端点 “{r.get("b")}” 未在 nodes 中定义')
        if r.get('a')==r.get('b'):bad(path,'道路定义','道路两端不能是同一节点')
        q=r.get('quality',1)
        if isinstance(q,bool) or not isinstance(q,(int,float)) or not 0.3<=q<=1:bad(path+'.quality','道路系数','道路通行系数必须为 0.3–1.0')
    units=data.get('units') if isinstance(data.get('units'),list) else []
    if not 2<=len(units)<=80:bad('$.units','单位数量','units 需要 2–80 个作战单位')
    unit_ids=set();sides=set()
    for i,u in enumerate(units):
        path=f'$.units[{i}]';label='单位编制'
        if not isinstance(u,dict):bad(path,label,'单位必须是对象');continue
        uid=u.get('id')
        if not isinstance(uid,str) or not uid.strip():bad(path+'.id',label,'单位 ID 不能为空')
        elif uid in unit_ids:bad(path+'.id',label,f'单位 ID “{uid}” 重复')
        else:unit_ids.add(uid)
        if u.get('node') not in node_ids:bad(path+'.node',label,f'部署节点 “{u.get("node")}” 不存在')
        if u.get('side') not in ('blue','red'):bad(path+'.side',label,'阵营必须为 blue / red')
        else:sides.add(u['side'])
        if u.get('kind') not in ('armor','mech','infantry','recon'):bad(path+'.kind',label,'兵种必须为 armor / mech / infantry / recon')
        for field,default in (('strength',100),('ammo',80),('fuel',80),('organization',90),('fatigue',0)):
            value=u.get(field,default)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=100:bad(f'{path}.{field}',label,f'{field} 必须为 0–100 的数值')
        commander=u.get('commander',{})
        if not isinstance(commander,dict):bad(path+'.commander',label,'commander 必须是对象')
        else:
            for field in ('competence','initiative','caution'):
                value=commander.get(field,0.65)
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=1:bad(f'{path}.commander.{field}',label,f'{field} 必须为 0–1 的数值')
    if units and sides!={'blue','red'}:bad('$.units','阵营构成','剧本必须同时包含 blue 与 red 单位')
    objectives=data.get('objectives') if isinstance(data.get('objectives'),list) else []
    if not 1<=len(objectives)<=20:bad('$.objectives','目标数量','objectives 需要 1–20 个计分目标')
    for i,o in enumerate(objectives):
        path=f'$.objectives[{i}]'
        if not isinstance(o,dict):bad(path,'目标定义','目标必须是对象');continue
        if o.get('node') not in node_ids:bad(path+'.node','节点引用',f'目标节点 “{o.get("node")}” 不存在')
        points=o.get('points')
        if isinstance(points,bool) or not isinstance(points,(int,float)) or not 1<=points<=20:bad(path+'.points','目标分值','目标分值必须为 1–20')
    depots=data.get('depots') if isinstance(data.get('depots'),list) else []
    if not 2<=len(depots)<=20:bad('$.depots','补给站数量','depots 需要 2–20 个补给站')
    depot_sides=set()
    for i,d in enumerate(depots):
        path=f'$.depots[{i}]'
        if not isinstance(d,dict):bad(path,'补给站定义','补给站必须是对象');continue
        if d.get('node') not in node_ids:bad(path+'.node','节点引用',f'补给站节点 “{d.get("node")}” 不存在')
        if d.get('side') not in ('blue','red'):bad(path+'.side','补给站定义','补给站阵营必须为 blue / red')
        else:depot_sides.add(d['side'])
        for field in ('ammo','fuel'):
            value=d.get(field)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=100000:bad(f'{path}.{field}','补给库存',f'{field} 必须为 0–100000 的数值')
    if depots and depot_sides!={'blue','red'}:bad('$.depots','补给站构成','双方都需要至少一个补给站')
    rules=data.get('rules') if isinstance(data.get('rules'),dict) else {}
    for field,default,lo,hi in (('movement_kph',18,1,45),('combat_range_km',5.5,0.5,12),('detection_km',16,3,35),('supply_range_km',65,10,150)):
        value=rules.get(field,default)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not lo<=value<=hi:bad(f'$.rules.{field}','规则参数',f'{field} 必须为 {lo}–{hi}')
    library=data.get('event_library',[])
    if not isinstance(library,list) or len(library)>50:bad('$.event_library','事件库','event_library 必须是最多 50 项的数组')
    else:
        event_ids=set()
        for i,event in enumerate(library):
            path=f'$.event_library[{i}]'
            if not isinstance(event,dict):bad(path,'事件定义','事件必须是对象');continue
            eid=event.get('id')
            if not isinstance(eid,str) or not eid:bad(path+'.id','事件定义','事件 ID 不能为空')
            elif eid in event_ids:bad(path+'.id','事件定义',f'事件 ID “{eid}” 重复')
            else:event_ids.add(eid)
            if event.get('kind') not in ('weather','road','comms','supply','friction'):bad(path+'.kind','事件类型','事件类型必须为 weather / road / comms / supply / friction')
            for field,lo,hi in (('duration',1,12),('severity',0,0.6),('probability',0,1),('cooldown',1,100)):
                value=event.get(field)
                if value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not lo<=value<=hi):bad(f'{path}.{field}','事件数值',f'{field} 必须为 {lo}–{hi}')
            if event.get('visibility','public') not in ('public','side'):bad(path+'.visibility','事件可见性','visibility 必须为 public / side')
    if not errors:
        try:e.validate_scenario(data)
        except (ValueError,KeyError,TypeError,IndexError) as exc:bad('$','规则校验',str(exc))
    return errors


def history_summary(w,side,omniscient):
    """Compact turn-by-turn metrics for the replay scrubber and assessment screen.

    Enemy strength and true control are only included for an omniscient spectator.
    """
    start=dt.datetime.fromisoformat(w['scenario']['start_time'])
    objective_ids={o['node'] for o in w['scenario']['objectives']}
    all_logs=w.get('logs',[])
    frames=[]
    for i,frame in enumerate(w['history']):
        control=frame['control'] if omniscient else frame.get('known_control',{}).get(side,{})
        counts={'blue':0,'red':0,'neutral':0}
        for value in control.values():counts[value]=counts.get(value,0)+1
        units=frame.get('units',[])
        own=[u for u in units if u.get('side')==side]
        strength={side:round(sum(u.get('strength',0) for u in own),1)}
        alive={side:sum(1 for u in own if u.get('strength',0)>0)}
        if omniscient:
            other='red' if side=='blue' else 'blue'
            enemy=[u for u in units if u.get('side')==other]
            strength[other]=round(sum(u.get('strength',0) for u in enemy),1)
            alive[other]=sum(1 for u in enemy if u.get('strength',0)>0)
        visible_events=[ev for ev in frame.get('events',[]) if omniscient or ev.get('visibility') in ('public',side)]
        visible_adjudications=[item for item in frame.get('adjudications',[]) if omniscient or item.get('side') in ('public',side)]
        log_end=frame.get('log_end',0)
        visible_logs=sum(1 for entry in all_logs[:log_end]
            if omniscient or (entry.get('visibility') in ('public',side) and entry.get('release',0)<=frame.get('step',0)))
        frames.append({
            'index':i,'turn':frame.get('turn',0),'step':frame.get('step',0),
            'time':(start+dt.timedelta(minutes=10*frame.get('step',0))).isoformat(),
            'status':frame.get('status','active'),'scores':copy.deepcopy(frame.get('scores',{})),
            'strength':strength,'alive':alive,'control_counts':counts,
            'objective_control':{nid:control.get(nid,'neutral') for nid in objective_ids},
            'events':len(visible_events),'adjudications':len(visible_adjudications),
            'logs':visible_logs,
        })
    return {'length':len(frames),'side':side,'omniscient':omniscient,'frames':frames}


def load_world():
    DB_PATH.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(DB_PATH) as db:
        db.execute('CREATE TABLE IF NOT EXISTS campaign (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        row=db.execute('SELECT data FROM campaign WHERE id=1').fetchone()
    if row:
        try:
            w=json.loads(row[0]);e.assert_invariants(w);return w
        except (ValueError,KeyError,TypeError):pass
    return e.new_game(default_scenario())


WORLD=None


def persist(w):
    e.assert_invariants(w)
    DB_PATH.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(DB_PATH) as db:
        db.execute('CREATE TABLE IF NOT EXISTS campaign (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO campaign VALUES (1, ?)',(json.dumps(w,ensure_ascii=False,allow_nan=False),))


def plan(w,cfg,side,intent='',target='',advisor=False):
    obs=e.view(w,side)
    fallback=e.heuristic_orders(w,side,intent,target)
    if not ai.available(cfg):return fallback,'离线规则 AI'
    try:
        context=ai.briefing(obs);context['intent']=intent;context['intent_target']=target
        schema='{"summary":"简短建议依据","orders":[{"unit_id":"本方ID","target":"节点ID","posture":"move|attack|defend|recon|resupply|hold","reason":"原因"}]}'
        obj=ai.call(w,cfg,'参谋' if advisor else '阵营指挥官',context,schema)
        orders=obj.get('orders',[])
        if not isinstance(orders,list) or not orders:raise ValueError('模型没有提供可执行命令')
        # Validate against a detached game; advice never moves troops or issues commands.
        probe=copy.deepcopy(w);e.issue(probe,side,orders,'llm')
        return orders,e.text(obj.get('summary','模型根据本方态势提出方案'),1000)
    except (ai.AIError,ValueError,KeyError,TypeError) as exc:
        msg=str(exc) if isinstance(exc,ai.AIError) else '模型命令未通过单位、路线或格式校验'
        e.log(w,'ai','模型回退',msg+'；本次使用规则方案',side)
        return fallback,msg+' / 规则方案'


def perform_turn(w,cfg):
    settings=w['settings'];mode=settings['mode'];player=settings['side']
    sides=e.SIDES if mode=='spectator' else tuple(s for s in e.SIDES if s!=player)
    if mode=='intent':sides=(*sides,player)
    # Continuous missions are retained; model planning is triggered rather than called per battalion.
    for side in sides:
        needs=(w['turn']%3==0 or bool(w['event_queue']) or settings.get('plan_needed',False) or not any(u['order'] or u['pending'] for u in w['units'] if u['side']==side and e.alive(u)))
        if not needs:continue
        intent=settings['intent'] if side==player and mode=='intent' else ''
        target=settings.get('intent_target','') if side==player and mode=='intent' else ''
        orders,summary=plan(w,cfg,side,intent,target)
        if orders:
            e.issue(w,side,orders,'模型/规则意图指挥' if side==player else 'AI 对手')
            e.log(w,'ai','指挥方案已提交',summary,side)
    settings['plan_needed']=False
    e.advance(w)
    w['last_advice']=[]


class Handler(BaseHTTPRequestHandler):
    server_version='FuldaCommand/0.2'

    def log_message(self,fmt,*args):
        # URLs and request payloads are intentionally not logged.
        pass

    def session(self):
        cookie=http.cookies.SimpleCookie()
        try:cookie.load(self.headers.get('Cookie',''))
        except http.cookies.CookieError:pass
        sid=cookie.get('fulda_session')
        sid=sid.value if sid else None
        if sid not in SESSION_CONFIG:
            sid=secrets.token_urlsafe(24)
            SESSION_CONFIG[sid]=ai.validate_config({})
            self.new_cookie=sid
        self.session_id=sid
        return SESSION_CONFIG[sid]

    def v2_policy(self):
        return SESSION_V2.setdefault(self.session_id, {'side':'blue','mode':'manual','authoring':False,
            'intent':{'text':'','target':'','risk':'medium','reserve_ap':1,'prohibitions':'','priority':'normal','allowed_cells':[]}})

    def v2_usage(self):
        return SESSION_V2_USAGE.setdefault(self.session_id, {'calls':0,'input_tokens':0,'output_tokens':0,'failures':0})

    def v2_error(self, exc):
        if isinstance(exc, (MapUnavailable,MapVersionMismatch)):
            code='map_version_mismatch' if isinstance(exc,MapVersionMismatch) else 'map_unavailable'
            return self.respond({'error':{'code':code,'message':str(exc)}},422)
        if isinstance(exc, APIError):
            return self.respond({'error':{'code':exc.code,'message':str(exc)}},exc.status)
        if isinstance(exc, IntegrationPending):
            return self.respond({'error':{'code':'integration_pending','message':str(exc)}},501)
        if isinstance(exc, sqlite3.OperationalError):
            return self.respond({'error':{'code':'storage_unavailable','message':'存储忙碌或不可用；当前操作未提交'}},503)
        if isinstance(exc, (ValueError, KeyError, TypeError, IndexError)):
            message=str(exc) if isinstance(exc, ValueError) else '字段缺失或数据类型无效'
            detail=[]
            if isinstance(exc, ValueError) and (':' in message or '：' in message):
                separator = ':' if ':' in message else '：'
                path, _, rest = message.partition(separator)
                detail=[{'path':path.strip(), 'message':rest.strip()}]
            return self.respond({'error':{'code':'invalid_request','message':message,'errors':detail}},400)
        return self.respond({'error':{'code':'internal_error','message':'新版操作未提交'}},500)

    def v2_get(self, path, query):
        try:
            policy=self.v2_policy()
            if path=='/api/v2/session':
                payload=dict(policy);payload['storage']={'database':str(DB_PATH.parent/'campaign-v2.sqlite3'),'data_dir':str(DB_PATH.parent)};payload['api']=ai.public_config(getattr(self,'request_cfg',None) or self.session());payload['usage']=dict(self.v2_usage());return self.respond(payload)
            if path=='/api/v2/maps':
                maps=MAPS.catalog()
                for item in maps:item['campaign_ready']=False
                return self.respond({'maps':maps})
            if path=='/api/v2/map-manifest' and ('map_id' in query or 'map_version' in query):
                if set(query)!={'map_id','map_version'} or any(len(v)!=1 for v in query.values()):
                    raise ContractError('Map selector requires exactly one map_id and map_version')
                _,manifest,_=MAPS.package(query['map_id'][0],query['map_version'][0])
                return self.respond(manifest)
            host=v2_host()
            if path=='/api/v2/settings':
                return self.respond(host.settings())
            if path=='/api/v2/package':
                return self.respond_bytes(host.portable_package(),'application/zip','fulda-command-v0.2-portable.zip')
            if path=='/api/v2/package/import':
                if set(data)!={'expected_revision','package_base64'}:
                    raise ContractError('package import: expected_revision and package_base64 required')
                try:
                    raw=base64.b64decode(str(data['package_base64']),validate=True)
                except Exception as exc:
                    raise APIError('invalid_package','package_base64 不是有效的 Base64',400) from exc
                return self.respond(host.import_portable_package(data['expected_revision'],raw))
            if path=='/api/v2/state':
                frame=int(query['frame'][0]) if 'frame' in query else None
                global_view = query.get('view') == ['all'] or query.get('side') == ['global']
                if global_view:
                    if policy['mode'] != 'spectator': raise APIError('mode_forbidden','全局观察只在 AI 对战/观战模式可用',403)
                    return self.respond(host.state('global',frame))
                return self.respond(host.state(policy['side'],frame))
            if path=='/api/v2/map-manifest':
                return self.respond(host.map_manifest()['manifest'])
            if path=='/api/v2/narrative':
                return self.respond(host.narrative())
            if path=='/api/v2/scenario':
                scenario=host.scenario_payload()
                if query.get('full')==['1']:
                    if policy['mode'] != 'spectator' and not policy.get('authoring'):
                        raise APIError('authoring_required','完整初始部署包含双方位置；请先开启作者权限或切换到观战模式',403)
                    return self.respond(scenario,download='fulda-scenario-v2.json')
                return self.respond({k:scenario[k] for k in (
                    'format','version','id','title','synthetic','map_id','map_version')} | {
                    'units':len(scenario['units']),'objectives':len(scenario['objectives'])})
            if path=='/api/v2/save':
                if query.get('full')!=['1']:
                    raise APIError('full_export_required','完整存档包含双方私有数据；显式使用 full=1 导出',403)
                return self.respond(host.save_payload(),download='fulda-m3-save-v2.json')
            if path=='/api/v2/history':
                side=policy['side']
                if query.get('view') == ['all'] or query.get('side') == ['global']:
                    if policy['mode'] != 'spectator': raise APIError('mode_forbidden','全局历史只在 AI 对战/观战模式可用',403)
                    side='global'
                return self.respond(host.history(side))
            if path=='/api/v2/battles':
                global_view = query.get('view') == ['all'] or query.get('side') == ['global']
                if global_view:
                    if policy['mode'] != 'spectator':
                        raise APIError('mode_forbidden','全局战斗视图只在 AI 对战/观战模式可用',403)
                    return self.respond({'view':'all','battles':host.battle_list_global()})
                return self.respond({'battles':host.battle_list(policy['side'])})
            if path=='/api/v2/movement-views':
                frame=int(query['frame'][0]) if 'frame' in query else None
                event_ids=query.get('event_ids',[None])[0]
                ids=event_ids.split(',') if event_ids else None
                return self.respond({'format':'fulda-m3-movement-views','version':1,
                    'movements':host.movement_views(policy['side'],ids,frame)})
            if path.startswith('/api/v2/battle/') and path.endswith('/eligible'):
                battle_id=unquote(path[len('/api/v2/battle/'):-len('/eligible')])
                return self.respond({'battle_id':battle_id,'eligible':host.battle_eligible(policy['side'],battle_id)})
            if path.startswith('/api/v2/battle/'):
                return self.respond(host.battle_view(policy['side'],unquote(path[len('/api/v2/battle/'):])))
            raise APIError('not_found','接口不存在',404)
        except Exception as exc:return self.v2_error(exc)

    def v2_post(self, path, data):
        try:
            policy=self.v2_policy()
            host=v2_host()
            if path=='/api/v2/session':
                if set(data)!={'side','mode'}:raise ContractError('Session: side and mode required')
                actor_for(data)
                policy.update(data)
                policy['intent']=policy.get('intent',{})
                host.update_settings(host.revision, {'difficulty_side': policy['side']})
                payload=dict(policy);payload['storage']={'database':str(DB_PATH.parent/'campaign-v2.sqlite3'),'data_dir':str(DB_PATH.parent)};payload['api']=ai.public_config(getattr(self,'request_cfg',None) or self.session());payload['usage']=dict(self.v2_usage());return self.respond(payload)
            if path=='/api/v2/authoring':
                if set(data)!={'enabled','confirm'} or type(data['enabled']) is not bool:
                    raise ContractError('authoring: enabled and confirm required')
                if data['enabled'] and data.get('confirm')!='AUTHORING':
                    raise APIError('confirmation_required','开启作者权限需要显式确认',403)
                policy['authoring']=data['enabled']
                return self.respond({'ok':True,'authoring':policy['authoring']})
            actor=actor_for(policy)
            if path=='/api/v2/events/library':
                return self.respond(host.update_event_library(data))
            if path=='/api/v2/adjudicate':
                return self.respond(host.adjudicate({**data, 'side': data.get('side') or policy['side']}))
            if path=='/api/v2/package':
                return self.respond_bytes(host.portable_package(),'application/zip','fulda-command-v0.2-portable.zip')
            if path=='/api/v2/package/import':
                if set(data)!={'expected_revision','package_base64'}:
                    raise ContractError('package import: expected_revision and package_base64 required')
                try:
                    raw=base64.b64decode(str(data['package_base64']),validate=True)
                except Exception as exc:
                    raise APIError('invalid_package','package_base64 不是有效的 Base64',400) from exc
                return self.respond(host.import_portable_package(data['expected_revision'],raw))
            if path=='/api/v2/settings':
                if set(data)!={'expected_revision','payload'}:raise ContractError('settings: expected_revision and payload required')
                return self.respond(host.update_settings(data['expected_revision'],data['payload']))
            if path=='/api/v2/reset':
                if set(data)!={'expected_revision'}:raise ContractError('reset: expected_revision required')
                return self.respond(host.reset(data['expected_revision']))
            if path=='/api/v2/intent':
                if set(data)!={'intent'} or not isinstance(data['intent'],dict):raise ContractError('intent: object required')
                intent=data['intent'];allowed={'text','target','risk','reserve_ap','prohibitions','priority','allowed_cells'}
                if set(intent)-allowed:raise ContractError('intent: unknown field')
                text=str(intent.get('text',''))[:1500];target=str(intent.get('target',''))[:96]
                if target and target not in host.space.cells:raise ContractError('intent: target cell unknown')
                risk=intent.get('risk','medium')
                if risk not in ('low','medium','high'):raise ContractError('intent: risk invalid')
                priority=intent.get('priority','normal')
                if priority not in ('low','normal','high'):raise ContractError('intent: priority invalid')
                reserve=int(intent.get('reserve_ap',1))
                if not 0<=reserve<=4:raise ContractError('intent: reserve_ap invalid')
                raw_allowed=intent.get('allowed_cells') or []
                if not isinstance(raw_allowed,list):raise ContractError('intent: allowed_cells must be an array')
                allowed_cells=[]
                for cid in raw_allowed[:200]:
                    cid=str(cid)
                    if cid not in host.space.cells:raise ContractError('intent: allowed cell unknown: '+cid)
                    if cid not in allowed_cells:allowed_cells.append(cid)
                policy['intent']={'text':text,'target':target,'risk':risk,'reserve_ap':reserve,
                                  'prohibitions':str(intent.get('prohibitions',''))[:500],
                                  'priority':priority,'allowed_cells':allowed_cells}
                return self.respond({'ok':True,'intent':policy['intent']})
            if path.startswith('/api/v2/battle/') and path.endswith('/ai-submit'):
                if policy['mode'] not in ('manual', 'advisor'):
                    raise APIError('mode_forbidden', '只有直接指挥/参谋辅助模式可以让 AI 代为本方提交编组', 403)
                battle_id=unquote(path[len('/api/v2/battle/'):-len('/ai-submit')])
                host.battle_view(policy['side'],battle_id)
                results=host.commands.submit_battle(policy['side'],battle_id)
                other='red' if policy['side']=='blue' else 'blue'
                results+=host.commands.submit_pending_battles(other)
                return self.respond({'ok':bool(results),'battle_id':battle_id,'results':results})
            if path=='/api/v2/action-preview':return self.respond(host.preview(actor,data))
            if path=='/api/v2/actions':
                result=host.submit(actor,data)
                if data.get('kind') in ('prepare_battle','submit_force') and result.get('ok'):
                    other='red' if policy['side']=='blue' else 'blue'
                    try:result={**result,'battle_auto':host.commands.submit_pending_battles(other)}
                    except Exception as exc:result={**result,'battle_auto':[{'error':str(exc)[:300]}]}
                if data.get('kind')=='end_side' and policy['mode'] in ('manual','advisor') and result.get('ok'):
                    observation=host.state(policy['side'])
                    if observation['clock']['active_side']!=policy['side'] and observation['clock']['active_side'] in ('blue','red'):
                        try:
                            ai_result=host.commands.auto_turn(observation['clock']['active_side'],policy['mode'],intent=policy.get('intent'),cfg=self.session(),usage=self.v2_usage(),max_actions=4)
                            result={**result,'ai_turn':ai_result}
                        except Exception as exc:
                            result={**result,'ai_turn':{'error':str(exc)[:500]}}
                if data.get('kind')=='end_side' and result.get('ok'):
                    try:
                        auto_event=host.maybe_event(policy['side'])
                        if auto_event:result={**result,'auto_event':auto_event}
                    except Exception as exc:
                        result={**result,'auto_event_error':str(exc)[:300]}
                return self.respond(result)
            if path=='/api/v2/scenario/validate':
                return self.respond(host.validate_scenario_payload(data.get('scenario') if set(data)=={'scenario'} else data))
            if path=='/api/v2/event':
                return self.respond(host.store.add_event(data,policy['side']))
            if path=='/api/v2/event/propose':
                if set(data)-{'prompt'}:raise ContractError('event propose: unknown field')
                return self.respond(host.propose_event(policy['side'],data.get('prompt','')))
            if path=='/api/v2/advice':
                if policy['mode'] not in ('advisor','manual'):
                    raise APIError('mode_forbidden','参谋建议只在参谋辅助模式可用',403)
                return self.respond(host.commands.advisor(policy['side'],data.get('intent') or policy.get('intent',{}),cfg=self.session(),usage=self.v2_usage()))
            if path=='/api/v2/ai-turn':
                observation=host.state(policy['side'])
                side=data.get('side') or observation['clock']['active_side']
                if policy['mode'] in ('manual','advisor') and side==policy['side']:
                    raise APIError('mode_forbidden','玩家本方行动不能由 AI 代替',403)
                return self.respond(host.commands.auto_turn(side,policy['mode'],intent=policy.get('intent'),cfg=self.session(),usage=self.v2_usage(),max_actions=4))
            if path=='/api/v2/route-view':return self.respond(host.route_view(actor,data))
            if path=='/api/v2/scenario':
                if set(data)!={'expected_revision','payload'}:raise ContractError('Import: expected_revision and payload required')
                return self.respond(host.install_scenario(data['expected_revision'],data['payload']))
            if path=='/api/v2/save':
                if set(data)!={'expected_revision','payload'}:raise ContractError('Import: expected_revision and payload required')
                return self.respond(host.install_save(data['expected_revision'],data['payload']))
            raise APIError('not_found','接口不存在',404)
        except Exception as exc:return self.v2_error(exc)

    def map_asset(self, path):
        try:
            parts=unquote(path[len('/map-assets/'):]).split('/',2)
            if len(parts)!=3:raise ValueError('资源路径无效')
            map_id,version,name=parts
            root,manifest,_=MAPS.package(map_id,version)
            if name not in manifest['files']:raise ValueError('资源未登记')
            target=safe_asset(root,name)
            raw=target.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=manifest['files'][name]:
                raise ValueError('地图资源校验失败')
            mime={'.json':'application/json; charset=utf-8','.geojson':'application/geo+json',
                  '.png':'image/png','.jpg':'image/jpeg','.webp':'image/webp',
                  '.pbf':'application/x-protobuf','.woff2':'font/woff2','.wasm':'application/wasm'}.get(target.suffix,'application/octet-stream')
            self.send_response(200);self.send_header('Content-Type',mime)
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Cache-Control','no-cache')
            self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        except (ValueError,OSError):return self.respond({'error':'地图资源不存在或校验失败'},404)

    def allowed(self):
        host=self.headers.get('Host','').split(':')[0]
        if host not in ('localhost','127.0.0.1'):return False
        origin=self.headers.get('Origin')
        return not origin or origin in ('http://'+self.headers.get('Host',''),)

    def respond_bytes(self,raw,content_type,download=None):
        self.send_response(200);self.send_header('Content-Type',content_type);self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if getattr(self,'new_cookie',None):self.send_header('Set-Cookie','fulda_session='+self.new_cookie+'; HttpOnly; SameSite=Strict; Path=/')
        if download:self.send_header('Content-Disposition','attachment; filename="'+download+'"')
        self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)

    def respond(self,data,status=200,download=None):
        raw=json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if getattr(self,'new_cookie',None):
            self.send_header('Set-Cookie','fulda_session='+self.new_cookie+'; HttpOnly; SameSite=Strict; Path=/')
        if download:self.send_header('Content-Disposition','attachment; filename="'+download+'"')
        self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)

    def observation(self,w,query):
        side=query.get('side',[w['settings']['side']])[0]
        if side not in e.SIDES:raise ValueError('观察阵营错误')
        if w['settings']['mode']!='spectator':side=w['settings']['side']
        omniscient=query.get('view',[''])[0]=='all' and w['settings']['mode']=='spectator'
        if 'frame' in query:
            obs=e.replay_view(w,int(query['frame'][0]),side,omniscient)
        else:obs=e.view(w,side,omniscient)
        obs['view_side']=side
        obs['history_length']=len(w['history'])
        return obs

    def do_GET(self):
        if not self.allowed():return self.respond({'error':'仅允许本机同源访问'},403)
        self.new_cookie=None
        p=urlsplit(self.path);q=parse_qs(p.query)
        if p.path.startswith('/api/'):
            with LOCK:
                cfg=self.session();self.request_cfg=cfg
                try:
                    if p.path=='/api/state':
                        obj=self.observation(WORLD,q);obj['api']=ai.public_config(cfg);obj['storage']={'database':str(DB_PATH),'data_dir':str(DB_PATH.parent),'v2_database':str(DB_PATH.parent/'campaign-v2.sqlite3')};return self.respond(obj)
                    if p.path=='/api/history':
                        side=q.get('side',[WORLD['settings']['side']])[0]
                        if side not in e.SIDES:raise ValueError('观察阵营错误')
                        if WORLD['settings']['mode']!='spectator':side=WORLD['settings']['side']
                        omniscient=q.get('view',[''])[0]=='all' and WORLD['settings']['mode']=='spectator'
                        return self.respond(history_summary(WORLD,side,omniscient))
                    if p.path=='/api/export':
                        if q.get('kind',['scenario'])[0]=='save':return self.respond({'format':'fulda-save','version':1,'world':WORLD},download='fulda-save.json')
                        return self.respond(WORLD['scenario'],download='fulda-scenario.json')
                    if p.path=='/api/default':return self.respond(default_scenario())
                    if p.path.startswith('/api/v2/'):return self.v2_get(p.path,q)
                    return self.respond({'error':'接口不存在'},404)
                except (ValueError,KeyError,TypeError,IndexError) as ex:return self.respond({'error':str(ex)},400)
        if p.path.startswith('/map-assets/'):return self.map_asset(p.path)
        name={'/':'index.html'}.get(p.path,p.path.lstrip('/'))
        path=(ROOT/'static'/name).resolve()
        if ROOT/'static' not in path.parents or not path.is_file():return self.respond({'error':'文件不存在'},404)
        raw=path.read_bytes()
        mime={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.svg':'image/svg+xml','.woff2':'font/woff2','.woff':'font/woff','.png':'image/png','.webp':'image/webp','.json':'application/json; charset=utf-8'}.get(path.suffix,'application/octet-stream')
        self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(raw)))
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers();self.wfile.write(raw)

    def do_POST(self):
        global WORLD
        self.new_cookie=None
        if not self.allowed():return self.respond({'error':'仅允许本机同源访问'},403)
        if not self.headers.get('Content-Type','').startswith('application/json'):
            return self.respond({'error':'请求需要 application/json'},415)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=110_000_000:raise ValueError('请求为空或超过 110 MB')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict):raise ValueError('需要 JSON 对象')
        except (ValueError,TypeError):return self.respond({'error':'请求 JSON 无效或过大'},400)
        # Local single-player campaign. A nonblocking gate avoids double advances and queues.
        if not LOCK.acquire(blocking=False):return self.respond({'error':'正在结算，请等待完成后再操作'},409)
        try:
            cfg=self.session();self.request_cfg=cfg;path=urlsplit(self.path).path
            if path.startswith('/api/v2/'):return self.v2_post(path,data)
            w=copy.deepcopy(WORLD)
            result={}
            if path=='/api/config':
                cfg.update(ai.validate_config(data,cfg));return self.respond({'api':ai.public_config(cfg)})
            elif path=='/api/validate':
                scenario=data.get('scenario')
                errors=diagnose_scenario(scenario)
                if errors:
                    return self.respond({'error':{'code':'scenario_invalid','message':errors[0]['message'],'errors':errors}},400)
                normalised=e.validate_scenario(scenario)
                return self.respond({'ok':True,'scenario':normalised,'stats':{
                    'nodes':len(normalised['nodes']),'roads':len(normalised['roads']),
                    'units':len(normalised['units']),'objectives':len(normalised['objectives']),
                    'events':len(normalised.get('event_library',[])),
                    'blue_units':sum(1 for u in normalised['units'] if u['side']=='blue'),
                    'red_units':sum(1 for u in normalised['units'] if u['side']=='red'),
                }})
            elif path=='/api/test':
                result=ai.call(w,cfg,'连接测试',{'request':'连接测试，不执行游戏行动'},'{"ok":true}')
            elif path=='/api/new':
                w=e.new_game(data.get('scenario',default_scenario()),data.get('settings',{}))
            elif path=='/api/import':
                payload=data.get('payload',{})
                if not isinstance(payload,dict):raise ValueError('导入文件需要 JSON 对象')
                if payload.get('format')=='fulda-scenario':
                    w=e.new_game(payload,w['settings'])
                elif payload.get('format')=='fulda-save' and payload.get('version')==1:
                    candidate=payload.get('world',{})
                    validate_save(candidate)
                    w=copy.deepcopy(candidate)
                else:raise ValueError('请选择本应用导出的 JSON 剧本或存档')
            elif path=='/api/settings':
                changes={k:v for k,v in data.items() if k in ('mode','side','difficulty','event_rate','autonomy','intent','intent_target')}
                settings={**w['settings'],**changes};e.validate_settings(settings)
                if settings.get('intent_target') and settings['intent_target'] not in {n['id'] for n in w['scenario']['nodes']}:raise ValueError('意图目标不存在')
                settings['plan_needed']=True
                w['last_advice']=[]
                w['settings']=settings
                e.log(w,'system','指挥设置已更新','新设置用于后续命令与回合。')
            elif path=='/api/orders':
                if w['settings']['mode'] not in ('manual','advisor'):raise ValueError('当前模式由 AI 调动友军；请切换直接指挥或参谋辅助')
                result={'accepted':e.issue(w,w['settings']['side'],data.get('orders',[]))}
                applied={o['unit_id'] for o in data['orders']}
                w['last_advice']=[o for o in w['last_advice'] if o['unit_id'] not in applied]
            elif path=='/api/advance':
                perform_turn(w,cfg)
            elif path=='/api/advice':
                if w['settings']['mode']!='advisor':raise ValueError('请切换到参谋辅助模式')
                orders,summary=plan(w,cfg,w['settings']['side'],data.get('question',''),data.get('target',''),True)
                w['last_advice']=orders
                e.log(w,'advice','参谋建议（待批准）',summary,w['settings']['side'],details={'orders':orders})
                result={'summary':summary,'orders':orders}
            elif path=='/api/event':
                result={'event':e.queue_event(w,data)}
            elif path=='/api/generate-event':
                if ai.available(cfg):
                    obs=e.view(w,w['settings']['side'])
                    obj=ai.call(w,cfg,'战场事件导演',{'situation':ai.briefing(obs),'request':e.text(data.get('prompt','生成符合当前局面的事件'),1000)},'{"kind":"weather|road|comms|supply|friction","title":"事件名","description":"事件描述","side":"blue|red","duration":2,"severity":0.3,"visibility":"public|side"}')
                    result={'event':e.queue_event(w,obj,True)}
                else:
                    lib=w['scenario']['event_library']
                    if not lib:raise ValueError('离线事件库为空，请手动添加事件或配置模型')
                    tpl=copy.deepcopy(lib[w['sequence']%len(lib)])
                    result={'event':e.queue_event(w,{**tpl,'side':w['settings']['side']})}
            elif path=='/api/adjudicate':
                if not ai.available(cfg):raise ValueError('特殊情况的 AI 裁决需要先配置模型；基础损失始终由规则计算')
                side=w['settings']['side']
                obj=ai.call(w,cfg,'特殊情况裁判',{'situation':ai.briefing(e.view(w,side)),'case':e.text(data.get('case',''),1500)},'{"modifier":0.0,"reason":"简短裁决依据；仅允许-0.1到0.1的下一回合本方损失系数修正"}')
                e.add_adjudication(w,side,obj.get('modifier',0),obj.get('reason','未发现需修正情况'))
            else:return self.respond({'error':'接口不存在'},404)
            persist(w);WORLD=w
            return self.respond({'ok':True,**result,'usage':w['usage']})
        except ai.AIError as ex:
            # Failed calls still count toward the budget, including failed connection tests.
            WORLD['usage']=w['usage'];persist(WORLD)
            return self.respond({'error':str(ex)},502)
        except (ValueError,KeyError,TypeError,IndexError,OverflowError,AttributeError) as ex:
            WORLD['usage']=w['usage'];persist(WORLD)
            return self.respond({'error':str(ex) if isinstance(ex,ValueError) else '字段缺失或数据类型无效'},400)
        except Exception:
            return self.respond({'error':'本机服务发生内部错误，当前回合未提交'},500)
        finally:LOCK.release()


def validate_save(w):
    """Import only our data model; no pickle, executable scripts, or settings credentials."""
    if not isinstance(w,dict):raise ValueError('存档结构无效')
    s=e.validate_scenario(w['scenario']);e.validate_settings(w['settings'])
    json.dumps(w,allow_nan=False)
    validate_runtime(w,s)
    known={u['id']:u for u in s['units']};nodes={n['id'] for n in s['nodes']}
    if len(w['units'])!=len(known) or {u['id'] for u in w['units']}!=set(known):raise ValueError('存档单位名单与剧本不符')
    for u in w['units']:
        if u['side']!=known[u['id']]['side'] or u['kind']!=known[u['id']]['kind']:raise ValueError('存档阵营或类型错误')
        e.number(u['lon'],-180,180,'经度');e.number(u['lat'],-85,85,'纬度')
        if not isinstance(u['route'],list) or any(n not in nodes for n in u['route']):raise ValueError('存档路径无效')
        cursor=u['node']
        for n in u['route']:
            if n not in {v[0] for v in e.graph(s)[cursor]}:raise ValueError('存档路径不相邻')
            cursor=n
    e.number(w['turn'],0,s['duration_turns'],'回合');e.number(w['step'],0,3000,'时间步')
    if w['status'] not in ('active','finished'):raise ValueError('存档状态无效')
    for field in ('sequence','logs','events','event_queue','event_last','contacts','known_control','reports','scores','usage','ai_records','last_advice','adjudications','history','depots','control'):
        if field not in w:raise ValueError('存档缺少字段：'+field)
    if not isinstance(w['history'],list) or not 1<=len(w['history'])<=241:raise ValueError('回放历史长度无效')
    if len(w['history'])!=w['turn']+1:raise ValueError('回放历史与回合数不符')
    for index,frame in enumerate(w['history']):
        if not isinstance(frame,dict) or frame.get('turn')!=index:raise ValueError('回放回合顺序错误')
        validate_runtime(frame,s)
        if 'log_end' in frame:
            if not isinstance(frame['log_end'],int):raise ValueError('回放日志索引需要整数')
            e.number(frame['log_end'],0,len(w['logs']),'回放日志索引')
        elif not isinstance(frame.get('logs'),list):raise ValueError('回放日志无效')
    if not isinstance(w['logs'],list) or len(w['logs'])>50000:raise ValueError('日志长度无效')
    if any(k in json.dumps(w).lower() for k in ('"api_key"','"authorization"')):raise ValueError('存档不得包含 API 凭据')
    e.assert_invariants(w)


def validate_runtime(w,s):
    """Check the mutable state as well as every historical frame before committing imports."""
    e.validate_settings(w['settings'])
    originals={u['id']:u for u in s['units']};nodes={n['id']:n for n in s['nodes']}
    if not isinstance(w.get('units'),list) or len(w['units'])!=len(originals):raise ValueError('存档单位数量错误')
    if {u['id'] for u in w['units']}!=set(originals):raise ValueError('存档单位名单错误')
    for u in w['units']:
        original=originals[u['id']]
        if u['side']!=original['side'] or u['kind']!=original['kind'] or u['initial_strength']!=original['strength']:raise ValueError('存档单位身份或初始战力错误')
        if u['node'] not in nodes:raise ValueError('存档节点不存在')
        for field in ('strength','ammo','fuel','organization','fatigue','initial_strength','losses'):e.number(u[field],0,100,field)
        if abs(u['initial_strength']-u['strength']-u['losses'])>1e-6:raise ValueError('战力账目不守恒')
        e.text(u['name'],100);e.text(u['formation'],100);e.text(u['commander']['name'],100)
        for k in ('competence','initiative','caution'):e.number(u['commander'][k],0,1,'指挥官能力')
        for k in ('radio_until','last_report_step'):e.number(u[k],0,10000,k)
        e.number(u['lon'],-180,180,'经度');e.number(u['lat'],-85,85,'纬度')
        e.number(u['edge_progress'],0,1000,'路段进度')
        if not isinstance(u['route'],list) or len(u['route'])>150:raise ValueError('存档路径过长')
        cursor=u['node']
        for nxt in u['route']:
            if nxt not in {n[0] for n in e.graph(s)[cursor]}:raise ValueError('存档路径不相邻')
            cursor=nxt
        if u['route']:
            nxt,km,quality=next(edge for edge in e.graph(s)[u['node']] if edge[0]==u['route'][0])
            if u['edge_progress']>km/quality:raise ValueError('存档路段进度越界')
        for order in (u['pending'],u['order']):
            if order is None:continue
            if not isinstance(order,dict) or order.get('unit_id')!=u['id'] or order.get('target') not in nodes or order.get('posture') not in e.POSTURES:raise ValueError('存档命令无效')
            e.text(order['reason'],500)
            for k in ('issued','deliver'):e.number(order[k],0,10000,'命令时间')
    for k in ('turn','step','sequence'):e.number(w[k],0,100000,k)
    if w['step']!=w['turn']*(s['turn_minutes']//10):raise ValueError('模拟时间与回合不一致')
    if w.get('status') not in ('active','finished'):raise ValueError('战役状态无效')
    if set(w['control'])!=set(nodes) or any(v not in (*e.SIDES,'neutral') for v in w['control'].values()):raise ValueError('控制区数据错误')
    for side in e.SIDES:
        e.number(w['scores'][side],0,1_000_000,'积分')
        controls=w['known_control'][side]
        if set(controls)!=set(nodes) or any(v not in (*e.SIDES,'neutral') for v in controls.values()):raise ValueError('情报控制区错误')
        contacts=w['contacts'][side]
        if not isinstance(contacts,dict) or len(contacts)>80:raise ValueError('接触记录错误')
        for uid,c in contacts.items():
            if uid not in originals or originals[uid]['side']==side or c['id']!=uid:raise ValueError('接触所属阵营错误')
            e.number(c['lon'],-180,180,'接触经度');e.number(c['lat'],-85,85,'接触纬度')
            e.number(c['last_turn'],0,s['duration_turns'],'接触时间')
    if not isinstance(w['reports'],dict) or set(w['reports'])!=set(originals):raise ValueError('本方回报名单错误')
    for uid,report in w['reports'].items():
        if report['id']!=uid or report['side']!=originals[uid]['side'] or report['kind']!=originals[uid]['kind']:raise ValueError('本方回报身份错误')
        for field in ('strength','ammo','fuel','organization','fatigue'):e.number(report[field],0,100,'回报'+field)
        if report['node'] not in nodes:raise ValueError('回报位置错误')
        e.number(report['lon'],-180,180,'回报经度');e.number(report['lat'],-85,85,'回报纬度')
        if not isinstance(report['route'],list) or any(n not in nodes for n in report['route']):raise ValueError('回报路径错误')
    if not isinstance(w['event_last'],dict):raise ValueError('事件冷却记录错误')
    for value in w['event_last'].values():e.number(value,0,s['duration_turns'],'事件冷却时间')
    for k in ('calls','input_tokens','output_tokens','failures'):e.number(w['usage'][k],0,1_000_000_000,'调用统计')
    if not isinstance(w['depots'],list) or len(w['depots'])!=len(s['depots']):raise ValueError('补给站数据错误')
    for d in w['depots']:
        if not any(d['node']==i['node'] and d['side']==i['side'] for i in s['depots']):raise ValueError('补给站身份错误')
        for k in ('ammo','fuel'):e.number(d[k],0,1_000_000,'补给库存')
    for events in (w['events'],w['event_queue']):
        if not isinstance(events,list) or len(events)>200:raise ValueError('事件数量过多')
        for ev in events:
            if ev['kind'] not in e.EVENT_KINDS or ev['side'] not in e.SIDES or ev['visibility'] not in (*e.SIDES,'public'):raise ValueError('存档事件错误')
            e.number(ev['duration'],1,12,'事件时长');e.number(ev['severity'],0,.6,'事件强度')
            e.text(ev['title'],100);e.text(ev['description'],1000)
            for k in ('start','end'):
                if k in ev:e.number(ev[k],0,10000,'事件时间')
    for a in w['adjudications']:
        if a['side'] not in e.SIDES:raise ValueError('裁决阵营错误')
        e.number(a['modifier'],-.1,.1,'裁决修正');e.text(a['reason'],500)
    if not isinstance(w.get('last_advice'),list) or len(w['last_advice'])>80:raise ValueError('参谋记录错误')
    for l in w.get('logs',[]):
        if l['visibility'] not in (*e.SIDES,'public') or not isinstance(l['details'],dict):raise ValueError('日志可见性或依据错误')
        e.text(l['title'],100);e.text(l['body'],4000)
        for k in ('id','turn','step','release'):e.number(l[k],0,100000,k)


def main():
    global WORLD,DB_PATH,V2_SCENARIO_PATH
    parser=argparse.ArgumentParser(description='富尔达指挥所 · 本地网页兵棋')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--data-dir',type=Path,default=ROOT/'.runtime')
    parser.add_argument('--scenario',type=Path,help='v2 剧本包目录（含 scenario.json）或 scenario.json；用于演示/作者测试')
    parser.add_argument('--open',action='store_true',help='启动后在默认浏览器打开页面')
    args=parser.parse_args()
    if args.scenario:
        candidate=args.scenario
        if candidate.is_dir():candidate=candidate/'scenario.json'
        if not candidate.exists():
            print('剧本路径不存在：'+str(candidate),flush=True);return
        V2_SCENARIO_PATH=candidate.resolve()
    DB_PATH=args.data_dir/'campaign.sqlite3';WORLD=load_world()
    try:server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    except OSError as ex:
        print('无法启动本地服务：'+str(ex)+'。若端口被占用，可尝试 --port 8766。',flush=True)
        return
    print('富尔达指挥所已启动：http://127.0.0.1:'+str(args.port),flush=True)
    print('仅本机访问；Ctrl+C 停止。存档自动保存在 '+str(DB_PATH),flush=True)
    if V2_SCENARIO_PATH:print('v2 剧本：'+str(V2_SCENARIO_PATH),flush=True)
    if args.open:threading.Timer(.5,lambda:webbrowser.open('http://127.0.0.1:'+str(args.port))).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()


if __name__=='__main__':main()
