"""M0 map registry: versioned assets and the M1 GeoService, independent of saves."""
import copy
import json
from pathlib import Path
import threading

from contracts import ContractError, ROOT, load_map, safe_asset, validate


class MapUnavailable(ContractError):
    pass


class MapVersionMismatch(ContractError):
    pass


class MapRegistry:
    def __init__(self, project_root=None):
        self.project_root = Path(project_root or ROOT.parent)
        self._entries = {}
        self._lock = threading.RLock()

    @staticmethod
    def _signature(root, manifest):
        paths = [root / 'manifest.json']
        paths.extend(safe_asset(root, name) for name in sorted(manifest['files']))
        return tuple((str(path.resolve()), path.stat().st_ino, path.stat().st_size,
                      path.stat().st_mtime_ns, path.stat().st_ctime_ns) for path in paths)

    @staticmethod
    def _json(root, manifest, name):
        if name not in manifest['files']:
            raise ContractError('Map: required sidecar not registered: ' + name)
        return json.loads(safe_asset(root, name).read_text(encoding='utf-8'))

    def _entry(self, map_id, map_version):
        validate('ID', map_id)
        validate('ID', map_version)
        root = ROOT / 'fixtures' / 'map' if map_id == 'm0-synthetic' else self.project_root / 'maps' / map_id
        with self._lock:
            try:
                entry = self._entries.get(map_id)
                if entry is None or entry['signature'] != self._signature(root, entry['manifest']):
                    manifest, grid = load_map(root)
                    if manifest['map_id'] != map_id:
                        raise ContractError('Map: directory/manifest identity mismatch')
                    geo = None
                    if manifest['rules_crs'] == 'EPSG:32632':
                        for name, schema in (('rules/grid-index.json', 'GridIndex'),
                                             ('rules/topology.json', 'RoadTopology')):
                            sidecar = validate(schema, self._json(root, manifest, name))
                            if any(sidecar[k] != manifest[k] for k in ('map_id', 'map_version')):
                                raise ContractError('Map: sidecar identity/version mismatch')
                        if 'historical/source.json' in manifest['files']:
                            source = validate('HistoricalRasterSource', self._json(root, manifest, 'historical/source.json'))
                            for image in source['images']:
                                if image['url'] not in manifest['files']:
                                    raise ContractError('Map: unregistered historical image')
                        # Lazy import keeps the base fixture usable without GIS or M1 build tools.
                        from tools.geo.service import MapGeoService
                        geo = MapGeoService(root)
                    entry = {'root': root, 'manifest': manifest, 'grid': grid, 'geo': geo,
                             'signature': self._signature(root, manifest)}
                    self._entries[map_id] = entry
                if entry['manifest']['map_version'] != map_version:
                    raise MapVersionMismatch('已安装地图版本不符')
                return entry
            except MapVersionMismatch:
                raise
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self._entries.pop(map_id, None)
                raise MapUnavailable('地图缺失、校验失败或格式不兼容') from exc

    def package(self, map_id, map_version):
        entry = self._entry(map_id, map_version)
        return entry['root'], copy.deepcopy(entry['manifest']), copy.deepcopy(entry['grid'])

    def geo_service(self, map_id, map_version):
        """Authoritative read-only service for M3/M4; no AP or movement rules here."""
        entry = self._entry(map_id, map_version)
        if entry['geo'] is None:
            raise MapUnavailable('此地图未提供 UTM32N GeoService')
        return entry['geo']

    def catalog(self):
        manifests = [ROOT / 'fixtures' / 'map' / 'manifest.json']
        maps_root = self.project_root / 'maps'
        if maps_root.is_dir():
            manifests.extend(sorted(maps_root.glob('*/manifest.json')))
        result = []
        seen = set()
        for path in manifests:
            try:
                manifest = json.loads(path.read_text(encoding='utf-8'))
                entry = self._entry(manifest['map_id'], manifest['map_version'])
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise MapUnavailable('已安装地图目录存在无效包') from exc
            if manifest['map_id'] in seen:
                raise MapUnavailable('已安装地图 ID 重复')
            seen.add(manifest['map_id'])
            summary = {k: copy.deepcopy(manifest[k]) for k in (
                'map_id', 'map_version', 'synthetic', 'bounds', 'cell_size_m', 'rules_crs')}
            summary.update(asset_base='/map-assets/' + manifest['map_id'] + '/' + manifest['map_version'] + '/',
                           geo_available=entry['geo'] is not None, campaign_ready=False)
            result.append(validate('MapSummary', summary))
        return result
