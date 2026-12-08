import {fillDemMargin} from './dem-fill.js';
const records=new Map();let installed=false;
const stats={decoded_tiles:0,filled_pixels:0};
function localURL(url){
 if(!url.startsWith('fulda-dem:'))return null;
 const local=url.replace(/^fulda-dem:/,location.protocol);
 if(new URL(local).origin!==location.origin || !records.has(local))return null;
 return local;
}
export const isDisplayDemURL=url=>Boolean(localURL(url));
export const demDiagnostics=()=>({...stats,registered_tiles:records.size});
export function attachDisplayDem(pkg,ml){
 if(!pkg.terrain)return ()=>{};
 if(!installed){
  ml.addProtocol('fulda-dem',async(params,abort)=>{
   const url=localURL(params.url);if(!url)throw new Error('未登记的显示地形瓦片');
   const record=records.get(url);
   if(record.cache)return {data:record.cache.slice(0)};
   const response=await fetch(url,{signal:abort.signal});if(!response.ok)throw new Error('地形瓦片加载失败');
   const original=await response.arrayBuffer();
   const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',original)),b=>b.toString(16).padStart(2,'0')).join('');
   if(hash!==record.sha256)throw new Error('显示地形源校验失败');
   const image=await createImageBitmap(new Blob([original],{type:'image/png'}));
   const canvas=document.createElement('canvas');canvas.width=image.width;canvas.height=image.height;
   const context=canvas.getContext('2d',{willReadFrequently:true});context.drawImage(image,0,0);image.close();
   const pixels=context.getImageData(0,0,canvas.width,canvas.height),result=fillDemMargin(pixels.data,canvas.width,canvas.height,record.fallback);
   context.putImageData(pixels,0,0);
   const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
   if(!blob)throw new Error('无法编码显示地形');
   const data=await blob.arrayBuffer();stats.decoded_tiles++;stats.filled_pixels+=result.filled;
   if(records.get(url)===record)record.cache=data.slice(0);
   return {data};
  });installed=true;
 }
 const fallback=pkg.grid.cells.reduce((v,c)=>v+c.elevation_m,0)/pkg.grid.cells.length,urls=[];
 for(const [name,sha256]of Object.entries(pkg.manifest.files))if(/^terrain\/\d+\/\d+\/\d+\.png$/.test(name)){
  const url=pkg.asset(name);urls.push(url);const record=records.get(url);
  if(record)record.refs++;else records.set(url,{refs:1,sha256,fallback,cache:null});
 }
 pkg.renderTile=name=>pkg.tile(name).replace(/^https?:/,'fulda-dem:');
 let released=false;
 return ()=>{if(released)return;released=true;for(const url of urls){const r=records.get(url);if(r&&--r.refs===0)records.delete(url);}};
}
