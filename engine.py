"""Seeded operational game rules. Pure standard library; never imports an LLM."""
import copy
import datetime as dt
import heapq
import json
import math
import random

SIDES = ('blue', 'red')
MODES = ('manual', 'advisor', 'intent', 'spectator')
POSTURES = ('move', 'attack', 'defend', 'recon', 'resupply', 'hold')
KINDS = ('armor', 'mech', 'infantry', 'recon')
TERRAINS = ('town', 'urban', 'hills', 'forest', 'plain')
EVENT_KINDS = ('weather', 'comms', 'road', 'supply', 'friction')
DIFFICULTIES = {'training': 0.65, 'standard': 0.85, 'hard': 1.0}
SIDE_NAMES = {'blue': '北约', 'red': '华约'}


def number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(label + '超出允许范围')
    return value


def text(value, limit=1000):
    if not isinstance(value, str):
        raise ValueError('文字字段必须是字符串')
    return value[:limit]


def validate_scenario(data):
    """Validate references and numerical budgets before creating any game state."""
    if not isinstance(data, dict) or data.get('format') != 'fulda-scenario' or data.get('version') != 1:
        raise ValueError('需要 version=1 的 fulda-scenario JSON 剧本')
    s = copy.deepcopy(data)
    if len(json.dumps(s)) > 2_000_000:
        raise ValueError('剧本不能超过 2 MB')
    for name in ('title', 'description', 'provenance'):
        s[name] = text(s.get(name, ''), 3000)
    dt.datetime.fromisoformat(s['start_time'])
    s['duration_turns'] = int(number(s.get('duration_turns', 48), 1, 240, '回合数'))
    s['turn_minutes'] = int(number(s.get('turn_minutes', 60), 10, 120, '回合分钟数'))
    if s['turn_minutes']%10:
        raise ValueError('回合分钟数必须是 10 的倍数')
    if not isinstance(s.get('nodes'), list) or not 2 <= len(s['nodes']) <= 150:
        raise ValueError('节点数量必须为 2–150')
    ids = set()
    for n in s['nodes']:
        nid = text(n['id'], 64)
        if not nid or nid in ids:
            raise ValueError('节点 ID 为空或重复')
        ids.add(nid)
        n['id'] = nid
        n['name'] = text(n['name'], 80)
        number(n['lon'], -180, 180, '经度')
        number(n['lat'], -85, 85, '纬度')
        if n['terrain'] not in TERRAINS or n.get('control') not in (*SIDES, 'neutral'):
            raise ValueError('地形或控制方无效')
    bounds = s.get('bounds')
    if not isinstance(bounds, list) or len(bounds) != 4:
        raise ValueError('bounds 需要四个经纬度数值')
    for i,v in enumerate(bounds):
        number(v, -180 if i%2==0 else -85, 180 if i%2==0 else 85, '地图边界')
    if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise ValueError('地图边界顺序错误')
    for n in s['nodes']:
        if not bounds[0] <= n['lon'] <= bounds[2] or not bounds[1] <= n['lat'] <= bounds[3]:
            raise ValueError('节点必须位于地图边界内')
    if not isinstance(s.get('roads'), list) or not 1 <= len(s['roads']) <= 600:
        raise ValueError('路网数量必须为 1–600')
    for r in s['roads']:
        if r['a'] not in ids or r['b'] not in ids or r['a'] == r['b']:
            raise ValueError('路网引用无效节点')
        r['quality'] = number(r.get('quality', 1), 0.3, 1, '道路系数')
    if not isinstance(s.get('units'), list) or not 2 <= len(s['units']) <= 80:
        raise ValueError('单位数量必须为 2–80')
    unit_ids = set()
    for u in s['units']:
        u['id'] = text(u['id'], 64)
        if not u['id'] or u['id'] in unit_ids or u['node'] not in ids or u['side'] not in SIDES or u['kind'] not in KINDS:
            raise ValueError('单位 ID、节点、阵营或类型错误')
        unit_ids.add(u['id'])
        u['name'] = text(u['name'], 100)
        u['formation'] = text(u.get('formation', '独立编组'), 100)
        for field, default in [('strength',100),('ammo',80),('fuel',80),('organization',90),('fatigue',0)]:
            u[field] = number(u.get(field,default), 0, 100, field)
        c = u.get('commander', {})
        u['commander'] = {'name': text(c.get('name','值班指挥官'),80)}
        for field in ('competence', 'initiative', 'caution'):
            u['commander'][field] = number(c.get(field,0.65),0,1,field)
        u['autonomy'] = bool(u.get('autonomy',True))
    if set(u['side'] for u in s['units']) != set(SIDES):
        raise ValueError('剧本必须包含双方单位')
    if not isinstance(s.get('objectives'),list) or not 1 <= len(s['objectives']) <= 20:
        raise ValueError('目标数量必须为 1–20')
    for o in s['objectives']:
        if o['node'] not in ids:
            raise ValueError('目标节点不存在')
        number(o['points'],1,20,'目标分值')
    if not isinstance(s.get('depots'),list) or not 2 <= len(s['depots']) <= 20:
        raise ValueError('双方需要补给站')
    for d in s['depots']:
        if d['node'] not in ids or d['side'] not in SIDES:
            raise ValueError('补给站引用错误')
        for k in ('ammo','fuel'):
            number(d[k],0,100000,'补给库存')
    if set(d['side'] for d in s['depots']) != set(SIDES):
        raise ValueError('双方需要补给站')
    rules = s.setdefault('rules',{})
    for k,default,lo,hi in [('movement_kph',18,1,45),('combat_range_km',5.5,0.5,12),('detection_km',16,3,35),('supply_range_km',65,10,150)]:
        rules[k] = number(rules.get(k,default),lo,hi,k)
    lib = s.setdefault('event_library', [])
    if not isinstance(lib,list) or len(lib)>50:
        raise ValueError('事件库最多 50 项')
    eids=set()
    for e in lib:
        e['id']=text(e['id'],64)
        if not e['id'] or e['id'] in eids or e['kind'] not in EVENT_KINDS:
            raise ValueError('事件 ID 或类型无效')
        eids.add(e['id'])
        for k,default,lo,hi in [('duration',2,1,12),('severity',0.3,0,0.6),('probability',0.1,0,1),('earliest_turn',1,0,240),('cooldown',4,1,100)]:
            e[k] = number(e.get(k,default),lo,hi,k)
        e['title']=text(e.get('title','战场事件'),100)
        e['description']=text(e.get('description',''),500)
        if e.get('visibility','public') not in ('public','side'):
            raise ValueError('事件可见性无效')
    s['goals'] = {side: text(s.get('goals',{}).get(side,'控制关键目标并保存部队'),1000) for side in SIDES}
    return s


