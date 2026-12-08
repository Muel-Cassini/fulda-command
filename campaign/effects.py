"""Bounded M6 event seam using M0's existing numeric effects dictionary.

Only delivered, active, global effects visible to the moving side apply. The
strongest simultaneous modifier wins; duplicate events cannot multiply costs.
"""
import copy
import math


def effective_profile(base,view,side):
    result=copy.deepcopy(base);phase=view['clock']['phase_index'];groups={'m3_weather_permille':[],'m3_communications_permille':[],'m3_road_permille':[]}
    scoped_road={}
    for e in view['events']:
        if e['visibility'] not in ('public',side) or e['release_revision']>view['revision'] or e['clock']['phase_index']>phase or e['expires_phase']<=phase:continue
        if e['scope']:
            if 'm3_road_permille' in e['effects']:
                for cid in e['scope']:
                    scoped_road[cid]=max(scoped_road.get(cid,0),max(500,min(2000,math.ceil(e['effects']['m3_road_permille']))))
            continue
        for key in groups:
            if key in e['effects']:groups[key].append(max(500,min(2000,math.ceil(e['effects'][key]))))
    weather=base['weather_by_phase'].get(str(phase),1000)
    result['weather_by_phase'][str(phase)]=max(100,min(10000,(weather*max(groups['m3_weather_permille'],default=1000)+999)//1000))
    comms=base['communications_permille']
    result['communications_permille']=max(100,min(10000,(comms*max(groups['m3_communications_permille'],default=1000)+999)//1000))
    result['road_permille']=max(100,min(10000,max(groups['m3_road_permille'],default=1000)))
    result['scoped_road_permille']=scoped_road
    return result
