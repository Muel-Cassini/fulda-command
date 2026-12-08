"""OpenAI-compatible HTTP adapter. Credentials are supplied from session memory."""
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from engine import text, number


class AIError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise AIError('API 接口发生重定向；请直接配置最终接口地址，以免转发凭据')


def validate_config(data, previous=None):
    old=previous or {}
    cfg={k:old.get(k,v) for k,v in dict(base_url='https://api.deepseek.com/v1',model='',api_key='',enabled=False,call_limit=120).items()}
    for k in ('base_url','model','api_key','enabled','call_limit'):
        if k in data:cfg[k]=data[k]
    cfg['base_url']=text(cfg['base_url'],500).strip().rstrip('/')
    p=urllib.parse.urlsplit(cfg['base_url'])
    if not p.hostname or p.username or p.password or p.query or p.fragment or p.scheme not in ('http','https'):
        raise ValueError('API 地址需要有效的 HTTP(S) URL，不能含凭据、查询参数或片段')
    if p.scheme=='http' and p.hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('远程 API 请使用 HTTPS；本机模型可使用 HTTP')
    cfg['model']=text(cfg['model'],150).strip()
    cfg['api_key']=text(cfg['api_key'],1000).strip()
    if '\n' in cfg['api_key'] or '\r' in cfg['api_key']:raise ValueError('Key 格式错误')
    cfg['enabled']=bool(cfg['enabled'])
    cfg['call_limit']=int(number(cfg['call_limit'],1,2000,'单局调用上限'))
    return cfg


def public_config(cfg):
    return {**{k:v for k,v in cfg.items() if k!='api_key'},'has_key':bool(cfg.get('api_key')),'ready':available(cfg)}


def available(cfg):
    p=urllib.parse.urlsplit(cfg['base_url'])
    return bool(cfg.get('enabled') and cfg.get('model') and (cfg.get('api_key') or p.hostname in ('localhost','127.0.0.1','::1')))


def parse_json(content):
    if not isinstance(content,str) or len(content)>40000:
        raise AIError('模型返回内容为空或过长')
    value=content.strip()
    if value.startswith('```'):
        value=re.sub(r'^```(?:json)?\s*','',value,flags=re.I)
        value=re.sub(r'\s*```$','',value)
    try:
        obj=json.loads(value)
        json.dumps(obj,allow_nan=False)
    except (ValueError,TypeError):
        raise AIError('模型未返回有效 JSON；本次保留已有命令并使用规则对手')
    if not isinstance(obj,dict):raise AIError('模型需要返回 JSON 对象')
    return obj


def call(w,cfg,role,context,schema):
    if not available(cfg):raise AIError('未启用模型，使用离线规则 AI')
    if w['usage']['calls']>=cfg['call_limit']:raise AIError('已达到单局调用上限，使用离线规则 AI')
    system=('你是一个架空兵棋游戏中的'+role+'。年代以剧本时间为准。仅根据提供的本方已知情报行动。'
        '返回JSON对象，不输出思维链。保留已在执行的有效任务，不能移动敌方单位或修改世界状态。'
        '原因应是简短、可核查的执行依据。不得把公开历史结局当成模拟中已经发生的事。输出格式：'+schema)
    raw=json.dumps({'context':context},ensure_ascii=False,separators=(',',':'))
    body={'model':cfg['model'],'messages':[{'role':'system','content':system},{'role':'user','content':raw}]}
    # New OpenAI models use max_completion_tokens; compatible gateways commonly use max_tokens.
    field='max_completion_tokens' if urllib.parse.urlsplit(cfg['base_url']).hostname=='api.openai.com' else 'max_tokens'
    body[field]=2200
    base=cfg['base_url']
    endpoint=base if base.endswith('/chat/completions') else base+'/chat/completions'
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if cfg['api_key']:headers['Authorization']='Bearer '+cfg['api_key']
    req=urllib.request.Request(endpoint,data=json.dumps(body).encode(),headers=headers,method='POST')
    w['usage']['calls']+=1
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=40) as response:
            payload=response.read(1_000_001)
        if len(payload)>1_000_000:raise AIError('模型返回数据过大')
        result=json.loads(payload)
        usage=result.get('usage',{})
        for dest,src in [('input_tokens','prompt_tokens'),('output_tokens','completion_tokens')]:
            v=usage.get(src,0)
            if isinstance(v,int) and 0<=v<10_000_000:w['usage'][dest]+=v
        content=result['choices'][0]['message']['content']
        obj=parse_json(content)
    except urllib.error.HTTPError as exc:
        w['usage']['failures']+=1
        # Provider error bodies can echo credentials. Never forward them to the UI or logs.
        raise AIError('API 返回 HTTP '+str(exc.code)+'，请检查模型名、Key、额度和接口地址')
    except AIError:
        w['usage']['failures']+=1
        raise
    except Exception:
        w['usage']['failures']+=1
        raise AIError('API 连接超时或响应格式不兼容，请检查网络与服务设置')
    w['ai_records'].append({'turn':w['turn'],'role':role,'context_hash':hashlib.sha256(raw.encode()).hexdigest()[:16],'model':cfg['model'],'result':obj})
    return obj


def briefing(obs):
    return dict(turn=obs['turn'],time=obs['time'],goals=obs['scenario']['goals'],settings=obs['settings'],units=obs['units'],contacts=obs['contacts'],nodes=[{k:n[k] for k in ('id','name','terrain')} for n in obs['scenario']['nodes']],roads=obs['scenario']['roads'],objectives=obs['scenario']['objectives'],known_control=obs['control'],depots=obs['depots'],events=obs['events'],recent_reports=obs['logs'][-8:])
