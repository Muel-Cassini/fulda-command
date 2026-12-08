"""Auditable 1989 annotations and explicit road closures, applied at build time.

No inferred geometry edits. Unknown targets fail the build rather than being
silently ignored. Closures affect the graph before render export, so rules
and display cannot accidentally use different historical road states.
"""
import copy
import math

CLASSES={'confirmed_source','reasonable_estimate','fictional_setting'}


def apply_history(topology,document):
    result=copy.deepcopy(topology)
    known={e['id'] for e in result['edges']} | {e['source_way_id'] for e in result['edges']}
    seen=set()
    for entry in document['entries']:
        if entry['id'] in seen or entry['classification'] not in CLASSES:
            raise ValueError('Duplicate or invalid historical entry')
        seen.add(entry['id'])
        if not all(entry.get(k) for k in ('object_ids','source','confidence','uncertainty')):
            raise ValueError('Historical evidence/uncertainty fields required')
        if entry['operation'] in ('annotate','rule_policy','exclude_features'):
            continue
        if entry['operation'] not in ('close_roads','review_corridor'):
            raise ValueError('Unsupported historical geometry operation')
        targets=set(entry['object_ids'])
        if not targets <= known:
            raise ValueError('Unknown historical road target')
        for edge in result['edges']:
            if edge['id'] in targets or edge['source_way_id'] in targets:
                if entry['operation']=='review_corridor':
                    if any(r.startswith('historical_closure:') for r in edge['blocked_reasons']):
                        continue
                    edge['blocked_reasons']=[r for r in edge['blocked_reasons'] if r!='historical_map_support_insufficient']
                    edge['passable']=not edge['blocked_reasons']
                    edge['historical_status']=entry['classification']
                    edge['historical_review_id']=entry['id']
                    edge['historical_visible']=True
                    edge['historical_period_status']='estimated_present'
                    continue
                edge['passable']=False
                edge['blocked_reasons']=sorted(set(edge['blocked_reasons']+['historical_closure:'+entry['id']]))
                edge['historical_status']=entry['classification']
                edge['historical_visible']=False
                edge['historical_period_status']='confirmed_absent' if entry['classification']=='confirmed_source' else 'estimated_absent'
                edge['historical_review_id']=entry['id']
    return result


def apply_crossing_reviews(topology,document):
    """Attach local observations without granting bridge load or passability."""
    result=copy.deepcopy(topology)
    known={e['source_way_id'] for e in result['edges']}
    for record in document['records']:
        if not set(record['source_way_ids'])<=known:
            raise ValueError('Historical crossing review references unknown road')
        hits=0
        for edge in result['edges']:
            if edge['source_way_id'] not in record['source_way_ids'] or not edge['crossings']:
                continue
            a=result['nodes'][edge['from_node']]['position_m'];b=result['nodes'][edge['to_node']]['position_m']
            if math.dist([(a[0]+b[0])/2,(a[1]+b[1])/2],record['position_m'])>200:
                continue
            if record['target_year_status']=='confirmed_absent' and edge['passable']:
                raise ValueError('Later crossing is still traversable')
            edge['historical_crossing_review_id']=record['id']
            edge['historical_crossing_observation']=record['observation']
            hits+=1
        if not hits:
            raise ValueError('Historical crossing review has no local crossing segment')
    return result
