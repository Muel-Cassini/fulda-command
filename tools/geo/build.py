"""Offline, deterministic M1 map builder. GIS dependencies are build-only.

python tools/geo/build.py --cache /tmp/fulda-m1-inputs --output maps/fulda-huenfeld
No network calls. Inputs must match downloads.json. Outputs replace only
builder-owned files; use a fresh output directory for a different package.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pyproj import Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.warp import reproject
from shapely.geometry import Point, LineString, Polygon, box, mapping
from shapely.ops import transform, unary_union, polygonize
from shapely import make_valid
from shapely.strtree import STRtree

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT))
from contracts import load_map
from tools.geo.service import MapGeoService
from tools.geo.history import apply_history,apply_crossing_reviews
from tools.geo.historical_raster import HistoricalRaster,apply_raster_review


def write_json(root, name, data):
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                 allow_nan=False, separators=(',',':'))+'\n', encoding='utf-8')


def collection(features):
    return {'type':'FeatureCollection','features':features}


def feature(identifier, geom, props, inverse):
    return {'type':'Feature','id':identifier,'properties':dict(props,source_id=identifier),
            'geometry':mapping(transform(inverse.transform,geom))}


def direction(tags):
    value = tags.get('oneway')
    if value == '-1':
        return 'backward'
    if value in ('yes','1','true') or (value is None and (tags.get('junction') == 'roundabout' or tags.get('highway') == 'motorway')):
        return 'forward'
    return 'both'


def access_allowed(tags):
    # Most specific motor access overrides generic access; conditional tags are
    # conservative blocks until M3 has time/vehicle-specific restriction rules.
    access = next((tags[k] for k in ('motor_vehicle','vehicle','access') if k in tags),'yes')
    return access not in ('no','private') and not any(k.endswith(':conditional') for k in tags)


ROAD_TYPES = set('motorway motorway_link trunk trunk_link primary primary_link secondary secondary_link tertiary tertiary_link unclassified residential living_street service track'.split())


def simplify_road_ways(ways,xy,tolerance,rivers=()):
    """Retain OSM junction/end/loop nodes; simplify shape-only vertices.

    DP selects original coordinates, so no new junction identity is invented.
    Tags and bridge endpoints remain on their original way boundaries.
    """
    from collections import Counter
    selected=[w for w in ways if w.get('tags',{}).get('highway') in ROAD_TYPES]
    shared=Counter(n for w in selected for n in set(w['nodes']))
    waters=STRtree([r['geometry'] for r in rivers]) if rivers else None
    result=[]
    for way in selected:
        ids=way['nodes']; repeated=Counter(ids)
        protected=set()
        if waters is not None:
            for i,(a,b) in enumerate(zip(ids,ids[1:])):
                if len(waters.query(LineString([xy[a],xy[b]]),predicate='dwithin',distance=tolerance)):
                    protected.update((i,i+1))
        anchors=[i for i,n in enumerate(ids) if i in (0,len(ids)-1) or shared[n]>1 or repeated[n]>1 or i in protected]
        kept=[]
        for start,end in zip(anchors,anchors[1:]):
            chunk=ids[start:end+1]
            if len(chunk)<=2:
                chosen=chunk
            else:
                coord_to_id={tuple(xy[n]):n for n in chunk}
                simplified=LineString([xy[n] for n in chunk]).simplify(tolerance,preserve_topology=True)
                chosen=[coord_to_id[tuple(p)] for p in simplified.coords]
                chosen[0],chosen[-1]=chunk[0],chunk[-1]
            kept.extend(chosen if not kept else chosen[1:])
        if len(kept)>=2:
            result.append(dict(way,nodes=kept))
    return result


def road_graph(ways, xy, extent, size, rivers, map_info):
    """Split original OSM segments at grid ports, never at visual crossings.

    River intersections without a tagged bridge/culvert are blocked rather
    than guessed. The road and rule geometries are the same segments.
    """
    xmin,ymin,xmax,ymax = extent
    nodes,edges = {},[]
    river_shapes = [r['geometry'] for r in rivers]
    tree = STRtree(river_shapes) if river_shapes else None
    bridge_audit = []
    for way in sorted(ways,key=lambda w:w['id']):
        tags = way.get('tags',{})
        prefix=way.get('id_prefix','')
        if tags.get('highway') not in ROAD_TYPES:
            continue
        bridge = tags.get('bridge','no') not in ('no','false','0')
        road_allowed = access_allowed(tags)
        for segment,(a,b) in enumerate(zip(way['nodes'],way['nodes'][1:])):
            if a not in xy or b not in xy:
                raise ValueError('Incomplete OSM road nodes')
            ax,ay = xy[a]; bx,by = xy[b]
            dx,dy = bx-ax,by-ay
            if math.hypot(dx,dy) < .001:
                continue
            cuts = {0.,1.}
            for start,stop,origin,delta in ((xmin,xmax,ax,dx),(ymin,ymax,ay,dy)):
                if abs(delta) > 1e-12:
                    first = max(start, math.ceil(min(origin,origin+delta)/size)*size)
                    last = min(stop, math.floor(max(origin,origin+delta)/size)*size)
                    for boundary in range(int(first),int(last)+1,int(size)):
                        t=(boundary-origin)/delta
                        if 0 < t < 1:
                            cuts.add(round(t,12))
            cuts=sorted(cuts)
            for part,(t0,t1) in enumerate(zip(cuts,cuts[1:])):
                mx,my = ax+dx*(t0+t1)/2,ay+dy*(t0+t1)/2
                if not xmin <= mx < xmax or not ymin <= my < ymax:
                    continue
                start=(ax+dx*t0,ay+dy*t0); end=(ax+dx*t1,ay+dy*t1)
                geom = LineString([start,end])
                if geom.length < .001:
                    continue
                node_ids=[]
                for t,point in ((t0,start),(t1,end)):
                    nid = 'osm-n'+str(a if t==0 else b) if t in (0,1) else f'{prefix}port-w{way["id"]}-s{segment}-t{round(t*1e12)}'
                    nodes[nid]={'position_m':[round(v,4) for v in point]}
                    node_ids.append(nid)
                crosses=[]
                if tree is not None:
                    # A sub-millimetre tolerance includes segment endpoints.
                    for ri in tree.query(geom.buffer(.001)):
                        river = rivers[int(ri)]
                        if not geom.buffer(.001).intersects(river['geometry']):
                            continue
                        rt=river['tags']
                        culvert=rt.get('tunnel') in ('culvert','yes')
                        status='bridge' if bridge else 'culvert' if culvert else 'unverified'
                        crosses.append({'water_id':river['id'],'status':status})
                reasons=[]
                if not road_allowed:
                    reasons.append('access_restricted_or_conditional')
                if any(c['status']=='unverified' for c in crosses):
                    reasons.append('unverified_water_crossing')
                if tags.get('ford') in ('yes','stepping_stones'):
                    reasons.append('ford_requires_vehicle_rule')
                identifier=f'{prefix}road-w{way["id"]}-s{segment}-p{part}'
                edge={'id':identifier,'source_way_id':f'{prefix}osm-w{way["id"]}',
                      'from_node':node_ids[0],'to_node':node_ids[1],
                      'cell_id':f'c-{int(xmin+math.floor((mx-xmin)/size)*size)}-{int(ymin+math.floor((my-ymin)/size)*size)}',
                      'length_m':round(geom.length,4),'highway':tags['highway'],
                      'direction':direction(tags),'layer':tags.get('layer','0'),
                      'bridge':bridge,'tunnel':tags.get('tunnel','no'),
                      'passable':not reasons,'blocked_reasons':reasons,'crossings':crosses,
                      'name':tags.get('name',''),'ref':tags.get('ref',''),
                      'surface':tags.get('surface','unknown'),
                      'maxweight':tags.get('maxweight','unknown'),
                      'historical_status':'unreviewed_1989'}
                edges.append(edge)
                if crosses:
                    bridge_audit.append({k:edge[k] for k in ('id','source_way_id','crossings','passable','blocked_reasons')})
    return dict(format='fulda-road-topology',version=1,**map_info,nodes=nodes,edges=edges,
                semantics='OSM shared node identity + per-segment cell ports; no implicit cell junction; physical lengths only'),bridge_audit


def osm_geometries(osm, forward, clip):
    elements = osm['elements']
    nodes={e['id']:e for e in elements if e['type']=='node'}
    xy={key:forward.transform(n['lon'],n['lat']) for key,n in nodes.items()}
    ways={e['id']:e for e in elements if e['type']=='way'}
    rivers=[]; polygons=[]; places=[]; rejected=[]
    def line(w):
        try:
            return LineString([xy[n] for n in w['nodes']])
        except (KeyError,ValueError):
            raise ValueError('Incomplete OSM geometry: '+str(w['id']))
    def land_kind(tags):
        if tags.get('natural')=='water' or tags.get('water') or tags.get('landuse')=='reservoir':
            return 'water'
        if tags.get('natural')=='wood' or tags.get('landuse')=='forest':
            return 'forest'
        if tags.get('landuse') in ('residential','commercial','industrial','retail'):
            return 'town'
        return 'plain'
    relation_members=set()
    for rel in sorted((e for e in elements if e['type']=='relation'),key=lambda e:e['id']):
        rings={'outer':[],'inner':[]}
        for member in rel.get('members',[]):
            role=member.get('role','outer') or 'outer'
            if member['type']=='way' and member['ref'] in ways and role in rings:
                rings[role].append(line(ways[member['ref']]))
        outer=list(polygonize(unary_union(rings['outer']))) if rings['outer'] else []
        if not outer:
            rejected.append('osm-r'+str(rel['id']))
            continue
        geom=unary_union(outer)
        if rings['inner']:
            geom=geom.difference(unary_union(list(polygonize(unary_union(rings['inner'])))))
        geom=make_valid(geom).intersection(clip)
        if not geom.is_empty:
            polygons.append({'id':'osm-r'+str(rel['id']),'geometry':geom,'tags':rel.get('tags',{}),'terrain':land_kind(rel.get('tags',{}))})
            relation_members.update(m['ref'] for m in rel['members'] if m['type']=='way')
    for w in sorted(ways.values(),key=lambda e:e['id']):
        tags=w.get('tags',{})
        if not tags:
            continue
        geom=line(w)
        if tags.get('waterway') in ('river','stream','canal'):
            clipped=geom.intersection(clip)
            if not clipped.is_empty:
                rivers.append({'id':'osm-w'+str(w['id']),'geometry':clipped,'tags':tags})
        if w['id'] not in relation_members and w['nodes'][0]==w['nodes'][-1] and len(w['nodes'])>=4 and ('landuse' in tags or tags.get('natural') in ('wood','water','scrub')):
            clipped=make_valid(Polygon(geom.coords)).intersection(clip)
            if not clipped.is_empty:
                polygons.append({'id':'osm-w'+str(w['id']),'geometry':clipped,'tags':tags,'terrain':land_kind(tags)})
    for n in sorted(nodes.values(),key=lambda e:e['id']):
        if n.get('tags',{}).get('place') in ('city','town','village','hamlet') and clip.covers(Point(xy[n['id']])):
            places.append({'id':'osm-n'+str(n['id']),'geometry':Point(xy[n['id']]),'tags':n['tags']})
    return list(ways.values()),xy,rivers,polygons,places,rejected


def make_grid(extent,size,dem,source_transform,sample_transform,polygons,rivers,info):
    xmin,ymin,xmax,ymax=extent
    groups={kind:unary_union([p['geometry'] for p in polygons if p['terrain']==kind]) for kind in ('water','forest','town')}
    major=unary_union([r['geometry'] for r in rivers if r['tags'].get('waterway') in ('river','canal')])
    cells=[]; details={}; river_cells=[]
    for y in range(ymin,ymax,size):
        for x in range(xmin,xmax,size):
            cell_id=f'c-{x}-{y}'; cx,cy=x+size/2,y+size/2
            footprint=box(x,y,x+size,y+size)
            fractions={kind:round(shape.intersection(footprint).area/size**2,4) for kind,shape in groups.items()}
            sx,sy=sample_transform.transform(cx,cy)
            row,col=dem.index(sx,sy)
            val=source_transform[row,col]
            if not np.isfinite(val) or val == dem.nodata:
                raise ValueError('NoData at rule cell '+cell_id)
            # Cross stencil over the downsampled DEM, not a 1m precision claim.
            left,right=source_transform[row,max(0,col-1)],source_transform[row,min(dem.width-1,col+1)]
            up,down=source_transform[max(0,row-1),col],source_transform[min(dem.height-1,row+1),col]
            slope=math.degrees(math.atan(math.hypot((right-left)/(2*dem.res[0]),(down-up)/(2*dem.res[1]))))
            terrain='water' if fractions['water']>=.5 else 'town' if fractions['town']>=.25 else 'forest' if fractions['forest']>=.35 else 'hills' if slope>=6 else 'plain'
            river_cell=not major.is_empty and major.intersects(footprint)
            if river_cell:
                river_cells.append(cell_id)
            cells.append({'id':cell_id,'center_m':[cx,cy],
                          'center_wgs84':[round(v,8) for v in Transformer.from_crs(32632,4326,always_xy=True).transform(cx,cy)],
                          'terrain':terrain,'elevation_m':round(float(val),2),'neighbors':[]})
            details[cell_id]={'slope_deg':round(slope,2),'landcover_fractions':fractions,
                              'major_river_cell':river_cell,'historical_status':'unreviewed_1989'}
    by_id={c['id']:c for c in cells}; river_set=set(river_cells)
    for c in cells:
        if c['id'] in river_set or c['terrain']=='water':
            continue
        cx,cy=c['center_m']
        for dx,dy in ((-size,0),(size,0),(0,-size),(0,size)):
            nid=f'c-{int(cx-size/2+dx)}-{int(cy-size/2+dy)}'
            if nid in by_id and nid not in river_set and by_id[nid]['terrain']!='water':
                c['neighbors'].append(nid)
        c['neighbors'].sort()
    index=dict(format='fulda-grid-index',version=1,**info,extent_m=extent,cell_size_m=size,
               boundary='half-open west/south inclusive, east/north exclusive',
               offroad_policy='4-neighbor; water and all major-river cells excluded; bridge travel uses road ports; streams remain M3 terrain risk',
               terrain_details=details,river_cells=river_cells)
    return {'cells':cells},index


def terrain_tiles(root,dem):
    """Terrarium XYZ, EPSG:3857; transparent NoData outside source crop."""
    half=20037508.342789244
    to_lonlat=Transformer.from_crs(dem.crs,4326,always_xy=True)
    w,s=to_lonlat.transform(dem.bounds.left,dem.bounds.bottom)
    e,n=to_lonlat.transform(dem.bounds.right,dem.bounds.top)
    def tile(lon,lat,z):
        count=2**z
        return int((lon+180)/360*count),int((1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*count)
    paths=[]
    for z in (10,11):
        left,bottom=tile(w,s,z); right,top=tile(e,n,z)
        for x in range(left,right+1):
            for y in range(top,bottom+1):
                span=2*half/2**z
                bounds=(-half+x*span,half-(y+1)*span,-half+(x+1)*span,half-y*span)
                dst=np.full((256,256),-9999,dtype='float32')
                reproject(rasterio.band(dem,1),dst,src_transform=dem.transform,src_crs=dem.crs,
                          src_nodata=dem.nodata,dst_transform=from_bounds(*bounds,256,256),
                          dst_crs=3857,dst_nodata=-9999,resampling=Resampling.bilinear)
                valid=dst!=-9999
                height=np.where(valid,dst,0)+32768
                rgb=np.stack([np.floor(height/256),np.floor(height)%256,np.floor((height%1)*256),valid*255],axis=-1).astype('uint8')
                path=f'terrain/{z}/{x}/{y}.png'
                (root/path).parent.mkdir(parents=True,exist_ok=True)
                Image.fromarray(rgb).save(root/path)
                paths.append(path)
    return paths


def preview(root,extent,dem,polygons,rivers,topology,places):
    xmin,ymin,xmax,ymax=extent
    width,height=1000,1120
    canvas=Image.new('RGB',(width,height),(29,39,32)); draw=ImageDraw.Draw(canvas)
    rect=(50,100,950,1020)
    def pixel(x,y):
        return (rect[0]+(x-xmin)/(xmax-xmin)*(rect[2]-rect[0]),rect[3]-(y-ymin)/(ymax-ymin)*(rect[3]-rect[1]))
    # Hillshade is a display of the downloaded elevation, never rule input.
    array=np.empty((height-200,width-100),dtype='float32')
    reproject(rasterio.band(dem,1),array,src_transform=dem.transform,src_crs=dem.crs,
              dst_transform=from_bounds(*extent,array.shape[1],array.shape[0]),dst_crs=32632,resampling=Resampling.bilinear)
    gy,gx=np.gradient(array)
    shade=np.clip(145+gx*3-gy*4,60,200)
    pixels=np.stack([shade*.65,shade*.75,shade*.59],axis=-1).astype('uint8')
    canvas.paste(Image.fromarray(pixels), (50,100)); draw=ImageDraw.Draw(canvas,'RGBA')
    for poly in polygons:
        parts=list(poly['geometry'].geoms) if hasattr(poly['geometry'],'geoms') else [poly['geometry']]
        color={'forest':(49,93,57,110),'town':(165,157,132,140),'water':(76,141,170,230)}.get(poly['terrain'])
        if not color:
            continue
        for part in parts:
            if part.geom_type=='Polygon':
                draw.polygon([pixel(*p) for p in part.exterior.coords],fill=color)
    for river in rivers:
        parts=list(river['geometry'].geoms) if hasattr(river['geometry'],'geoms') else [river['geometry']]
        for part in parts:
            if part.geom_type=='LineString':
                draw.line([pixel(*p) for p in part.coords],fill=(81,166,199,255),width=3 if river['tags'].get('waterway')=='river' else 1)
    for edge in topology['edges']:
        if not edge.get('historical_visible',True):
            continue
        a=topology['nodes'][edge['from_node']]['position_m']; b=topology['nodes'][edge['to_node']]['position_m']
        major=edge['highway'] in ('motorway','trunk','primary')
        draw.line([pixel(*a),pixel(*b)],fill=(231,200,126,255) if major else (200,195,169,170),width=3 if major else 1)
    font_path='/System/Library/Fonts/Supplemental/Arial.ttf'
    try:
        title=ImageFont.truetype(font_path,26); label=ImageFont.truetype(font_path,16); small=ImageFont.truetype(font_path,14)
    except OSError:
        title=label=small=ImageFont.load_default()
    draw.text((50,25),'FULDA - HUENFELD | M1 geographic preview',font=title,fill=(236,231,210))
    draw.text((50,65),'1989 strategic profile | official 1986 corrections, 1988/89 editions',font=label,fill=(231,191,114))
    for place in places:
        if place['tags'].get('place') not in ('city','town'):
            continue
        x,y=pixel(place['geometry'].x,place['geometry'].y)
        draw.ellipse((x-4,y-4,x+4,y+4),fill=(255,235,170))
        draw.text((x+7,y-10),place['tags'].get('name',''),font=label,fill=(255,250,227),stroke_width=2,stroke_fill=(25,35,27))
    draw.text((50,1040),'Elevation: HVBG DGM1, resampled. Map data: (c) OpenStreetMap contributors, ODbL.',font=small,fill=(205,213,196))
    draw.text((50,1067),'Historical estimates are explicit. Modern elevation retained; bridge load ratings unknown.',font=small,fill=(205,213,196))
    draw.text((910,115),'N ^',font=label,fill=(255,250,227))
    (root/'preview').mkdir(exist_ok=True)
    canvas.save(root/'preview/map.png')


def build(cache,root):
    config=json.loads((HERE/'config.json').read_text())
    records=json.loads((cache/'downloads.json').read_text())
    for name in ('dem.tif','osm.json','multipolygons.json'):
        if hashlib.sha256((cache/name).read_bytes()).hexdigest()!=records[name]['sha256']:
            raise ValueError('Source checksum mismatch: '+name)
    osm=json.loads((cache/'osm.json').read_text())
    if osm.get('remark'):
        raise ValueError('Overpass partial response')
    supplement=json.loads((cache/'multipolygons.json').read_text())
    if supplement.get('remark'):
        raise ValueError('Overpass partial multipolygon response')
    merged={(e['type'],e['id']):e for e in osm['elements']}
    merged.update({(e['type'],e['id']):e for e in supplement['elements']})
    osm['elements']=list(merged.values())
    info={k:config[k] for k in ('map_id','map_version')}
    west,south,east,north=config['bounds']; size=config['cell_size_m']
    fwd=Transformer.from_crs(4326,32632,always_xy=True)
    inv=Transformer.from_crs(32632,4326,always_xy=True)
    xmin=math.ceil(max(fwd.transform(west,y)[0] for y in (south,north))/size)*size
    xmax=math.floor(min(fwd.transform(east,y)[0] for y in (south,north))/size)*size
    ymin=math.ceil(max(fwd.transform(x,south)[1] for x in (west,east))/size)*size
    ymax=math.floor(min(fwd.transform(x,north)[1] for x in (west,east))/size)*size
    extent=[xmin,ymin,xmax,ymax]; clip=box(*extent)
    ways,xy,rivers,polygons,places,rejected=osm_geometries(osm,fwd,clip)
    roads_for_rules=simplify_road_ways(ways,xy,config['road_simplification_m'],rivers)
    topology,audit=road_graph(roads_for_rules,xy,extent,size,rivers,info)
    restoration=json.loads((HERE/'road_restoration.json').read_text())
    restoration_path=cache/'history'/restoration['snapshot_path']
    if hashlib.sha256(restoration_path.read_bytes()).hexdigest()!=restoration['snapshot_sha256']:
        raise ValueError('Historical surviving-road snapshot checksum mismatch')
    supplementary=json.loads(restoration_path.read_text())
    extra_xy={e['id']:fwd.transform(e['lon'],e['lat']) for e in supplementary['elements'] if e['type']=='node'}
    for identifier,point in extra_xy.items():
        if identifier in xy and math.dist(point,xy[identifier])>.1:
            raise ValueError('Historical road snapshot differs from primary OSM node geometry')
    extra_ways={e['id']:e for e in supplementary['elements'] if e['type']=='way'}
    restored=[]
    for selection in restoration['ways']:
        source=extra_ways[selection['id']]
        restored.append(dict(source,id_prefix='hist-1989-',tags={'highway':selection['historical_highway'],
                       'name':selection['name'],'ref':selection['historical_ref'],'surface':source.get('tags',{}).get('surface','unknown')}))
    restored_graph,_=road_graph(restored,extra_xy,extent,size,rivers,info)
    for identifier,node in restored_graph['nodes'].items():
        if identifier in topology['nodes'] and math.dist(node['position_m'],topology['nodes'][identifier]['position_m'])>.03:
            raise ValueError('Historical restored port differs from installed graph')
        topology['nodes'][identifier]=node
    topology['edges'].extend(restored_graph['edges'])
    topology['simplification_m']=config['road_simplification_m']
    historical=json.loads((HERE/'historical.json').read_text())
    removed_features={identifier for entry in historical['entries'] if entry['operation']=='exclude_features' for identifier in entry['object_ids']}
    known_features={p['id'] for p in polygons}
    if not removed_features<=known_features:
        raise ValueError('Historical feature exclusion target not found')
    polygons=[p for p in polygons if p['id'] not in removed_features]
    reference=HistoricalRaster(cache)
    root.mkdir(parents=True,exist_ok=True)
    with rasterio.open(cache/'dem.tif') as dem:
        values=dem.read(1)
        sampler=Transformer.from_crs(32632,dem.crs,always_xy=True)
        grid,index=make_grid(extent,size,dem,values,sampler,polygons,rivers,info)
        historical_metrics=apply_raster_review(grid,index,topology,reference)
        topology=apply_history(topology,historical)
        crossing_reviews=json.loads((HERE/'crossing_review.json').read_text())
        topology=apply_crossing_reviews(topology,crossing_reviews)
        audit=[{k:e[k] for k in ('id','source_way_id','crossings','passable','blocked_reasons','historical_status','historical_period_status')}
               for e in topology['edges'] if e['crossings']]
        historical_polygons=reference.polygons()
        tiles=terrain_tiles(root,dem)
        preview(root,extent,dem,historical_polygons+[p for p in polygons if p['terrain']=='water'],rivers,topology,places)
        dem_meta={'source_crs':str(dem.crs),'source_shape':[dem.width,dem.height],
                  'source_pixel_size_m':list(dem.res),'source_bounds_m':list(dem.bounds),
                  'nodata':dem.nodata,'vertical_datum':config['vertical_datum'],
                  'product':'DGM1 bare-earth DTM per provider product specification',
                  'metadata_conflict':'WCS DescribeCoverage surfaceType says DSM despite he_dgm1 identifier and official DGM specification; preserved as source inconsistency',
                  'acquisition_epoch':'modern multi-date ALS mosaic; exact local flight dates not provided by WCS; not 1989',
                  'resampling':'WCS scaleSize server sampling; then bilinear to EPSG:3857 Terrarium; rule elevations sampled from same source raster',
                  'tiles':tiles}
        horizontal=Transformer.from_crs(dem.crs,32632,always_xy=True)
        horizontal.transform(dem.bounds.left,dem.bounds.bottom)
        dem_meta['horizontal_transform']={'operation':horizontal.description,'proj_pipeline':horizontal.definition,
                                          'reported_accuracy_m':horizontal.accuracy,
                                          'epoch_correction_applied':False}
    write_json(root,'rules/grid.json',grid)
    write_json(root,'rules/grid-index.json',index)
    write_json(root,'rules/topology.json',topology)
    write_json(root,'rules/crossings.json',dict(version=1,**info,crossings=audit))
    roads=[]
    excluded=[]
    for edge in topology['edges']:
        shape=LineString([topology['nodes'][edge[k]]['position_m'] for k in ('from_node','to_node')])
        visible={k:edge[k] for k in ('cell_id','source_way_id','highway','direction','layer',
                                    'bridge','tunnel','passable','blocked_reasons','name','ref','historical_status',
                                    'historical_visible','historical_period_status','historical_map_match','historical_source_sheets')}
        (roads if edge['historical_visible'] else excluded).append(feature(edge['id'],shape,visible,inv))
    write_json(root,'vector/roads.geojson',collection(roads))
    write_json(root,'historical/excluded-roads.geojson',collection(excluded))
    write_json(root,'vector/water.geojson',collection([
        feature(r['id'],r['geometry'],dict(r['tags'],historical_status='reasonable_estimate',historical_note='Modern geometry proxy; major corridors compared with 1986 TK25; small channels and 1989/1994 renaturation not precisely reconstructed'),inv) for r in rivers]+[
        feature(p['id'],p['geometry'],dict(p['tags'],terrain='water',historical_status='reasonable_estimate'),inv) for p in polygons if p['terrain']=='water']))
    write_json(root,'vector/landcover.geojson',collection([feature(p['id'],p['geometry'],dict(p['tags'],terrain=p['terrain']),inv) for p in historical_polygons]))
    write_json(root,'vector/places.geojson',collection([feature(p['id'],p['geometry'],dict(p['tags'],historical_status='reasonable_estimate',historical_note='Modern label position; core settlement names compared at map scale, no post-1989 administrative title certification'),inv) for p in places]))
    write_json(root,'vector/coverage.geojson',collection([feature('coverage',clip,{'scope':'inscribed metric rectangle; outside returns no cell'},inv)]))
    write_json(root,'terrain/metadata.json',dem_meta)
    write_json(root,'terrain/source.json',{'type':'raster-dem','encoding':'terrarium','tileSize':256,'minzoom':10,'maxzoom':11,'bounds':config['bounds'],'tiles':['terrain/{z}/{x}/{y}.png'],
        'attribution':'Elevation: HVBG, modified/resampled; DHHN2016 NH. Transparent NoData outside source crop; clip terrain to vector/coverage.geojson.'})
    historical.update(info)
    crossing_reviews.update(info)
    write_json(root,'historical/crossing-review.json',crossing_reviews)
    reference.export(root,write_json)
    historical_metrics.update(explicitly_excluded_feature_ids=sorted(removed_features),
                               manually_reviewed_corridor_ids=[e['id'] for e in historical['entries'] if e['operation']=='review_corridor'],
                               visible_road_segments=len(roads),hidden_road_segments=len(excluded),
                               explicit_closure_segments=sum(any(r.startswith('historical_closure:') for r in e['blocked_reasons']) for e in topology['edges']))
    historical_metrics['crossing_review_locations']=len(crossing_reviews['records'])
    historical_metrics['restored_road_source_ids']=[f'hist-1989-osm-w{s["id"]}' for s in restoration['ways']]
    write_json(root,'historical/road-restoration.json',restoration)
    write_json(root,'historical/review-metrics.json',historical_metrics)
    write_json(root,'historical/revisions.json',historical)
    write_json(root,'historical/coverage.geojson',collection([feature('1989-reviewed-scope',clip,{'status':'reviewed_with_estimates','year':1989,'source_correction_year':1986,'exact_1989_survey':False,'note':'Strategic 500m profile: source-backed exclusions plus explicitly estimated source-map interpretation; not a complete engineering or cadastral reconstruction'},inv)]))
    sources={'format':'fulda-map-sources','version':1,**info,'build_config':config,'downloads':records,
             'osm_base_timestamp':osm.get('osm3s',{}).get('timestamp_osm_base'),
             'historical_source_catalog':'historical/sources.json','historical_review_metrics':historical_metrics,
             'sources':[
                 {'id':'hvbg-dgm1','url':'https://hvbg.hessen.de/landesvermessung/geotopographie/3d-daten/digitale-gelaendemodelle',
                  'license':'Datenlizenz Deutschland Zero 2.0 (WCS capabilities Fees)','license_url':'https://www.govdata.de/dl-de/zero-2-0',
                  'attribution':'Elevation: Hessische Verwaltung fuer Bodenmanagement und Geoinformation (HVBG), clipped, resampled, transformed',
                  'details':dem_meta},
                 {'id':'osm','url':'https://www.openstreetmap.org/copyright','license':'ODbL 1.0',
                  'license_url':'https://opendatacommons.org/licenses/odbl/1-0/',
                  'attribution':'© OpenStreetMap contributors','epoch':'modern snapshot, not 1989'}],
             'derived_database_license':'ODbL 1.0 for OSM-derived vector, topology and combined rule database',
             'steps':['verify cached inputs','WGS84/ETRS89 to EPSG:32632 with PROJ always_xy; ETRS89-WGS84 default operation has metre-level datum uncertainty, not an epoch correction',
                      'inscribe 500m UTM rectangle in requested bounds; clip before export',
                      'OSM multipolygon assembly including inner rings; no geometry crossing becomes a junction',
                      'simplify shape-only road vertices to 5m tolerance, retaining shared OSM junctions, bridge way endpoints and original segments within 5m of water',
                      'same simplified road segments exported to render GeoJSON and rule graph; bridges only from explicit OSM tags',
                      'land cover polygon area thresholds; elevation/slope from downsampled DGM raster',
                      'apply six official 1986-corrected TK25 sheets (1988/1989 editions); interpret forest/settlement masks; screen roads against source-map ink; apply manual evidence-backed exclusions and corridor reviews',
                      'explicitly distinguish estimated 1989 geometry from source-confirmed dates; no inter-German border in this western slice'],
             'quality':{'rejected_multipolygon_ids':rejected,'historical_review_complete':historical['review_complete'],
                        'exact_1989_reconstruction':False,
                        'road_water_intersections':len(audit),'blocked_crossing_segments':sum(not a['passable'] for a in audit),
                        'known_limitations':['500m major-river cells block all offroad travel, a conservative game abstraction; no intra-cell bank position',
                                             'OSM bridge/culvert tags are modern mapped evidence, not load-rating or 1989 verification',
                                             'conditional access is blocked; turn restrictions and vehicle dimensions await M3',
                                             'unmapped roads/water and historical changes are not inferred']}}
    write_json(root,'sources.json',sources)
    write_json(root,'LICENSES.json',{'osm_derived':'ODbL-1.0','osm_license_url':'https://opendatacommons.org/licenses/odbl/1-0/','hvbg_elevation':'DL-DE-ZERO-2.0','hvbg_license_url':'https://www.govdata.de/dl-de/zero-2-0',
                                   'historical_tk25_raster':'DL-DE-ZERO-2.0','historical_metadata':'CC-BY-SA-4.0','historical_metadata_attribution':'Hessisches Institut für Landesgeschichte (HIL)',
                                   'display_attribution':'© OpenStreetMap contributors | Elevation: HVBG, modified/resampled',
                                   'display_links':['https://www.openstreetmap.org/copyright','https://hvbg.hessen.de/geoinformation/open-data']})
    files={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*')) if p.is_file() and p.name!='manifest.json'}
    manifest=dict(format='fulda-map',version=1,**info,synthetic=False,bounds=config['bounds'],
                  geographic_crs='EPSG:4326',rules_crs='EPSG:32632',vertical_datum=config['vertical_datum'],
                  cell_size_m=size,grid_path='rules/grid.json',
                  coordinate_derivation='OSM WGS84 -> PROJ EPSG:32632 always_xy. HVBG EPSG:25832 -> PROJ -> rule sample; height remains DHHN2016. Grid centre WGS84 derived from same UTM centres. Exact footprint: rules/grid-index.json and vector/coverage.geojson; geographic bounds envelope includes a no-cell margin.',
                  terrain_codes=['plain','forest','town','urban','hills','water'],files=files)
    write_json(root,'manifest.json',manifest)
    load_map(root); service=MapGeoService(root)
    if any(service.cell_at(*c['center_wgs84'])!=c['id'] for c in grid['cells']):
        raise ValueError('Coordinate/cell identity roundtrip failed')
    print(json.dumps({'map_id':info['map_id'],'cells':len(grid['cells']),'road_nodes':len(topology['nodes']),
                      'road_edges':len(topology['edges']),'crossings':len(audit),'files':len(files),
                      'bytes':sum(p.stat().st_size for p in root.rglob('*') if p.is_file())},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    build(args.cache,args.output)
