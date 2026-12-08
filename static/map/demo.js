import {mount} from './index.js';
import {loadMapPackage} from './package.js';
import {defaultVisibility} from './style.js';
import {makeDemo} from './demo-fixture.js';
import {statusText} from './model.js';
const $=id=>document.getElementById(id),seed=await (await fetch('/map/fixtures/observation-blue.json')).json();
let component,fixture,scene='real',replay=false,busy=false,qaReport={};
const layerNames={terrain:'起伏地形',landcover:'历史地表',water:'河流湖泊',roads:'1989 道路',places:'聚落地名',history:'历史参考图',grid:'规则网格',control:'已知控制',contacts:'不确定接触',units:'部队棋子'};
for(const [key,label]of Object.entries(layerNames)){
 const row=document.createElement('label'),box=document.createElement('input');box.type='checkbox';box.checked=defaultVisibility[key];box.dataset.layer=key;
 box.addEventListener('change',()=>component?.setLayerVisibility(key,box.checked));row.append(box,document.createTextNode(label));$('layers').append(row);
}
function status({kind,message}){$('status').textContent=message;$('status').classList.toggle('error',kind==='error');}
function selection({unit_ids,contact_id}){
 for(const row of $('roster').querySelectorAll('button'))row.setAttribute('aria-pressed',String(unit_ids.includes(row.dataset.unit)));
 if(contact_id){const c=component.observation.contacts.find(c=>c.id===contact_id);$('inspect').textContent=`接触 ${contact_id} · 报告 r${c.reported_revision} · 误差 ${c.uncertainty_m} m`;}
 else $('inspect').textContent=unit_ids.length?`已选择 ${unit_ids.length} 个本方单位；点击规则格查看目标位置`:'选择棋子，或点击一个规则格';
}
function target({cell_id,position}){
 const cell=component.cells.get(cell_id);$('inspect').textContent=`${cell_id} · ${position.map(v=>v.toFixed(5)).join(', ')} · ${cell.terrain} · 高程 ${Math.round(cell.elevation_m)} m`;
}
function roster(){
 $('roster').replaceChildren();const obs=component.observation;
 for(const u of obs?.units||[]){
  const b=document.createElement('button');b.className='unit-row';b.dataset.unit=u.id;b.setAttribute('aria-pressed','false');
  const icon=document.createElement('span');icon.className='unit-symbol';icon.textContent='×';icon.setAttribute('aria-hidden','true');
  const text=document.createElement('span');text.className='unit-text';const name=document.createElement('strong');name.textContent=u.name;
  const small=document.createElement('small');small.textContent=`AP ${u.ap}/${u.max_ap} · 疲劳 ${u.fatigue} · ${statusText(u.status)}`;text.append(name,small);b.append(icon,text);
  b.onclick=ev=>{let ids=ev.shiftKey?[...component.selected]:[];ids=ids.includes(u.id)?ids.filter(id=>id!==u.id):[...ids,u.id];component.setSelection(ids);selection({unit_ids:ids});component.focusUnit(u.id);};$('roster').append(b);
 }
 $('sideLabel').textContent=obs?.observer_side?.toUpperCase()||'—';
 $('revision').textContent=obs?`${replay?'REPLAY':'OBS'} r${obs.revision} / ${obs.units.length} OWN`:'';
}
async function install(next){
 if(busy)return;busy=true;scene=next;replay=false;$('scene').disabled=true;
 try{
  const live=next==='live'?await (await fetch('/api/v2/state')).json():null;
  const descriptor=next==='real'?{mapId:'fulda-huenfeld',mapVersion:'0.2.0-m1'}:next==='fixture'?{mapId:'m0-synthetic',mapVersion:'0.1.0'}:{mapId:live.map_id,mapVersion:live.map_version};
  await component.setMapPackage(descriptor);
  if(next==='real'){fixture=makeDemo(seed,component.pkg);component.setObservation(fixture.obs);}
  else {const obs=live||seed;component.setObservation(obs);fixture=null;}
  for(const [key,visible]of Object.entries(component.visibility)){const box=$('layers').querySelector(`[data-layer="${key}"]`);if(box)box.checked=visible;}
  $('hint').textContent=next==='real'?'真实地理 + 合成部署/控制/接触；支援范围与交战点也仅为表现示例。':'M0 共享 Observation；只读操作，未提交行动。';
  $('viewTitle').textContent=next==='real'?'富尔达 · 真实地理 / 合成态势':'M0 · 合成规则网格';
  $('epoch').textContent=next==='real'?'历史图 1986 修订 · 1988/89 发行 · 含估计':'合成 fixture · 无历史测绘或实测高程';
  for(const id of ['preview','events','replay'])$(id).disabled=!fixture;
  roster();component.resetCamera({oblique:next==='real'});
 }catch(error){status({kind:'error',message:error.message});}finally{busy=false;$('scene').disabled=false;}
}
component=await mount('#map',{onSelect:selection,onTarget:target,onStatus:status});
$('scene').onchange=()=>install($('scene').value);
$('oblique').onclick=()=>component.resetCamera({oblique:true});$('north').onclick=()=>component.resetCamera();
$('rotate').onclick=()=>component.map.easeTo({bearing:component.map.getBearing()+45,duration:400});
$('preview').onclick=()=>{if(!fixture)return;component.showPreview(fixture.preview);component.showOverlays({revision:component.observation.revision,features:fixture.overlays});$('hint').textContent='合成表现示例：预览不可执行；线连接规则格心，支援圈为演示值。';};
$('events').onclick=async()=>{if(!fixture)return;component.setObservation(fixture.frame,{replay:true});component.setObservation(fixture.obs);replay=false;roster();await component.playEvents(fixture.obs.events);$('hint').textContent='已读取保存事件；位置更新提示结束，规则状态与 revision 未推进。';};
$('skip').onclick=()=>component.skipEvents();
$('replay').onclick=()=>{if(!fixture)return;replay=!replay;component.setObservation(replay?fixture.frame:fixture.obs,{replay:true});roster();$('hint').textContent=replay?'保存帧 r1；不重算、不播放实时事件。':'返回保存帧 r2；未重新运行规则。';};
$('compact').onclick=()=>{document.body.classList.toggle('compact');component.resize();};
async function saveQA(){
 $('qaResult').textContent=JSON.stringify(qaReport,null,2);
 // Only the explicit development runner implements this endpoint; production has no write API here.
 if(new URLSearchParams(location.search).get('qa')==='1')await fetch('/__m2/qa',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(qaReport)}).catch(()=>{});
}
const check=(ok,name)=>{if(!ok)throw new Error(name);};
const idle=()=>new Promise(resolve=>{if(component.map.loaded())return resolve();const timer=setTimeout(resolve,12000);component.map.once('idle',()=>{clearTimeout(timer);resolve();});});
$('qa').onclick=async()=>{
 if(busy)return;busy=true;$('qa').disabled=true;const results=[];
 const test=async(name,fn)=>{try{await fn();results.push({name,ok:true});}catch(e){results.push({name,ok:false,error:e.message});}qaReport.component=results;await saveQA();};
 try{
  await test('真实地图 / 固定 SDK',()=>{check(component.pkg.manifest.map_id==='fulda-huenfeld','先选择真实地图');check(component.diagnostics().sdk==='6.17.0','SDK version');check(component.cells.size===1147,'grid count');});
  await test('俯视总览覆盖完整战区',()=>{component.resetCamera();const [w,s,e,n]=component.pkg.manifest.bounds,b=component.map.getBounds();check(b.contains([w,s])&&b.contains([e,n]),'overview clipped by camera bounds');});
  await test('选择只保留本方 ID',()=>{component.setSelection(['demo-blue-1','secret-enemy']);check(component.selected.size===1,'selection leak');});
  await test('过期预览拒绝并清除',()=>{let rejected=false;try{component.showPreview({...fixture.preview,revision:999});}catch{rejected=true;}check(rejected&&!component.preview,'stale preview');});
  await test('拒绝 World 字段并清除旧态势',()=>{let rejected=false;try{component.setObservation({...fixture.obs,stocks:{red:{secret:99}}});}catch{rejected=true;}check(rejected&&!component.observation,'World accepted');component.setObservation(fixture.obs);});
  await test('拒绝真实敌方单位',()=>{const raw=structuredClone(fixture.obs);raw.units[0].side='red';let rejected=false;try{component.setObservation(raw);}catch{rejected=true;}check(rejected&&!component.observation,'enemy accepted');component.setObservation(fixture.obs);});
  await test('观察地图版本不符拒绝',()=>{let rejected=false;try{component.setObservation({...fixture.obs,map_version:'wrong'});}catch{rejected=true;}check(rejected&&!component.observation,'version accepted');component.setObservation(fixture.obs);});
  await test('换阵营清除选择/预览/叠加',()=>{component.setSelection(['demo-blue-1']);const red=structuredClone(fixture.obs);red.observer_side='red';red.units=[];red.contacts=[];red.events=[];component.setObservation(red);check(component.selected.size===0 && !component.preview,'perspective stale');component.setObservation(fixture.obs);});
  await test('保存帧不推进 revision / 不播放事件',async()=>{component.setObservation(fixture.frame,{replay:true});const r=await component.playEvents(fixture.obs.events);check(r.played===0&&component.observation.revision===1,'replay mutation');component.setObservation(fixture.obs);});
  await test('事件去重、跳过及伪造 scope 不采用',async()=>{const events=structuredClone(fixture.obs.events);events[0].scope=['secret-cell'];const p=component.playEvents(events,{duration:3000});component.skipEvents();await p;const second=await component.playEvents(events);check(second.played===0&&component.eventFrame===0,'duplicate event');check(component.observation.revision===2,'animation changed revision');});
  await test('历史参考图四分 / 同源加载',async()=>{component.setLayerVisibility('history',true);await idle();check(component.pkg.history.images.length===4,'panels');for(const i of component.pkg.history.images)check(component.map.isSourceLoaded(i.id),'history not loaded');component.setLayerVisibility('history',false);});
  await test('地形与实际覆盖遮罩',async()=>{component.setLayerVisibility('terrain',true);await idle();check(component.map.getTerrain()?.source==='dem','terrain missing');check(Boolean(component.map.getLayer('outside-mask')),'mask missing');const h=component.map.queryTerrainElevation([9.725,50.605]);check(Number.isFinite(h)&&h>100&&h<1000,'DEM not loaded');check(component.diagnostics().dem.filled_pixels>0,'NoData margin not padded');qaReport.elevation_sample_m=h;});
  await test('释放场景和重新挂载',async()=>{const old=component;old.destroy();check(old.diagnostics().canvas_count===0,'canvas leaked');check(old.diagnostics().dem.registered_tiles===0,'DEM cache retained');component=await mount('#map',{onSelect:selection,onTarget:target,onStatus:status});await component.setMapPackage({mapId:'m0-synthetic',mapVersion:'0.1.0'});component.setObservation(seed);check(component.cells.size===3&&!component.pkg.terrain,'fixture contaminated');await component.setMapPackage({mapId:'fulda-huenfeld',mapVersion:'0.2.0-m1'});fixture=makeDemo(seed,component.pkg);component.setObservation(fixture.obs);check(component.diagnostics().canvas_count===1,'canvas duplicate');});
  await idle();
  await test('切换后 SDK 无错误且仅一个画布',()=>{check(component.errors.length===0,component.errors.join('; '));check(component.diagnostics().canvas_count===1,'canvas duplicate');});
  roster();component.resetCamera({oblique:true});
  const resources=performance.getEntriesByType('resource').filter(r=>/^https?:/.test(r.name));
  qaReport.local_only={external_resources:resources.filter(r=>new URL(r.name).origin!==location.origin).map(r=>r.name),model_or_mutating_campaign_requests:resources.filter(r=>/\/api\/(?:v2\/(?:actions|action-preview|save|scenario)|advice|advance|test|adjudicate)/.test(new URL(r.name).pathname)).map(r=>r.name),resource_count:resources.length};
  qaReport.component_passed=results.filter(r=>r.ok).length;qaReport.component_total=results.length;qaReport.diagnostics=component.diagnostics();qaReport.user_agent=navigator.userAgent;
 }finally{busy=false;$('qa').disabled=false;await saveQA();}
};
$('perf').onclick=async()=>{
 if(busy)return;busy=true;$('perf').disabled=true;
 try{
  $('qaDetails').open=false;$('viewTitle').scrollIntoView({block:'nearest'});
  component.resetCamera({oblique:true});await idle();const frames=[],start=performance.now(),map=component.map;
  const record=()=>frames.push(performance.now());map.on('render',record);
  map.easeTo({bearing:map.getBearing()+60,duration:5000,easing:t=>t,essential:true});
  await new Promise(resolve=>setTimeout(resolve,5100));map.off('render',record);
  if(frames.length<2)throw new Error('没有取得足够地图渲染帧');
  const intervals=frames.slice(1).map((t,i)=>t-frames[i]).sort((a,b)=>a-b),seconds=(frames.at(-1)-frames[0])/1000;
  const gl=map.getCanvas().getContext('webgl2'),ext=gl?.getExtension('WEBGL_debug_renderer_info');
  qaReport.performance={test:'5 s continuous 60-degree camera rotation, pitch 52, terrain 1.25x, history off',render_frames:frames.length,render_fps:Math.round((frames.length-1)/seconds*10)/10,p95_render_interval_ms:Math.round((intervals[Math.floor(intervals.length*.95)]||0)*10)/10,elapsed_ms:Math.round(performance.now()-start),css_viewport:[map.getCanvas().clientWidth,map.getCanvas().clientHeight],device_pixel_ratio:devicePixelRatio,gpu:ext?gl.getParameter(ext.UNMASKED_RENDERER_WEBGL):'unavailable',cpu_logical_cores:navigator.hardwareConcurrency,grid_cells:component.cells.size,road_segments:38102,own_units:component.observation?.units.length,contacts:component.observation?.contacts.length,user_agent:navigator.userAgent};
  qaReport.performance.camera_end={center:map.getCenter().toArray(),zoom:map.getZoom(),pitch:map.getPitch(),bearing:map.getBearing()};
  $('hint').textContent=`本机当前视角实测 ${qaReport.performance.render_fps} fps；仅代表本次演示与浏览器环境。`;
  component.resetCamera({oblique:true});
  if(new URLSearchParams(location.search).get('qa')==='1'){
   map.once('render',async()=>{try{await fetch('/__m2/map-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({png:map.getCanvas().toDataURL('image/png')})});}catch{}});map.triggerRepaint();
  }
 }finally{busy=false;$('perf').disabled=false;await saveQA();}
};
window.addEventListener('pagehide',()=>component.destroy());
await install('real');
