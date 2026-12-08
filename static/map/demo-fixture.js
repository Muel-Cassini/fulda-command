import {circle,point} from './model.js';
/** Synthetic DISPLAY fixture on M1 geography. Never a scenario or a World. */
export function makeDemo(seed,pkg){
 const obs=structuredClone(seed),cells=pkg.grid.cells;
 const near=([lon,lat])=>cells.reduce((a,b)=>Math.hypot(a.center_wgs84[0]-lon,(a.center_wgs84[1]-lat)*1.55)<Math.hypot(b.center_wgs84[0]-lon,(b.center_wgs84[1]-lat)*1.55)?a:b);
 const anchors=[[9.695,50.559],[9.735,50.579],[9.685,50.604],[9.733,50.623],[9.749,50.664],[9.651,50.645],[9.797,50.636],[9.777,50.545],[9.64,50.574]];
 const labels=['第 1 装甲营','第 2 装甲营','第 3 机械化营','第 4 机械化营','侦察营','战区预备队','第 2 侦察队','炮兵支援群','后勤支援营'];
 obs.map_id=pkg.manifest.map_id;obs.map_version=pkg.manifest.map_version;obs.revision=2;obs.integration_status='synthetic-fixture';
 obs.units=anchors.slice(0,pkg.manifest.synthetic?1:9).map((a,i)=>({...structuredClone(seed.units[0]),id:`demo-blue-${i+1}`,name:labels[i],cell_id:near(a).id,ap:4-i%3,fatigue:i*6,status:i===8?'disordered':'ready',reported_revision:2}));
 obs.control={};
 for(const cell of cells){const [lon,lat]=cell.center_wgs84;obs.control[cell.id]=lon<9.75?'blue':lon<9.775&&lat>50.575?'red':'unknown';}
 obs.contacts=pkg.manifest.synthetic?[]:[{id:'demo-contact-1',position:[9.779,50.603],uncertainty_m:850,reported_revision:1},{id:'demo-contact-2',position:[9.796,50.665],uncertainty_m:1200,reported_revision:1}];
 const moving=obs.units[0],destination=cells.find(c=>c.id===moving.cell_id);
 const previous=destination.neighbors.map(id=>cells.find(c=>c.id===id)).find(Boolean)||destination;
 obs.events=[{id:'demo-committed-move',kind:'move',clock:structuredClone(obs.clock),scope:[moving.cell_id],visibility:'blue',release_revision:2,expires_phase:1,effects:{},caused_by:'demo-command',summary:'合成保存事件：本方位置报告已更新'}];
 const frame=structuredClone(obs);frame.revision=1;frame.events=[];frame.units[0].cell_id=previous.id;frame.units.forEach(u=>u.reported_revision=1);
 const route=[previous.id,destination.id];
 const preview={command_id:'demo-preview',revision:obs.revision,executable:false,estimated_ap:2,route,known_risks:['合成预览，只显示格心示意；没有生产移动规则或道路端口路线'],requires_approval:true};
 const overlays=pkg.manifest.synthetic?[]:[circle(cells.find(c=>c.id===obs.units[7].cell_id).center_wgs84,2200,{kind:'support'}),point([9.764,50.61],{kind:'battle'})];
 return {obs,frame,preview,overlays};
}
