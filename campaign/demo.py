"""Run both sides, phase recovery, reinforcement, a checkpoint and exact retry.

python3 -m campaign.demo --output /tmp/fulda-m3-demo
"""
import argparse
import json
from pathlib import Path
from .fixtures import demo_space,demo_scenario,geographic_scenario
from .space import SpatialMap
from .store import M3CampaignStore


def run(output,map_path=None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    path=output/'campaign-m3.sqlite3'
    if path.exists():raise ValueError('Use an empty output directory to preserve previous demo data')
    space=SpatialMap.from_package(map_path) if map_path else demo_space()
    scenario=geographic_scenario(space) if map_path else demo_scenario(space)
    store=M3CampaignStore(path,space,scenario);record=[]
    def act(side,kind,ids,target=None):
        world=store.read()['world'];a={'command_id':'demo-'+str(len(record)),'expected_revision':world['revision'],'kind':kind,'unit_ids':ids}
        if target:a['target']={'cell_id':target}
        actor={'side':side,'mode':'manual','role':'player'};preview=store.preview(actor,a);result=store.submit(actor,a)
        record.append({'actor':actor,'action':a,'preview':preview,'result':result});return actor,a
    if map_path:
        origin=scenario['units'][0]['cell_id'];destination=None
        for cid in space.cells[origin]['neighbors']:
            try:
                store.preview({'side':'blue','mode':'manual','role':'player'},{'command_id':'probe','expected_revision':0,'kind':'move','unit_ids':['blue-1'],'target':{'cell_id':cid}})
                destination=cid;break
            except ValueError:pass
        if destination is None:raise ValueError('No budgeted geographic demo move')
    else:destination='c-549500-5601000'
    act('blue','move',['blue-1'],destination)
    act('blue','hold',['blue-reserve'])
    act('blue','end_side',[])
    act('red','defend',['red-1'])
    act('red','hold',['red-reserve'])
    actor,action=act('red','end_side',[])
    before=store.read();retry=M3CampaignStore(path,space,scenario).submit(actor,action)
    assert retry['replayed'] and before==store.read()
    result={'date':'2026-12-03','synthetic':True,'actions':record,'final_clock':before['world']['clock'],
            'units':[{'id':u['id'],'cell_id':u['cell_id'],'ap':u['ap'],'fatigue':u['fatigue'],'organization':u['organization']} for u in before['world']['units']],
            'reinforcements':before['campaign']['reinforcements_arrived'],'retry_did_not_mutate':True}
    (output/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    (output/'save.json').write_text(json.dumps(before,ensure_ascii=False,indent=2)+'\n')
    (output/'observation-blue.json').write_text(json.dumps(store.observation('blue'),ensure_ascii=False,indent=2)+'\n')
    (output/'movement-views-blue.json').write_text(json.dumps(store.movement_views('blue'),ensure_ascii=False,indent=2)+'\n')
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--map',type=Path);args=parser.parse_args()
    r=run(args.output,args.map);print(json.dumps({'clock':r['final_clock'],'actions':len(r['actions']),'reinforcements':r['reinforcements'],'retry_did_not_mutate':True},ensure_ascii=False))
