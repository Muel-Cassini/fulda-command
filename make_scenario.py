"""Build the bundled, explicitly fictional 1989 example. No downloaded game assets."""
import json
from pathlib import Path

nodes = [
    ('alsfeld','阿尔斯费尔德',9.27,50.75,'town','blue'),
    ('lauterbach','劳特巴赫',9.39,50.64,'town','blue'),
    ('schlitz','施利茨',9.56,50.67,'forest','blue'),
    ('hersfeld','巴特黑尔斯费尔德',9.71,50.87,'town','blue'),
    ('burghaun','布尔格豪恩',9.72,50.70,'forest','blue'),
    ('hunfeld','许恩费尔德',9.77,50.67,'town','blue'),
    ('fulda','富尔达',9.68,50.55,'urban','blue'),
    ('rasdorf','拉斯多夫',9.90,50.72,'hills','blue'),
    ('tann','坦恩',10.02,50.64,'hills','blue'),
    ('hilders','希尔德斯',10.00,50.57,'forest','blue'),
    ('gersfeld','格斯费尔德',9.92,50.45,'hills','blue'),
    ('neuhof','诺伊霍夫',9.62,50.45,'town','blue'),
    ('geisa','盖萨',9.95,50.71,'town','red'),
    ('vacha','瓦恰',10.02,50.83,'town','red'),
    ('salzungen','巴特萨尔宗根',10.23,50.81,'town','red'),
    ('dermbach','德尔姆巴赫',10.12,50.71,'forest','red'),
    ('kalten','卡尔滕诺德海姆',10.16,50.63,'hills','red'),
    ('eisenach','艾森纳赫',10.32,50.98,'town','red'),
]
edges = [('alsfeld','lauterbach'),('alsfeld','hersfeld'),('lauterbach','schlitz'),('lauterbach','fulda'),('schlitz','burghaun'),('schlitz','fulda'),('hersfeld','burghaun'),('hersfeld','vacha'),('burghaun','hunfeld'),('burghaun','rasdorf'),('hunfeld','fulda'),('hunfeld','rasdorf'),('fulda','tann'),('fulda','hilders'),('fulda','neuhof'),('neuhof','gersfeld'),('gersfeld','hilders'),('hilders','tann'),('tann','geisa'),('tann','kalten'),('rasdorf','geisa'),('geisa','vacha'),('geisa','dermbach'),('vacha','salzungen'),('salzungen','dermbach'),('salzungen','eisenach'),('dermbach','kalten'),('kalten','hilders')]
units = []
blue = [('B01','第 11 骑兵侦察营','recon','rasdorf'),('B02','第 21 装甲营','armor','hunfeld'),('B03','第 22 装甲营','armor','fulda'),('B04','第 31 机械化营','mech','tann'),('B05','第 32 机械化营','mech','hilders'),('B06','第 41 步兵营','infantry','hersfeld'),('B07','第 12 骑兵侦察营','recon','gersfeld'),('B08','第 23 装甲营','armor','schlitz'),('B09','第 33 机械化营','mech','neuhof')]
red = [('R01','第 51 摩步营','mech','geisa'),('R02','第 61 坦克营','armor','dermbach'),('R03','第 62 坦克营','armor','salzungen'),('R04','第 52 摩步营','mech','kalten'),('R05','第 71 侦察营','recon','vacha'),('R06','第 53 摩步营','mech','salzungen'),('R07','第 63 坦克营','armor','eisenach'),('R08','第 54 摩步营','mech','dermbach'),('R09','第 72 侦察营','recon','kalten')]
for side, roster in [('blue',blue),('red',red)]:
    for i, (uid,name,kind,node) in enumerate(roster):
        units.append(dict(id=uid,name=name,side=side,kind=kind,node=node,formation=('北约第 1 战斗群' if side=='blue' else '华约第 5 突击群'),strength=100,ammo=80,fuel=85,organization=90,fatigue=5,
            commander=dict(name=(['霍夫曼','韦伯','米勒'] if side=='blue' else ['沃尔科夫','彼得罗夫','索科洛夫'])[i%3],competence=[0.85,0.65,0.75][i%3],initiative=[0.7,0.4,0.6][i%3],caution=[0.6,0.8,0.4][i%3]),autonomy=True))
scenario = dict(format='fulda-scenario',version=1,id='fulda-1989-demo',title='富尔达 · 1989',subtitle='冷战转热 / 架空战役',start_time='1989-06-20T05:00:00',duration_turns=48,turn_minutes=60,
    description='1989 年夏，紧张局势演变为中欧的常规武装冲突。双方围绕富尔达及周边通道展开争夺。你需要在有限情报、补给和通信条件下完成任务。',
    provenance='受 WARNO 架空 1989 年战役背景启发。营番号、部署、能力、路网、历史边界与数值均为自建游戏参数；坐标与地形为近似示意，尚未做历史或战斗效能校准。无 WARNO 资产或数据库。',
    sources=[dict(title='WARNO 官方背景（仅用于世界观参考）',url='https://eugensystems.com/games/warno/'),dict(title='本地剧本作者说明',url='',note='地名采用近似坐标；编制、部署、事件和规则为架空。')],
    bounds=[9.15,50.37,10.43,51.04],nodes=[dict(id=i,name=n,lon=x,lat=y,terrain=t,control=c) for i,n,x,y,t,c in nodes],
    roads=[dict(a=a,b=b,quality=0.85) for a,b in edges],units=units,
    objectives=[dict(node=n,points=p) for n,p in [('fulda',4),('hunfeld',2),('rasdorf',2),('tann',2),('hersfeld',2),('geisa',2)]],
    depots=[dict(node='alsfeld',side='blue',ammo=1600,fuel=1600),dict(node='neuhof',side='blue',ammo=900,fuel=900),dict(node='salzungen',side='red',ammo=1600,fuel=1600),dict(node='eisenach',side='red',ammo=900,fuel=900)],
    goals=dict(blue='保持富尔达及周边通道，维持部队组织与补给。',red='取得富尔达方向关键节点，在推进中保持补给连通。'),
    rules=dict(movement_kph=18,combat_range_km=5.5,detection_km=16,supply_range_km=65),
    event_library=[dict(id='rain',title='降雨锋面',kind='weather',description='持续降雨降低道路通行速度。',duration=3,severity=0.3,probability=0.18,earliest_turn=1,cooldown=5,visibility='public'),
        dict(id='radio',title='通信干扰',kind='comms',description='局部无线电干扰导致命令与回报延迟。',duration=2,severity=0.5,probability=0.15,earliest_turn=1,cooldown=4,visibility='side'),
        dict(id='traffic',title='道路拥堵',kind='road',description='运输车辆与军用车队争用通道，部分路段暂时降速。',duration=2,severity=0.4,probability=0.14,earliest_turn=2,cooldown=4,visibility='public'),
        dict(id='supply',title='补给车队抵达',kind='supply',description='后方车队抵达补给站，补充弹药与燃油库存。',duration=1,severity=0.5,probability=0.12,earliest_turn=3,cooldown=5,visibility='side')])

if __name__ == '__main__':
    Path(__file__).with_name('scenarios').joinpath('fulda-1989.json').write_text(json.dumps(scenario,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