def distance(a, b):
    lat = math.radians((a['lat']+b['lat'])/2)
    return math.hypot((a['lon']-b['lon'])*111.32*math.cos(lat),(a['lat']-b['lat'])*111.32)


def graph(s):
    nodes={n['id']:n for n in s['nodes']}
    g={nid:[] for nid in nodes}
    for r in s['roads']:
        km=max(0.3,distance(nodes[r['a']],nodes[r['b']]))
        g[r['a']].append((r['b'],km,r['quality']))
        g[r['b']].append((r['a'],km,r['quality']))
    return g


def route(s, start, target, blocked=()):
    g=graph(s)
    q=[(0,start,[])]
    seen=set()
    while q:
        cost,node,path=heapq.heappop(q)
        if node in seen:
            continue
        seen.add(node)
        if node==target:
            return path,cost
        for nxt,km,quality in g.get(node,[]):
            if nxt not in seen and nxt not in blocked:
                heapq.heappush(q,(cost+km/quality,nxt,path+[nxt]))
    return [],float('inf')


def log(w, kind, title, body, side='public', unit=None, details=None, delay=0):
    w['sequence']+=1
    item=dict(id=w['sequence'],turn=w['turn'],step=w['step'],release=w['step']+delay,kind=kind,title=title,body=body,visibility=side,unit=unit,details=details or {})
    w['logs'].append(item)
    return item


