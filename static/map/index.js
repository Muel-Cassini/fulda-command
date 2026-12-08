import * as ml from '../vendor/maplibre/maplibre-gl.js';
import {loadMapPackage} from './package.js';
import {collection,point,indexGrid,readObservation,observationLayers,previewLayers,visibleEvents,cellAt,position} from './model.js';
import {buildStyle,emptyStyle,defaultVisibility} from './style.js';
import {attachDisplayDem,isDisplayDemURL,demDiagnostics} from './dem.js';

ml.setWorkerUrl(new URL('../vendor/maplibre/maplibre-gl-worker.js?v=6.17.0',import.meta.url).href);
ml.setWorkerCount(2);
const clone = value => structuredClone(value);
const waitFor=(map,event,signal,timeout=30000)=>new Promise((resolve,reject)=>{
 const clean=()=>{clearTimeout(timer);map.off(event,done);signal?.removeEventListener('abort',abort);};
 const done=()=>{clean();resolve();};
 const abort=()=>{clean();reject(new DOMException('地图已释放','AbortError'));};
 const timer=setTimeout(()=>{clean();reject(new Error(`地图等待 ${event} 超时`));},timeout);
 map.once(event,done);signal?.addEventListener('abort',abort,{once:true});
});
function unitImage(side){
 const canvas=document.createElement('canvas');canvas.width=72;canvas.height=64;const c=canvas.getContext('2d');
 c.fillStyle='#1b2826';c.fillRect(5,10,62,42);c.fillStyle=side==='blue'?'#a8c4ca':'#d3a28f';c.fillRect(9,14,54,34);
 c.strokeStyle='#263732';c.lineWidth=3;c.strokeRect(9,14,54,34);c.beginPath();c.moveTo(10,15);c.lineTo(62,47);c.moveTo(10,47);c.lineTo(62,15);c.stroke();
 c.fillStyle='#f3eed2';c.font='bold 13px sans-serif';c.textAlign='center';c.fillText('II',36,10);
 return c.getImageData(0,0,72,64);
}
function arrowImage(color){
 const canvas=document.createElement('canvas');canvas.width=40;canvas.height=48;const c=canvas.getContext('2d');
 c.fillStyle='#0a0f10';c.strokeStyle='#0a0f10';c.lineWidth=4;
 c.beginPath();c.moveTo(20,3);c.lineTo(37,22);c.lineTo(27,22);c.lineTo(27,44);c.lineTo(13,44);c.lineTo(13,22);c.lineTo(3,22);c.closePath();c.stroke();
 c.fillStyle=color;c.fill();c.strokeStyle='#0a0f10';c.lineWidth=1.5;c.stroke();
 return c.getImageData(0,0,40,48);
}
export async function mount(container,options={}){
 const component=new CampaignMap(container,options);
 try{await component.ready; if(options.mapPackage)await component.setMapPackage(options.mapPackage);return component;}
 catch(error){component.destroy();throw error;}
}
export class CampaignMap {
 constructor(container,{onSelect=()=>{},onTarget=()=>{},onStatus=()=>{}}={}){
  this.container=typeof container==='string'?document.querySelector(container):container;
  if(!this.container)throw new Error('地图容器不存在');
  this.onSelect=onSelect;this.onTarget=onTarget;this.onStatus=onStatus;
  this.cells=new Map();this.selected=new Set();this.visibility={...defaultVisibility};this.errors=[];this.played=new Set();this.destroyed=false;this.generation=0;this.eventFrame=0;this.pendingMoves=[];this.lifetime=new AbortController();
  this.map=new ml.Map({container:this.container,style:emptyStyle(),center:[9.725,50.605],zoom:11.6,minZoom:9,maxZoom:16,maxPitch:65,renderWorldCopies:false,attributionControl:false,canvasContextAttributes:{antialias:true},transformRequest:url=>{
   if(isDisplayDemURL(url))return {url};
   const result=new URL(url,location.href);
   if(result.origin!==location.origin || !['http:','https:'].includes(result.protocol))throw new Error('地图禁止请求外部资源');
   return {url:result.href};
  }});
  this.map.addControl(new ml.NavigationControl({visualizePitch:true}),'top-right');
  this.map.addControl(new ml.ScaleControl({unit:'metric'}),'bottom-left');
  this.attribution=new ml.AttributionControl({compact:true,customAttribution:'Fulda Command · M2'});
  this.map.addControl(this.attribution,'bottom-right');
  this.map.getCanvas().setAttribute('aria-label','战役地图；方向键平移，加减号缩放，Shift 加方向键旋转和倾斜');
  this.map.on('error',e=>{const message=e.error?.message || String(e.error);this.errors.push(message);this.errors=this.errors.slice(-30);this.onStatus({kind:'error',message});});
  this.map.on('click',e=>{
   if(!this.pkg || !this.observation)return;
   const layers=['unit-icon','unit-base','contact'].filter(id=>this.map.getLayer(id));
   const hit=layers.length?this.map.queryRenderedFeatures(e.point,{layers})[0]:null;
   if(hit?.source==='view-units'){
    const id=hit.properties.id,next=e.originalEvent.shiftKey?new Set(this.selected):new Set();
    if(next.has(id))next.delete(id);else next.add(id);this.setSelection([...next]);this.onSelect({unit_ids:[...this.selected],contact_id:null});
   }else if(hit?.source==='view-contacts')this.onSelect({unit_ids:[],contact_id:hit.properties.id});
   else {const cell_id=cellAt([e.lngLat.lng,e.lngLat.lat],this.cells);if(cell_id)this.onTarget({cell_id,position:[...this.cells.get(cell_id).center_wgs84]});}
  });
  this.ready=waitFor(this.map,'load',this.lifetime.signal);
 }
 _alive(){if(this.destroyed)throw new Error('地图已释放');}
 _set(id,data){const s=this.map.getSource('view-'+id);if(s)s.setData(data);}
 _clearView(){
  this.skipEvents();this.observation=null;this.preview=null;this.selected.clear();this.pendingMoves=[];this.played.clear();
  for(const id of ['units','contacts','uncertainty','control','fronts','preview','overlays','events'])this._set(id,collection());
 }
 async setMapPackage(descriptor){
  this._alive();await this.ready;const generation=++this.generation;
  this.abort?.abort();this.abort=new AbortController();this._clearView();this.pkg=null;this.cells=new Map();
  this.onStatus({kind:'loading',message:'正在读取本地地图…'});
  try{
   const pkg=await loadMapPackage({...descriptor,signal:this.abort.signal});
   if(this.destroyed || generation!==this.generation)return false;
   const cells=indexGrid(pkg.manifest,pkg.grid),release=attachDisplayDem(pkg,ml);
   const {style,groups}=buildStyle(pkg,cells);
   this.releaseDem?.();this.releaseDem=release;
   const loaded=waitFor(this.map,'style.load',this.lifetime.signal);this.map.setTerrain(null);this.map.setStyle(style);await loaded;
   if(this.destroyed || generation!==this.generation)return false;
   this.pkg=pkg;this.cells=cells;this.groups=groups;
   this.map.removeControl(this.attribution);
   const attribution=pkg.manifest.synthetic?'合成 fixture · 无实测地图来源':pkg.manifest.map_id==='fulda-huenfeld'?'© OpenStreetMap contributors · HVBG · HIL / TK25':`<a href="${pkg.asset('sources.json')}">地图来源</a>`;
   this.attribution=new ml.AttributionControl({compact:true,customAttribution:attribution});this.map.addControl(this.attribution,'bottom-right');
   for(const side of ['blue','red'])if(!this.map.hasImage('unit-'+side))this.map.addImage('unit-'+side,unitImage(side),{pixelRatio:1});
   for(const [name,color] of [['arrow-blue','#c0e8ff'],['arrow-red','#ff8d4b'],['arrow-retreat','#e3b47d'],['arrow-preview','#e3d49d'],['arrow-attack','#f5dda0']])if(!this.map.hasImage(name))this.map.addImage(name,arrowImage(color),{pixelRatio:1});
   const [w,s,e,n]=pkg.manifest.bounds;
   // maxBounds constrains the viewport, not just its centre. Leave enough room
   // around the portrait theatre to fit its full height on a wide display.
   this.map.setMaxBounds([[w-.35,s-.25],[e+.35,n+.25]]);
   for(const [group,visible] of Object.entries(this.visibility))this.setLayerVisibility(group,visible);
   this.resetCamera();this.onStatus({kind:'ready',message:`${pkg.manifest.map_id} / ${pkg.manifest.map_version}`,cells:cells.size});return true;
  }catch(error){
   if(generation!==this.generation || this.destroyed || error.name==='AbortError')return false;
   this.map.setStyle(emptyStyle());this.releaseDem?.();this.releaseDem=null;this.onStatus({kind:'error',message:error.message});throw error;
  }
 }
 setObservation(input,{replay=false}={}){
  this._alive();if(!this.pkg)throw new Error('先安装地图');
  let obs;try{obs=readObservation(input,this.pkg.manifest,this.cells);}catch(error){this._clearView();throw error;}
  if(this.observation && !replay && this.observation.observer_side===obs.observer_side && obs.revision<this.observation.revision)throw new Error('过期 Observation；回放需显式 replay=true');
  const previous=this.observation,changed=!previous || previous.observer_side!==obs.observer_side || replay || this.replay;
  this.skipEvents();this._set('overlays',collection());this._set('preview',collection());this.preview=null;
  if(changed){this.selected.clear();this.played.clear();}
  this.pendingMoves=!changed&&previous?obs.units.flatMap(u=>{const old=previous.units.find(p=>p.id===u.id);return old&&old.cell_id!==u.cell_id?[{id:u.id,from:old.cell_id,to:u.cell_id}]:[]}):[];
  this.observation=obs;this.replay=replay;
  const data=observationLayers(obs,this.cells);for(const [id,value]of Object.entries(data))this._set(id,value);
  this.setSelection([...this.selected]);
 }
 setSelection(ids){
  this._alive();const own=new Set(this.observation?.units.map(u=>u.id)||[]);
  this.selected=new Set(ids.filter(id=>own.has(id)));
  if(this.map.getLayer('unit-selection'))this.map.setFilter('unit-selection',['in',['get','id'],['literal',[...this.selected]]]);
 }
 showPreview(preview){
  this._alive();try{const data=previewLayers(preview,this.observation,this.cells);this._set('preview',data);this.preview=clone(preview);return true;}
  catch(error){this._set('preview',collection());this.preview=null;throw error;}
 }
 /** Renderer-local optional adapter. Caller supplies already-filtered geometry;
  * no range, battle eligibility or historical boundary is computed here. */
 showOverlays({revision,features=[]}){
  this._alive();if(!this.observation || revision!==this.observation.revision)throw new Error('叠加视图已过期');
  for(const f of features){
   if(!['support','battle','battle-focus','battle-participant','historical-boundary','objective','depot','arrow','arrow-head','event'].includes(f.properties?.kind))throw new Error('不支持的表现叠加');
   if(['battle','battle-focus','battle-participant','objective','depot','arrow-head','event'].includes(f.properties.kind) && (f.geometry?.type!=='Point'||!position(f.geometry.coordinates)))throw new Error('叠加位置无效');
   if(['support','historical-boundary','arrow'].includes(f.properties.kind) && !['LineString','Polygon'].includes(f.geometry?.type))throw new Error('范围形状无效');
   const coords=f.geometry.type==='Polygon'?f.geometry.coordinates.flat():f.geometry.type==='LineString'?f.geometry.coordinates:[f.geometry.coordinates];
   if(!coords.every(position))throw new Error('叠加坐标无效');
  }
  this._set('overlays',collection(clone(features)));
 }
 playEvents(events,{duration=1100}={}){
  this._alive();this.skipEvents();if(this.replay || !this.observation)return Promise.resolve({played:0});
  // Only IDs already present in the installed, filtered Observation are accepted.
  // Ignore supplied effects/coordinates: a forged receipt cannot add information.
  const wanted=new Set(events.map(e=>e.id)),canonical=visibleEvents(this.observation.events,this.observation).filter(e=>wanted.has(e.id)&&!this.played.has(e.id));
  const points=[];
  for(const event of canonical){
   this.played.add(event.id);
   for(const id of event.scope)if(this.cells.has(id))points.push(point(this.cells.get(id).center_wgs84,{event_id:event.id,kind:event.kind}));
   if(/move|movement/.test(event.kind))for(const move of this.pendingMoves)if(event.scope.includes(move.to))points.push(point(this.cells.get(move.from).center_wgs84,{event_id:event.id,kind:'departure-ghost'}));
  }
  this.pendingMoves=[];if(this.played.size>10000)this.played=new Set([...this.played].slice(-5000));
  if(!points.length)return Promise.resolve({played:canonical.length});
  this._set('events',collection(points));
  const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
  if(reduce){this._set('events',collection());return Promise.resolve({played:canonical.length});}
  const started=performance.now();duration=Math.max(100,Math.min(duration,5000));
  return new Promise(resolve=>{
   this.finishAnimation=()=>resolve({played:canonical.length});
   const tick=now=>{
    if(this.destroyed)return;
    const t=Math.min(1,(now-started)/duration);
    if(this.map.getLayer('event-ring')){this.map.setPaintProperty('event-ring','circle-radius',12+28*t);this.map.setPaintProperty('event-ring','circle-opacity',.22*(1-t));this.map.setPaintProperty('event-ring','circle-stroke-opacity',1-t);}
    if(t<1)this.eventFrame=requestAnimationFrame(tick);else this.skipEvents();
   };this.eventFrame=requestAnimationFrame(tick);
  });
 }
 skipEvents(){
  cancelAnimationFrame(this.eventFrame);this.eventFrame=0;this._set('events',collection());
  if(this.finishAnimation){const done=this.finishAnimation;this.finishAnimation=null;done();}
 }
 setLayerVisibility(group,visible){
  this._alive();if(!Object.hasOwn(defaultVisibility,group))throw new Error('未知图层');
  this.visibility[group]=Boolean(visible);if(!this.pkg)return;
  if(group==='terrain'){
   this.map.setTerrain(visible&&this.pkg.terrain?{source:'dem',exaggeration:1.25}:null);
   if(this.map.getLayer('hillshade'))this.map.setLayoutProperty('hillshade','visibility',visible?'visible':'none');return;
  }
  for(const id of this.groups[group]||[])if(this.map.getLayer(id))this.map.setLayoutProperty(id,'visibility',visible?'visible':'none');
 }
 resetCamera({oblique=false}={}){
  this._alive();if(!this.pkg)return;const [w,s,e,n]=this.pkg.manifest.bounds;
  this.map.fitBounds([[w,s],[e,n]],{padding:38,bearing:oblique?-18:0,pitch:oblique?52:0,duration:0});
  if(oblique)this.map.jumpTo({zoom:this.map.getZoom()+.55});
 }
 focusUnit(id){const unit=this.observation?.units.find(u=>u.id===id);if(unit)this.map.easeTo({center:this.cells.get(unit.cell_id).center_wgs84,zoom:13.3,duration:400});}
 focusCell(id,{zoom=12.9,duration=600}={}){const cell=this.cells.get(id);if(cell)this.map.easeTo({center:cell.center_wgs84,zoom,duration});}
 cellCenter(id){const cell=this.cells.get(id);return cell?[...cell.center_wgs84]:null;}
 cellAt(coordinates){return cellAt(coordinates,this.cells);}
 resize(){this._alive();this.map.resize();}
 diagnostics(){
  return {sdk:ml.getVersion(),destroyed:this.destroyed,map_id:this.pkg?.manifest.map_id,map_version:this.pkg?.manifest.map_version,cells:this.cells.size,observer_side:this.observation?.observer_side,revision:this.observation?.revision,replay:this.replay||false,selected:[...this.selected],errors:[...this.errors],sources:this.destroyed?0:Object.keys(this.map.getStyle()?.sources||{}).length,canvas_count:this.container.querySelectorAll('canvas').length,dem:demDiagnostics()};
 }
 destroy(){
  if(this.destroyed)return;this.abort?.abort();this.lifetime.abort();this.generation++;this.skipEvents();this.map.remove();this.releaseDem?.();this.releaseDem=null;this.pkg=null;this.cells.clear();this.observation=null;this.selected.clear();this.destroyed=true;
 }
}
