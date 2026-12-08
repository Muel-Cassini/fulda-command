"""One immutable spatial graph. Road ports are never joined merely by cell ID."""
import copy
import math
from pathlib import Path
from contracts import load_map, safe_asset
import json


def geometry_for_states(space,states):
    from tools.geo.coordinates import to_wgs84
    coordinates=[]
    for state in states:
        p=list(to_wgs84(*space.nodes[state[2:]]['position_m'])) if state.startswith('r:') else copy.deepcopy(space.cells[state[2:]]['center_wgs84'])
        if not coordinates or coordinates[-1]!=p:coordinates.append(p)
    return {'type':'LineString','coordinates':coordinates} if len(coordinates)>1 else {'type':'Point','coordinates':coordinates[0]}


class SpatialMap:
    def __init__(self, manifest, grid, topology=None, index=None):
        self.manifest = copy.deepcopy(manifest)
        self.cells = {c['id']: copy.deepcopy(c) for c in grid['cells']}
        self.size = manifest['cell_size_m']
        self.details = copy.deepcopy((index or {}).get('terrain_details', {}))
        self.river_cells = set((index or {}).get('river_cells', []))
        self.nodes = copy.deepcopy((topology or {}).get('nodes', {}))
        self.edges = copy.deepcopy((topology or {}).get('edges', []))
        self.node_cells, self.access, self.graph = {}, {}, {}
        h=self.size/2
        origins={(round(c['center_m'][0]-h,6),round(c['center_m'][1]-h,6)):c['id'] for c in self.cells.values()}
        xmin=min(x for x,y in origins);ymin=min(y for x,y in origins)
        owners_by_node={n:set() for n in self.nodes}
        ground_nodes=set()
        for edge in self.edges:
            for node in (edge['from_node'],edge['to_node']):owners_by_node[node].add(edge['cell_id'])
            if edge['passable'] and edge.get('historical_visible') is not False and not edge.get('bridge',False) and str(edge.get('layer','0'))=='0' and edge.get('tunnel','no') in ('no',False,None):
                ground_nodes.update((edge['from_node'],edge['to_node']))
        nodes_by_cell={cid:[] for cid in self.cells}
        for node, data in self.nodes.items():
            x, y = data['position_m']
            origin=(round(xmin+math.floor((x-xmin)/self.size)*self.size,6),round(ymin+math.floor((y-ymin)/self.size)*self.size,6))
            owners=[origins[origin]] if origin in origins else []
            if not owners:
                owners = sorted(owners_by_node[node])
            if not owners: raise ValueError('Unowned road node')
            self.node_cells[node] = sorted(owners)[0]
            nodes_by_cell[self.node_cells[node]].append(node)
        for edge in self.edges:
            if edge['cell_id'] not in self.cells: raise ValueError('Unknown edge cell')
            if not edge['passable'] or edge.get('historical_visible') is False: continue
            a, b = 'r:'+edge['from_node'], 'r:'+edge['to_node']
            step = {'kind': 'road', 'length_mm': round(edge['length_m']*1000),
                    'cell_id': edge['cell_id'], 'edge_id': edge['id']}
            if edge['direction'] != 'backward': self._edge(a,b,step)
            if edge['direction'] != 'forward': self._edge(b,a,step)
        for cell in self.cells.values():
            cid = cell['id']; origin = 'c:'+cid
            self.graph.setdefault(origin, [])
            if cid in self.river_cells: continue
            for other in cell['neighbors']:
                if other in self.river_cells: continue
                length = math.dist(cell['center_m'], self.cells[other]['center_m'])
                self._edge(origin,'c:'+other,dict(kind='offroad',length_mm=round(length*1000),cell_id=other))
            # Water cells deliberately have no cell-centre/road transfer edges.
            for node in nodes_by_cell[cid]:
                if node not in ground_nodes:continue
                data=self.nodes[node]
                length = math.dist(cell['center_m'],data['position_m'])
                step = dict(kind='access',length_mm=round(length*1000),cell_id=cid)
                self._edge(origin,'r:'+node,step);self._edge('r:'+node,origin,step)
        for transitions in self.graph.values():
            transitions.sort(key=lambda item:(item[0],item[1].get('edge_id','')))
        self.adjacent = {}
        for c in self.cells.values():
            self.adjacent[c['id']] = sorted(d['id'] for d in self.cells.values()
                if abs(math.dist(c['center_m'],d['center_m'])-self.size) < .05)
        self.road_cells = {edge['cell_id'] for edge in self.edges if edge.get('passable')}
        self._base_graph = None
        self.tactical_edges = {}

    def set_tactical_network(self, nodes, roads):
        """Layer scenario-authored tactical roads onto the M1 graph.

        A tactical node is pinned to its nearest real cell; each road adds a
        bidirectional, coefficient-weighted movement edge between those cells.
        Validation guarantees both endpoints exist and that node coordinates
        are inside the installed map. This is deliberately a scenario overlay:
        it never rewrites the verified M1 package itself.
        """
        if self._base_graph is None:
            self._base_graph = copy.deepcopy(self.graph)
        else:
            self.graph = copy.deepcopy(self._base_graph)
        self.tactical_edges = {}
        if not nodes:
            return
        node_cell = {}
        for node in nodes:
            node_cell[node['id']] = min(
                self.cells.values(),
                key=lambda cell: (cell['center_wgs84'][0] - node['lon']) ** 2 +
                                 (cell['center_wgs84'][1] - node['lat']) ** 2)['id']
        for road in roads:
            a, b = node_cell[road['a']], node_cell[road['b']]
            if a == b:
                continue
            coefficient = max(1, int(round(float(road['coefficient']) * 1000)))
            length = round(math.dist(self.cells[a]['center_m'], self.cells[b]['center_m']) * 1000)
            self.tactical_edges[road['id']] = {'a_cell': a, 'b_cell': b, 'permille': coefficient}
            for source, target in ((a, b), (b, a)):
                step = {'kind': 'tactical', 'length_mm': length, 'cell_id': target,
                        'edge_id': 'tactical-road-' + road['id'], 'tactical_permille': coefficient}
                self.graph.setdefault('c:' + source, []).append(('c:' + target, step))
        for transitions in self.graph.values():
            transitions.sort(key=lambda item: (item[0], item[1].get('edge_id', '')))

    @classmethod
    def from_package(cls, root):
        root=Path(root); manifest,grid=load_map(root)
        def read(name):
            if name not in manifest['files']: return None
            return json.loads(safe_asset(root,name).read_text())
        if manifest['rules_crs']=='EPSG:32632':
            # Reuse M1's sidecar, historical and topology validation as well.
            from tools.geo.service import MapGeoService
            MapGeoService(root)
        return cls(manifest,grid,read('rules/topology.json'),read('rules/grid-index.json'))

    def _edge(self,a,b,step):
        self.graph.setdefault(a,[]).append((b,copy.deepcopy(step)))
        self.graph.setdefault(b,[])

    def cell(self,state):
        return state[2:] if state.startswith('c:') else self.node_cells[state[2:]]

    def position(self, anchor, cell_id):
        if anchor is None: anchor={'kind':'offroad'}
        if anchor.get('kind')=='offroad':
            if set(anchor)!={'kind'}:raise ValueError('Unexpected offroad anchor fields')
            if cell_id not in self.cells or cell_id in self.river_cells:
                raise ValueError('Invalid offroad anchor (river cells require a road port)')
            return 'c:'+cell_id
        if set(anchor)!={'kind','node_id'} or anchor['kind']!='road' or anchor['node_id'] not in self.nodes:
            raise ValueError('Invalid road anchor')
        state='r:'+anchor['node_id']
        if self.cell(state)!=cell_id: raise ValueError('Road port/cell mismatch')
        return state

    def anchor(self,state):
        return {'kind':'road','node_id':state[2:]} if state.startswith('r:') else {'kind':'offroad'}

    def near_contact(self, contact):
        # Haversine uses only a delivered contact and public cell centres.
        lon,lat=map(math.radians,contact['position']);result=set()
        for cell in self.cells.values():
            x,y=map(math.radians,cell['center_wgs84'])
            a=math.sin((lat-y)/2)**2+math.cos(lat)*math.cos(y)*math.sin((lon-x)/2)**2
            if 2*6371008.8*math.asin(min(1,math.sqrt(a))) <= contact['uncertainty_m']+self.size*.71:
                result.add(cell['id'])
        return result