def new_game(scenario, settings=None):
    s=validate_scenario(scenario)
    cfg=dict(mode='manual',side='blue',difficulty='standard',event_rate=0.7,seed=1989,autonomy=True,intent='保持关键目标，维持补给，保留预备队。',intent_target='')
    cfg.update(settings or {})
    validate_settings(cfg)
    if cfg.get('intent_target') not in {n['id'] for n in s['nodes']}:cfg['intent_target']=''
    w=dict(scenario=s,settings=cfg,turn=0,step=0,sequence=0,units=copy.deepcopy(s['units']),control={n['id']:n['control'] for n in s['nodes']},depots=copy.deepcopy(s['depots']),logs=[],events=[],event_queue=[],event_last={},contacts={side:{} for side in SIDES},known_control={side:{n['id']:n['control'] for n in s['nodes']} for side in SIDES},reports={},scores={'blue':0,'red':0},status='active',usage={'calls':0,'input_tokens':0,'output_tokens':0,'failures':0},ai_records=[],last_advice=[],adjudications=[],history=[])
    for u in w['units']:
        n=node_of(w,u['node'])
        u.update(lon=n['lon'],lat=n['lat'],order=None,pending=None,route=[],edge_progress=0,radio_until=0,initial_strength=u['strength'],losses=0,last_report_step=0)
    log(w,'system','战役开始',s['description'])
    log(w,'system','剧本资料说明',s['provenance'])
    refresh_knowledge(w,random.Random(cfg['seed']))
    snapshot(w)
    return w


def validate_settings(cfg):
    if cfg.get('mode') not in MODES or cfg.get('side') not in SIDES or cfg.get('difficulty') not in DIFFICULTIES:
        raise ValueError('指挥模式、玩家阵营或难度无效')
    number(cfg.get('event_rate',0.7),0,2,'事件强度')
    number(cfg.get('seed',1989),0,2**31-1,'随机种子')
    cfg['seed']=int(cfg['seed'])
    cfg['intent']=text(cfg.get('intent',''),1500)
    cfg['intent_target']=text(cfg.get('intent_target',''),64)


def node_of(w,nid):
    return next(n for n in w['scenario']['nodes'] if n['id']==nid)


def unit_of(w,uid):
    return next((u for u in w['units'] if u['id']==uid),None)


def alive(u):
    return u['strength']>0


def connected(w,u):
    return u['radio_until']<=w['step']


def refresh_knowledge(w,rng):
    for side in SIDES:
        friends=[u for u in w['units'] if u['side']==side and alive(u)]
        for u in w['units']:
            if u['side']==side and connected(w,u):
                previous=w['reports'].get(u['id'])
                if previous and previous['strength']>0 and not alive(u):
                    u['pending']=None
                    log(w,'execution','部队停止作战回报',u['name']+' 已失去作战能力；未执行命令终止',side,u['id'])
                u['last_report_step']=w['step']
                w['reports'][u['id']]=copy.deepcopy(u)
        for enemy in w['units']:
            if enemy['side']==side:
                continue
            visible=any(connected(w,u) and distance(u,enemy)<=w['scenario']['rules']['detection_km']*(1.25 if u['kind']=='recon' else 1) for u in friends)
            if visible:
                w['contacts'][side][enemy['id']]=dict(id=enemy['id'],name=('敌方装甲集群' if enemy['kind']=='armor' else '敌方地面部队'),side=enemy['side'],kind=enemy['kind'],lon=round(enemy['lon']+rng.uniform(-.008,.008),4),lat=round(enemy['lat']+rng.uniform(-.006,.006),4),node=enemy['node'],last_step=w['step'],last_turn=w['turn'],status='活动迹象' if alive(enemy) else '失去活动迹象')
        for n in w['scenario']['nodes']:
            if any(connected(w,u) and distance(u,n)<8 for u in friends):
                w['known_control'][side][n['id']]=w['control'][n['id']]
        w['contacts'][side]={k:v for k,v in w['contacts'][side].items() if w['turn']-v['last_turn']<=3}


