"""Fetch small, licensed, georeferenced historical source crops, not whole sheets.

Explicit build-time network use only. Full paper margins are masked by the
provider's sheet index. No private-key or protected map service is used.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import urllib.request

HERE=Path(__file__).resolve().parent


def fetch_history(cache):
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from shapely.geometry import shape,box,mapping
    from shapely.ops import transform
    from pyproj import Transformer
    cache=cache/'history';cache.mkdir(parents=True,exist_ok=True)
    selected=json.loads((HERE/'history_sources.json').read_text())
    grid_url='https://lagis.hessen.de/assets/maps/tk_grid.geojson'
    index=cache/'tk_grid.geojson'
    if not index.exists():
        index.write_bytes(urllib.request.urlopen(grid_url,timeout=40).read(1_000_000))
    grid=json.loads(index.read_text())
    grid_by_sheet={int(f['properties']['blatt_nr']):f for f in grid['features']}
    fwd=Transformer.from_crs(3857,25832,always_xy=True)
    theatre=box(543500,5597000,559000,5615500)
    record_path=cache/'catalog.json'
    records=json.loads(record_path.read_text()) if record_path.exists() else {'format':'fulda-history-crops','version':1,'sheets':[]}
    by_id={r['id']:r for r in records['sheets']}
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif',GDAL_HTTP_TIMEOUT='45'):
        for entry in selected['sheets']:
            identifier=entry['id']; sheet=entry['sheet']; dest=cache/f'{sheet}-{identifier}.tif'
            if identifier in by_id and by_id[identifier].get('crop_processor_version')==2 and dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest()==by_id[identifier]['crop_sha256']:
                print('cached historical crop',sheet,flush=True);continue
            detail_path=cache/f'detail-{identifier}.json'
            api=f'https://www.lagis-hessen.de/de/api/idrecng/sn/topografische-karten/id/{identifier}'
            if not detail_path.exists():
                detail_path.write_bytes(urllib.request.urlopen(api,timeout=40).read(200_000))
            detail=json.loads(detail_path.read_text())
            columns=detail['recordData']['Kartenblatt']['cols']
            if detail['customData']['sheetNo']!=sheet or columns['Berichtigung']!=entry['correction_year'] or columns['Ausgabe']!=entry['edition_year']:
                raise ValueError('Historical sheet identity/epoch differs from selected source')
            rights=detail['imgData'][0]['rights']
            if 'zero-2-0' not in rights:
                raise ValueError('Selected source redistribution licence must be reviewed')
            clip=transform(fwd.transform,shape(grid_by_sheet[sheet]['geometry'])).intersection(theatre)
            xmin,ymin,xmax,ymax=clip.bounds;res=selected['resolution_m']
            xmin=math.floor(xmin/res)*res;ymin=math.floor(ymin/res)*res
            xmax=math.ceil(xmax/res)*res;ymax=math.ceil(ymax/res)*res
            width,height=round((xmax-xmin)/res),round((ymax-ymin)/res)
            affine=from_origin(xmin,ymax,res,res)
            url=f'https://wms.hlgl.uni-marburg.de/shared/tk25_cogs_renamed/tk25_{sheet}_{identifier:05}.tif'
            print('reading historical COG crop',sheet,width,height,flush=True)
            with rasterio.open('/vsicurl/'+url) as src:
                with WarpedVRT(src,crs='EPSG:25832',transform=affine,width=width,height=height,
                               resampling=Resampling.bilinear) as vrt:
                    rgb=vrt.read(indexes=[1,2,3])
                source_profile={'crs':str(src.crs),'bounds':list(src.bounds),'pixel_size_m':list(src.res)}
            mask=geometry_mask([mapping(clip)],out_shape=(height,width),transform=affine,invert=True)
            # Black roofs/road ink inside the official sheet are valid data.
            valid=mask
            rgba=np.concatenate([rgb,np.where(valid,255,0)[None].astype('uint8')],axis=0)
            with rasterio.open(dest,'w',driver='GTiff',height=height,width=width,count=4,dtype='uint8',
                               crs='EPSG:25832',transform=affine,compress='deflate',predictor=2,tiled=True) as out:
                out.write(rgba)
            record=dict(entry,url=url,canonical_url=detail['context']['canonicalUrl'],metadata_url=api,
                        metadata_sha256=hashlib.sha256(detail_path.read_bytes()).hexdigest(),
                        crop_path=dest.name,crop_sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),
                        fetched_at=datetime.now(timezone.utc).isoformat(),crop_bounds_m=[xmin,ymin,xmax,ymax],
                        resolution_m=res,rights=rights,source_profile=source_profile,
                        crop_processor_version=2,
                        sheet_geometry=mapping(clip),editorial_changes=columns.get('Redaktionelle Änderungen',''))
            by_id[identifier]=record
            records.update(source_selection=selected,index_url=grid_url,index_sha256=hashlib.sha256(index.read_bytes()).hexdigest(),sheets=sorted(by_id.values(),key=lambda r:r['sheet']))
            record_path.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
            print('saved historical crop',sheet,dest.stat().st_size,flush=True)
    restoration=json.loads((HERE/'road_restoration.json').read_text())
    snapshot=cache/restoration['snapshot_path']
    if not snapshot.exists():
        import urllib.parse
        query=restoration['query']
        request=urllib.request.Request(query['url'],data=urllib.parse.urlencode({'data':query['query']}).encode(),
                    headers={'User-Agent':'FuldaCommand-M1/0.2 bounded historical road build'})
        raw=urllib.request.urlopen(request,timeout=75).read(5_000_001)
        if len(raw)>5_000_000:raise ValueError('Historical road input exceeds size bound')
        snapshot.write_bytes(raw)
    if hashlib.sha256(snapshot.read_bytes()).hexdigest()!=restoration['snapshot_sha256']:
        raise ValueError('Road source snapshot changed; use the versioned release input archive for this map version')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,required=True)
    fetch_history(parser.parse_args().cache)
