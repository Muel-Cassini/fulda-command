"""Small, dependency-free topology fixture at real UTM coordinates.

It is synthetic, deliberately not a historic Fulda map. Tests cover a bridge,
an unbridged crossing, a grade-separated crossing and a broken road.
"""
import hashlib
import json
from pathlib import Path

from .coordinates import to_wgs84


def make_synthetic(root):
    root=Path(root)
    def write(name,value):
        path=root/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value,sort_keys=True,separators=(',',':'))+'\n')
    xmin,ymin,size=548000,5600000,500
    info={'map_id':'m1-topology-test','map_version':'0.1.0'}
    cells=[]; details={}; river_cells=[]
    for j in range(3):
        for i in range(3):
            x,y=xmin+i*size,ymin+j*size; key=f'c-{x}-{y}'
            center=[x+250,y+250]
            neighbors=[]
            if i != 1:
                for dj in (-1,1):
                    if 0 <= j+dj < 3:
                        neighbors.append(f'c-{x}-{ymin+(j+dj)*size}')
            else:
                river_cells.append(key)
            cells.append(dict(id=key,center_m=center,center_wgs84=list(to_wgs84(*center)),
                              terrain='plain',elevation_m=250,neighbors=neighbors))
            details[key]={'major_river_cell':i==1,'slope_deg':0,'historical_status':'synthetic'}
    nodes={}; edges=[]
    def node(key,x,y):
        nodes[key]={'position_m':[xmin+x,ymin+y]}
        return key
    def edge(key,a,b,cell,allowed=True,direction='both',bridge=False):
        import math
        edges.append(dict(id=key,source_way_id=key,from_node=a,to_node=b,cell_id=cell,
                          length_m=math.dist(nodes[a]['position_m'],nodes[b]['position_m']),
                          passable=allowed,direction=direction,bridge=bridge,layer='1' if bridge else '0',
                          blocked_reasons=[] if allowed else ['unverified_water_crossing']))
    # Three ports for one bridge, each segment owned by one cell.
    for key,x in [('b0',250),('b1',500),('b2',1000),('b3',1250)]:
        node(key,x,250)
    for i in range(3):
        edge('bridge-'+str(i),'b'+str(i),'b'+str(i+1),f'c-{xmin+i*size}-{ymin}',bridge=True)
    node('u0',600,750);node('u1',900,750)
    edge('unbridged','u0','u1',f'c-{xmin+size}-{ymin+size}',False)
    # Two roads intersect geometrically at (750,1250), but share no node.
    node('over-a',600,1250);node('over-b',900,1250)
    node('under-a',750,1100);node('under-b',750,1400)
    edge('overpass','over-a','over-b',f'c-{xmin+size}-{ymin+2*size}',bridge=True)
    edge('underpass','under-a','under-b',f'c-{xmin+size}-{ymin+2*size}')
    node('dead-a',50,600);node('dead-b',200,600)
    node('dead-c',210,600);node('dead-d',400,600)
    edge('break-west','dead-a','dead-b',f'c-{xmin}-{ymin+size}')
    edge('break-east','dead-c','dead-d',f'c-{xmin}-{ymin+size}',direction='forward')
    write('rules/grid.json',{'cells':cells})
    write('rules/grid-index.json',dict(version=1,**info,extent_m=[xmin,ymin,xmin+1500,ymin+1500],
                                     cell_size_m=size,terrain_details=details,river_cells=river_cells))
    write('rules/topology.json',dict(version=1,**info,nodes=nodes,edges=edges))
    write('sources.json',{'synthetic':True,'purpose':'bridge/no bridge/overpass/break topology tests; not real geographic evidence'})
    corners=[to_wgs84(x,y) for x in (xmin-1,xmin+1501) for y in (ymin-1,ymin+1501)]
    bounds=[min(p[0] for p in corners),min(p[1] for p in corners),max(p[0] for p in corners),max(p[1] for p in corners)]
    files={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and p.name!='manifest.json'}
    manifest=dict(format='fulda-map',version=1,**info,synthetic=True,bounds=bounds,geographic_crs='EPSG:4326',
                  rules_crs='EPSG:32632',vertical_datum='Synthetic 250m; no measured vertical datum',
                  cell_size_m=size,coordinate_derivation='Synthetic UTM32N grid and standard WGS84 inverse; no real terrain',
                  terrain_codes=['plain'],grid_path='rules/grid.json',files=files)
    write('manifest.json',manifest)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    make_synthetic(parser.parse_args().output)