def view(w,side=None,omniscient=False):
    side=side or w['settings']['side']
    omniscient=bool(omniscient and w['settings']['mode']=='spectator')
    friendly=[]
    for u in w['units']:
        if omniscient or u['side']==side:
            shown=copy.deepcopy(u if omniscient else w['reports'].get(u['id'],u))
            # Pending command is known to the issuing HQ, even before a field report arrives.
            shown['pending']=copy.deepcopy(u['pending'])
            shown['communication']='畅通' if connected(w,u) else '失联 / 等待回报'
            friendly.append(shown)
    items=[copy.deepcopy(l) for l in w['logs'] if omniscient or (l['visibility'] in ('public',side) and l['release']<=w['step'])]
    return dict(turn=w['turn'],step=w['step'],time=(dt.datetime.fromisoformat(w['scenario']['start_time'])+dt.timedelta(minutes=w['step']*10)).isoformat(),status=w['status'],settings=copy.deepcopy(w['settings']),scenario={k:copy.deepcopy(w['scenario'][k]) for k in ('title','subtitle','description','provenance','start_time','turn_minutes','duration_turns','bounds','nodes','roads','objectives','goals','rules') if k in w['scenario']},units=friendly,contacts=[] if omniscient else list(copy.deepcopy(w['contacts'][side]).values()),control=copy.deepcopy(w['control'] if omniscient else w['known_control'][side]),depots=[copy.deepcopy(d) for d in w['depots'] if omniscient or d['side']==side],logs=items[-250:],events=[copy.deepcopy(e) for e in w['events'] if omniscient or e['visibility'] in ('public',side)],queued_events=sum(1 for e in w['event_queue'] if omniscient or e['visibility'] in ('public',side)),scores=copy.deepcopy(w['scores']),usage=copy.deepcopy(w['usage']),advice=copy.deepcopy(w['last_advice']),adjudications=[copy.deepcopy(a) for a in w['adjudications'] if omniscient or a['side'] in ('public',side)],omniscient=omniscient)


def issue(w,side,orders,source='player'):
    if w['status']!='active':
        raise ValueError('战役已结束，请新建或载入战役')
    if not isinstance(orders,list) or not 1<=len(orders)<=80:
        raise ValueError('每次需要 1–80 条命令')
    if not all(isinstance(o,dict) for o in orders):raise ValueError('每条命令必须是对象')
    result=[]
    # Check entire batch first; malformed batches never leave partial orders behind.
    for o in orders:
        u=unit_of(w,o.get('unit_id'))
        unknown_loss=bool(u and not alive(u) and not connected(w,u) and w['reports'].get(u['id'],{}).get('strength',0)>0)
        if not u or u['side']!=side or (not alive(u) and not unknown_loss):
            raise ValueError('只能指挥本方仍在作战的单位')
        target=o.get('target',u['node'])
        if o.get('posture')=='hold':target=u['route'][0] if u['route'] and u['edge_progress'] else u['node']
        if target not in {n['id'] for n in w['scenario']['nodes']} or o.get('posture') not in POSTURES:
            raise ValueError('目的地或任务类型无效')
        path,cost=route(w['scenario'],u['node'],target)
        if not math.isfinite(cost):
            raise ValueError('目的地与当前路网不连通')
        result.append((u,dict(unit_id=u['id'],target=target,posture=o['posture'],reason=text(o.get('reason','按命令执行'),500),source=source,issued=w['step'],autonomy=bool(o.get('autonomy',w['settings'].get('autonomy',True))))))
    for u,o in result:
        delay=1+int((1-u['commander']['competence'])*6)
        o['base_delay']=delay
        o['comms_delayed']=not connected(w,u)
        if not connected(w,u):
            delay=max(delay,u['radio_until']-w['step']+1)
        o['deliver']=w['step']+delay
        if u['pending']:
            log(w,'order','未送达命令已替换',u['name']+' 的先前待传命令已由新命令替换',side,u['id'],{'previous_target':u['pending']['target'],'new_target':o['target']})
        u['pending']=o
        log(w,'order','命令已发出',u['name']+' → '+node_of(w,o['target'])['name'],side,u['id'],dict(order=o,expected_delay_minutes=delay*10))
    return len(result)


