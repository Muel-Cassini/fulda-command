import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';
import {fillDemMargin} from './dem-fill.js';
import {indexGrid,utm32ToWgs84,readObservation,observationLayers,previewLayers,cellAt,circle,safeAsset,visibleEvents} from './model.js';
import {buildStyle} from './style.js';
import {loadMapPackage} from './package.js';
import {makeDemo} from './demo-fixture.js';
const json=path=>JSON.parse(readFileSync(new URL(path,import.meta.url),'utf8'));
const manifest=json('../../maps/fulda-huenfeld/manifest.json'),grid=json('../../maps/fulda-huenfeld/rules/grid.json');
const cells=indexGrid(manifest,grid),seed=json('./fixtures/observation-blue.json');
const pkg={manifest,grid,terrain:json('../../maps/fulda-huenfeld/terrain/source.json'),history:json('../../maps/fulda-huenfeld/historical/source.json'),coverage:json('../../maps/fulda-huenfeld/vector/coverage.geojson'),asset:p=>safeAsset(manifest,'http://localhost/map-assets/fulda-huenfeld/0.2.0-m1/',p,'http://localhost'),tile:p=>'http://localhost/map-assets/fulda-huenfeld/0.2.0-m1/'+p};
const fixture=makeDemo(seed,pkg),fresh=()=>structuredClone(fixture.obs);
test('generated display frames and preview validate against the actual M0 Python schema',()=>{
 execFileSync('python3',['-c',"import json,sys; from contracts import validate; v=json.load(sys.stdin); validate('Observation',v['obs']); validate('Observation',v['frame']); validate('Preview',v['preview'])"],{input:JSON.stringify(fixture),cwd:fileURLToPath(new URL('../../',import.meta.url)),env:{...process.env,PYTHONPYCACHEPREFIX:'/tmp/fulda-m2-pycache'}});
});
// Paths above are relative to static/map/; the repository is two more parents.
test('all M1 centres roundtrip through the same inverse; no independent unit position',()=>{
 assert.equal(cells.size,1147);
 for(const c of cells.values()){const p=utm32ToWgs84(...c.center_m);assert.ok(Math.hypot(p[0]-c.center_wgs84[0],p[1]-c.center_wgs84[1])<2e-8);assert.equal(cellAt(c.center_wgs84,new Map([[c.id,c]])),c.id);}
});
test('valid filtered Observation is copied, input never mutated',()=>{
 const input=fresh(),before=JSON.stringify(input),obs=readObservation(input,manifest,cells);obs.units[0].ap=0;assert.equal(JSON.stringify(input),before);
});
test('World/private top-level fields fail closed',()=>assert.throws(()=>readObservation({...fresh(),stocks:{red:99}},manifest,cells),/World/));
test('true enemy units rejected',()=>{const o=fresh();o.units[0].side='red';assert.throws(()=>readObservation(o,manifest,cells),/敌方/);});
test('contact private fields rejected',()=>{const o=fresh();o.contacts[0].true_cell='secret';assert.throws(()=>readObservation(o,manifest,cells),/未过滤/);});
test('map/version mismatch never rebases Observation',()=>assert.throws(()=>readObservation({...fresh(),map_version:'wrong'},manifest,cells),/版本/));
test('unknown unit and control cells rejected',()=>{const o=fresh();o.units[0].cell_id='missing';assert.throws(()=>readObservation(o,manifest,cells));const c=fresh();c.control.secret='red';assert.throws(()=>readObservation(c,manifest,cells));});
test('enemy, delayed and expired events excluded defensively',()=>{
 const o=fresh(),valid=o.events[0];o.events=[valid,{...valid,id:'hidden',visibility:'red'},{...valid,id:'future',release_revision:100},{...valid,id:'expired',expires_phase:0}];assert.deepEqual(visibleEvents(o.events,o).map(e=>e.id),[valid.id]);
});
test('features contain only reported own units and coarse contacts',()=>{
 const data=observationLayers(readObservation(fresh(),manifest,cells),cells);assert.equal(data.units.features.length,9);assert.equal(data.contacts.features.length,2);assert.ok(data.units.features.every(f=>f.properties.side==='blue'));assert.ok(!JSON.stringify(data).includes('equipment'));assert.equal(data.uncertainty.features.length,2);
});
test('known control never infers a frontline from contacts',()=>{
 const o=fresh();o.control={};const data=observationLayers(o,cells);assert.equal(data.fronts.features.length,0);assert.ok(data.control.features.every(f=>f.properties.side==='unknown'));
});
test('preview uses only current backend route and flags; no client AP calculation',()=>{
 const data=previewLayers(fixture.preview,fixture.obs,cells);assert.equal(data.features[0].properties.executable,false);assert.equal(data.features[0].properties.ap,2);assert.throws(()=>previewLayers({...fixture.preview,revision:1},fixture.obs,cells),/过期/);assert.throws(()=>previewLayers({...fixture.preview,route:['secret']},fixture.obs,cells));
});
test('uncertainty ring closed and radii bounded',()=>{const p=circle([9.7,50.6],1000);assert.deepEqual(p.geometry.coordinates[0][0],p.geometry.coordinates[0].at(-1));assert.throws(()=>circle([9.7,50.6],-1));});
test('registered local assets only, no traversal or off-origin',()=>{
 for(const p of ['../secret','%2e%2e/secret','https://evil.invalid/map.json','/map.json','unlisted'])assert.throws(()=>safeAsset(manifest,pkg.asset('sources.json'),p,'http://localhost'));
 assert.throws(()=>safeAsset(manifest,'https://evil.invalid/','sources.json','http://localhost'));
});
test('style never loads the historical exclusion audit as roads',()=>{
 const {style,groups}=buildStyle(pkg,cells);const all=JSON.stringify(style);assert.ok(!all.includes('excluded-roads'));assert.equal(groups.history.length,4);assert.ok(style.layers.find(l=>l.id==='outside-mask'));assert.notEqual(style.layers.find(l=>l.id==='hillshade').source,'dem');assert.ok(style.layers.find(l=>l.id==='road').filter);assert.equal(style.layers.find(l=>l.id==='grid').layout.visibility,'none');
});
test('reference sources local, max4096, no remote glyphs or sprites',()=>{
 const {style}=buildStyle(pkg,cells);assert.equal(style.glyphs,undefined);assert.equal(style.sprite,undefined);for(const i of pkg.history.images){assert.ok(i.width<=4096&&i.height<=4096);assert.ok(style.sources[i.id].url.startsWith('http://localhost/'));}
});
test('vendored binaries and shared fixture byte hashes match their owners',()=>{
 const v=json('../vendor/maplibre/vendor.json');assert.equal(v.version,'6.17.0');for(const [name,hash]of Object.entries(v.files))assert.equal(createHash('sha256').update(readFileSync(new URL('../vendor/maplibre/'+name,import.meta.url))).digest('hex'),hash);
 assert.deepEqual(readFileSync(new URL('./fixtures/observation-blue.json',import.meta.url)),readFileSync(new URL('../../contracts/fixtures/observation-blue.json',import.meta.url)));
});
test('package loader enforces requested version before reading resources',async()=>{
 await assert.rejects(loadMapPackage({mapId:'expected',mapVersion:'wrong',origin:'http://localhost',fetcher:async()=>new Response(JSON.stringify(manifest))}),/版本/);
});
test('package loader rejects altered JSON despite a successful HTTP response',async()=>{
 const minimal={...manifest,files:{'rules/grid.json':'0'.repeat(64)},grid_path:'rules/grid.json'};
 await assert.rejects(loadMapPackage({mapId:manifest.map_id,mapVersion:manifest.map_version,origin:'http://localhost',fetcher:async(url)=>new Response(JSON.stringify(url.includes('/api/')?minimal:grid))}),/校验/);
});
test('DEM padding preserves every valid source texel and removes alpha-zero cliffs',()=>{
 const a=new Uint8ClampedArray(4*3*3);a.set([129,44,10,255],4*4);const original=a.slice(16,20),r=fillDemMargin(a,3,3);
 assert.deepEqual(a.slice(16,20),original);assert.equal(r.filled,8);for(let i=0;i<9;i++)assert.deepEqual(a.slice(i*4,i*4+4),original);
});
test('all-NoData DEM has finite display-only fallback, no source-height claim',()=>{
 const a=new Uint8ClampedArray(16),r=fillDemMargin(a,2,2,300);assert.equal(r.all_nodata,true);assert.deepEqual([...a.slice(0,4)],[129,44,0,255]);
});
