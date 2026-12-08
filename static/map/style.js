import {collection,feature} from './model.js';
export const GROUPS={history:[],landcover:['forest','settlement'],water:['water-fill','water-line'],roads:['road-casing','road','road-blocked'],places:['place-label'],grid:['grid'],control:['control','front-known','front-uncertain'],contacts:['uncertainty-fill','uncertainty-line','contact','contact-label'],units:['unit-selection','unit-base','unit-icon','unit-label'],overlays:['support-fill','support-line','battle','battle-focus','battle-participant','objective','depot','historical-boundary','arrow-line','arrow-head','event-marker'],preview:['preview-line','preview-point','preview-arrow'],events:['event-ring']};
export const defaultVisibility={history:false,landcover:true,water:true,roads:true,places:true,grid:false,control:true,contacts:true,units:true,overlays:true,preview:true,events:true,terrain:true};
const font=['Arial','Helvetica','sans-serif'];
export function emptyStyle(){return {version:8,sources:{},layers:[{id:'background',type:'background',paint:{'background-color':'#798070'}}]};}
export function buildStyle(pkg,cells){
 const {manifest:m}=pkg,sources={},layers=[],groups=structuredClone(GROUPS);
 const add=(id,type,source,paint={},layout={},extra={})=>layers.push({id,type,...(source?{source}:{}),paint,...(Object.keys(layout).length?{layout}:{}),...extra});
 const geo=(id,data)=>{sources[id]={type:'geojson',data,...(id==='roads'?{tolerance:1,buffer:32}:{})};};
 const vector=(id,path)=>{if(Object.hasOwn(m.files,path)){geo(id,pkg.asset(path));return true;}return false;};
 add('background','background',null,{'background-color':'#929782'});
 if(pkg.terrain){sources.dem={...pkg.terrain,tiles:pkg.terrain.tiles.map(pkg.renderTile||pkg.tile),attribution:'Elevation © HVBG · 现代高程'};sources['dem-shade']={...sources.dem};add('hillshade','hillshade','dem-shade',{'hillshade-shadow-color':'#343c31','hillshade-highlight-color':'#d2d2b0','hillshade-accent-color':'#545e4b','hillshade-exaggeration':.38});}
 if(vector('landcover','vector/landcover.geojson')){
  add('forest','fill','landcover',{'fill-color':'#53634a','fill-opacity':.6},{},{filter:['==',['get','terrain'],'forest']});
  add('settlement','fill','landcover',{'fill-color':'#b2aa8c','fill-opacity':.8,'fill-outline-color':'#7d7d68'},{},{filter:['in',['get','terrain'],['literal',['town','urban']]]});
 }
 if(pkg.history)for(const image of pkg.history.images){const id=image.id;sources[id]={type:'image',url:pkg.asset(image.url),coordinates:image.coordinates};add(id,'raster',id,{'raster-opacity':.85,'raster-fade-duration':0},{visibility:'none'});groups.history.push(id);}
 if(vector('water','vector/water.geojson')){
  add('water-fill','fill','water',{'fill-color':'#628d97','fill-opacity':.9},{},{filter:['==',['geometry-type'],'Polygon']});
  add('water-line','line','water',{'line-color':'#547f8a','line-width':['interpolate',['linear'],['zoom'],10,1,14,2.4]},{},{filter:['==',['geometry-type'],'LineString']});
 }
 if(vector('roads','vector/roads.geojson')){
  const visible=['==',['get','historical_visible'],true];
  add('road-casing','line','roads',{'line-color':'#52584a','line-width':['interpolate',['linear'],['zoom'],10,1.4,14,5.4],'line-opacity':.85},{'line-join':'round'},{filter:['all',visible,['in',['get','highway'],['literal',['motorway','trunk','primary','secondary']]]]});
  add('road','line','roads',{'line-color':['case',['in',['get','highway'],['literal',['motorway','trunk']]],'#d8c99c',['in',['get','highway'],['literal',['primary','secondary']]],'#d2d1b7','#bec2a6'],'line-width':['interpolate',['linear'],['zoom'],10,['case',['in',['get','highway'],['literal',['motorway','trunk','primary','secondary']]],1.2,.2],14,['case',['in',['get','highway'],['literal',['motorway','trunk','primary','secondary']]],3.4,1]],'line-opacity':.85},{'line-join':'round'},{filter:visible});
  add('road-blocked','line','roads',{'line-color':'#9b6651','line-dasharray':[2,2],'line-width':1.6},{},{minzoom:13,filter:['all',visible,['==',['get','passable'],false]]});
 }
 geo('cells',collection([...cells.values()].map(c=>feature({type:'Polygon',coordinates:[c.ring]},{cell_id:c.id}))));
 for(const id of ['units','contacts','uncertainty','control','fronts','preview','overlays','events'])geo('view-'+id,collection());
 add('control','fill','view-control',{'fill-color':['match',['get','side'],'blue','#547d9e','red','#a97962','#818873'],'fill-opacity':['match',['get','side'],'blue',.12,'red',.12,0]});
 add('grid','line','cells',{'line-color':'#d7dfc1','line-opacity':.3,'line-width':.6},{visibility:'none'});
 add('front-known','line','view-fronts',{'line-color':'#f5dda0','line-width':2.6,'line-dasharray':[4,3]},{},{filter:['==',['get','uncertain'],false]});
 add('front-uncertain','line','view-fronts',{'line-color':'#b8bf9b','line-width':1.8,'line-dasharray':[1,4]},{},{filter:['==',['get','uncertain'],true]});
 add('uncertainty-fill','fill','view-uncertainty',{'fill-color':'#d4a66b','fill-opacity':.09});
 add('uncertainty-line','line','view-uncertainty',{'line-color':'#e0ba7b','line-width':1.2,'line-dasharray':[3,3]});
 add('support-fill','fill','view-overlays',{'fill-color':'#b9bf91','fill-opacity':.07},{},{filter:['==',['get','kind'],'support']});
 add('support-line','line','view-overlays',{'line-color':'#c8cda3','line-width':1.4,'line-dasharray':[2,3]},{},{filter:['==',['get','kind'],'support']});
 add('historical-boundary','line','view-overlays',{'line-color':'#8d727b','line-width':1.8,'line-dasharray':[8,3]},{},{filter:['==',['get','kind'],'historical-boundary']});
 add('battle','circle','view-overlays',{'circle-radius':13,'circle-color':'#a86843','circle-opacity':.25,'circle-stroke-width':2,'circle-stroke-color':'#e3b47d'},{},{filter:['==',['get','kind'],'battle']});
 add('event-marker','circle','view-overlays',{'circle-radius':7,'circle-color':['match',['get','event_kind'],'m3_road_permille','#e0ba7b','m3_communications_permille','#b9a6c9','#d4a66b'],'circle-opacity':.25,'circle-stroke-width':2,'circle-stroke-color':['match',['get','event_kind'],'m3_road_permille','#f0d39b','m3_communications_permille','#d8c5e6','#f0c58a']},{},{filter:['==',['get','kind'],'event']});
 add('objective','circle','view-overlays',{'circle-radius':9,'circle-color':'#0a0f10','circle-opacity':1,'circle-stroke-width':2,'circle-stroke-color':['match',['get','side'],'blue','#7BD1FA','red','#FF8D4B','neutral','#c0e8ff','#8C9B97']},{},{filter:['==',['get','kind'],'objective']});
 add('depot','circle','view-overlays',{'circle-radius':6,'circle-color':'#0a0f10','circle-opacity':1,'circle-stroke-width':2,'circle-stroke-color':'#b7b78c'},{},{filter:['==',['get','kind'],'depot']});
 add('preview-line','line','view-preview',{'line-color':['case',['get','executable'],'#e3d49d','#cd9175'],'line-width':4,'line-dasharray':[2,1]});
 add('preview-point','circle','view-preview',{'circle-radius':6,'circle-color':'#e3d49d'},{},{filter:['all',['==',['geometry-type'],'Point'],['!=',['get','arrow'],true]]});
 if(vector('places','vector/places.geojson'))add('place-label','symbol','places',{'text-color':'#f2efd3','text-halo-color':'#4b5446','text-halo-width':1.5},{'text-font':font,'text-field':['get','name'],'text-size':['interpolate',['linear'],['zoom'],10,11,14,14],'text-letter-spacing':.04,'text-padding':12});
 add('contact','circle','view-contacts',{'circle-radius':8,'circle-color':'#c4a469','circle-opacity':.25,'circle-stroke-color':'#efcb86','circle-stroke-width':2});
 add('contact-label','symbol','view-contacts',{'text-color':'#f6dca4','text-halo-color':'#494e40','text-halo-width':1.5},{'text-font':font,'text-field':['get','label'],'text-size':11,'text-offset':[0,1.7]});
 add('unit-selection','circle','view-units',{'circle-radius':23,'circle-color':'#f5dda0','circle-opacity':.08,'circle-stroke-color':'#f5dda0','circle-stroke-width':2},{},{filter:['in',['get','id'],['literal',[]]]});
 add('unit-base','circle','view-units',{'circle-radius':['interpolate',['linear'],['zoom'],9,8,11,12,13,17],'circle-color':'#192d30','circle-opacity':.7});
 add('unit-icon','symbol','view-units',{}, {'icon-image':['get','icon'],'icon-size':['interpolate',['linear'],['zoom'],9,.28,11,.42,13,.58,15,.7],'icon-allow-overlap':true,'icon-pitch-alignment':'viewport'});
 add('unit-label','symbol','view-units',{'text-color':'#f0ecd5','text-halo-color':'#303d36','text-halo-width':2},{'text-font':font,'text-field':['step',['zoom'],['get','name'],12.4,['get','label']],'text-size':['interpolate',['linear'],['zoom'],9,9,12,11],'text-offset':[0,2.2],'text-anchor':'top','text-allow-overlap':false});
 add('battle-focus','circle','view-overlays',{'circle-radius':30,'circle-color':'#f5dda0','circle-opacity':.05,'circle-stroke-width':2,'circle-stroke-color':'#f5dda0'},{},{filter:['==',['get','kind'],'battle-focus']});
 add('battle-participant','circle','view-overlays',{'circle-radius':12,'circle-color':['match',['get','side'],'blue','#c0e8ff','#ff8d4b'],'circle-opacity':.035,'circle-stroke-width':1,'circle-stroke-color':['match',['get','side'],'blue','#c0e8ff','#ff8d4b']},{},{filter:['==',['get','kind'],'battle-participant']});
 add('event-ring','circle','view-events',{'circle-radius':25,'circle-color':'#e3b47d','circle-opacity':.1,'circle-stroke-width':2,'circle-stroke-color':'#efca8e'});
 add('arrow-line','line','view-overlays',{'line-color':['case',['==',['get','arrow_kind'],'retreat'],'#e3b47d',['==',['get','side'],'blue'],'#c0e8ff','#ff8d4b'],'line-width':['case',['==',['get','arrow_kind'],'attack'],2.4,3],'line-opacity':.9,'line-dasharray':[2,2]},{'line-join':'round'},{filter:['==',['get','kind'],'arrow']});
 add('arrow-head','symbol','view-overlays',{}, {'icon-image':['case',['==',['get','arrow_kind'],'retreat'],'arrow-retreat',['==',['get','side'],'blue'],'arrow-blue','arrow-red'],'icon-rotate':['get','heading'],'icon-rotation-alignment':'map','icon-size':['interpolate',['linear'],['zoom'],9,.6,13,1],'icon-allow-overlap':true},{filter:['==',['get','kind'],'arrow-head']});
 add('preview-arrow','symbol','view-preview',{}, {'icon-image':'arrow-preview','icon-rotate':['get','heading'],'icon-rotation-alignment':'map','icon-size':['interpolate',['linear'],['zoom'],9,.55,13,.9],'icon-allow-overlap':true},{filter:['==',['get','arrow'],true]});
 if(pkg.coverage){
  const ring=pkg.coverage.features[0].geometry.coordinates[0];
  const [w,s,e,n]=m.bounds;
  geo('outside',collection([feature({type:'Polygon',coordinates:[[[w-.8,s-.8],[e+.8,s-.8],[e+.8,n+.8],[w-.8,n+.8],[w-.8,s-.8]],ring]})]));
  add('outside-mask','fill','outside',{'fill-color':'#29362f','fill-opacity':.88});
  geo('coverage',pkg.coverage);add('coverage-border','line','coverage',{'line-color':'#c4c5a3','line-width':1.2,'line-opacity':.7});
 }
 return {style:{version:8,sources,layers},groups};
}