def heuristic_orders(w,side,intent='',target=''):
    obs=view(w,side)
    enemies=obs['contacts']
    objectives=w['scenario']['objectives']
    orders=[]
    for u in obs['units']:
        if not alive(u) or (u['pending'] and not (intent and w['settings'].get('plan_needed'))):
            continue
        if u['order'] and u['route'] and w['turn']%3 and not intent:
            continue
        threshold=14+u['commander']['caution']*15
        if u['ammo']<threshold or u['fuel']<20 or u['organization']<25 or '整补' in intent or '补给优先' in intent:
            ds=[(route(w['scenario'],u['node'],d['node'])[1],d['node']) for d in obs['depots']]
            dest=min(ds)[1]
            posture='resupply';reason='根据本方回报，优先恢复补给与组织'
        elif target:
            dest=target
            posture='defend' if any(k in intent for k in ('防守','守住','迟滞','保持')) or (obs['control'].get(target)==side and not any(k in intent for k in ('进攻','推进','夺取'))) else 'attack'
            if '侦察' in intent: posture='recon'
            reason='根据已收到的战役意图向指定地域执行任务'
        else:
            defensive=any(k in intent for k in ('防守','守住','迟滞','保持')) or (side=='blue' and not any(k in intent for k in ('进攻','推进','夺取')))
            targets=[o for o in objectives if (obs['control'].get(o['node'])==side if defensive else obs['control'].get(o['node'])!=side)]
            if side=='blue' and not targets:
                targets=objectives[:4]
            if not targets: targets=objectives
            # Harder opponents coordinate by objective value and reported threat, not hidden truth.
            ranked=sorted(targets,key=lambda o:route(w['scenario'],u['node'],o['node'])[1]/(o['points'] if w['settings']['difficulty']=='hard' else 1))
            dest=ranked[(int(u['id'][-1])%2 if w['settings']['difficulty']=='training' and len(ranked)>1 else 0)]['node']
            posture='attack' if obs['control'].get(dest)!=side else 'defend'
            if u['kind']=='recon': posture='recon'
            reason='依据本方可知态势与公开目标组织行动'
            if enemies and u['strength']<25+u['commander']['caution']*20:
                dest=min(obs['depots'],key=lambda d:route(w['scenario'],u['node'],d['node'])[1])['node']
                posture='resupply';reason='本方战力回报偏低，转入恢复任务'
        orders.append(dict(unit_id=u['id'],target=dest,posture=posture,reason=reason))
    return orders


def queue_event(w,data,generated=False):
    kind=data.get('kind','friction')
    side=data.get('side',w['settings']['side'])
    if kind not in EVENT_KINDS or side not in SIDES:
        raise ValueError('事件类型或阵营无效')
    duration=int(number(data.get('duration',2),1,12,'事件持续回合'))
    severity=number(data.get('severity',0.3),0,0.6,'事件强度')
    title=text(data.get('title','临时战场事件'),100)
    body=text(data.get('description',''),1000)
    visibility=data.get('visibility','public')
    if visibility=='side':visibility=side
    if visibility not in (*SIDES,'public'):
        raise ValueError('事件可见范围无效')
    e=dict(id='event-'+str(w['sequence']+1)+'-'+str(w['step']),kind=kind,title=title,description=body,side=side,duration=duration,severity=severity,visibility=visibility,origin='AI生成' if generated else '导演注入',queued=w['step'])
    # Weather and road changes are shared physical facts, with public announcements in v1.
    if kind in ('weather','road'):e['visibility']='public'
    w['event_queue'].append(e)
    log(w,'event','事件已排入时间线',title+'；下一结算节点生效',e['visibility'])
    return e


