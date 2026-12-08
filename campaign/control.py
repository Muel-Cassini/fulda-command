"""Authoritative control queries and separate knowledge-only planning constraints."""
from collections import deque


def active(unit):
    return unit['status'] != 'destroyed' and any(unit['equipment'].values())


def zones(space, units, enemy_side, settings):
    occupied={u['cell_id'] for u in units if u['side']==enemy_side and active(u)}
    zoc=set()
    for u in units:
        if u['side']!=enemy_side or not active(u): continue
        if u['status']!='ready' or u['organization']<settings['zoc_min_organization'] or u['fatigue']>settings['zoc_max_fatigue']:continue
        zoc.add(u['cell_id']);zoc.update(space.adjacent[u['cell_id']])
    return occupied,zoc


def known_zones(space, observation):
    occupied=set()
    # A delivered uncertain contact is a planning risk envelope, never a true unit.
    for contact in observation['contacts']:occupied.update(space.near_contact(contact))
    zoc=set(occupied)
    for cid in occupied:zoc.update(space.adjacent[cid])
    occupied.difference_update(u['cell_id'] for u in observation['units'])
    return occupied,zoc


def visible_cells(space, origin, radius=1):
    seen={origin};q=deque([(origin,0)])
    while q:
        cell,d=q.popleft()
        if d==radius:continue
        for other in space.adjacent[cell]:
            if other not in seen:seen.add(other);q.append((other,d+1))
    return seen


def known_front(space, observation):
    result=[];control=observation['control'];seen=set()
    for a in sorted(control):
        if control[a] not in ('blue','red'):continue
        for b in space.adjacent[a]:
            key=tuple(sorted((a,b)))
            if key in seen:continue
            seen.add(key)
            other=control.get(b,'unknown')
            if other!=control[a] and other!='neutral':
                result.append({'cells':[a,b],'uncertain':other=='unknown','basis':'reported-control'})
    return result
