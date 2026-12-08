"""Offline historical evidence raster, coarse land cover and road-map matching.

Raster classification is explicitly an estimate, never object-level historical
certification. Manual, source-backed exclusions take precedence over matching.
"""
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image,ImageFilter,ImageDraw,ImageFont
import rasterio
from rasterio.enums import Resampling
from rasterio.features import shapes
from rasterio.transform import from_origin,from_bounds
from rasterio.warp import reproject
from shapely.geometry import shape,mapping,box
from shapely.ops import transform
from pyproj import Transformer
from scipy.ndimage import maximum_filter,minimum_filter,uniform_filter


class HistoricalRaster:
    def __init__(self,cache):
        self.root=Path(cache)/'history'
        self.catalog=json.loads((self.root/'catalog.json').read_text())
        self.res=4
        self.extent=[543500,5597000,559000,5615500]
        self.transform=from_origin(543500,5615500,self.res,self.res)
        self.width,self.height=3875,4625
        self.rgba=np.zeros((4,self.height,self.width),dtype='uint8')
        self.sheet_index=np.zeros((self.height,self.width),dtype='uint16')
        for record in self.catalog['sheets']:
            if record.get('crop_processor_version')!=2:
                raise ValueError('Historical crop processor version mismatch')
            path=self.root/record['crop_path']
            if hashlib.sha256(path.read_bytes()).hexdigest()!=record['crop_sha256']:
                raise ValueError('Historical crop checksum mismatch')
            with rasterio.open(path) as src:
                data=src.read()
                col,row=(~self.transform)*(src.bounds.left,src.bounds.top)
                col,row=round(col),round(row)
                h,w=data.shape[1:]
                if col<0 or row<0 or col+w>self.width or row+h>self.height:
                    raise ValueError('Historical crop outside selected theatre')
                valid=data[3]>0
                view=self.rgba[:,row:row+h,col:col+w]
                view[:,valid]=data[:,valid]
                self.sheet_index[row:row+h,col:col+w][valid]=record['sheet']
        valid=self.rgba[3]>0
        # Fill at most one source pixel at sheet seams using an adjacent pixel.
        # Do not substitute modern geography for an uncovered historical cell.
        original=self.rgba.copy();original_index=self.sheet_index.copy();original_valid=valid.copy()
        for dy,dx in [(0,1),(0,-1),(1,0),(-1,0)]:
            neighbor=np.roll(original,(dy,dx),axis=(1,2))
            index=np.roll(original_index,(dy,dx),axis=(0,1))
            fill=(~original_valid)&(neighbor[3]>0)
            if dy>0: fill[:dy]=False
            if dy<0: fill[dy:]=False
            if dx>0: fill[:,:dx]=False
            if dx<0: fill[:,dx:]=False
            self.rgba[:,fill]=neighbor[:,fill];self.sheet_index[fill]=index[fill]
            valid=self.rgba[3]>0
        self.coverage_fraction=float(valid.mean())
        if self.coverage_fraction<.995:
            raise ValueError('Historical source coverage incomplete: '+str(self.coverage_fraction))
        rgb=self.rgba[:3].astype('int16');r,g,b=rgb
        green=(g-r>6)&(g-b>12)&(g>85)&valid
        # Closing fills map text/contours within forest colour regions.
        self.forest=minimum_filter(maximum_filter(green,size=5),size=5)&valid
        neutral=(rgb.max(axis=0)-rgb.min(axis=0)<28)&(rgb.mean(axis=0)<115)&valid
        density=uniform_filter(neutral.astype('float32'),size=13,mode='constant')
        core=(density>=.2)&(~self.forest)&valid
        # Remove narrow roads, labels and line symbols before making a coarse
        # settlement envelope; their black ink is not an urban land-use class.
        core=maximum_filter(minimum_filter(core,size=7),size=7)
        # Neighbourhood envelope, not individual buildings. 4m pixels; 40m halo.
        self.town=maximum_filter(core,size=21)
        self.town &= (~self.forest)&valid
        black=(rgb.max(axis=0)-rgb.min(axis=0)<38)&(rgb.mean(axis=0)<145)&valid
        self.road_ink=maximum_filter(black,size=11)

    def sample(self,x,y,array=None):
        col,row=(~self.transform)*(x,y)
        col,row=int(col),int(row)
        if not (0<=col<self.width and 0<=row<self.height): return None
        return (self.sheet_index if array is None else array)[row,col]

    def cell_details(self,x,y,size=500):
        col0,row0=(~self.transform)*(x-size/2,y+size/2)
        col1,row1=(~self.transform)*(x+size/2,y-size/2)
        selection=np.s_[max(0,int(row0)):min(self.height,math.ceil(row1)),max(0,int(col0)):min(self.width,math.ceil(col1))]
        valid=self.rgba[3][selection]>0
        if valid.size==0 or valid.mean()<.98:
            raise ValueError('Historical rule cell source coverage incomplete')
        return {'forest':round(float(self.forest[selection][valid].mean()),4),
                'town':round(float(self.town[selection][valid].mean()),4),
                'source_sheets':sorted(int(s) for s in np.unique(self.sheet_index[selection]) if s),
                'source_coverage_fraction':round(float(valid.mean()),4)}

    def road_match(self,edge,nodes):
        a=nodes[edge['from_node']]['position_m'];b=nodes[edge['to_node']]['position_m']
        count=max(2,math.ceil(edge['length_m']/12)+1)
        scores=[];sheets=set()
        for i in range(count):
            t=i/(count-1);x=a[0]*(1-t)+b[0]*t;y=a[1]*(1-t)+b[1]*t
            value=self.sample(x,y,self.road_ink)
            if value is not None:
                scores.append(bool(value));sheets.add(int(self.sample(x,y)))
        return round(sum(scores)/len(scores),3) if scores else 0,sorted(s for s in sheets if s)

    def polygons(self):
        result=[]
        for terrain,mask in [('forest',self.forest),('town',self.town)]:
            # Remove tiny glyph fragments. Geometry is display-only; rule area
            # fractions come directly from the same 4m source mask.
            for geo,value in shapes(mask.astype('uint8'),mask=mask,transform=self.transform):
                if value!=1:continue
                poly=shape(geo)
                if poly.area<2500:continue
                result.append({'id':f'hist-1986-{terrain}-{len(result):05}',
                               'geometry':poly.simplify(8,preserve_topology=True),
                               'terrain':terrain,'tags':{'method':'colour/density extraction from official TK25',
                                 'historical_status':'reasonable_estimate','source_epoch':1986,'target_year':1989}})
        return result

    def export(self,root,write_json):
        root=Path(root);(root/'historical').mkdir(exist_ok=True)
        bounds=[9.61,50.52,9.84,50.69]
        forward=Transformer.from_crs(4326,3857,always_xy=True)
        west,south=forward.transform(bounds[0],bounds[1]);east,north=forward.transform(bounds[2],bounds[3])
        width,height=math.ceil((east-west)/6),math.ceil((north-south)/6)
        affine=from_bounds(west,south,east,north,width,height)
        dst=np.zeros((4,height,width),dtype='uint8')
        for band in range(4):
            reproject(self.rgba[band],dst[band],src_transform=self.transform,src_crs=25832,
                      dst_transform=affine,dst_crs=3857,resampling=Resampling.nearest if band==3 else Resampling.bilinear)
        inverse=Transformer.from_crs(3857,4326,always_xy=True)
        panels=[]
        for row in range(2):
            for col in range(2):
                x0,x1=col*width//2,(col+1)*width//2
                y0,y1=row*height//2,(row+1)*height//2
                url=f'historical/reference-{row}-{col}.webp'
                Image.fromarray(dst[:,y0:y1,x0:x1].transpose(1,2,0)).save(root/url,lossless=True,method=4)
                corners=[affine*(x0,y0),affine*(x1,y0),affine*(x1,y1),affine*(x0,y1)]
                panels.append({'id':f'history-r{row}c{col}','type':'image','url':url,
                               'width':x1-x0,'height':y1-y0,
                               'coordinates':[list(inverse.transform(*point)) for point in corners]})
        for stale in ['reference.png','reference.webp']:
            path=root/'historical'/stale
            if path.is_file():path.unlink()
        write_json(root,'historical/source.json',{'format':'fulda-historical-raster','version':1,'images':panels,
            'compression':'lossless WebP; 2x2 panels keep each texture below 4096px',
            'source_crs':'EPSG:25832','display_crs':'EPSG:3857','target_year':1989,
            'geometry_correction_year':1986,'edition_years':[1988,1989],
            'exact_1989_survey':False,'coverage_fraction':self.coverage_fraction,
            'boundary_warning':'Red source lines are historical municipal/administrative boundaries, never a battle front or inter-German border in this western theatre.',
            'attribution':'Historical TK25: Hessisches Landesvermessungsamt / HIL, DL-DE-ZERO-2.0; clipped, reprojected; 1986 corrections, 1988/1989 editions.'})
        catalog=dict(self.catalog)
        for record in catalog['sheets']:
            record.pop('source_profile',None)
        write_json(root,'historical/sources.json',catalog)
        # An overview plus six detailed, labelled review zones.
        image=Image.fromarray(self.rgba.transpose(1,2,0)).convert('RGB')
        (root/'preview').mkdir(exist_ok=True)
        image.resize((1162,1388)).save(root/'preview/historical-overview.png')


