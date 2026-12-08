"""Standard-library M0 acceptance check: python3 -m tools.geo.verify MAP_DIR."""
import argparse
import json
from pathlib import Path

from .service import MapGeoService


def verify(root):
    geo=MapGeoService(root)
    read=lambda p:json.loads((Path(root)/p).read_text(encoding='utf-8'))
    visible=read('vector/roads.geojson')['features']
    excluded=read('historical/excluded-roads.geojson')['features']
    a,b={e['id'] for e in visible},{e['id'] for e in excluded}
    if a&b or a|b!={e['id'] for e in geo.topology['edges']}:
        raise ValueError('Road render/exclusion partition differs from rules')
    if any(e['properties']['passable'] for e in excluded):
        raise ValueError('An excluded road remains traversable')
    for key in geo.cells:
        if geo.cell_at(*geo.cell_center(key)['center_wgs84'])!=key:
            raise ValueError('Cell identity/coordinate mismatch')
    source=read('historical/source.json')
    for img in source['images']:
        if img['url'] not in geo.manifest['files'] or max(img['width'],img['height'])>4096:
            raise ValueError('Historical image missing or exceeds texture bound')
    history=read('historical/revisions.json')
    if history.get('exact_1989_reconstruction') or history.get('all_features_manually_verified'):
        raise ValueError('This source profile cannot assert exact all-feature certification')
    return dict(map_id=geo.manifest['map_id'],map_version=geo.manifest['map_version'],
                cells=len(geo.cells),rendered_roads=len(a),excluded_roads=len(b),
                historical_profile='1989 strategic source review with explicit estimates',
                exact_1989_reconstruction=False,all_manifest_checksums='verified',
                terrain_crs=geo.manifest['rules_crs'],geographic_crs=geo.manifest['geographic_crs'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('map_directory',type=Path)
    print(json.dumps(verify(parser.parse_args().map_directory),ensure_ascii=False,indent=2))
