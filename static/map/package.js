import {safeAsset} from './model.js';
export async function loadMapPackage({mapId, mapVersion, signal, fetcher=fetch, origin=location.origin}) {
  if(!mapId || !mapVersion)throw new Error('必须显式提供地图 ID 和版本');
  const response=await fetcher(`${origin}/api/v2/map-manifest?${new URLSearchParams({map_id:mapId,map_version:mapVersion})}`,{signal});
  const manifest=await response.json();
  if(!response.ok)throw new Error(manifest.error?.message || '地图不存在');
  if(manifest.map_id!==mapId || manifest.map_version!==mapVersion || manifest.format!=='fulda-map' || manifest.version!==1)throw new Error('地图版本不匹配');
  const base=`${origin}/map-assets/${encodeURIComponent(mapId)}/${encodeURIComponent(mapVersion)}/`;
  async function resource(name, optional=false){
    if(optional && !Object.hasOwn(manifest.files,name))return null;
    const result=await fetcher(safeAsset(manifest,base,name,origin),{signal});
    if(!result.ok)throw new Error(`地图资源加载失败：${name}`);
    const bytes=await result.arrayBuffer();
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
    if(hash!==manifest.files[name])throw new Error(`地图资源校验失败：${name}`);
    return JSON.parse(new TextDecoder().decode(bytes));
  }
  const [grid,index,terrain,history,coverage]=await Promise.all([resource(manifest.grid_path),resource('rules/grid-index.json',true),resource('terrain/source.json',true),resource('historical/source.json',true),resource('vector/coverage.geojson',true)]);
  const asset=name=>safeAsset(manifest,base,name,origin);
  const tile=name=>{
    if(!/^terrain\/\{z\}\/\{x\}\/\{y\}\.png$/.test(name))throw new Error('不支持的地形瓦片模板');
    return base+name;
  };
  if(history)for(const image of history.images){asset(image.url);if(image.type!=='image'||image.width>4096||image.height>4096)throw new Error('历史参考图格式无效');}
  return {manifest,base,grid,index,terrain,history,coverage,asset,tile};
}