def apply_raster_review(grid,index,topology,historical):
    for cell in grid['cells']:
        detail=historical.cell_details(*cell['center_m'])
        old=index['terrain_details'][cell['id']]
        old['modern_landcover_fractions']=dict(old['landcover_fractions'])
        old['landcover_fractions'].update(forest=detail['forest'],town=detail['town'])
        old.update(historical_status='reasonable_estimate',historical_source_sheets=detail['source_sheets'],
                   historical_coverage=detail['source_coverage_fraction'],
                   historical_method='1986 TK25 forest colour / settlement density; 1988-1989 editions; coarse 500m interpretation')
        water=old['landcover_fractions'].get('water',0)
        cell['terrain']='water' if water>=.5 else 'town' if detail['town']>=.25 else 'forest' if detail['forest']>=.35 else 'hills' if old['slope_deg']>=6 else 'plain'
    matches={}
    for edge in topology['edges']:
        score,sheets=historical.road_match(edge,topology['nodes'])
        edge.update(historical_status='reasonable_estimate',historical_source_sheets=sheets,
                    historical_map_match=score,historical_visible=score>=.5,
                    historical_period_status='estimated_present' if score>=.5 else 'uncertain',
                    historical_method='black map ink within 20m; automatic evidence screening, not manual certification')
        if score<.5:
            edge['passable']=False
            edge['blocked_reasons']=sorted(set(edge['blocked_reasons']+['historical_map_support_insufficient']))
            edge['historical_status']='insufficient_evidence'
        matches[edge['id']]=score
    return {'source_coverage_fraction':historical.coverage_fraction,
            'roads_with_map_support':sum(e['historical_map_match']>=.5 for e in topology['edges']),
            'roads_insufficient_evidence':sum(e['historical_map_match']<.5 for e in topology['edges']),
            'method_warning':'Automatic raster evidence is a reasonable estimate, never confirmed-source object geometry.'}