def start_events(w,rng):
    rate=w['settings']['event_rate']
    for tpl in w['scenario']['event_library']:
        if w['turn']<tpl.get('earliest_turn',1) or w['turn']-w['event_last'].get(tpl['id'],-999)<tpl.get('cooldown',4):
            continue
        if rng.random()<tpl['probability']*rate:
            e=copy.deepcopy(tpl)
            e['side']=rng.choice(SIDES)
            queue_event(w,e)
            w['event_queue'][-1]['origin']='剧本事件库'
            w['event_last'][tpl['id']]=w['turn']
            break
    for e in w['event_queue']:
        e['start']=w['step']
        e['end']=w['step']+e['duration']*max(1,w['scenario']['turn_minutes']//10)
        if e['kind']=='supply':
            d=next(d for d in w['depots'] if d['side']==e['side'])
            amount=round(120+300*e['severity'])
            d['ammo']+=amount;d['fuel']+=amount
            e['effect']='本方一座补给站增加弹药、燃油库存各 '+str(amount)
        elif e['kind']=='comms':
            for u in w['units']:
                if u['side']==e['side'] and alive(u):u['radio_until']=max(u['radio_until'],e['end'])
            e['effect']='该方命令与回报延迟；沿用已经收到的命令'
        else:
            e['effect']={'weather':'全战区行军速度下降','road':'全战区路网通行速度下降','friction':'该方组织恢复效率下降'}[e['kind']]
        w['events'].append(e)
        log(w,'event',e['title'],e['description']+' '+e['effect'],e['visibility'],details={'origin':e['origin'],'duration':e['duration'],'severity':e['severity']})
    w['event_queue']=[]


def event_factor(w,kinds,side=None):
    return math.prod(1-e['severity'] for e in w['events'] if e['kind'] in kinds and e['end']>w['step'] and (side is None or e['side']==side))


def supply(w,u,minutes):
    enemy_nodes={v['node'] for v in w['units'] if v['side']!=u['side'] and alive(v) and not v['route']}
    choices=[]
    for d in w['depots']:
        if d['side']==u['side'] and w['control'].get(d['node'])==u['side']:
            _,cost=route(w['scenario'],d['node'],u['node'],enemy_nodes)
            if cost<=w['scenario']['rules']['supply_range_km']:choices.append((cost,d))
    u['supply_connected']=bool(choices)
    if choices:
        _,d=min(choices,key=lambda t:t[0])
        boost=2.5 if u.get('order') and u['order']['posture']=='resupply' else 1
        for k in ('ammo','fuel'):
            take=min(100-u[k],d[k],minutes/60*7*boost)
            u[k]+=take;d[k]-=take
    if not u['route']:
        recovery=minutes/60*5*event_factor(w,('friction',),u['side'])
        u['organization']=min(100,u['organization']+recovery)
        u['fatigue']=max(0,u['fatigue']-minutes/60*6)


def deliver_and_move(w,u,rng):
    if u['pending'] and u['pending']['deliver']<=w['step'] and connected(w,u):
        o=u['pending'];u['pending']=None
        # A command received mid-edge is routed after finishing that physical edge.
        anchor=u['route'][0] if u['route'] and u['edge_progress']>0 else u['node']
        newpath,_=route(w['scenario'],anchor,o['target'])
        u['route']=([anchor]+newpath) if anchor!=u['node'] else newpath
        u['order']=o
        delay=(w['step']-o['issued'])*10
        log(w,'execution','命令已接收',u['name']+'：'+o['reason'],u['side'],u['id'],{'target':o['target'],'posture':o['posture'],'delay_minutes':delay,'commander':u['commander'],'source':o['source']},delay=0 if connected(w,u) else 6)
        if delay>10:
            log(w,'deviation','执行延迟',u['name']+' 的命令送达延迟 '+str(delay)+' 分钟',u['side'],u['id'],{'original':'收到后立即执行','actual':'延迟 '+str(delay)+' 分钟','reason':'通信不可用' if o.get('comms_delayed') or delay>o.get('base_delay',1)*10 else '指挥组织与传令耗时','authority':'未改变任务目标','impact':'开始执行时间推迟'},delay=0 if connected(w,u) else 6)
    o=u.get('order')
    autonomous=(w['settings']['mode'] in ('intent','spectator') or u['side']!=w['settings']['side']) and w['settings'].get('autonomy',True) and u['autonomy']
    # Field initiative uses this unit's own resources and local contacts only.
    if o and autonomous and o.get('autonomy',True) and o['posture'] not in ('resupply','hold') and min(u['ammo'],u['fuel'],u['organization'])<14:
        if rng.random()<u['commander']['initiative']*u['commander']['competence']:
            ds=[d for d in w['depots'] if d['side']==u['side']]
            dest=min(ds,key=lambda d:route(w['scenario'],u['node'],d['node'])[1])['node']
            anchor=u['route'][0] if u['route'] and u['edge_progress'] else u['node']
            path,_=route(w['scenario'],anchor,dest)
            u['route']=([anchor]+path) if anchor!=u['node'] else path
            original=o['target'];u['order']={**o,'target':dest,'posture':'resupply'}
            log(w,'deviation','指挥官自主调整',u['name']+' 暂停原任务，转入授权整补',u['side'],u['id'],{'original':node_of(w,original)['name'],'actual':node_of(w,dest)['name'],'reason':'本部队弹药、燃油或组织度低于 14；按常设保全命令行动','authority':'有限自主权：允许恢复补给，未获准更改战役目标','impact':'原任务推迟；恢复后需重新下达任务','commander':u['commander']},delay=max(0,u['radio_until']-w['step']))
    if not u['route'] or not o or (o['posture'] in ('hold','defend') and o['target']==u['node']):
        return
    if u['fuel']<1:
        if w['step']%6==0:log(w,'deviation','行军中止',u['name']+' 燃油不足，等待补给',u['side'],u['id'],{'reason':'燃油不足','actual':'原地等待','authority':'物理约束'})
        return
    factor=event_factor(w,('weather','road'))
    speed=w['scenario']['rules']['movement_kph']*{'armor':1,'mech':.9,'infantry':.55,'recon':1.2}[u['kind']]
    speed*=max(.35,1-u['fatigue']/150)*factor
    if u['order']['posture']=='recon':speed*=.8
    budget=min(speed/6,u['fuel']/.8)
    if factor<.9 and w['step']%6==0:
        log(w,'deviation','行军速度下降',u['name']+' 受天气或通行条件影响',u['side'],u['id'],{'reason':'已生效的天气 / 道路事件','actual':'速度系数 '+str(round(factor,2)),'impact':'到达时间延后','authority':'任务保持'})
    nodes={n['id']:n for n in w['scenario']['nodes']}
    while budget>0 and u['route']:
        a=nodes[u['node']];b=nodes[u['route'][0]]
        quality=next(q for n,_,q in graph(w['scenario'])[u['node']] if n==b['id'])
        length=max(.3,distance(a,b))/quality
        move=min(budget,length-u['edge_progress'])
        u['edge_progress']+=move;budget-=move;u['fuel']=max(0,u['fuel']-move*.8)
        u['fatigue']=min(100,u['fatigue']+move*.25)
        ratio=min(1,u['edge_progress']/length)
        u['lon']=a['lon']+(b['lon']-a['lon'])*ratio;u['lat']=a['lat']+(b['lat']-a['lat'])*ratio
        if ratio>=.999999:
            u['node']=u['route'].pop(0);u['edge_progress']=0
            if not any(alive(e) and e['side']!=u['side'] and distance(u,e)<2.5 for e in w['units']):
                w['control'][u['node']]=u['side']
            if not u['route']:
                log(w,'execution','抵达任务地域',u['name']+' 抵达 '+b['name'],u['side'],u['id'],{'posture':u['order']['posture']},delay=max(0,u['radio_until']-w['step']))


def combat(w,rng):
    engaged=set()
    for a in w['units']:
        if not alive(a) or a['id'] in engaged or a['ammo']<1:continue
        targets=[b for b in w['units'] if alive(b) and b['side']!=a['side'] and b['id'] not in engaged and distance(a,b)<=w['scenario']['rules']['combat_range_km']]
        if not targets:continue
        b=min(targets,key=lambda v:distance(a,v));engaged.update((a['id'],b['id']))
        values=[]
        for u in (a,b):
            terrain=node_of(w,u['node'])['terrain']
            stance=u['order']['posture'] if u['order'] else 'defend'
            p=max(1,u['strength'])*(.3+u['organization']/140)*(1-u['fatigue']/200)*(.2+u['ammo']/125)
            p*=dict(armor=1.3,mech=1.15,infantry=.9,recon=.65)[u['kind']]
            p*=1.2 if stance in ('defend','hold') and terrain in ('urban','hills','forest') else 1
            values.append(p)
        # AI can only adjust a named, validated friction factor, bounded to +/- 10%.
        modifiers={side:1 for side in SIDES}
        for adj in w['adjudications']:
            if adj['turn']==w['turn']:modifiers[adj['side']]=1+adj['modifier']
        base_losses=[max(.25,2.2*values[1]/max(values[0],1)*rng.uniform(.7,1.3)),max(.25,2.2*values[0]/max(values[1],1)*rng.uniform(.7,1.3))]
        losses=[min(u['strength'],base*modifiers[u['side']]) for u,base in zip((a,b),base_losses)]
        for u,loss,base_loss in zip((a,b),losses,base_losses):
            before=u['strength'];u['strength']=max(0,before-loss);u['losses']+=loss
            u['ammo']=max(0,u['ammo']-2.2);u['organization']=max(0,u['organization']-loss*.7);u['fatigue']=min(100,u['fatigue']+1)
            if u['strength']<.5:u['losses']+=u['strength'];u['strength']=0;u['route']=[];u['pending']=None
            # Derive the cumulative ledger from conserved endpoints, avoiding floating-point drift.
            u['losses']=u['initial_strength']-u['strength']
            if w['step']%3==0 or not alive(u):
                log(w,'combat','交战回报',u['name']+' 与敌接触；本方战力损失 '+str(round(before-u['strength'],1))+' 点',u['side'],u['id'],{'base_model':'兵力 × 组织 × 弹药 × 疲劳 × 类型 / 地形态势；固定种子扰动','before':round(before,2),'base_loss':round(min(before,base_loss),2),'final_loss':round(before-u['strength'],2),'after':round(u['strength'],2),'ai_modifier':round(modifiers[u['side']]-1,3)},delay=max(0,u['radio_until']-w['step']))


def update_control(w):
    for n in w['scenario']['nodes']:
        occupants=[u for u in w['units'] if alive(u) and distance(u,n)<1.5]
        sides={u['side'] for u in occupants}
        if len(sides)==1:
            side=next(iter(sides))
            if w['control'][n['id']]!=side:
                w['control'][n['id']]=side
                delay=min(max(0,u['radio_until']-w['step']) for u in occupants)
                log(w,'execution','地域控制更新',n['name']+' 已由本方控制',side,details={'node':n['id']},delay=delay)


def add_adjudication(w,side,modifier,reason):
    if side not in SIDES:raise ValueError('裁决阵营错误')
    number(modifier,-.1,.1,'AI 裁决修正')
    item=dict(turn=w['turn']+1,side=side,modifier=modifier,reason=text(reason,500),scope='仅下一回合本方损失系数；不修改命中、库存或位置')
    w['adjudications'].append(item)
    log(w,'adjudication','混合裁决记录',item['reason'],side,details=item)


def advance(w):
    if w['status']!='active':raise ValueError('战役已结束')
    rng=random.Random(w['settings']['seed']*100003+w['turn']+1)
    w['turn']+=1
    start_events(w,rng)
    for _ in range(max(1,w['scenario']['turn_minutes']//10)):
        w['step']+=1
        w['events']=[e for e in w['events'] if e['end']>w['step']]
        for u in w['units']:
            if alive(u):
                deliver_and_move(w,u,rng)
                supply(w,u,10)
        combat(w,rng)
        update_control(w)
        refresh_knowledge(w,rng)
    for side in SIDES:
        w['scores'][side]+=sum(o['points'] for o in w['scenario']['objectives'] if w['control'][o['node']]==side)
    if w['turn']>=w['scenario']['duration_turns'] or any(not any(alive(u) and u['side']==side for u in w['units']) for side in SIDES):
        w['status']='finished'
        winner=max(w['scores'],key=w['scores'].get)
        outcome='双方积分相同' if w['scores']['blue']==w['scores']['red'] else SIDE_NAMES[winner]+'积分领先'
        log(w,'system','战役结束',outcome+'；积分基于关键目标的累计控制。')
    log(w,'summary','第 '+str(w['turn'])+' 回合结算完成','移动、补给、战斗与情报更新已入账。')
    snapshot(w)
    return w


def snapshot(w):
    frame={k:copy.deepcopy(v) for k,v in w.items() if k not in ('history','scenario','ai_records','logs')}
    frame['log_end']=len(w['logs'])
    w['history'].append(frame)


def replay_view(w,index,side=None,omniscient=False):
    if not 0<=index<len(w['history']):raise ValueError('回放位置不存在')
    frame=copy.deepcopy(w['history'][index]);frame['scenario']=w['scenario']
    if 'log_end' in frame:frame['logs']=copy.deepcopy(w['logs'][:frame.pop('log_end')])
    # Present control permissions follow current mode; past knowledge remains historical.
    frame['settings']['mode']=w['settings']['mode']
    return view(frame,side,omniscient)


def assert_invariants(w):
    for u in w['units']:
        for k in ('strength','ammo','fuel','organization','fatigue'):number(u[k],0,100,k)
        if abs(u['initial_strength']-u['strength']-u['losses'])>1e-6:
            raise ValueError('战力账目不守恒')
        if u['node'] not in {n['id'] for n in w['scenario']['nodes']}:raise ValueError('单位节点错误')
    for d in w['depots']:
        for k in ('ammo','fuel'):number(d[k],0,1_000_000,'库存')
