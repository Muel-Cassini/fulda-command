"""Read-only M1 GeoService adapter; standard library and frozen M0 contracts.

Topology is an M1 sidecar proposal, not an edit to M0's shared Schema. Road
ports must stay distinct: sharing a cell never joins unrelated road nodes.
"""
import copy
import json
import math
from pathlib import Path

from contracts import ContractError, load_map, safe_asset
from .coordinates import to_utm32


class MapGeoService:
    def __init__(self, root):
        self.root = Path(root)
        self.manifest, grid = load_map(self.root)
        if self.manifest['rules_crs'] != 'EPSG:32632':
            raise ContractError('M1 service requires a real UTM32N map')
        self.cells = {cell['id']: cell for cell in grid['cells']}
        self.index = self._read('rules/grid-index.json')
        self.topology = self._read('rules/topology.json')
        self._by_cell = {key: [] for key in self.cells}
        self._validate()

    def _read(self, name):
        if name not in self.manifest['files']:
            raise ContractError('M1 sidecar missing from manifest: ' + name)
        return json.loads(safe_asset(self.root, name).read_text(encoding='utf-8'))

    def _validate(self):
        for sidecar in (self.index, self.topology):
            if sidecar.get('version') != 1 or any(sidecar.get(k) != self.manifest[k] for k in ('map_id','map_version')):
                raise ContractError('M1 sidecar version mismatch')
        size = self.manifest['cell_size_m']
        xmin, ymin, xmax, ymax = self.index['extent_m']
        if not xmin < xmax or not ymin < ymax or self.index['cell_size_m'] != size:
            raise ContractError('Invalid M1 grid extent/resolution')
        if len(self.cells) != round((xmax-xmin)/size)*round((ymax-ymin)/size):
            raise ContractError('Incomplete M1 regular grid')
        for cell in self.cells.values():
            x, y = cell['center_m']
            if not xmin <= x < xmax or not ymin <= y < ymax:
                raise ContractError('M1 cell outside metric extent')
            if self._id_at(x, y) != cell['id']:
                raise ContractError('M1 cell identity/coordinate mismatch')
            px, py = to_utm32(*cell['center_wgs84'])
            if math.hypot(px-x, py-y) > .1:
                raise ContractError('M1 coordinate derivation mismatch')
            if any(cell['id'] not in self.cells[n]['neighbors'] for n in cell['neighbors']):
                raise ContractError('Asymmetric offroad neighbors')
        nodes = self.topology['nodes']
        seen = set()
        for edge in self.topology['edges']:
            if edge['id'] in seen or edge['from_node'] not in nodes or edge['to_node'] not in nodes:
                raise ContractError('Invalid or duplicate road edge')
            seen.add(edge['id'])
            if edge['cell_id'] not in self.cells or not math.isfinite(edge['length_m']) or edge['length_m'] <= 0:
                raise ContractError('Invalid road length/cell')
            if edge['direction'] not in ('both','forward','backward') or type(edge['passable']) is not bool:
                raise ContractError('Invalid road direction/passability')
            if 'historical_visible' in edge:
                if type(edge['historical_visible']) is not bool or (not edge['historical_visible'] and edge['passable']):
                    raise ContractError('Historically hidden road cannot remain passable')
            a, b = nodes[edge['from_node']]['position_m'], nodes[edge['to_node']]['position_m']
            if abs(math.dist(a,b)-edge['length_m']) > .03:
                raise ContractError('Road geometry/length mismatch')
            self._by_cell[edge['cell_id']].append(edge)
        for cell_id in self.index['river_cells']:
            if self.cells[cell_id]['neighbors']:
                raise ContractError('Major-river cell has an offroad bypass')

    def _id_at(self, x, y):
        xmin, ymin, xmax, ymax = self.index['extent_m']
        if not xmin <= x < xmax or not ymin <= y < ymax:
            return None
        s = self.manifest['cell_size_m']
        return 'c-{}-{}'.format(int(xmin+math.floor((x-xmin)/s)*s), int(ymin+math.floor((y-ymin)/s)*s))

    def cell_at(self, lon, lat):
        """Return cell ID; raise ValueError outside the metric footprint.

        The footprint is smaller than its geographic envelope. Edges are
        half-open: west/south included, east/north excluded.
        """
        cell_id=self._id_at(*to_utm32(lon,lat))
        if cell_id is None:
            raise ValueError('Coordinate outside installed map coverage')
        return cell_id

    def cell_center(self, cell_id):
        cell = self.cells[cell_id]
        return copy.deepcopy({k:cell[k] for k in ('center_m','center_wgs84')})

    def terrain_at(self, cell_id):
        cell = self.cells[cell_id]
        result = {k:cell[k] for k in ('terrain','elevation_m')}
        result.update(copy.deepcopy(self.index['terrain_details'][cell_id]))
        return result

    def neighbors(self, cell_id):
        """Offroad transitions only. Road crossings require graph ports."""
        return list(self.cells[cell_id]['neighbors'])

    def road_edges(self, cell_id):
        """All road segments in this cell, including blocked diagnostic edges."""
        return copy.deepcopy(self._by_cell[cell_id])

    def road_route(self, from_node, to_node):
        """Physical shortest road route in metres; no AP, ZOC or unit rules.

        Returns None if disconnected. Respects access, one-way and crossing
        blocks. M3 can price these edges without merging cell-local ports.
        """
        import heapq
        nodes = self.topology['nodes']
        if from_node not in nodes or to_node not in nodes:
            raise KeyError('Unknown road node')
        graph = {}
        for edge in self.topology['edges']:
            if not edge['passable']:
                continue
            a,b = edge['from_node'],edge['to_node']
            if edge['direction'] != 'backward':
                graph.setdefault(a,[]).append((b,edge))
            if edge['direction'] != 'forward':
                graph.setdefault(b,[]).append((a,edge))
        distances, previous, queue = {from_node:0}, {}, [(0,from_node)]
        while queue:
            distance, node = heapq.heappop(queue)
            if distance != distances[node]:
                continue
            if node == to_node:
                path=[]
                while node != from_node:
                    node,edge_id = previous[node]
                    path.append(edge_id)
                return {'length_m':round(distance,3),'edge_ids':list(reversed(path))}
            for other,edge in graph.get(node,[]):
                cost = distance+edge['length_m']
                if cost < distances.get(other,math.inf):
                    distances[other]=cost
                    previous[other]=(node,edge['id'])
                    heapq.heappush(queue,(cost,other))
        return None
