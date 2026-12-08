/** Presentation-only transforms of M0's filtered DTOs. No World or rule execution. */
export const CONTRACT = '0.2.0-m0.1';
export const statusText = value => ({ready:'就绪',disordered:'失序',retreating:'退却',destroyed:'摧毁'}[value] || value);
const copy = value => structuredClone(value);
const finite = x => typeof x === 'number' && Number.isFinite(x);
const assert = (ok, message) => { if (!ok) throw new Error(message); };
export const collection = (features = []) => ({type: 'FeatureCollection', features});
export const feature = (geometry, properties = {}) => ({type: 'Feature', geometry, properties});
export const point = (coordinates, properties) => feature({type: 'Point', coordinates}, properties);
export const line = (coordinates, properties) => feature({type: 'LineString', coordinates}, properties);
export const position = p => Array.isArray(p) && p.length === 2 && p.every(finite) && Math.abs(p[0]) <= 180 && Math.abs(p[1]) <= 85;

// Same Snyder inverse as M1 coordinates.py. Only display corners are derived here;
// authoritative unit locations always use grid.cells[].center_wgs84 unchanged.
export function utm32ToWgs84(x, y) {
  const A=6378137, E2=0.0066943799901413165, EP=E2/(1-E2), K=.9996;
  const mu=(y/K)/(A*(1-E2/4-3*E2**2/64-5*E2**3/256));
  const e=(1-Math.sqrt(1-E2))/(1+Math.sqrt(1-E2));
  const p=mu+(3*e/2-27*e**3/32)*Math.sin(2*mu)+(21*e**2/16-55*e**4/32)*Math.sin(4*mu)+(151*e**3/96)*Math.sin(6*mu)+(1097*e**4/512)*Math.sin(8*mu);
  const s=Math.sin(p),c=Math.cos(p),t=Math.tan(p),n=A/Math.sqrt(1-E2*s*s),r=A*(1-E2)/(1-E2*s*s)**1.5,T=t*t,C=EP*c*c,d=(x-500000)/(n*K);
  const lat=p-(n*t/r)*(d*d/2-(5+3*T+10*C-4*C*C-9*EP)*d**4/24+(61+90*T+298*C+45*T*T-252*EP-3*C*C)*d**6/720);
  const lon=Math.PI/20+(d-(1+2*T+C)*d**3/6+(5-2*C+28*T-3*C*C+8*EP+24*T*T)*d**5/120)/c;
  return [lon*180/Math.PI,lat*180/Math.PI];
}
export function indexGrid(manifest, grid) {
  assert(manifest.geographic_crs === 'EPSG:4326' && Array.isArray(grid.cells), '地图坐标或网格无效');
  const cells=new Map(), size=manifest.cell_size_m;
  for (const raw of grid.cells) {
    assert(!cells.has(raw.id) && position(raw.center_wgs84), '重复网格或中心坐标无效');
    const cell=copy(raw), [x,y]=cell.center_m, h=size/2;
    if (manifest.rules_crs === 'EPSG:32632') {
      cell.ring=[[x-h,y-h],[x+h,y-h],[x+h,y+h],[x-h,y+h],[x-h,y-h]].map(p=>utm32ToWgs84(...p));
    } else {
      assert(manifest.synthetic === true, '不支持的规则投影');
      // Explicitly synthetic display footprint; not geographic measurement.
      const [lon,lat]=cell.center_wgs84, dx=(size/2)/(111320*Math.cos(lat*Math.PI/180)),dy=(size/2)/111320;
      cell.ring=[[lon-dx,lat-dy],[lon+dx,lat-dy],[lon+dx,lat+dy],[lon-dx,lat+dy],[lon-dx,lat-dy]];
    }
    cells.set(cell.id,cell);
  }
  return cells;
}
export function circle(center, radius, properties = {}, count = 48) {
  assert(position(center) && finite(radius) && radius >= 0 && radius <= 1000000, '范围坐标无效');
  const [lon,lat]=center.map(v=>v*Math.PI/180),d=radius/6371008.8,ring=[];
  for(let i=0;i<=count;i++){
    const b=2*Math.PI*i/count,p=Math.asin(Math.sin(lat)*Math.cos(d)+Math.cos(lat)*Math.sin(d)*Math.cos(b));
    const l=lon+Math.atan2(Math.sin(b)*Math.sin(d)*Math.cos(lat),Math.cos(d)-Math.sin(lat)*Math.sin(p));
    ring.push([l*180/Math.PI,p*180/Math.PI]);
  }
  return feature({type:'Polygon',coordinates:[ring]},properties);
}
const observationKeys=new Set(['contract_version','revision','map_id','map_version','ruleset_id','ruleset_version','clock','observer_side','units','contacts','control','events','deviations','rules','capabilities','integration_status','objectives','depots']);
export function readObservation(input, manifest, cells) {
  assert(input && Object.keys(input).every(k=>observationKeys.has(k)), '只接受 M0 Observation，拒绝 World 或额外私有字段');
  assert(input.contract_version === CONTRACT && ['blue','red','global'].includes(input.observer_side), '观察契约或阵营无效');
  assert(input.map_id === manifest.map_id && input.map_version === manifest.map_version, '观察与地图版本不一致');
  assert(Number.isInteger(input.revision) && input.revision>=0 && input.clock && Number.isInteger(input.clock.phase_index), '观察版本或时钟无效');
  assert(Array.isArray(input.units) && Array.isArray(input.contacts) && Array.isArray(input.events) && input.control && typeof input.control==='object', '观察内容缺失');
  if(input.objectives!==undefined){assert(Array.isArray(input.objectives) && input.objectives.every(o=>cells.has(o.cell_id) && typeof o.id==='string' && Number.isInteger(o.points) && ['blue','red','neutral','unknown'].includes(o.control)), '目标数据无效');}
  if(input.depots!==undefined){assert(Array.isArray(input.depots) && input.depots.every(d=>cells.has(d.cell_id) && ['blue','red'].includes(d.side)), '补给站数据无效');}
  const ids=new Set();
  for(const unit of input.units){
    assert(input.observer_side==='global' || unit.side===input.observer_side, 'Observation 含真实敌方单位，拒绝渲染');
    assert(cells.has(unit.cell_id) && typeof unit.id==='string' && !ids.has(unit.id), '单位引用未知格或重复 ID');
    assert([unit.ap,unit.max_ap,unit.fatigue,unit.organization].every(finite), '单位摘要无效');ids.add(unit.id);
  }
  for(const contact of input.contacts){
    assert(Object.keys(contact).every(k=>['id','position','uncertainty_m','reported_revision'].includes(k)), '接触含未过滤字段');
    assert(typeof contact.id==='string' && position(contact.position) && finite(contact.uncertainty_m) && contact.uncertainty_m>=0 && contact.uncertainty_m<=1000000, '接触位置或误差无效');
  }
  for(const [id,side] of Object.entries(input.control))assert(cells.has(id) && ['blue','red','neutral','unknown'].includes(side), '已知控制数据无效');
  const obs=copy(input);
  obs.events=visibleEvents(obs.events,obs);
  return obs;
}
export function visibleEvents(events, observation) {
  return events.filter(e=>e && typeof e.id==='string' && (e.visibility==='public'||e.visibility===observation.observer_side) && Number.isInteger(e.release_revision) && e.release_revision<=observation.revision && Array.isArray(e.scope) && (e.expires_phase==null || e.expires_phase>observation.clock.phase_index)).map(copy);
}
export function observationLayers(obs, cells) {
  const units=[],contacts=[],uncertainty=[],control=[],fronts=[];
  if(!obs)return {units:collection(),contacts:collection(),uncertainty:collection(),control:collection(),fronts:collection()};
  for(const u of obs.units) units.push(point(cells.get(u.cell_id).center_wgs84,{id:u.id,side:u.side,name:u.name,ap:u.ap,max_ap:u.max_ap,fatigue:u.fatigue,status:u.status,organization:u.organization,label:`${u.name}\nAP ${u.ap}/${u.max_ap} · 疲劳 ${u.fatigue} · ${statusText(u.status)}`,icon:`unit-${u.side}`}));
  for(const c of obs.contacts){contacts.push(point(c.position,{id:c.id,label:`接触 · r${c.reported_revision}`,uncertainty_m:c.uncertainty_m}));uncertainty.push(circle(c.position,c.uncertainty_m,{id:c.id}));}
  const edges=new Map();
  for(const cell of cells.values()){
    const side=obs.control[cell.id] || 'unknown';
    control.push(feature({type:'Polygon',coordinates:[cell.ring]},{cell_id:cell.id,side}));
    for(let i=0;i<4;i++){
      const a=cell.ring[i],b=cell.ring[i+1],key=[a,b].map(p=>p.map(v=>v.toFixed(9)).join(',')).sort().join('|');
      if(!edges.has(key))edges.set(key,[]);edges.get(key).push({a,b,side});
    }
  }
  for(const pair of edges.values()){
    if(pair.length!==2)continue;
    const [a,b]=pair;
    if(a.side===b.side || a.side==='neutral' || b.side==='neutral')continue;
    const uncertain=a.side==='unknown'||b.side==='unknown';
    fronts.push(line([a.a,a.b],{uncertain,meaning:uncertain?'known-control-limit':'reported-control-boundary'}));
  }
  return {units:collection(units),contacts:collection(contacts),uncertainty:collection(uncertainty),control:collection(control),fronts:collection(fronts)};
}
export function previewLayers(preview, obs, cells) {
  if(!preview)return collection();
  assert(obs && preview.revision===obs.revision, '预览已过期');
  assert(typeof preview.executable==='boolean' && Number.isInteger(preview.estimated_ap) && Array.isArray(preview.route), '预览不是 M0 Preview');
  assert(preview.route.every(id=>cells.has(id)), '预览含未知格');
  // Cell centres only: M3 must supply road-port geometry before road-accurate rendering.
  const route=[];for(const id of preview.route)if(!route.includes(id)&&cells.has(id))route.push(id);
  const coords=route.map(id=>cells.get(id).center_wgs84);
  const features=[];
  if(coords.length>1){
    features.push(line(coords,{executable:preview.executable,ap:preview.estimated_ap,requires_approval:preview.requires_approval}));
    features.push(point(coords[0],{executable:preview.executable,ap:preview.estimated_ap}));
    const from=coords[coords.length-2],to=coords[coords.length-1];
    const rad=Math.PI/180,lat1=from[1]*rad,lat2=to[1]*rad,dLon=(to[0]-from[0])*rad;
    const y=Math.sin(dLon)*Math.cos(lat2),x=Math.cos(lat1)*Math.sin(lat2)-Math.sin(lat1)*Math.cos(lat2)*Math.cos(dLon);
    features.push(point(to,{arrow:true,heading:(Math.atan2(y,x)/rad+360)%360,executable:preview.executable}));
  }else if(coords.length){
    features.push(point(coords[0],{executable:preview.executable,ap:preview.estimated_ap}));
  }
  return collection(features);
}
export function cellAt(point, cells) {
  for(const cell of cells.values()){
    const r=cell.ring; let inside=false;
    for(let i=0,j=r.length-1;i<r.length;j=i++)if(((r[i][1]>point[1])!==(r[j][1]>point[1])) && point[0]<(r[j][0]-r[i][0])*(point[1]-r[i][1])/(r[j][1]-r[i][1])+r[i][0])inside=!inside;
    if(inside)return cell.id;
  }
  return null;
}
export function safeAsset(manifest, base, name, origin) {
  assert(typeof name==='string' && !name.includes('..') && !/[\\%?#]/.test(name) && !name.startsWith('/') && Object.hasOwn(manifest.files,name), '地图资源未登记或路径无效');
  const url=new URL(name,base),baseURL=new URL(base,origin);
  assert(url.origin===new URL(origin).origin && url.href.startsWith(baseURL.href), '禁止外部地图资源');return url.href;
}
