"""Bounded public-data fetch; explicit invocation only, never at game startup.

python tools/geo/fetch.py --cache /tmp/fulda-m1-inputs
Resume uses existing verified cache entries; --refresh explicitly refetches.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent


def fetch(cache, refresh=False):
    from pyproj import Transformer
    import rasterio
    config = json.loads((HERE / 'config.json').read_text())
    west, south, east, north = config['bounds']
    transform = Transformer.from_crs(4326, 25832, always_xy=True)
    points = [transform.transform(x, y) for x in (west, east) for y in (south, north)]
    # A small halo covers projection skew and resampling at the geographic crop.
    import math
    xmin = math.floor(min(p[0] for p in points) / 500) * 500 - 500
    xmax = math.ceil(max(p[0] for p in points) / 500) * 500 + 500
    ymin = math.floor(min(p[1] for p in points) / 500) * 500 - 500
    ymax = math.ceil(max(p[1] for p in points) / 500) * 500 + 500
    query = f'''[out:json][timeout:120];
(
 way["highway"~"^(motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|unclassified|residential|living_street|service|track)$"]({south},{west},{north},{east});
 way["waterway"~"^(river|stream|canal)$"]({south},{west},{north},{east});
 way["natural"~"^(water|wood|scrub)$"]({south},{west},{north},{east});
 way["landuse"]({south},{west},{north},{east});
 node["place"~"^(city|town|village|hamlet)$"]({south},{west},{north},{east});
);
(._;>;);out body;'''
    relations = f'''[out:json][timeout:60];
(
 relation["type"="multipolygon"]["natural"~"^(water|wood)$"]({south},{west},{north},{east});
 relation["type"="multipolygon"]["landuse"~"^(forest|residential|reservoir)$"]({south},{west},{north},{east});
);out body;'''
    wcs = [('service','WCS'),('version','2.0.1'),('request','GetCoverage'),
           ('coverageId','he_dgm1'),('subset',f'E({xmin},{xmax})'),
           ('subset',f'N({ymin},{ymax})'),('scaleSize',f'E({config["dem_size"][0]}),N({config["dem_size"][1]})'),
           ('format','image/tiff')]
    jobs = [('dem.tif',config['wcs_endpoint']+'?'+urllib.parse.urlencode(wcs),None),
            ('osm.json',config['overpass_endpoint'],urllib.parse.urlencode({'data':query}).encode()),
            ('relations.json',config['overpass_endpoint'],urllib.parse.urlencode({'data':relations}).encode()),
            ('multipolygons.json',config['overpass_endpoint'],None)]
    cache.mkdir(parents=True, exist_ok=True)
    (cache / 'query.overpassql').write_text(query, encoding='utf-8')
    record_path = cache / 'downloads.json'
    records = json.loads(record_path.read_text()) if record_path.exists() else {}
    for name, url, data in jobs:
        if name=='multipolygons.json':
            rels=json.loads((cache/'relations.json').read_text())['elements']
            if any(len(r.get('members',[]))>1000 for r in rels):
                raise ValueError('Large multipolygon requires an explicitly smaller build scope')
            ids=','.join(str(r['id']) for r in rels)
            closure=f'[out:json][timeout:120];relation(id:{ids});(._;>;);out body;' if ids else '[out:json];node(id:0);out body;'
            (cache/'multipolygons.overpassql').write_text(closure)
            data=urllib.parse.urlencode({'data':closure}).encode()
        target = cache / name
        digest = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else None
        query_digest=hashlib.sha256(data).hexdigest() if data else None
        cached=records.get(name,{})
        if (not refresh and digest and digest==cached.get('sha256') and url==cached.get('url')
                and query_digest==cached.get('query_sha256')):
            print('cached', name, flush=True)
            continue
        print('fetching', name, url, flush=True)
        request = urllib.request.Request(url, data=data, headers={'User-Agent':'FuldaCommand-M1/0.1 (bounded educational map build)'})
        with urllib.request.urlopen(request, timeout=150) as response:
            payload = response.read(40_000_001)
        if len(payload) > 40_000_000:
            raise ValueError('Input exceeds bounded download size')
        temporary = cache / (name + '.part')
        temporary.write_bytes(payload)
        try:
            if name == 'dem.tif':
                with rasterio.open(temporary) as ds:
                    if ds.crs.to_epsg() != 25832 or ds.width > 2048 or ds.height > 2048:
                        raise ValueError('Unexpected DEM CRS/size')
                    if ds.read(1, masked=True).count() == 0:
                        raise ValueError('DEM contains no valid data')
            else:
                osm = json.loads(payload)
                if 'remark' in osm or 'elements' not in osm or (name=='osm.json' and not osm['elements']):
                    raise ValueError('Incomplete or empty Overpass response')
            temporary.replace(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        records[name] = dict(url=url, method='POST' if data else 'GET',
                             fetched_at=datetime.now(timezone.utc).isoformat(),
                             sha256=hashlib.sha256(payload).hexdigest(),bytes=len(payload))
        if data:
            records[name]['query_sha256'] = query_digest
        record_path.write_text(json.dumps(records,indent=2)+'\n')
        print('saved', name, len(payload), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    fetch(args.cache, args.refresh)
