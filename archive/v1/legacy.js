/* FULDA COMMAND — front-end controller.
   Rule authority and all persistence live in Python; this module only
   renders observations and submits player actions. */
import {TacticalMap} from './map.js';

const $ = id => document.getElementById(id);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const SIDES = {blue:'北约', red:'华约', neutral:'中立'};
const SIDE_EN = {blue:'NATO', red:'PACT', neutral:'NEUTRAL'};
const KIND = {armor:'装甲', mech:'机械化', infantry:'步兵', recon:'侦察'};
const KIND_EN = {armor:'ARMOR', mech:'MECH', infantry:'INF', recon:'RECON'};
const TERRAIN = {town:'TOWN', urban:'URBAN', hills:'HILLS', forest:'FOREST', plain:'PLAIN'};
const POSTURES = {move:'机动', attack:'推进 / 交战', defend:'防御', recon:'侦察', resupply:'整补', hold:'待命'};
const MODES = {manual:'直接指挥', advisor:'参谋辅助', intent:'意图指挥', spectator:'AI 对战'};
const MODE_EN = {manual:'DIRECT COMMAND', advisor:'STAFF ASSIST', intent:'INTENT COMMAND', spectator:'AI VS AI'};
const DIFFICULTY = {training:'教学', standard:'标准', hard:'困难'};
const PROVIDERS = {deepseek:'https://api.deepseek.com/v1', openai:'https://api.openai.com/v1', openrouter:'https://openrouter.ai/api/v1', ollama:'http://localhost:11434/v1'};
const VIEW_META = {
  live:{title:'FULDA COMMAND // 富尔达指挥所', sub:'1989 FULDA-HUENFELD · SCHEMATIC GRID · LOCAL SESSION'},
  replay:{title:'FULDA COMMAND // 战报复盘与历史回放', sub:'REPLAY ARCHIVE · READ-ONLY DETERMINISTIC PLAYBACK'},
  assessment:{title:'FULDA COMMAND // 模拟推演结算', sub:'CAMPAIGN ASSESSMENT · RULE-DERIVED · NO MODEL CALLS'},
  editor:{title:'FULDA COMMAND // 剧本编辑器', sub:'FULDA-SCENARIO V1 · LOCAL VALIDATION · NO UPLOAD'},
  settings:{title:'FULDA COMMAND // 总体设置与规则 AI', sub:'LOCAL SERVER 127.0.0.1 · SESSION MEMORY KEY POLICY'},
};

const S = {
  view:'live', viewMode:'all', live:null, replayState:null, state:null,
  selected:new Set(), target:'', posture:'move',
  reportTab:'reports', auto:false, autoTimer:null, autoSpeed:1400,
  busy:false, toastTimer:null, lastSaved:null,
  history:null, replayFrame:null, replayPlaying:false, replayTimer:null,
  mapSupply:false, mapSensors:false,
  editor:null, intentDraft:'', ignoredAdvice:new Set(), autoBlocked:false,
};

let liveMap = null;
let replayMap = null;

/* ------------------------------------------------------------------ */
/* helpers                                                             */
/* ------------------------------------------------------------------ */
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const attr = value => esc(value).replace(/`/g, '&#96;');
const pad2 = value => String(value).padStart(2, '0');
const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
const fmt = value => Math.round(Number(value) || 0);

function fmtTime(iso) {
  if (!iso) return '--:--';
  const match = String(iso).match(/T(\d{2}:\d{2})/);
  return match ? match[1] : '--:--';
}
function fmtDate(iso) {
  if (!iso) return '-- --- ----';
  const match = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})/);
  return match ? `${match[3]} ${['JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'][Number(match[2])-1]} ${match[1]}` : String(iso);
}
function fmtTurn(state) {
  return `T${pad2(state?.turn || 0)}`;
}
function coord(lon, lat) {
  if (!Number.isFinite(lon) || !Number.isFinite(lat)) return 'N50°39\' E09°47\'';
  const ns = lat >= 0 ? 'N' : 'S';
  const ew = lon >= 0 ? 'E' : 'W';
  const a = Math.abs(lat), b = Math.abs(lon);
  return `${ns}${String(Math.floor(a)).padStart(2,'0')}°${String(Math.floor((a % 1) * 60)).padStart(2,'0')}' ${ew}${String(Math.floor(b)).padStart(3,'0')}°${String(Math.floor((b % 1) * 60)).padStart(2,'0')}'`;
}
function nodeName(state, id) {
  return state?.scenario?.nodes?.find(n => n.id === id)?.name || id || '—';
}
function sideName(side) { return SIDES[side] || side || '未知'; }
function unitName(state, id) {
  return state?.units?.find(u => u.id === id)?.name || id;
}
function sum(list, key) { return list.reduce((total, item) => total + (Number(item?.[key]) || 0), 0); }
function avg(list, key) { return list.length ? sum(list, key) / list.length : 0; }
function statusText(value) {
  if (value >= 78) return 'NOMINAL';
  if (value >= 45) return 'DEGRADED';
  return 'CRITICAL';
}
function statusClass(value) { return value >= 78 ? 'state' : value >= 45 ? 'state warn' : 'state bad'; }
function htmlState(value, label) {
  return `<span class="${statusClass(value)}">${esc(label || statusText(value))}</span>`;
}
function resourceBar(value, kind) {
  return `<div class="bar-cell"><span class="bar ${kind || ''}"><span style="width:${clamp(Number(value)||0,0,100)}%"></span></span><b class="mono">${fmt(value)}</b></div>`;
}
function badge(text, kind = '') { return `<span class="badge ${kind}">${esc(text)}</span>`; }
function icon(name) { return `<svg aria-hidden="true"><use href="#i-${name}"></use></svg>`; }
function download(path, filename) {
  const a = document.createElement('a');
  a.href = path;
  a.download = filename || '';
  document.body.appendChild(a);
  a.click();
  a.remove();
}
function downloadBlob(text, filename, mime = 'application/json') {
  const blob = new Blob([text], {type:mime});
  const url = URL.createObjectURL(blob);
  download(url, filename);
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

class ApiError extends Error {
  constructor(message, status = 0, code = '', payload = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.payload = payload;
  }
}

async function api(path, data, options = {}) {
  const init = data === undefined ? {method:'GET'} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data),
  };
  const response = await fetch(path, init);
  let payload = null;
  const text = await response.text();
  if (text) { try { payload = JSON.parse(text); } catch { payload = {error:text}; } }
  if (!response.ok) {
    const error = payload?.error;
    const message = typeof error === 'string' ? error : error?.message || `请求失败（HTTP ${response.status}）`;
    const code = typeof error === 'object' ? error?.code || '' : '';
    throw new ApiError(message, response.status, code, payload);
  }
  return payload;
}

function viewQuery() {
  if (!S.live) return '';
  if (S.live.settings.mode !== 'spectator') return '';
  return S.viewMode === 'all' ? 'view=all' : `side=${encodeURIComponent(S.viewMode)}`;
}
function qs(extra = {}) {
  const params = new URLSearchParams();
  const view = viewQuery();
  if (view) for (const [k, v] of new URLSearchParams(view)) params.set(k, v);
  for (const [k, v] of Object.entries(extra)) if (v !== undefined && v !== null) params.set(k, v);
  const text = params.toString();
  return text ? `?${text}` : '';
}

/* ------------------------------------------------------------------ */
/* toast / loading / dialog helpers                                    */
/* ------------------------------------------------------------------ */
function toast(message, isError = false) {
  clearTimeout(S.toastTimer);
  const el = $('toast');
  el.textContent = message;
  el.className = `toast${isError ? ' error' : ''}`;
  el.hidden = false;
  S.toastTimer = setTimeout(() => { el.hidden = true; }, isError ? 8000 : 3600);
}
function showLoading(text) {
  $('loadingText').textContent = text || '正在结算…';
  $('loading').hidden = false;
}
function hideLoading() { $('loading').hidden = true; }
function openDialog(id) {
  const dialog = $(id);
  if (!dialog) return;
  if (typeof dialog.showModal === 'function') {
    if (!dialog.open) dialog.showModal();
  } else dialog.setAttribute('open', '');
}
function closeDialog(id) {
  const dialog = $(id);
  if (!dialog) return;
  if (dialog.open) dialog.close(); else dialog.removeAttribute('open');
}
function confirmAction(title, message) {
  return new Promise(resolve => {
    $('confirmTitle').textContent = title;
    $('confirmMessage').textContent = message;
    const dialog = $('confirmDialog');
    const ok = $('confirmOk');
    const cancel = dialog.querySelectorAll('[data-close-dialog]');
    let settled = false;
    const finish = value => {
      if (settled) return;
      settled = true;
      ok.removeEventListener('click', accept);
      cancel.forEach(button => button.removeEventListener('click', reject));
      dialog.removeEventListener('close', onClose);
      closeDialog('confirmDialog');
      resolve(value);
    };
    const accept = () => finish(true);
    const reject = () => finish(false);
    const onClose = () => finish(false);
    ok.addEventListener('click', accept);
    cancel.forEach(button => button.addEventListener('click', reject));
    dialog.addEventListener('close', onClose, {once:true});
    openDialog('confirmDialog');
  });
}

function errorCode(err) {
  if (err?.code) return err.code;
  if (err?.status === 502) return 'ERR_LLM_UPSTREAM';
  if (err?.status === 408) return 'ERR_LLM_TIMEOUT';
  if (err?.status === 409) return 'ERR_BUSY_409';
  if (err?.status === 400) return 'ERR_INPUT_400';
  return 'ERR_OPERATION';
}
function showError(err, options = {}) {
  const message = options.message || err?.message || '本机服务未返回有效响应';
  const code = options.code || errorCode(err);
  $('errorTitle').textContent = options.title || (code.startsWith('ERR_LLM') ? '模型接口异常 / FALLBACK ACTIVE' : '系统异常告警 / OPERATION ERROR');
  $('errorCode').textContent = code;
  $('errorMode').textContent = options.mode || (code.startsWith('ERR_LLM') ? 'FALLBACK ACTIVE' : 'STATE INTACT');
  $('errorMessage').textContent = message;
  const lines = [
    `ENDPOINT: ${options.endpoint || location.origin}`,
    `STATUS:   ${err?.status || 'local'} ${code}`,
    `SESSION:  ${S.live ? `T${pad2(S.live.turn)} · ${S.live.settings.mode}` : 'not loaded'}`,
    `MODE:     ${options.mode || '规则引擎仍可继续'}`,
    `TIME:     ${new Date().toISOString()}`,
  ];
  if (err?.payload?.error?.errors) {
    lines.push('', '细节：');
    for (const item of err.payload.error.errors) lines.push(`- ${item.path || '$'} [${item.label || '校验'}] ${item.message}`);
  } else if (options.diagnostics) {
    lines.push('', ...String(options.diagnostics).split('\n'));
  }
  $('errorDiagnostics').textContent = lines.join('\n');
  $('errorAi').style.display = code.startsWith('ERR_LLM') || options.showAi ? '' : 'none';
  $('errorClose').textContent = code.startsWith('ERR_LLM') ? '采用规则方案并继续' : '返回当前战役';
  openDialog('errorDialog');
}

/* ------------------------------------------------------------------ */
/* boot / navigation                                                   */
/* ------------------------------------------------------------------ */
function setHeader() {
  const state = S.state || S.live;
  const meta = VIEW_META[S.view] || VIEW_META.live;
  $('viewTitle').textContent = meta.title;
  $('viewSubtitle').textContent = (S.view === 'live' && state)
    ? `${state.scenario.title} · ${state.scenario.nodes.length} NODES / ${state.scenario.roads.length} ROADS · SEED #${state.settings.seed}`
    : meta.sub;
  document.title = `${meta.title.replace('FULDA COMMAND // ', '')} // FULDA COMMAND`;
  if (!state) {
    $('headerClock').textContent = 'T00 · --:--Z';
    $('headerScore').innerHTML = `<span class="nato">NATO --</span><span class="dim"> : </span><span class="pact">-- PACT</span>`;
    return;
  }
  const turn = state.turn || 0;
  $('headerClock').textContent = `T${pad2(turn)}/${pad2(state.scenario.duration_turns)} · ${fmtTime(state.time)}Z`;
  $('headerScore').innerHTML = `<span class="nato">NATO ${state.scores.blue}</span><span class="dim"> : </span><span class="pact">${state.scores.red} PACT</span>`;
  const settings = S.live?.settings || state.settings;
  $('difficultyChip').textContent = `${DIFFICULTY[settings.difficulty]} · ${settings.autonomy ? '有限自主' : '自主关闭'}`;
  const apiReady = Boolean(S.live?.api?.ready && S.live?.api?.model);
  $('apiChip').textContent = apiReady ? '模型已启用' : '规则 AI · OFFLINE';
  $('apiChip').className = `badge ${apiReady ? 'badge-primary' : 'badge-muted'}`;
  $('advanceBtn').disabled = S.busy || S.view !== 'live' || state.status === 'finished';
  $('advanceBtn').innerHTML = `${icon('forward')}<span>${state.status === 'finished' ? '战役已结束' : `推进回合 (+${state.scenario.turn_minutes}M)`}</span>`;
  $('navStatus').innerHTML = `<span class="status-dot"></span><span>LOCAL · ${S.view === 'replay' ? 'REPLAY' : S.view.toUpperCase()}</span>`;
  const spectator = (S.live?.settings.mode === 'spectator');
  $('perspectiveTabs').hidden = !spectator || !['live','replay'].includes(S.view);
  if (!$('perspectiveTabs').hidden) {
    for (const button of $$('#perspectiveTabs [data-view]')) {
      button.setAttribute('aria-selected', String(button.dataset.view === S.viewMode));
    }
  }
  $('autoBanner').hidden = !S.auto || S.view !== 'live';
  if (S.auto && S.live && S.view === 'live') {
    $('autoBannerDetail').textContent = `T${pad2(S.live.turn)}/${pad2(S.live.scenario.duration_turns)} · ${(S.autoSpeed / 1000).toFixed(1)}S / TURN · 每 3 回合重新规划`;
  }
  $('tokenUsage').textContent = `${(S.live?.usage ? S.live.usage.input_tokens + S.live.usage.output_tokens : 0).toLocaleString()} tokens`;
  $('saveStatus').textContent = S.lastSaved ? '本回合已自动保存' : '自动存档已就绪';
}

function setViewVisible(view) {
  for (const name of Object.keys(VIEW_META)) {
    const section = $(`view-${name}`);
    if (section) section.hidden = name !== view;
  }
  for (const button of $$('#mainNav [data-nav]')) {
    if (button.dataset.nav === view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
}

async function navigate(view, options = {}) {
  if (!['live','replay','assessment','editor','settings'].includes(view)) view = 'live';
  if (S.view === 'replay') stopReplay();
  if (view !== 'live') stopAuto();
  S.view = view;
  if (view !== 'replay') S.state = S.live;
  setViewVisible(view);
  S.target = options.target ?? S.target;
  try {
    if (view === 'live') {
      if (S.live) { S.state = S.live; renderAll(); }
      else await refreshLive();
    } else if (view === 'replay') {
      await enterReplay(options.frame);
    } else if (view === 'assessment') {
      await enterAssessment();
    } else if (view === 'editor') {
      await enterEditor();
    } else if (view === 'settings') {
      if (!S.live) await refreshLive();
      renderAll();
    }
  } catch (err) {
    showError(err, {title:'视图载入失败'});
  }
  setHeader();
  if (location.hash.replace('#','') !== view) {
    try { history.replaceState(null, '', `#${view}`); } catch { /* file:// fallback */ }
  }
  $('mainContent').scrollTop = 0;
}

/* ------------------------------------------------------------------ */
/* live state / actions                                                */
/* ------------------------------------------------------------------ */
async function refreshLive() {
  const data = await api('/api/state' + qs());
  S.live = data;
  S.state = data;
  if (data.omniscient) {
    if (S.viewMode !== 'blue' && S.viewMode !== 'red') S.viewMode = 'all';
  } else {
    S.viewMode = data.view_side || data.settings.side;
  }
  S.selected = new Set([...S.selected].filter(id => data.units.some(u => u.id === id)));
  if (!S.intentDraft) S.intentDraft = data.settings.intent || '';
  renderAll();
}

async function runAction(path, data = {}, options = {}) {
  if (S.busy) return null;
  if (S.view === 'replay' && !['/api/import','/api/new','/api/settings'].includes(path)) { toast('回放为只读，请先返回实时推演', true); return null; }
  S.busy = true;
  stopAuto(false);
  if (options.loading) showLoading(options.loading);
  try {
    const result = await api(path, data);
    S.history = null;
    if (path === '/api/advance') S.ignoredAdvice.clear();
    S.lastSaved = new Date();
    await refreshLive();
    if (options.message) toast(options.message);
    return result;
  } catch (err) {
    if (options.errorMode === 'silent') return null;
    if (options.errorMode === 'toast') toast(err.message, true);
    else if (err instanceof ApiError && (err.status >= 500 || err.status === 502 || err.status === 0)) {
      showError(err, {endpoint:path, diagnostics:options.diagnostics});
    } else if (options.errorMode === 'dialog') {
      showError(err, {endpoint:path});
    } else {
      toast(err.message, true);
    }
    if (S.auto) {
      S.autoBlocked = true;
      stopAuto();
      toast('自动推进已暂停：上一步未成功提交', true);
    }
    try { await refreshLive(); } catch { /* keep last known state */ }
    return null;
  } finally {
    S.busy = false;
    hideLoading();
    setHeader();
    if (S.auto && S.view === 'live' && !S.autoBlocked) scheduleAuto();
    else setHeader();
  }
}

function advanceTurn(auto = false) {
  if (S.busy || S.view !== 'live') return;
  if (S.live?.status === 'finished') { toast('战役已结束，请新建或载入战役'); return; }
  runAction('/api/advance', {}, {
    loading:auto ? '双方 AI 正在决策并结算…' : '双方正在决策并结算本回合…',
    message:auto ? null : '回合已结算；地图、报告与执行偏差已更新',
  }).then(result => {
    if (result && S.live?.status === 'finished') {
      stopAuto();
      toast('战役已结束；可在结算大屏查看综合评估');
    }
  });
}

function stopAuto(disable = true) {
  clearTimeout(S.autoTimer);
  S.autoTimer = null;
  if (disable) S.auto = false;
  if (S.live) setHeader();
  if (S.view === 'live') renderDock();
}
function scheduleAuto() {
  clearTimeout(S.autoTimer);
  if (!S.auto || S.view !== 'live' || S.live?.status !== 'active') { stopAuto(); return; }
  S.autoTimer = setTimeout(() => advanceTurn(true), S.autoSpeed);
}
function startAuto() {
  if (S.auto) return;
  S.auto = true;
  S.autoBlocked = false;
  if (S.live?.settings.mode !== 'spectator') toast('自动推进已启动；可在 AI 对战面板查看双方规划状态', false);
  scheduleAuto();
  setHeader();
  renderDock();
}

/* ------------------------------------------------------------------ */
/* render all                                                          */
/* ------------------------------------------------------------------ */
function renderAll() {
  setViewVisible(S.view);
  setHeader();
  if (S.view === 'live') renderLive();
  else if (S.view === 'replay') renderReplay();
  else if (S.view === 'assessment') renderAssessment();
  else if (S.view === 'editor') renderEditor();
  else if (S.view === 'settings') renderSettings();
}

/* ------------------------------------------------------------------ */
/* live view                                                           */
/* ------------------------------------------------------------------ */
function renderLive() {
  const state = S.live;
  if (!state) return;
  S.state = state;
  const scenario = state.scenario;
  const weather = state.events.find(ev => ev.kind === 'weather');
  const comms = state.events.find(ev => ev.kind === 'comms');
  $('mapTheater').textContent = `THEATER: ${String(scenario.title || 'FULDA-HUENFELD').toUpperCase()}`;
  $('mapMeta').textContent = `${scenario.nodes.length} NODES / ${scenario.roads.length} ROADS / ${state.units.length} VISIBLE`;
  $('mapSeed').textContent = `SEED #${state.settings.seed}`;
  $('weatherBadge').textContent = weather ? `WEATHER: ${String(weather.title).toUpperCase()}` : 'WEATHER: CLEAR';
  $('weatherBadge').className = `badge ${weather ? 'badge-warning' : 'badge-primary'}`;
  $('commsBadge').hidden = !comms;
  if (comms) $('commsBadge').textContent = `ECM: ${sideName(comms.side)} · ${comms.title}`;
  $('mapStatus').innerHTML = `<span class="status-dot"></span><span>${state.omniscient ? '全局观战 / 双方完整态势' : '本方可知态势 / 情报可能滞后'}</span>`;
  $('liveFrameLabel').textContent = `LIVE · T${pad2(state.turn)}`;
  $('liveFrameDetail').textContent = `历史帧 ${state.history_length} · ${state.omniscient ? '全局' : sideName(state.view_side || state.settings.side)}`;
  const slider = $('timelineSlider');
  const max = Math.max(0, state.history_length - 1);
  slider.max = String(max);
  slider.value = String(max);
  slider.disabled = max === 0;
  $('timelineEnd').textContent = `T${pad2(state.turn)}`;
  for (const button of $$('#modeTabs [data-mode]')) button.setAttribute('aria-selected', String(button.dataset.mode === state.settings.mode));
  renderDock();
  renderInspector();
  renderDeviationPanel();
  renderObjectivePanel();
  renderDirectorPanel();
  if (!liveMap) {
    liveMap = new TacticalMap($('tacticalMap'), {
      onUnit: (id, ev) => chooseUnit(id, ev.shiftKey),
      onContact: id => {
        const contact = S.live?.contacts?.find(c => c.id === id);
        if (contact) toast(`${contact.name}：第 ${contact.last_turn} 回合接触，位置带有误差（情报年龄 ${Math.max(0, S.live.turn - contact.last_turn)} 回合）`);
      },
      onNode: id => { S.target = id; renderLive(); renderDock(); renderInspector(); },
      onCoord: point => { $('mapCoord').textContent = coord(point.lon, point.lat); },
    });
  }
  liveMap.render(state, {
    selected:S.selected, target:S.target, showSupply:S.mapSupply, showSensors:S.mapSensors,
  });
  for (const button of $$('[data-map-action]')) {
    const action = button.dataset.mapAction;
    if (action === 'supply') button.setAttribute('aria-pressed', String(S.mapSupply));
    if (action === 'sensors') button.setAttribute('aria-pressed', String(S.mapSensors));
  }
}

function unitStatus(unit) {
  if (unit.strength <= 0) return ['LOST', 'lost'];
  if (unit.communication && unit.communication !== '畅通') return [unit.communication, 'lost'];
  if (unit.pending) return ['CMD IN TRANSIT', 'delay'];
  if (unit.order) return [`${POSTURES[unit.order.posture] || unit.order.posture}`, 'ok'];
  return ['HOLDING', ''];
}

function renderRoster() {
  const state = S.live;
  if (!state) return '';
  const playerSide = state.view_side || state.settings.side;
  const units = state.units.filter(u => u.side === playerSide || state.omniscient);
  return units.map(unit => {
    const selected = S.selected.has(unit.id);
    const [status, tone] = unitStatus(unit);
    const node = nodeName(state, unit.node);
    return `<button type="button" class="unit-row ${selected ? 'selected' : ''} ${unit.strength <= 0 ? 'dead' : ''}" data-select-unit="${attr(unit.id)}" data-side="${attr(unit.side)}" aria-pressed="${selected}">
      <input class="unit-checkbox" type="checkbox" data-check-unit="${attr(unit.id)}" ${selected ? 'checked' : ''} tabindex="-1" aria-hidden="true">
      <span class="unit-main">
        <span class="unit-top"><span class="unit-name">${esc(unit.name)}</span><span class="unit-str">STR ${fmt(unit.strength)}</span></span>
        <span class="unit-bottom"><span class="unit-pos">${esc(unit.id)} · ${esc(node)} · ${esc(KIND[unit.kind] || unit.kind)}</span><span class="unit-status ${tone}">${esc(status)}</span></span>
      </span>
    </button>`;
  }).join('');
}

function renderDock() {
  const state = S.live;
  const panel = $('modePanel');
  if (!state) { panel.innerHTML = '<div class="empty-state">正在读取战役态势…</div>'; return; }
  const mode = state.settings.mode;
  if (mode === 'manual' || mode === 'advisor') {
    const playerSide = state.view_side || state.settings.side;
    const units = state.units.filter(u => u.side === playerSide);
    const alive = units.filter(u => u.strength > 0);
    const allSelected = alive.length > 0 && alive.every(u => S.selected.has(u.id));
    let html = `<div class="dock-head"><span class="dock-label">本方战斗序列 / OOB <span class="count">已选 ${S.selected.size} 营</span></span><button type="button" class="text-btn" id="selectAllBtn">${allSelected ? '清除选择' : '全选'}</button></div>`;
    html += `<div class="unit-roster">${renderRoster() || '<div class="empty-state">暂无可见单位</div>'}</div>`;
    if (mode === 'advisor') {
      html += `<div class="dock-head"><span class="dock-label">参谋部建议 <span class="count">${state.advice.filter(o => !S.ignoredAdvice.has(o.unit_id)).length}</span></span><button type="button" class="text-btn" id="adviceBtn">请求参谋建议</button></div>`;
      const advice = state.advice.filter(o => !S.ignoredAdvice.has(o.unit_id));
      if (advice.length) {
        html += advice.map((order, index) => `<article class="advice-card"><header><h3>建议 #${pad2(index + 1)} · ${esc(POSTURES[order.posture] || order.posture)}</h3><span class="mono secondary">${esc(unitName(state, order.unit_id))}</span></header><p>${esc(order.reason)}</p><p class="mono dim">→ ${esc(nodeName(state, order.target))}</p><footer><button type="button" class="btn btn-small" data-ignore-advice="${index}">忽略</button><button type="button" class="btn btn-small btn-primary" data-adopt="${index}">批准</button></footer></article>`).join('');
        html += `<button type="button" class="btn btn-primary wide-btn" id="adoptAllBtn">批准全部建议 (${advice.length})</button>`;
      } else {
        html += `<div class="empty-state">尚无待批准方案。点击“请求参谋建议”生成本方建议；推进后建议会清除。</div>`;
      }
    }
    html += `<div class="order-box">
      <div class="order-head"><b>下达作战命令 / DIRECT ORDER</b><span>${selectedCountLabel()}</span></div>
      <label class="field"><span class="field-label">目标地域 / TARGET NODE</span><select id="targetSelect">${nodeOptions(state, S.target)}</select></label>
      <label class="field"><span class="field-label">任务类型 / MISSION</span><select id="postureSelect">${Object.entries(POSTURES).map(([key, value]) => `<option value="${key}" ${key === S.posture ? 'selected' : ''}>${esc(value)} (${key.toUpperCase()})</option>`).join('')}</select></label>
      <button type="button" class="btn btn-primary wide-btn" id="issueOrderBtn" ${S.selected.size ? '' : 'disabled'}>${icon('arrow-right')}<span>下达命令</span></button>
    </div>`;
    panel.innerHTML = html;
    return;
  }
  if (mode === 'intent') {
    const apiReady = Boolean(state.api?.ready && state.api?.model);
    panel.innerHTML = `<div class="dock-head"><span class="dock-label">自然语言意图下达</span>${badge(state.settings.autonomy ? '有限自主已开启' : '自主调整关闭', state.settings.autonomy ? 'badge-primary' : 'badge-muted')}</div>
      <p class="mini-note">提交后由 AI 在下一回合组织行动；离线模式识别防守、侦察、进攻、整补等关键词。自由意图需要模型。</p>
      <label class="field"><span class="field-label">可选目标地域</span><select id="intentTargetSelect">${nodeOptions(state, S.target || state.settings.intent_target)}</select></label>
      <label class="field" style="flex:1"><span class="field-label">指挥官意图 / INTENT</span><textarea id="intentInput" class="intent-text" rows="6" placeholder="例如：第 11 骑兵营在 Hünfeld 组织纵深迟滞防守，如弹药低于 25% 允许自主整补…">${esc(S.intentDraft || state.settings.intent || '')}</textarea></label>
      <button type="button" class="btn btn-primary wide-btn" id="intentBtn">提交意图（下回合执行）</button>
      ${apiReady ? '<p class="micro">模型已启用；模型输出仍由规则层校验，非法命令会回退。</p>' : '<p class="micro">当前为离线规则意图；只识别有限关键词。自由自然语言意图需配置模型。</p>'}`;
    return;
  }
  const latest = state.logs.filter(l => l.kind === 'ai');
  const blueLog = [...latest].reverse().find(l => l.visibility === 'blue' || l.visibility === 'public');
  const redLog = [...latest].reverse().find(l => l.visibility === 'red' || l.visibility === 'public');
  panel.innerHTML = `<div class="dock-head"><span class="dock-label">双方 AI 独立推演</span><span class="mono dim">${state.omniscient ? 'GLOBAL OBSERVER' : sideName(state.view_side)}</span></div>
    <div class="ai-panel"><div class="ai-head"><span class="nato">BLUE AI (北约)</span><span class="mono primary">${state.api?.ready ? 'MODEL' : 'RULES ENGINE'}</span></div><p>${esc(blueLog?.body || '等待本方规划器提交方案。')}</p></div>
    <div class="ai-panel"><div class="ai-head"><span class="pact">RED AI (华约)</span><span class="mono primary">${state.api?.ready ? 'MODEL' : 'RULES ENGINE'}</span></div><p>${esc(redLog?.body || '等待本方规划器提交方案。')}</p></div>
    <label class="check-label">自动连续推进回合<input type="checkbox" id="spectatorAuto" ${S.auto ? 'checked' : ''}></label>
    <label class="field"><span class="field-label">自动推进间隔</span><select id="autoSpeed">${[[1400,'快速 1.4S'],[3000,'标准 3.0S'],[6000,'慢速 6.0S']].map(([v, l]) => `<option value="${v}" ${Number(v) === S.autoSpeed ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <div class="ai-panel"><div class="ai-head"><span>自动推进进度</span><span class="mono primary">${state.turn} / ${state.scenario.duration_turns} 回合</span></div><div class="progress"><span style="width:${clamp(state.turn / state.scenario.duration_turns * 100, 0, 100)}%"></span></div><p>连续触发回合，不是物理世界实时运行；相机操作与查看编制不调用模型。</p></div>
    <p class="micro">战场态势只显示当前观察方已送达的信息。切换顶部全局 / 北约 / 华约视角查看不同情报。</p>`;
  const checkbox = $('spectatorAuto');
  if (checkbox) checkbox.onchange = () => { if (checkbox.checked) startAuto(); else stopAuto(); };
  const speed = $('autoSpeed');
  if (speed) speed.onchange = () => { S.autoSpeed = Number(speed.value); if (S.auto) scheduleAuto(); setHeader(); };
}

function selectedCountLabel() {
  return S.selected.size ? `已选 ${S.selected.size} 单位` : 'SELECT UNITS';
}
function nodeOptions(state, selected) {
  return `<option value="">选择任务地域…</option>` + state.scenario.nodes.map(node => {
    const control = state.control[node.id] || 'neutral';
    const objective = state.scenario.objectives.find(o => o.node === node.id);
    return `<option value="${attr(node.id)}" ${node.id === selected ? 'selected' : ''}>${esc(node.name)} (${TERRAIN[node.terrain] || node.terrain} · ${sideName(control)}${objective ? ' · +' + objective.points : ''})</option>`;
  }).join('');
}

function chooseUnit(id, additive = false) {
  if (!S.selected.has(id)) {
    if (!additive) S.selected.clear();
    S.selected.add(id);
  } else if (additive) S.selected.delete(id);
  else S.selected = new Set([id]);
  S.state = S.live;
  renderDock();
  renderInspector();
  if (liveMap) liveMap.setOptions({selected:S.selected, target:S.target});
}
function selectAllUnits() {
  if (!S.live) return;
  const playerSide = S.live.view_side || S.live.settings.side;
  const units = S.live.units.filter(u => u.side === playerSide && u.strength > 0);
  const all = units.every(u => S.selected.has(u.id));
  S.selected = all ? new Set() : new Set(units.map(u => u.id));
  renderDock();
  renderInspector();
  if (liveMap) liveMap.setOptions({selected:S.selected});
}

function renderInspector() {
  const state = S.live;
  if (!state) return;
  const host = $('unitInspector');
  const unit = state.units.find(u => S.selected.has(u.id));
  if (!unit) {
    const own = state.units.filter(u => u.strength > 0);
    const target = S.target ? state.scenario.nodes.find(n => n.id === S.target) : null;
    if (target) {
      const control = state.control[target.id] || 'neutral';
      const objective = state.scenario.objectives.find(o => o.node === target.id);
      const present = state.units.filter(u => u.node === target.id);
      host.innerHTML = `<div class="inspector-title"><h2>${esc(target.name)}</h2><span class="node">${esc(TERRAIN[target.terrain] || target.terrain)}</span></div>
        <div class="inspector-sub"><span>NODE ${esc(target.id)}</span><span>${esc(coord(target.lon, target.lat))}</span></div>
        <table class="matrix"><thead><tr><th>指标</th><th>当前值</th><th>状态</th></tr></thead><tbody>
        <tr><td>控制方</td><td class="value">${sideName(control)}</td><td><span class="control-pill ${control}">${SIDE_EN[control] || 'UNKNOWN'}</span></td></tr>
        <tr><td>计分</td><td class="value">${objective ? '+' + objective.points + ' / T' : '—'}</td><td class="state">${objective ? 'OBJECTIVE' : 'STANDARD'}</td></tr>
        <tr><td>可见单位</td><td class="value">${present.length}</td><td class="state">${present.length ? 'OBSERVED' : 'NO CONTACT'}</td></tr>
        <tr><td>地形</td><td class="value">${esc(TERRAIN[target.terrain] || target.terrain)}</td><td class="state">${target.terrain === 'urban' || target.terrain === 'forest' ? 'COVER' : 'OPEN'}</td></tr>
        </tbody></table>
        <p class="mini-note" style="margin-top:5px">地图点选地域会设为任务目标；选择部队查看详细遥测。</p>`;
      return;
    }
    host.innerHTML = `<div class="section-head"><h2>态势摘要</h2><span class="mono dim">${state.omniscient ? '全局' : '本方已知'}</span></div>
      <table class="matrix"><thead><tr><th>指标</th><th>当前值</th><th>状态</th></tr></thead><tbody>
      <tr><td>弹药 AMMO</td><td class="value">${fmt(avg(own, 'ammo'))}%</td><td>${htmlState(avg(own, 'ammo'), 'AVG')}</td></tr>
      <tr><td>燃油 FUEL</td><td class="value">${fmt(avg(own, 'fuel'))}%</td><td>${htmlState(avg(own, 'fuel'), 'AVG')}</td></tr>
      <tr><td>组织 ORG</td><td class="value">${fmt(avg(own, 'organization'))}%</td><td>${htmlState(avg(own, 'organization'), 'AVG')}</td></tr>
      <tr><td>疲劳 FAT</td><td class="value">${fmt(avg(own, 'fatigue'))}%</td><td>${htmlState(100 - avg(own, 'fatigue'), 'LOW')}</td></tr>
      <tr><td>敌接触</td><td class="value">${state.contacts.length}</td><td class="state">${state.contacts.length ? 'CONTACT' : 'CLEAR'}</td></tr>
      <tr><td>生效事件</td><td class="value">${state.events.length}</td><td class="state warn">${state.queued_events} QUEUED</td></tr>
      </tbody></table>
      <p class="mini-note" style="margin-top:5px">选择一支部队查看 STR / ORG / AMMO / FUEL / FAT 与下级指挥官。</p>`;
    return;
  }
  const node = state.scenario.nodes.find(n => n.id === unit.node);
  const control = state.control[unit.node] || 'neutral';
  const objective = state.scenario.objectives.find(o => o.node === unit.node);
  const order = unit.order ? `${POSTURES[unit.order.posture] || unit.order.posture} → ${nodeName(state, unit.order.target)}` : (unit.pending ? '命令传递中' : '等待任务');
  host.innerHTML = `<div class="inspector-title"><h2>${esc(unit.name)}</h2><span class="node">${esc(node?.name || unit.node)}</span></div>
    <div class="inspector-sub"><span>${esc(unit.id)} · ${esc(KIND[unit.kind] || unit.kind)}</span><span>${esc(unit.formation || '')}</span></div>
    <table class="matrix"><thead><tr><th>指标</th><th>当前值</th><th>状态</th></tr></thead><tbody>
    <tr><td>战力 STR</td><td class="value">${fmt(unit.strength)} / ${fmt(unit.initial_strength ?? 100)}</td><td>${htmlState(unit.strength)}</td></tr>
    <tr><td>组织 ORG</td><td class="value">${resourceBar(unit.organization, 'org')}</td><td>${htmlState(unit.organization)}</td></tr>
    <tr><td>弹药 AMMO</td><td class="value">${resourceBar(unit.ammo, 'ammo')}</td><td>${htmlState(unit.ammo, unit.ammo < 30 ? 'LOW' : 'SUP-OK')}</td></tr>
    <tr><td>燃油 FUEL</td><td class="value">${resourceBar(unit.fuel, 'fuel')}</td><td>${htmlState(unit.fuel, unit.fuel < 25 ? 'LOW' : 'SUP-OK')}</td></tr>
    <tr><td>疲劳 FAT</td><td class="value">${resourceBar(unit.fatigue, 'fat')}</td><td>${htmlState(100 - unit.fatigue, unit.fatigue > 60 ? 'HIGH' : 'LOW')}</td></tr>
    </tbody></table>
    <table class="matrix" style="margin-top:4px"><tbody>
    <tr><td>通信</td><td class="value">${esc(unit.communication || '畅通')}</td><td>${unit.communication === '畅通' ? '<span class="state">COMMS OK</span>' : '<span class="state bad">DELAY</span>'}</td></tr>
    <tr><td>最后回报</td><td class="value">+${fmt((unit.last_report_step || 0) * 10)} MIN</td><td class="state">${unit.last_report_step === state.step ? 'CURRENT' : 'STALE'}</td></tr>
    <tr><td>补给连通</td><td class="value">${unit.supply_connected === undefined ? '待确认' : unit.supply_connected ? '已连通' : '未连通'}</td><td>${unit.supply_connected === false ? '<span class="state bad">CUT</span>' : '<span class="state">OK</span>'}</td></tr>
    <tr><td>任务</td><td class="value">${esc(order)}</td><td class="state">${objective ? 'OBJ +' + objective.points : esc(sideName(control))}</td></tr>
    </tbody></table>
    <div class="inspector-sub" style="margin-top:5px"><span>指挥官 ${esc(unit.commander?.name || '值班指挥官')}</span><span>能力 ${fmt((unit.commander?.competence || 0) * 100)} / 主动 ${fmt((unit.commander?.initiative || 0) * 100)} / 谨慎 ${fmt((unit.commander?.caution || 0) * 100)}</span></div>
    <p class="mini-note">${unit.pending ? '新命令传递中，下级尚未确认接收。' : unit.order ? esc(unit.order.reason || '') : '等待任务；可在地图或命令栏指定地域。'}</p>`;
}

function renderDeviationPanel() {
  const state = S.live;
  if (!state) return;
  const allItems = state.logs.filter(log => log.kind === 'deviation');
  const items = allItems.slice(-2).reverse();
  const host = $('deviationPanel');
  host.innerHTML = `<div class="section-head"><h2>执行偏差 &amp; 通信延迟</h2><span class="mono ${allItems.length ? 'pact' : 'dim'}">${allItems.length ? `${items.length}/${allItems.length}` : '0'} ACTIVE</span></div>
    <div class="dev-list">${items.length ? items.map(item => `<article class="dev-card">
      <div class="dev-head"><span class="mono error">${esc(item.unit || 'HQ')} · ${esc(item.title)}</span><span class="mono dim">T${pad2(item.turn)}</span></div>
      <p class="dev-body">${esc(item.body)}</p>
      <div class="dev-fields">${[['original','原令'],['actual','实际'],['reason','原因'],['authority','授权'],['impact','影响']].filter(([key]) => item.details?.[key]).map(([key, label]) => `<span>${label}</span><b>${esc(item.details[key])}</b>`).join('')}</div>
    </article>`).join('') : '<div class="empty-state">尚无执行偏差回报。通信、指挥组织、行军条件与自主调整都可能产生可追溯的偏差。</div>'}</div>
    <button type="button" class="btn btn-small" id="openReportsFromRail" style="margin-top:5px">查看完整回报</button>`;
}

function renderObjectivePanel() {
  const state = S.live;
  if (!state) return;
  let controlled = 0, total = state.scenario.objectives.length;
  const rows = state.scenario.objectives.map(objective => {
    const node = state.scenario.nodes.find(n => n.id === objective.node);
    const control = state.control[objective.node] || 'neutral';
    if (control === (state.view_side || state.settings.side)) controlled++;
    return `<div class="obj-row"><span class="obj-name"><i></i>${esc(node?.name || objective.node)} <small class="dim">+${objective.points}/T</small></span><span class="control-pill ${control}">${SIDE_EN[control] || 'UNKNOWN'}</span></div>`;
  }).join('');
  $('objectivePanel').innerHTML = `<div class="section-head"><h2>关键目标</h2><span class="mono dim">${controlled}/${total} HELD</span></div>${rows}`;
}

function renderDirectorPanel() {
  const state = S.live;
  if (!state) return;
  const adjudications = state.adjudications || [];
  const latest = adjudications[adjudications.length - 1];
  const pending = state.queued_events || 0;
  const active = state.events.length;
  $('directorPanel').innerHTML = `<div class="section-head"><h2>事件导演 &amp; 混合裁决</h2><span class="mono dim">±10% MAX</span></div>
    ${latest ? `<div class="adjudication-card"><div class="dev-head"><span class="mono primary">T${pad2(latest.turn)} 混合裁决</span><span class="mono ${latest.modifier < 0 ? 'primary' : 'pact'}">${latest.modifier > 0 ? '+' : ''}${Math.round(latest.modifier * 100)}%</span></div><p class="reason">${esc(latest.reason)}</p></div>` : '<div class="empty-state">规则计算基础损失；特殊情况可请求 AI 审查，修正幅度限定 ±10% 并记录依据。</div>'}
    <div class="mini-note">生效事件 ${active} 项 · 待生效 ${pending} 项 · 裁决 ${adjudications.length} 次</div>
    <div class="director-actions"><button type="button" class="btn btn-secondary btn-small" id="openAdjudicateBtn">AI 审查特殊情况</button><button type="button" class="btn btn-danger btn-small" id="openEventBtn">注入随机事件</button></div>`;
}

/* ------------------------------------------------------------------ */
/* replay                                                              */
/* ------------------------------------------------------------------ */
async function ensureHistory(force = false) {
  if (S.history && !force) return S.history;
  S.history = await api('/api/history' + qs());
  return S.history;
}
function historyFrameTime(frame) {
  return frame?.time ? fmtTime(frame.time) + 'Z' : '--:--Z';
}
async function enterReplay(frameIndex) {
  stopReplay();
  await ensureHistory(true);
  const history = S.history;
  if (!history?.frames?.length) { toast('尚无历史帧', true); return; }
  let index = frameIndex;
  if (index === undefined || index === null) index = S.replayFrame ?? S.live?.history_length - 1 ?? history.frames.length - 1;
  index = clamp(Number(index) || 0, 0, history.frames.length - 1);
  await setReplayFrame(index);
}
async function setReplayFrame(index) {
  if (!S.history) await ensureHistory(true);
  index = clamp(index, 0, S.history.frames.length - 1);
  S.replayFrame = index;
  const data = await api('/api/state' + qs({frame:index}));
  S.replayState = data;
  S.state = data;
  S.selected = new Set([...S.selected].filter(id => data.units.some(u => u.id === id)));
  renderReplay();
}
function renderReplay() {
  const state = S.replayState || S.live;
  const history = S.history;
  if (!state || !history) return;
  S.state = state;
  setHeader();
  const frames = history.frames;
  const index = clamp(S.replayFrame ?? frames.length - 1, 0, frames.length - 1);
  const frame = frames[index];
  $('replayFrameClock').textContent = `T${pad2(frame.turn)}/${pad2(state.scenario.duration_turns)} · ${historyFrameTime(frame)}`;
  $('replayMapTitle').textContent = `FRAME T${pad2(frame.turn)} SNAPSHOT · ${String(state.scenario.title || '').toUpperCase()}`;
  $('replayMapMeta').textContent = `SEED #${state.settings.seed} · DETERMINISTIC · ${state.omniscient ? 'GLOBAL' : sideName(state.view_side)} · 只读`;
  $('replayMapStatus').innerHTML = `<span class="status-dot"></span><span>历史态势 / 第 ${frame.turn} 回合 / 不重算 AI</span>`;
  const step = Math.max(1, Math.ceil(frames.length / 12));
  const pillFrames = frames.filter((f, i) => i % step === 0 || i === frames.length - 1 || i === index);
  const seenPills = new Set();
  const uniquePills = pillFrames.filter(f => !seenPills.has(f.index) && seenPills.add(f.index));
  $('replayPills').innerHTML = uniquePills.map(f => `<button type="button" class="turn-pill ${f.index === index ? 'active' : ''}" data-replay-frame="${f.index}">T${pad2(f.turn)} · ${historyFrameTime(f)}${f.events ? ' [事件]' : ''}</button>`).join('');
  $('replayPlay').innerHTML = S.replayPlaying ? `${icon('pause')}<span>暂停回放</span>` : `${icon('play')}<span>自动回放</span>`;
  $('replayPlay').className = `btn ${S.replayPlaying ? 'btn-danger' : 'btn-secondary'} btn-small`;
  $('replayPlay').disabled = frames.length <= 1;
  renderReplayLogs(state);
  renderReplayMatrix(frames, index);
  renderReplayAudit(state, frame);
  if (!replayMap) {
    replayMap = new TacticalMap($('replayMap'), {
      onUnit: id => { S.selected = new Set([id]); renderReplayAudit(state, frame); replayMap.setOptions({selected:S.selected}); renderReplayInspector(state); },
      onNode: id => { S.target = id; replayMap.setOptions({target:id}); },
    });
  }
  replayMap.render(state, {replay:true, selected:S.selected, target:S.target, showSupply:S.mapSupply, showSensors:S.mapSensors});
  renderReplayInspector(state);
}

function renderReplayLogs(state) {
  const logs = state.logs.filter(log => log.turn === state.turn && (log.visibility === 'public' || log.visibility === (state.view_side || state.settings.side) || state.omniscient));
  $('replayLogTitle').textContent = `T${pad2(state.turn)} 10 分钟节点日志`;
  const start = state.time;
  $('replayLogWindow').textContent = logs.length ? `${fmtTime(start)}Z · ${logs.length} 条` : fmtTime(start) + 'Z';
  $('replayLogs').innerHTML = logs.length ? logs.slice(-18).map(log => `<article class="chronology-card ${esc(log.kind)}">
    <div class="chrono-head"><span class="${log.kind === 'combat' ? 'pact' : log.kind === 'deviation' ? 'error' : 'secondary'}">+${fmt(log.step * 10)}M · ${esc(log.kind.toUpperCase())}</span><span class="dim">${esc(log.unit || 'HQ')}</span></div>
    <p><b class="primary">${esc(log.title)}</b><br>${esc(log.body)}</p>
  </article>`).join('') : '<div class="empty-state">本回合没有已送达的公开或本方报告。</div>';
}

function renderReplayMatrix(frames, index) {
  const rows = frames.slice(0, index + 1).slice(-9);
  $('replayMatrix').innerHTML = `<div class="section-head"><h2>回合积分与战力消耗矩阵</h2><span class="mono dim">CUMULATIVE</span></div>
    <div class="table-wrap compact"><table><thead><tr><th>回合</th><th class="nato">北约积分 / 战力</th><th class="pact">华约积分 / 战力</th><th>即知控制</th><th>关键事件</th></tr></thead><tbody>
    ${rows.map(frame => {
      const blueStr = frame.strength?.blue !== undefined ? fmt(frame.strength.blue) : '—';
      const redStr = frame.strength?.red !== undefined ? fmt(frame.strength.red) : '—';
      const eventText = frame.events ? `${frame.events} 项生效` : '—';
      return `<tr class="${frame.index === index ? 'selected' : ''}"><td class="${frame.index === index ? 'primary' : ''}">T${pad2(frame.turn)}</td><td class="nato">${frame.scores.blue} PT / ${blueStr}</td><td class="pact">${frame.scores.red} PT / ${redStr}</td><td>${frame.control_counts.blue}B / ${frame.control_counts.red}R</td><td class="dim">${eventText}</td></tr>`;
    }).join('')}
    </tbody></table></div>`;
}

function renderReplayAudit(state, frame) {
  const logs = state.logs;
  const aiLogs = logs.filter(log => log.kind === 'ai');
  const adjudications = state.adjudications || [];
  const latestAi = [...aiLogs].reverse()[0];
  $('replayAudit').innerHTML = `<div class="section-head"><h2>交战结算与混合裁决审计</h2><span class="mono secondary">T${pad2(frame.turn)}</span></div>
    <div class="audit-block">
      <div class="audit-row"><span class="dim">回合 / 结算节点</span><span>${pad2(frame.turn)} / ${pad2(frame.step)}</span></div>
      <div class="audit-row"><span class="dim">累计积分</span><span><span class="nato">${frame.scores.blue}</span> : <span class="pact">${frame.scores.red}</span></span></div>
      <div class="audit-row"><span class="dim">本方战力</span><span>${fmt(frame.strength?.[state.view_side || state.settings.side] || 0)}</span></div>
      <div class="audit-row"><span class="dim">已知控制</span><span>${frame.control_counts.blue} B / ${frame.control_counts.red} R / ${frame.control_counts.neutral} N</span></div>
      <div class="audit-row"><span class="dim">裁决次数</span><span>${adjudications.length}</span></div>
    </div>
    ${adjudications.length ? adjudications.map(item => `<div class="audit-block"><div class="audit-row"><span class="primary">T${pad2(item.turn)} · ${esc(sideName(item.side))}</span><span class="${item.modifier < 0 ? 'primary' : 'pact'}">${item.modifier > 0 ? '+' : ''}${Math.round(item.modifier * 100)}%</span></div><p class="dev-body" style="margin-top:3px">${esc(item.reason)}</p></div>`).join('') : '<div class="audit-block"><span class="dim mono">本帧没有混合裁决记录。规则计算基础结果。</span></div>'}
    <div class="audit-block"><div class="audit-row"><span class="secondary">已存档模型 / 规则决策</span><span class="dim">${aiLogs.length} LOG</span></div>
      <pre>${esc(latestAi ? JSON.stringify({turn:latestAi.turn, visibility:latestAi.visibility, title:latestAi.title, body:latestAi.body, details:latestAi.details}, null, 2) : '{ \n  "model": "rules-fallback-v1",\n  "tokens": 0,\n  "note": "离线规则决策；回放不重新请求模型"\n}')}</pre>
    </div>
    <div id="replayInspector"></div>`;
  renderReplayInspector(state);
}

function renderReplayInspector(state) {
  const host = $('replayInspector');
  if (!host) return;
  const unit = state.units.find(u => S.selected.has(u.id));
  if (!unit) {
    host.innerHTML = '<div class="audit-block"><div class="audit-row"><span class="dim">选择军标</span><span>查看该帧已送达遥测</span></div><p class="micro">历史帧中的位置、战力和报告均为当时已记录状态；不会因当前局面改变。</p></div>';
    return;
  }
  host.innerHTML = `<div class="audit-block"><div class="audit-row"><span class="primary">${esc(unit.name)}</span><span class="dim">${esc(unit.id)}</span></div>
    <div class="audit-row"><span class="dim">位置</span><span>${esc(nodeName(state, unit.node))}</span></div>
    <div class="audit-row"><span class="dim">战力 / 初始</span><span>${fmt(unit.strength)} / ${fmt(unit.initial_strength)}</span></div>
    <div class="audit-row"><span class="dim">弹药 / 燃油 / 组织</span><span>${fmt(unit.ammo)} / ${fmt(unit.fuel)} / ${fmt(unit.organization)}</span></div>
    <div class="audit-row"><span class="dim">通信 / 最后回报</span><span>${esc(unit.communication)} / +${fmt((unit.last_report_step || 0) * 10)}M</span></div>
  </div>`;
}

function stopReplay() {
  clearTimeout(S.replayTimer);
  S.replayTimer = null;
  S.replayPlaying = false;
}
function toggleReplayPlay() {
  if (S.replayPlaying) { stopReplay(); renderReplay(); return; }
  if (!S.history) return;
  if (S.history.frames.length <= 1) { toast('只有一帧历史，暂无可自动回放内容'); return; }
  if ((S.replayFrame ?? 0) >= S.history.frames.length - 1) {
    setReplayFrame(0).then(() => toggleReplayPlay()).catch(err => showError(err));
    return;
  }
  S.replayPlaying = true;
  const tick = () => {
    if (!S.replayPlaying) return;
    const next = (S.replayFrame ?? 0) + 1;
    if (next >= S.history.frames.length) { stopReplay(); renderReplay(); return; }
    setReplayFrame(next).then(() => {
      if (S.replayPlaying) S.replayTimer = setTimeout(tick, 1000);
    }).catch(err => { stopReplay(); showError(err); });
  };
  renderReplay();
  S.replayTimer = setTimeout(tick, 700);
}
function stepReplay(delta) {
  if (!S.history) return;
  stopReplay();
  setReplayFrame(clamp((S.replayFrame ?? 0) + delta, 0, S.history.frames.length - 1)).catch(err => showError(err));
}

/* ------------------------------------------------------------------ */
/* assessment                                                          */
/* ------------------------------------------------------------------ */
async function enterAssessment() {
  if (!S.live) await refreshLive();
  await ensureHistory(true);
  renderAssessment();
}

function assessmentMetrics() {
  const live = S.live;
  const history = S.history;
  const frames = history?.frames || [];
  const last = frames[frames.length - 1];
  const ownSide = live.view_side || live.settings.side;
  const own = live.units.filter(u => u.side === ownSide);
  const objectives = live.scenario.objectives;
  const controlled = objectives.filter(o => (live.control[o.node] || 'neutral') === ownSide).length;
  const controlRate = objectives.length ? controlled / objectives.length : 0;
  const initial = own.reduce((total, u) => total + (Number(u.initial_strength) || 0), 0);
  const current = own.reduce((total, u) => total + (Number(u.strength) || 0), 0);
  const retention = initial ? current / initial : 0;
  const adjudications = live.adjudications || [];
  const avgModifier = adjudications.length ? adjudications.reduce((total, a) => total + (Number(a.modifier) || 0), 0) / adjudications.length : 0;
  const deviations = live.logs.filter(log => log.kind === 'deviation').length;
  const scoreDiff = live.scores.blue - live.scores.red;
  return {live, history, frames, last, ownSide, own, objectives, controlled, controlRate, initial, current, retention, adjudications, avgModifier, deviations, scoreDiff};
}

function renderAssessment() {
  if (!S.live || !S.history) return;
  setHeader();
  const m = assessmentMetrics();
  const {live, frames, ownSide} = m;
  const status = live.status === 'finished' ? 'CAMPAIGN END' : 'IN PROGRESS';
  $('assessmentTitle').textContent = `${live.scenario.title || '富尔达战役'} · 综合评估`;
  $('assessmentSubtitle').textContent = `${status} · ${live.turn}/${live.scenario.duration_turns} TURNS · SEED #${live.settings.seed} · 只读规则评估`;
  const verdict = live.status === 'finished'
    ? (live.scores.blue === live.scores.red ? '平局' : `${sideName(live.scores.blue > live.scores.red ? 'blue' : 'red')}积分领先`)
    : '推演进行中';
  $('assessmentVerdictBadge').textContent = verdict;
  $('assessmentVerdictBadge').className = `badge ${live.status === 'finished' ? 'badge-primary' : 'badge-muted'}`;
  const objectiveControl = m.controlRate;
  const ownRetention = m.retention;
  const last = frames[frames.length - 1];
  const ownStrength = last?.strength?.[ownSide];
  const enemySide = ownSide === 'blue' ? 'red' : 'blue';
  const enemyStrength = last?.strength?.[enemySide];
  const kpi = [
    {label:'战役胜负裁定', tag:status, value:live.status === 'finished' ? verdict : '推演进行中', tone:m.scoreDiff >= 0 ? 'nato' : 'pact', note:`当前积分 ${live.scores.blue} : ${live.scores.red} · 差值 ${m.scoreDiff >= 0 ? '+' : ''}${m.scoreDiff} PT`},
    {label:'关键地域控制率', tag:'OBJECTIVES', value:`${Math.round(objectiveControl * 100)}% (${m.controlled}/${m.objectives.length})`, tone:'primary', note:`${m.controlled} 个关键目标处于本方控制；其余为敌方或未知`},
    {label:'本方战力留存', tag:'ATTRITION', value:`${Math.round(ownRetention * 100)}%`, tone:'', note:`${fmt(m.current)} / ${fmt(m.initial)} STR${enemyStrength !== undefined ? ` · 敌 ${fmt(enemyStrength)} STR` : ' · 敌方战力未获知'}`},
    {label:'混合裁决与偏差', tag:'AI AUDIT', value:`${m.adjudications.length} 次裁决`, tone:'secondary', note:`平均修正 ${m.avgModifier >= 0 ? '+' : ''}${Math.round(m.avgModifier * 100)}% · 执行偏差 ${m.deviations} 条`},
  ];
  $('assessmentKpis').innerHTML = kpi.map(item => `<article class="kpi"><div class="kpi-top"><span>${esc(item.label)}</span><span>${esc(item.tag)}</span></div><div class="kpi-value ${item.tone}">${esc(item.value)}</div><p>${esc(item.note)}</p></article>`).join('');
  renderScoreChart(frames, live);
  renderObjectiveAudit(m);
  renderAssessmentTimeline(live);
  renderRadar(live, m);
  renderUnitSummary(live, ownSide);
  renderStaffVerdict(m);
}

function chartPath(points, width, height, pad) {
  if (!points.length) return '';
  const maxX = points.length > 1 ? points.length - 1 : 1;
  return points.map((point, index) => `${index ? 'L' : 'M'} ${(pad.l + index / maxX * width).toFixed(1)} ${(pad.t + height - clamp(point, 0, 1) * height).toFixed(1)}`).join(' ');
}

function renderScoreChart(frames, live) {
  const width = 620, height = 200, pad = {l:42, r:16, t:18, b:30};
  const scores = frames.flatMap(f => [f.scores.blue, f.scores.red]);
  const maxScore = Math.max(10, ...scores);
  const strengthMax = Math.max(100, ...frames.flatMap(f => Object.values(f.strength || {})));
  const blue = frames.map(f => (f.scores.blue || 0) / maxScore);
  const red = frames.map(f => (f.scores.red || 0) / maxScore);
  const blueStr = frames.map(f => (f.strength?.blue || 0) / strengthMax);
  const redStr = frames.map(f => (f.strength?.red || 0) / strengthMax);
  const hasEnemyStrength = frames.some(f => f.strength?.red !== undefined);
  const n = frames.length;
  const xAt = i => pad.l + (n <= 1 ? 0 : i / (n - 1) * width);
  const yAt = v => pad.t + height - v * height;
  const grid = [0, .25, .5, .75, 1].map(v => `<line x1="${pad.l}" y1="${yAt(v)}" x2="${pad.l + width}" y2="${yAt(v)}" stroke="#263330" stroke-width="1" stroke-dasharray="3 3"/><text x="8" y="${yAt(v) + 3}" fill="#859490" font-family="Source Code Pro, monospace" font-size="8">${Math.round(v * maxScore)}</text>`).join('');
  const xLabels = frames.filter((f, i) => i === 0 || i === n - 1 || i === Math.floor((n - 1) / 2) || f.events).slice(0, 8).map(f => `<text x="${xAt(f.index)}" y="${pad.t + height + 16}" fill="${f.index === n - 1 ? '#C0E8FF' : '#859490'}" font-family="Source Code Pro, monospace" font-size="8" text-anchor="middle">T${pad2(f.turn)}</text>`).join('');
  const events = frames.filter(f => f.events || f.adjudications).slice(-6).map(f => `<line x1="${xAt(f.index)}" y1="${pad.t}" x2="${xAt(f.index)}" y2="${pad.t + height}" stroke="#FF8D4B" stroke-opacity=".22" stroke-dasharray="3 4"/><circle cx="${xAt(f.index)}" cy="${pad.t + 4}" r="2" fill="#FF8D4B"/>`).join('');
  $('scoreChart').innerHTML = `
    <rect x="0" y="0" width="760" height="300" fill="#0A0F10"/>
    <g transform="translate(40 24)">${grid}${events}${xLabels}
      <path d="${chartPath(blue, width, height, pad)}" fill="none" stroke="#7BD1FA" stroke-width="2"/>
      <path d="${chartPath(red, width, height, pad)}" fill="none" stroke="#FF8D4B" stroke-width="1.7"/>
      <path d="${chartPath(blueStr, width, height, pad)}" fill="none" stroke="#7BD1FA" stroke-width="1" stroke-dasharray="4 4" opacity=".6"/>
      ${hasEnemyStrength ? `<path d="${chartPath(redStr, width, height, pad)}" fill="none" stroke="#FF8D4B" stroke-width="1" stroke-dasharray="4 4" opacity=".55"/>` : ''}
      <circle cx="${xAt(n-1)}" cy="${yAt(blue[n-1] || 0)}" r="3.2" fill="#7BD1FA"/>
      <circle cx="${xAt(n-1)}" cy="${yAt(red[n-1] || 0)}" r="3.2" fill="#FF8D4B"/>
      <text x="${xAt(n-1) - 4}" y="${yAt(blue[n-1] || 0) - 8}" fill="#C0E8FF" font-family="Source Code Pro, monospace" font-size="8" text-anchor="end">NATO ${frames[n-1]?.scores.blue ?? 0}</text>
      <text x="${xAt(n-1) - 4}" y="${yAt(red[n-1] || 0) + 12}" fill="#FF8D4B" font-family="Source Code Pro, monospace" font-size="8" text-anchor="end">PACT ${frames[n-1]?.scores.red ?? 0}</text>
      <text x="${pad.l}" y="${pad.t + height + 26}" fill="#859490" font-family="Source Code Pro, monospace" font-size="8">实线 积分 · 虚线 战力留存${hasEnemyStrength ? '' : ' · 敌方战力未获知'}</text>
    </g>`;
  $('scoreChart').setAttribute('aria-label', `积分演化：NATO ${frames[frames.length-1]?.scores.blue ?? 0}，PACT ${frames[frames.length-1]?.scores.red ?? 0}`);
}

function renderObjectiveAudit(m) {
  const {live, frames, ownSide} = m;
  const rows = live.scenario.objectives.map(objective => {
    const node = live.scenario.nodes.find(n => n.id === objective.node);
    let controlledTurns = 0;
    frames.forEach(frame => { if (frame.objective_control?.[objective.node] === ownSide) controlledTurns++; });
    const control = live.control[objective.node] || 'neutral';
    const earned = controlledTurns * objective.points;
    const status = control === ownSide ? 'HELD' : control === 'neutral' ? 'UNKNOWN' : 'ENEMY';
    return `<tr><td class="primary">${esc(node?.name || objective.node)}</td><td class="${control === 'blue' ? 'nato' : control === 'red' ? 'pact' : 'dim'}">${SIDE_EN[control] || 'UNKNOWN'}</td><td>${controlledTurns} / ${frames.length}</td><td class="primary">+${earned} PT</td><td class="${status === 'HELD' ? 'primary' : status === 'ENEMY' ? 'pact' : 'dim'}">${status}</td></tr>`;
  }).join('');
  $('objectiveAudit').innerHTML = `<table><thead><tr><th>节点</th><th>终局 / 当前控制</th><th>本方控制回合</th><th>本方累计得分</th><th>状态</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function renderAssessmentTimeline(live) {
  const items = live.logs.filter(log => ['system','event','adjudication','summary','deviation','ai'].includes(log.kind)).slice(-24).reverse();
  $('assessmentTimeline').innerHTML = items.length ? items.map(log => `<div class="tl-item ${esc(log.kind)}"><span class="dim">T${pad2(log.turn)}</span><span class="${log.kind === 'adjudication' ? 'pact' : log.kind === 'event' ? 'secondary' : 'primary'}">${esc(log.kind.toUpperCase())}</span><span class="tl-body"><b>${esc(log.title)}</b> ${esc(log.body)}</span></div>`).join('') : '<div class="empty-state">尚无事件或裁决记录。</div>';
}

function renderRadar(live, m) {
  const own = m.own;
  const lost = live.units.filter(u => (u.side === m.ownSide) && (u.communication || '').includes('失联')).length;
  const contacts = live.contacts.length;
  const recon = own.filter(u => u.kind === 'recon').length;
  const values = {
    mobility: clamp(avg(own, 'fuel') * .55 + (100 - avg(own, 'fatigue')) * .45, 0, 100),
    logistics: clamp(avg(own, 'ammo') * .55 + (own.filter(u => u.supply_connected !== false).length / Math.max(1, own.length)) * 45, 0, 100),
    comms: clamp(100 - lost / Math.max(1, own.length) * 100 - m.deviations * 4, 0, 100),
    recon: clamp(45 + contacts * 7 + recon * 10, 0, 100),
    autonomy: clamp(45 + (live.settings.autonomy ? 15 : 0) + (own.length ? avg(own.map(u => ({initiative:u.commander?.initiative ?? .6})), 'initiative') : .6) * 30 - m.deviations * 3, 0, 100),
  };
  const labels = ['机动速度', '补给维持', '通信韧性', '侦察覆盖', '自主协同'];
  const valuesArr = [values.mobility, values.logistics, values.comms, values.recon, values.autonomy];
  const cx = 210, cy = 126, radius = 88;
  const point = (v, i) => {
    const angle = -Math.PI / 2 + i * Math.PI * 2 / 5;
    const r = radius * clamp(v, 0, 100) / 100;
    return [cx + Math.cos(angle) * r, cy + Math.sin(angle) * r];
  };
  const rings = [1, .68, .36].map(scale => {
    const pts = Array.from({length:5}, (_, i) => point(100 * scale, i).map(v => v.toFixed(1)).join(',')).join(' ');
    return `<polygon points="${pts}" fill="none" stroke="#263330" stroke-width="1"/>`;
  }).join('');
  const axes = Array.from({length:5}, (_, i) => {
    const [x, y] = point(100, i);
    return `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="#3C4946" stroke-width="1"/>`;
  }).join('');
  const polygon = valuesArr.map((v, i) => point(v, i).map(n => n.toFixed(1)).join(',')).join(' ');
  const labelsSvg = labels.map((label, i) => {
    const [x, y] = point(124, i);
    const anchor = i === 0 ? 'middle' : i === 1 ? 'start' : i === 2 ? 'start' : i === 3 ? 'end' : 'end';
    return `<text x="${x.toFixed(1)}" y="${(y + 3).toFixed(1)}" fill="#C0E8FF" font-family="Source Code Pro, monospace" font-size="8" text-anchor="${anchor}">${label} ${Math.round(valuesArr[i])}</text>`;
  }).join('');
  $('radarChart').innerHTML = `<rect width="420" height="250" fill="#0A0F10"/>${rings}${axes}<polygon points="${polygon}" fill="rgba(123,209,250,.14)" stroke="#7BD1FA" stroke-width="2"/>${labelsSvg}<text x="${cx}" y="${cy + 4}" fill="#859490" font-family="Source Code Pro, monospace" font-size="7" text-anchor="middle">本方 ${SIDE_EN[m.ownSide]}</text>`;
}

function renderUnitSummary(live, ownSide) {
  const units = live.units.filter(u => u.side === ownSide || live.omniscient);
  const rows = units.map(unit => {
    const change = `${fmt(unit.initial_strength)} → ${fmt(unit.strength)}`;
    const comms = (unit.communication || '').includes('失联') ? '<span class="error">失联</span>' : '<span class="primary">畅通</span>';
    return `<tr><td class="${unit.side === 'blue' ? 'nato' : 'pact'}">${esc(unit.name)}<br><span class="dim">${esc(unit.id)}</span></td><td class="primary">${change}</td><td>${comms}</td><td class="dim">${esc(nodeName(live, unit.node))}</td></tr>`;
  }).join('');
  $('unitSummary').innerHTML = `<table><thead><tr><th>部队番号</th><th>战力变化</th><th>通信</th><th>位置</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="dim">无可见单位</td></tr>'}</tbody></table>`;
}

function renderStaffVerdict(m) {
  const live = m.live;
  const strongest = [...m.own].sort((a, b) => (a.initial_strength - a.strength) - (b.initial_strength - b.strength))[0];
  const worst = [...m.own].sort((a, b) => (b.initial_strength - b.strength) - (a.initial_strength - a.strength))[0];
  const objectives = live.scenario.objectives;
  const held = objectives.filter(o => live.control[o.node] === m.ownSide);
  const lost = objectives.filter(o => live.control[o.node] && live.control[o.node] !== m.ownSide && live.control[o.node] !== 'neutral');
  const events = live.logs.filter(log => log.kind === 'event').length;
  const adjudications = live.adjudications || [];
  const lines = [];
  lines.push(`积分 ${live.scores.blue} : ${live.scores.red}，${m.scoreDiff === 0 ? '双方持平' : (m.scoreDiff > 0 ? 'NATO' : 'PACT') + ` 领先 ${Math.abs(m.scoreDiff)} PT`}。当前控制 ${held.length}/${objectives.length} 个关键目标${lost.length ? `，${lost.map(o => nodeName(live, o.node)).join('、')} 处于对方控制` : ''}。`);
  if (worst && worst.initial_strength > worst.strength) lines.push(`战损最高的是 ${worst.name}：${fmt(worst.initial_strength)} → ${fmt(worst.strength)} STR（-${fmt(worst.initial_strength - worst.strength)}）。${worst.communication !== '畅通' ? '该部当前通信受限，回报可能滞后。' : '建议评估轮换与整补优先级。'}`);
  if (strongest && strongest !== worst && strongest.initial_strength > strongest.strength) lines.push(`${strongest.name} 战损最低（-${fmt(strongest.initial_strength - strongest.strength)} STR），可作为后续反击或预备队选项。`);
  lines.push(`已记录 ${events} 项战区事件、${adjudications.length} 次混合裁决、${m.deviations} 条执行偏差。${live.omniscient ? '当前为全局观察，双方完整态势可见。' : '评估只使用本方可知信息；敌方战力与真实控制可能仍存在不确定性。'}`);
  $('staffVerdict').innerHTML = lines.map(line => `<p>${esc(line)}</p>`).join('');
}

/* ------------------------------------------------------------------ */
/* editor                                                              */
/* ------------------------------------------------------------------ */
async function enterEditor() {
  if (!S.editor) await loadEditor();
  renderEditor();
}
async function loadEditor() {
  showLoading('正在读取当前剧本…');
  try {
    const response = await fetch('/api/export?kind=scenario');
    if (!response.ok) throw new ApiError('无法读取当前剧本', response.status);
    const draft = await response.json();
    S.editor = {draft, sourceName:'fulda-1989.json', validation:null, jsonDirty:false, dirty:false};
  } finally { hideLoading(); }
}

function renderEditor() {
  if (!S.editor) return;
  setHeader();
  const draft = S.editor.draft;
  const nodes = Array.isArray(draft.nodes) ? draft.nodes : [];
  const roads = Array.isArray(draft.roads) ? draft.roads : [];
  const units = Array.isArray(draft.units) ? draft.units : [];
  const validation = S.editor.validation;
  $('editorSchemaState').textContent = validation ? (validation.errors?.length ? `${validation.errors.length} ERRORS` : `VALID · ${validation.stats?.nodes || nodes.length} NODES / ${validation.stats?.roads || roads.length} ROADS`) : '未校验';
  $('editorSchemaState').className = `mono ${validation ? (validation.errors?.length ? 'error' : 'primary') : 'primary'}`;
  $('editorStats').textContent = `${nodes.length} NODES / ${roads.length} ROADS / ${units.length} UNITS`;
  $('editorDuration').textContent = `${draft.duration_turns || '--'} TURNS × ${draft.turn_minutes || '--'}M`;
  renderEditorMeta();
  renderEditorNodes();
  renderEditorRoads();
  renderEditorUnits();
  renderEditorObjectives();
  renderEditorDepots();
  renderEditorEvents();
  renderEditorJson();
  renderEditorValidation();
}

function renderEditorMeta() {
  const draft = S.editor.draft;
  const bounds = Array.isArray(draft.bounds) ? draft.bounds : [0, 0, 1, 1];
  const rules = draft.rules || {};
  const goals = draft.goals || {};
  $('editorMetaForm').innerHTML = `
    <div class="form-stack">
      <label class="field"><span class="field-label">剧本名称 / TITLE</span><input data-sc="title" value="${attr(draft.title || '')}" maxlength="200"></label>
      <div class="form-row"><label class="field"><span class="field-label">起始时间</span><input data-sc="start_time" type="text" value="${attr(draft.start_time || '')}" placeholder="1989-06-20T05:00:00"></label>
      <label class="field"><span class="field-label">回合总数</span><input data-sc="duration_turns" data-num="1" type="number" min="1" max="240" value="${attr(draft.duration_turns)}"></label></div>
      <div class="form-row"><label class="field"><span class="field-label">单回合时长（10–120M）</span><input data-sc="turn_minutes" data-num="1" type="number" min="10" max="120" step="10" value="${attr(draft.turn_minutes)}"></label>
      <label class="field"><span class="field-label">格式版本</span><input value="${attr(draft.format || 'fulda-scenario')} v${attr(draft.version || 1)}" readonly></label></div>
      <label class="field"><span class="field-label">副标题 / SUBTITLE</span><input data-sc="subtitle" value="${attr(draft.subtitle || '')}"></label>
      <label class="field"><span class="field-label">战区边界 [W, S, E, N]</span><div class="form-row four">${[0,1,2,3].map(i => `<input data-bound="${i}" type="number" step="0.001" value="${attr(bounds[i])}" aria-label="边界 ${i + 1}">`).join('')}</div></label>
      <span class="field-label">规则距离 / RULES</span>
      <div class="form-row"><label class="field"><span class="field-label">行军 KM/H</span><input data-sc="rules.movement_kph" data-num="1" type="number" min="1" max="45" step="1" value="${attr(rules.movement_kph ?? 18)}"></label>
      <label class="field"><span class="field-label">交战 KM</span><input data-sc="rules.combat_range_km" data-num="1" type="number" min="0.5" max="12" step="0.5" value="${attr(rules.combat_range_km ?? 5.5)}"></label></div>
      <div class="form-row"><label class="field"><span class="field-label">侦察 KM</span><input data-sc="rules.detection_km" data-num="1" type="number" min="3" max="35" step="1" value="${attr(rules.detection_km ?? 16)}"></label>
      <label class="field"><span class="field-label">补给 KM</span><input data-sc="rules.supply_range_km" data-num="1" type="number" min="10" max="150" step="1" value="${attr(rules.supply_range_km ?? 65)}"></label></div>
      <label class="field"><span class="field-label">北约任务目标</span><textarea data-goal="blue" rows="2">${esc(goals.blue || '')}</textarea></label>
      <label class="field"><span class="field-label">华约任务目标</span><textarea data-goal="red" rows="2">${esc(goals.red || '')}</textarea></label>
      <details class="editor-details"><summary>背景与出处 / PROVENANCE</summary><label class="field"><span class="field-label">背景说明</span><textarea data-sc="description" rows="3">${esc(draft.description || '')}</textarea></label><label class="field"><span class="field-label">资料出处</span><textarea data-sc="provenance" rows="3">${esc(draft.provenance || '')}</textarea></label></details>
    </div>`;
}

function renderEditorNodes() {
  const draft = S.editor.draft;
  const nodes = draft.nodes || [];
  const objectives = new Set((draft.objectives || []).map(o => o.node));
  $('editorNodes').innerHTML = `<table><thead><tr><th>ID</th><th>地名 / NAME</th><th>地形</th><th>初始控制</th><th>经度</th><th>纬度</th><th>角色</th><th></th></tr></thead><tbody>${nodes.map((node, index) => {
    const role = objectives.has(node.id) ? 'objective' : (draft.depots || []).some(d => d.node === node.id) ? 'depot' : 'standard';
    return `<tr><td class="primary mono">${esc(node.id)}</td>
      <td><input data-arr="nodes" data-idx="${index}" data-field="name" value="${attr(node.name || '')}"></td>
      <td><select data-arr="nodes" data-idx="${index}" data-field="terrain">${Object.entries(TERRAIN).map(([key, label]) => `<option value="${key}" ${node.terrain === key ? 'selected' : ''}>${key} / ${label}</option>`).join('')}</select></td>
      <td><select data-arr="nodes" data-idx="${index}" data-field="control">${['blue','red','neutral'].map(side => `<option value="${side}" ${node.control === side ? 'selected' : ''}>${side}</option>`).join('')}</select></td>
      <td><input data-arr="nodes" data-idx="${index}" data-field="lon" data-num="1" type="number" step="0.001" value="${attr(node.lon)}"></td>
      <td><input data-arr="nodes" data-idx="${index}" data-field="lat" data-num="1" type="number" step="0.001" value="${attr(node.lat)}"></td>
      <td class="${role === 'objective' ? 'secondary' : role === 'depot' ? 'primary' : 'dim'}">${role}</td>
      <td><button type="button" class="icon-btn" data-remove-arr="nodes" data-idx="${index}" aria-label="删除节点" title="删除节点">${icon('trash')}</button></td></tr>`;
  }).join('')}</tbody></table>`;
}

function renderEditorRoads() {
  const draft = S.editor.draft;
  const nodes = draft.nodes || [];
  const roads = draft.roads || [];
  $('editorRoadCount').textContent = `${roads.length} LINKS`;
  $('editorRoads').innerHTML = `<table><thead><tr><th>A</th><th>B</th><th>通行系数</th><th></th></tr></thead><tbody>${roads.map((road, index) => `<tr>
    <td><select data-arr="roads" data-idx="${index}" data-field="a">${nodes.map(n => `<option value="${attr(n.id)}" ${road.a === n.id ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></td>
    <td><select data-arr="roads" data-idx="${index}" data-field="b">${nodes.map(n => `<option value="${attr(n.id)}" ${road.b === n.id ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></td>
    <td><input data-arr="roads" data-idx="${index}" data-field="quality" data-num="1" type="number" min="0.3" max="1" step="0.05" value="${attr(road.quality ?? 1)}"></td>
    <td><button type="button" class="icon-btn" data-remove-arr="roads" data-idx="${index}" aria-label="删除道路">${icon('trash')}</button></td>
  </tr>`).join('')}</tbody></table>`;
}

const UNIT_TEMPLATE = {id:'new-unit', name:'新编单位', side:'blue', kind:'mech', node:'', formation:'独立编组', strength:80, ammo:80, fuel:80, organization:85, fatigue:10, commander:{name:'值班指挥官', competence:.65, initiative:.6, caution:.5}, autonomy:true};

function renderEditorUnits() {
  const draft = S.editor.draft;
  const nodes = draft.nodes || [];
  const units = draft.units || [];
  $('editorUnits').innerHTML = `<table><thead><tr><th>单位 ID</th><th>名称</th><th>阵营</th><th>兵种</th><th>部署节点</th><th>STR</th><th>AMMO</th><th>FUEL</th><th>ORG</th><th>自主</th><th></th></tr></thead><tbody>${units.map((unit, index) => `<tr>
    <td class="primary mono">${esc(unit.id)}<br><span class="dim" style="font-size:7px;font-weight:400">${esc(unit.commander?.name || '值班指挥官')}</span></td>
    <td><input data-arr="units" data-idx="${index}" data-field="name" value="${attr(unit.name || '')}"></td>
    <td><select data-arr="units" data-idx="${index}" data-field="side">${['blue','red'].map(side => `<option value="${side}" ${unit.side === side ? 'selected' : ''}>${side}</option>`).join('')}</select></td>
    <td><select data-arr="units" data-idx="${index}" data-field="kind">${Object.entries(KIND_EN).map(([key, label]) => `<option value="${key}" ${unit.kind === key ? 'selected' : ''}>${label}</option>`).join('')}</select></td>
    <td><select data-arr="units" data-idx="${index}" data-field="node">${nodes.map(n => `<option value="${attr(n.id)}" ${unit.node === n.id ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></td>
    <td><input data-arr="units" data-idx="${index}" data-field="strength" data-num="1" type="number" min="0" max="100" value="${attr(unit.strength)}"></td>
    <td><input data-arr="units" data-idx="${index}" data-field="ammo" data-num="1" type="number" min="0" max="100" value="${attr(unit.ammo)}"></td>
    <td><input data-arr="units" data-idx="${index}" data-field="fuel" data-num="1" type="number" min="0" max="100" value="${attr(unit.fuel)}"></td>
    <td><input data-arr="units" data-idx="${index}" data-field="organization" data-num="1" type="number" min="0" max="100" value="${attr(unit.organization)}"></td>
    <td><input data-arr="units" data-idx="${index}" data-field="autonomy" type="checkbox" ${unit.autonomy !== false ? 'checked' : ''} aria-label="自主整补授权"></td>
    <td><button type="button" class="icon-btn" data-remove-arr="units" data-idx="${index}" aria-label="删除单位">${icon('trash')}</button></td>
  </tr>`).join('')}</tbody></table>`;
}

function renderEditorObjectives() {
  const draft = S.editor.draft;
  const nodes = draft.nodes || [];
  const objectives = draft.objectives || [];
  $('editorObjectives').innerHTML = `<table><thead><tr><th>节点</th><th>每回合分值</th><th></th></tr></thead><tbody>${objectives.map((objective, index) => `<tr>
    <td><select data-arr="objectives" data-idx="${index}" data-field="node">${nodes.map(n => `<option value="${attr(n.id)}" ${objective.node === n.id ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></td>
    <td><input data-arr="objectives" data-idx="${index}" data-field="points" data-num="1" type="number" min="1" max="20" value="${attr(objective.points)}"></td>
    <td><button type="button" class="icon-btn" data-remove-arr="objectives" data-idx="${index}" aria-label="删除目标">${icon('trash')}</button></td>
  </tr>`).join('')}</tbody></table>`;
}

function renderEditorDepots() {
  const draft = S.editor.draft;
  const nodes = draft.nodes || [];
  const depots = draft.depots || [];
  $('editorDepots').innerHTML = `<table><thead><tr><th>节点</th><th>阵营</th><th>弹药</th><th>燃油</th><th></th></tr></thead><tbody>${depots.map((depot, index) => `<tr>
    <td><select data-arr="depots" data-idx="${index}" data-field="node">${nodes.map(n => `<option value="${attr(n.id)}" ${depot.node === n.id ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></td>
    <td><select data-arr="depots" data-idx="${index}" data-field="side">${['blue','red'].map(side => `<option value="${side}" ${depot.side === side ? 'selected' : ''}>${side}</option>`).join('')}</select></td>
    <td><input data-arr="depots" data-idx="${index}" data-field="ammo" data-num="1" type="number" min="0" max="100000" value="${attr(depot.ammo)}"></td>
    <td><input data-arr="depots" data-idx="${index}" data-field="fuel" data-num="1" type="number" min="0" max="100000" value="${attr(depot.fuel)}"></td>
    <td><button type="button" class="icon-btn" data-remove-arr="depots" data-idx="${index}" aria-label="删除补给站">${icon('trash')}</button></td>
  </tr>`).join('')}</tbody></table>`;
}

function renderEditorEvents() {
  const draft = S.editor.draft;
  const events = draft.event_library || [];
  $('editorEvents').innerHTML = events.map((event, index) => `<article class="event-editor-card">
    <div class="event-top"><span class="primary mono">${esc(event.id || 'event')}</span><button type="button" class="icon-btn" data-remove-arr="event_library" data-idx="${index}" aria-label="删除事件">${icon('trash')}</button></div>
    <div class="form-row"><label class="field"><span class="field-label">类型</span><select data-arr="event_library" data-idx="${index}" data-field="kind">${['weather','road','comms','supply','friction'].map(kind => `<option value="${kind}" ${event.kind === kind ? 'selected' : ''}>${kind}</option>`).join('')}</select></label>
    <label class="field"><span class="field-label">强度</span><input data-arr="event_library" data-idx="${index}" data-field="severity" data-num="1" type="number" min="0" max="0.6" step="0.05" value="${attr(event.severity ?? .3)}"></label></div>
    <label class="field"><span class="field-label">名称</span><input data-arr="event_library" data-idx="${index}" data-field="title" value="${attr(event.title || '')}"></label>
    <div class="form-row four"><label class="field"><span class="field-label">持续</span><input data-arr="event_library" data-idx="${index}" data-field="duration" data-num="1" type="number" min="1" max="12" value="${attr(event.duration ?? 2)}"></label>
    <label class="field"><span class="field-label">概率</span><input data-arr="event_library" data-idx="${index}" data-field="probability" data-num="1" type="number" min="0" max="1" step="0.05" value="${attr(event.probability ?? .1)}"></label>
    <label class="field"><span class="field-label">冷却</span><input data-arr="event_library" data-idx="${index}" data-field="cooldown" data-num="1" type="number" min="1" max="100" value="${attr(event.cooldown ?? 4)}"></label>
    <label class="field"><span class="field-label">起始</span><input data-arr="event_library" data-idx="${index}" data-field="earliest_turn" data-num="1" type="number" min="0" max="240" value="${attr(event.earliest_turn ?? 1)}"></label></div>
    <label class="field"><span class="field-label">说明</span><textarea data-arr="event_library" data-idx="${index}" data-field="description" rows="2">${esc(event.description || '')}</textarea></label>
  </article>`).join('');
}

function renderEditorJson() {
  if (!S.editor.jsonDirty) $('editorJson').value = JSON.stringify(S.editor.draft, null, 2);
  $('editorJsonState').textContent = S.editor.jsonDirty ? 'UNSYNCED' : 'SYNCED';
  $('editorJsonState').className = `mono ${S.editor.jsonDirty ? 'pact' : 'dim'}`;
}

function renderEditorValidation() {
  const host = $('editorValidation');
  const validation = S.editor.validation;
  if (!validation) {
    host.className = 'validation-box';
    host.innerHTML = '<div class="v-title">JSON 校验状态 / NOT CHECKED</div><p>编辑后点击“校验剧本”或“校验并启动推演”。服务端会检查版本、引用、资源守恒、路径与事件数值。</p>';
    return;
  }
  if (validation.errors?.length) {
    host.className = 'validation-box invalid';
    host.innerHTML = `<div class="v-title">校验失败 · ${validation.errors.length} 项异常</div><ul class="validation-list">${validation.errors.slice(0, 12).map(error => `<li><span class="mono secondary">${esc(error.path)}</span> ${esc(error.message)}</li>`).join('')}</ul>${validation.errors.length > 12 ? '<p class="micro">仅显示前 12 条。</p>' : ''}`;
    return;
  }
  host.className = 'validation-box valid';
  const stats = validation.stats || {};
  host.innerHTML = `<div class="v-title">校验通过 · 可以启动推演</div><p class="mono">${stats.nodes || 0} NODES / ${stats.roads || 0} ROADS / ${stats.units || 0} UNITS · ${stats.objectives || 0} OBJECTIVES · ${stats.events || 0} EVENTS</p><p class="micro">启动会替换当前战役；当前存档不会自动备份，建议先导出。</p>`;
}

function setEditorDraftValue(target) {
  const draft = S.editor.draft;
  const num = target.dataset.num === '1';
  let value = target.type === 'checkbox' ? target.checked : target.value;
  if (num) value = value === '' ? 0 : Number(value);
  if (target.dataset.sc) {
    const parts = target.dataset.sc.split('.');
    let obj = draft;
    for (let i = 0; i < parts.length - 1; i++) {
      if (!obj[parts[i]] || typeof obj[parts[i]] !== 'object') obj[parts[i]] = {};
      obj = obj[parts[i]];
    }
    obj[parts[parts.length - 1]] = value;
  } else if (target.dataset.bound !== undefined) {
    if (!Array.isArray(draft.bounds)) draft.bounds = [0, 0, 1, 1];
    draft.bounds[Number(target.dataset.bound)] = Number(value) || 0;
  } else if (target.dataset.goal) {
    if (!draft.goals || typeof draft.goals !== 'object') draft.goals = {};
    draft.goals[target.dataset.goal] = value;
  } else if (target.dataset.arr) {
    const list = draft[target.dataset.arr];
    const item = list?.[Number(target.dataset.idx)];
    if (item) item[target.dataset.field] = value;
  }
  S.editor.dirty = true;
  S.editor.validation = null;
  $('editorSchemaState').textContent = '未校验';
  $('editorSchemaState').className = 'mono primary';
  $('editorStats').textContent = `${(draft.nodes || []).length} NODES / ${(draft.roads || []).length} ROADS / ${(draft.units || []).length} UNITS`;
  $('editorDuration').textContent = `${draft.duration_turns || '--'} TURNS × ${draft.turn_minutes || '--'}M`;
  S.editor.jsonDirty = false;
  renderEditorJson();
  renderEditorValidation();
}

async function validateEditor() {
  if (!S.editor) return null;
  const response = await api('/api/validate', {scenario:S.editor.draft}).catch(error => error);
  if (response instanceof Error) {
    const errors = response instanceof ApiError
      ? (response.payload?.error?.errors || [{path:'$', label:'规则校验', message:response.message}])
      : [{path:'$', label:'本机服务', message:response.message || '无法连接本机服务'}];
    S.editor.validation = {errors};
    renderEditorValidation();
    $('editorSchemaState').textContent = `${errors.length} ERRORS`;
    $('editorSchemaState').className = 'mono error';
    toast(`校验失败：${errors.length} 项异常`, true);
    return false;
  }
  S.editor.draft = response.scenario || S.editor.draft;
  S.editor.validation = {stats:response.stats};
  S.editor.jsonDirty = false;
  renderEditor();
  toast('剧本校验通过');
  return true;
}

async function startEditorCampaign() {
  if (!S.editor) return;
  const ok = await validateEditor();
  if (!ok) return;
  const confirmed = await confirmAction('启动新战役', '启动会替换当前战役，并未覆盖已导出的文件。是否继续？');
  if (!confirmed) return;
  const scenario = S.editor.draft;
  const result = await runAction('/api/new', {scenario, settings:S.live?.settings}, {
    loading:'正在安装剧本并初始化战役…', message:'新剧本已载入；开始实时推演', errorMode:'dialog',
  });
  if (result) {
    S.editor = null;
    S.history = null;
    S.selected.clear();
    S.target = '';
    S.intentDraft = '';
    navigate('live');
  }
}

function addEditorNode() {
  const draft = S.editor.draft;
  const nodes = draft.nodes;
  let n = nodes.length + 1;
  while (nodes.some(node => node.id === `node-${n}`)) n++;
  const bounds = Array.isArray(draft.bounds) ? draft.bounds : [9, 50, 10, 51];
  nodes.push({id:`node-${n}`, name:`新节点 ${n}`, lon:Number(((bounds[0] + bounds[2]) / 2).toFixed(3)), lat:Number(((bounds[1] + bounds[3]) / 2).toFixed(3)), terrain:'plain', control:'neutral'});
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor(); toast('已新增节点；请在表格中编辑名称与坐标');
}
function addEditorRoad() {
  const draft = S.editor.draft;
  if ((draft.nodes || []).length < 2) return toast('至少需要两个节点', true);
  draft.roads.push({a:draft.nodes[0].id, b:draft.nodes[1].id, quality:1});
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor();
}
function addEditorUnit() {
  const draft = S.editor.draft;
  const nodes = draft.nodes || [];
  let n = (draft.units || []).length + 1;
  while (draft.units.some(u => u.id === `new-unit-${n}`)) n++;
  const node = draft.units.find(u => u.side === 'blue')?.node || nodes[0]?.id || '';
  draft.units.push({...JSON.parse(JSON.stringify(UNIT_TEMPLATE)), id:`new-unit-${n}`, name:`新编单位 ${n}`, node});
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor();
}
function addEditorObjective() {
  const draft = S.editor.draft;
  const node = draft.nodes?.[0]?.id;
  if (!node) return toast('至少需要一个节点', true);
  draft.objectives.push({node, points:3});
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor();
}
function addEditorDepot() {
  const draft = S.editor.draft;
  const node = draft.nodes?.[0]?.id;
  if (!node) return toast('至少需要一个节点', true);
  draft.depots.push({node, side:'blue', ammo:180, fuel:180});
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor();
}
function addEditorEvent() {
  const draft = S.editor.draft;
  if (!Array.isArray(draft.event_library)) draft.event_library = [];
  let n = draft.event_library.length + 1;
  while (draft.event_library.some(event => event.id === `event-${n}`)) n++;
  draft.event_library.push({id:`event-${n}`, kind:'weather', title:`新事件 ${n}`, description:'', duration:2, severity:.3, probability:.1, cooldown:4, earliest_turn:1, visibility:'public'});
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor();
}
function removeEditorItem(listName, index) {
  const draft = S.editor.draft;
  const list = draft[listName];
  if (!Array.isArray(list)) return;
  const item = list[index];
  if (!item) return;
  if (listName === 'nodes') {
    const referenced = (draft.roads || []).some(road => road.a === item.id || road.b === item.id)
      || (draft.units || []).some(unit => unit.node === item.id)
      || (draft.objectives || []).some(objective => objective.node === item.id)
      || (draft.depots || []).some(depot => depot.node === item.id);
    if (referenced) { toast('该节点仍被道路、单位、目标或补给站引用；请先解除引用', true); return; }
  }
  list.splice(index, 1);
  S.editor.validation = null; S.editor.jsonDirty = false; renderEditor();
}

/* ------------------------------------------------------------------ */
/* settings                                                            */
/* ------------------------------------------------------------------ */
function renderSettings() {
  const state = S.live;
  if (!state) return;
  setHeader();
  const settings = state.settings;
  $('settingsSide').value = settings.side;
  $('settingsMode').value = settings.mode;
  $('settingsAutonomy').checked = Boolean(settings.autonomy);
  $('settingsEventRate').value = String(settings.event_rate);
  $('settingsRateValue').textContent = Number(settings.event_rate).toFixed(2);
  $('settingsSeed').value = String(settings.seed);
  for (const button of $$('#settingsDifficulty [data-diff]')) button.classList.toggle('active', button.dataset.diff === settings.difficulty);
  const api = state.api || {};
  $('settingsAiSummary').innerHTML = `
    <div class="row"><span>模型决策</span><span class="${api.ready && api.model ? 'primary' : 'dim'}">${api.enabled ? (api.ready && api.model ? '已启用' : '配置不完整') : '未启用 / 规则 AI'}</span></div>
    <div class="row"><span>BASE URL</span><span>${esc(api.base_url || '—')}</span></div>
    <div class="row"><span>MODEL</span><span>${esc(api.model || '—')}</span></div>
    <div class="row"><span>KEY</span><span class="${api.has_key ? 'primary' : 'dim'}">${api.has_key ? '已配置（会话内存）' : '未配置'}</span></div>
    <div class="row"><span>调用上限</span><span>${fmt(api.call_limit || 0)} / 局</span></div>`;
  const usage = state.usage || {};
  $('settingsUsage').innerHTML = [
    ['调用次数', fmt(usage.calls)], ['失败次数', fmt(usage.failures)],
    ['输入 tokens', Number(usage.input_tokens || 0).toLocaleString()], ['输出 tokens', Number(usage.output_tokens || 0).toLocaleString()],
  ].map(([label, value]) => `<div class="usage-cell"><b>${value}</b><span>${label}</span></div>`).join('');
  const storage = state.storage?.database || state.storage?.data_dir || '由启动参数 --data-dir 决定（默认 .runtime/campaign.sqlite3）';
  $('settingsCampaign').innerHTML = `
    <div class="row"><span>剧本</span><span>${esc(state.scenario.title)}</span></div>
    <div class="row"><span>进度</span><span>T${pad2(state.turn)} / ${state.scenario.duration_turns} · ${state.status === 'finished' ? '已结束' : '进行中'}</span></div>
    <div class="row"><span>玩家阵营 / 模式</span><span>${sideName(settings.side)} / ${MODES[settings.mode]}</span></div>
    <div class="row"><span>节点 / 道路 / 单位</span><span>${state.scenario.nodes.length} / ${state.scenario.roads.length} / ${state.units.length}</span></div>
    <div class="row"><span>历史帧</span><span>${state.history_length}</span></div>
    <div class="row"><span>存档</span><span title="${attr(storage)}">${esc(storage)}</span></div>`;
}

async function saveSettings(goLive = true) {
  const data = {
    side:$('settingsSide').value,
    mode:$('settingsMode').value,
    difficulty:(($$('#settingsDifficulty [data-diff]').find(b => b.classList.contains('active')) || {}).dataset?.diff) || S.live.settings.difficulty,
    autonomy:$('settingsAutonomy').checked,
    event_rate:Number($('settingsEventRate').value),
  };
  const result = await runAction('/api/settings', data, {
    message:'设置已应用于后续回合', loading:'正在保存推演设置…', errorMode:'dialog',
  });
  if (result && goLive) navigate('live');
}

/* ------------------------------------------------------------------ */
/* reports dialog                                                      */
/* ------------------------------------------------------------------ */
function openReportsDialog(tab = 'reports') {
  S.reportTab = tab;
  renderReports();
  openDialog('reportsDialog');
}
function renderReports() {
  const state = S.view === 'replay' ? S.replayState : S.live;
  if (!state) return;
  for (const button of $$('#reportTabs [data-report-tab]')) button.setAttribute('aria-selected', String(button.dataset.reportTab === S.reportTab));
  const host = $('reportsBody');
  if (S.reportTab === 'deviations') {
    const items = state.logs.filter(log => log.kind === 'deviation').reverse();
    host.innerHTML = items.length ? items.map(log => `<article class="dev-card"><div class="dev-head"><span class="mono error">${esc(log.unit || 'HQ')} · ${esc(log.title)}</span><span class="mono dim">T${pad2(log.turn)} · +${fmt(log.step * 10)}M</span></div><p class="dev-body">${esc(log.body)}</p><div class="dev-fields">${[['original','原令'],['actual','实际'],['reason','原因'],['authority','授权'],['impact','影响']].filter(([key]) => log.details?.[key]).map(([key, label]) => `<span>${label}</span><b>${esc(log.details[key])}</b>`).join('')}</div></article>`).join('') : '<div class="empty-state">尚无执行偏差回报。通信、指挥组织、行军条件与自主调整都可能产生可追溯的偏差。</div>';
    return;
  }
  if (S.reportTab === 'events') {
    host.innerHTML = `<div class="section-head"><h2>生效事件</h2><span class="mono dim">${state.events.length} ACTIVE / ${state.queued_events} QUEUED</span></div>${state.events.length ? state.events.map(event => `<article class="dev-card"><div class="dev-head"><span class="mono secondary">${esc(event.title)} · ${esc(event.kind)}</span><span class="mono dim">${esc(event.visibility)}</span></div><p class="dev-body">${esc(event.description)}</p><div class="dev-fields"><span>影响</span><b>${esc(event.effect || '')}</b><span>持续</span><b>${event.duration} 回合 · 强度 ${event.severity}</b></div></article>`).join('') : '<div class="empty-state">当前没有生效事件。可在事件导演中注入或让 AI 生成。</div>'}<div class="section-head" style="margin-top:8px"><h2>事件记录</h2></div>${state.logs.filter(log => log.kind === 'event').reverse().map(log => `<article class="dev-card"><div class="dev-head"><span class="mono secondary">T${pad2(log.turn)} · ${esc(log.title)}</span><span class="mono dim">${esc(log.visibility)}</span></div><p class="dev-body">${esc(log.body)}</p></article>`).join('')}`;
    return;
  }
  if (S.reportTab === 'adjudications') {
    const items = state.adjudications || [];
    host.innerHTML = `${items.length ? items.map(item => `<article class="dev-card"><div class="dev-head"><span class="mono primary">T${pad2(item.turn)} · ${esc(sideName(item.side))}</span><span class="mono ${item.modifier < 0 ? 'primary' : 'pact'}">${item.modifier > 0 ? '+' : ''}${Math.round(item.modifier * 100)}%</span></div><p class="dev-body">${esc(item.reason)}</p><div class="dev-fields"><span>作用域</span><b>${esc(item.scope)}</b></div></article>`).join('') : '<div class="empty-state">尚无混合裁决。规则计算基础结果；特殊情况可请求 AI 审查，修正幅度限定 ±10%。</div>'}`;
    return;
  }
  const logs = [...state.logs].reverse();
  host.innerHTML = logs.length ? logs.map(log => `<article class="dev-card ${esc(log.kind)}"><div class="dev-head"><span class="mono ${log.kind === 'combat' ? 'pact' : log.kind === 'deviation' ? 'error' : 'secondary'}">T${pad2(log.turn)} · ${String(Math.floor(log.step / 6)).padStart(2,'0')}:${String(log.step % 6 * 10).padStart(2,'0')} · ${esc(log.kind.toUpperCase())}</span><span class="mono dim">${esc(log.unit || 'HQ')}</span></div><p class="dev-body"><b class="primary">${esc(log.title)}</b><br>${esc(log.body)}</p>${Object.keys(log.details || {}).length ? `<details><summary>查看结算依据</summary><pre class="json-readout">${esc(JSON.stringify(log.details, null, 2))}</pre></details>` : ''}</article>`).join('') : '<div class="empty-state">暂无战报。下达命令并推进一个回合。</div>';
}

/* ------------------------------------------------------------------ */
/* AI dialog / files / events                                          */
/* ------------------------------------------------------------------ */
function openAiDialog() {
  const state = S.live;
  if (!state) return;
  const api = state.api || {};
  $('aiBaseUrl').value = api.base_url || PROVIDERS.deepseek;
  $('aiModel').value = api.model || '';
  $('aiEnabled').checked = Boolean(api.enabled);
  $('aiCallLimit').value = api.call_limit || 120;
  $('aiKey').value = '';
  $('aiKey').placeholder = api.has_key ? '已配置；留空保留原 Key' : '输入 Key（本地模型可留空）';
  $('aiClearKey').checked = false;
  const provider = Object.keys(PROVIDERS).find(key => PROVIDERS[key] === api.base_url) || 'custom';
  for (const button of $$('#aiProviders [data-provider]')) button.classList.toggle('active', button.dataset.provider === provider);
  $('aiUsage').innerHTML = `本局调用 <b>${state.usage.calls}</b> 次 / 失败 ${state.usage.failures} 次；供应商返回输入 ${Number(state.usage.input_tokens).toLocaleString()}、输出 ${Number(state.usage.output_tokens).toLocaleString()} tokens。`;
  openDialog('aiDialog');
}
async function saveAiConfig(test = false) {
  const data = {
    base_url:$('aiBaseUrl').value.trim(),
    model:$('aiModel').value.trim(),
    enabled:$('aiEnabled').checked,
    call_limit:Number($('aiCallLimit').value),
  };
  if ($('aiKey').value || $('aiClearKey').checked) data.api_key = $('aiClearKey').checked ? '' : $('aiKey').value;
  showLoading(test ? '正在测试模型连接…' : '正在保存接口设置…');
  try {
    await api('/api/config', data);
    await refreshLive();
    $('aiKey').value = '';
    toast('AI 设置已保存');
    if (!test) closeDialog('aiDialog');
    if (test) {
      await api('/api/test', {});
      await refreshLive();
      toast('连接测试成功；模型接口可用');
      closeDialog('aiDialog');
    }
    return true;
  } catch (err) {
    if (test) showError(err, {title:'模型连接测试失败', endpoint:$('aiBaseUrl').value, showAi:true});
    else toast(err.message, true);
    return false;
  } finally { hideLoading(); }
}

function openFilesDialog() {
  const state = S.live;
  if (!state) return;
  $('filesSummary').innerHTML = `<span class="tag">当前战役 / ${esc(state.status === 'finished' ? '已结束' : '进行中')}</span><h3>${esc(state.scenario.title)}</h3><p>${esc(state.scenario.subtitle || state.scenario.description || '')}</p><div class="tag-row"><span class="tag">${state.turn}/${state.scenario.duration_turns} TURNS</span><span class="tag">${state.scenario.nodes.length} NODES</span><span class="tag">${state.units.length} UNITS</span><span class="tag">SEED #${state.settings.seed}</span><span class="tag">v1 剧本</span></div>`;
  openDialog('filesDialog');
}

function openEventDialog(focus = '') {
  const state = S.live;
  if (!state) return;
  $('eventActive').innerHTML = state.events.length ? state.events.map(event => `<div class="active-event"><span class="mono secondary">${esc(event.title)} · ${esc(event.kind)}</span><span class="mono dim">${event.duration}T · ${event.severity}</span></div>`).join('') : `<p class="micro">当前无生效事件。${state.queued_events} 项待生效；事件将在下一次推进时进入战场。</p>`;
  $('eventSide').value = state.settings.side;
  $('eventTitle').value = {weather:'降雨锋面', comms:'局部通信干扰', road:'道路拥堵', supply:'补给车队抵达', friction:'指挥协调摩擦'}[$('eventKind').value] || '局部通信干扰';
  const apiReady = Boolean(state.api?.ready && state.api?.model);
  $('adjudicateBtn').disabled = !apiReady;
  $('adjudicationHint').textContent = apiReady ? '模型只修改下一回合本方损失系数，幅度 ±10%。' : '需要先配置模型接口才能请求特殊情况裁决。';
  openDialog('eventDialog');
  if (focus === 'adjudicate') setTimeout(() => $('caseText').focus(), 50);
}

function openImportError(errors, jsonText, summary) {
  const list = errors?.length ? errors : [{path:'$', label:'导入校验', message:summary || '文件无法通过校验'}];
  $('importErrorCount').textContent = `${list.length} ERRORS`;
  $('importErrorSummary').textContent = summary || `导入校验未通过：检测到 ${list.length} 项异常，已阻断写入（当前战役状态与 SQLite 存档保持完整）。`;
  $('importErrorTable').innerHTML = `<table><thead><tr><th>校验项</th><th>JSON 路径</th><th>失败原因与修复建议</th></tr></thead><tbody>${list.slice(0, 20).map(error => `<tr><td class="error">${esc(error.label || '校验')}</td><td class="secondary">${esc(error.path || '$')}</td><td>${esc(error.message || '')}</td></tr>`).join('')}</tbody></table>`;
  const has = path => list.some(error => String(error.path || '').startsWith(path));
  const syntaxBlocked = list.some(error => error.label === 'JSON 语法');
  const checks = syntaxBlocked
    ? [['格式 / 版本', 'N/A'], ['节点与路网', 'N/A'], ['单位与资源', 'N/A'], ['目标与补给', 'N/A'], ['事件数值', 'N/A'], ['当前战役', 'SAFE']]
    : [
        ['格式 / 版本', has('$.format') || has('$.version') ? 'FAIL' : 'PASS'],
        ['节点与路网', has('$.nodes') || has('$.roads') ? 'FAIL' : 'PASS'],
        ['单位与资源', has('$.units') ? 'FAIL' : 'PASS'],
        ['目标与补给', has('$.objectives') || has('$.depots') ? 'FAIL' : 'PASS'],
        ['事件数值', has('$.event_library') ? 'FAIL' : 'PASS'],
        ['当前战役', 'SAFE'],
      ];
  $('importErrorChecklist').innerHTML = checks.map(([label, value]) => `<div class="check-cell ${value === 'FAIL' ? 'bad' : value === 'N/A' ? 'na' : 'ok'}"><b>${label}</b>${value}</div>`).join('');
  $('importErrorJson').textContent = String(jsonText || '').split('\n').slice(0, 120).join('\n');
  openDialog('importErrorDialog');
}

async function importPayload(payload, rawText) {
  if (!payload || typeof payload !== 'object') throw new ApiError('导入文件需要 JSON 对象');
  if (payload.format === 'fulda-scenario') {
    const response = await api('/api/validate', {scenario:payload}).catch(error => error);
    if (response instanceof Error) {
      const errors = response instanceof ApiError
        ? (response.payload?.error?.errors || [{path:'$', label:'规则校验', message:response.message}])
        : [{path:'$', label:'本机服务', message:response.message || '无法连接本机服务'}];
      openImportError(errors, rawText, `导入校验未通过：检测到 ${errors.length} 项结构或数值异常，已阻断写入（当前战役保持完整）。`);
      return false;
    }
    payload = response.scenario || payload;
  }
  const confirmed = await confirmAction('导入将替换当前战役', '导入会替换当前战役。建议先导出存档。是否继续？');
  if (!confirmed) return false;
  const result = await runAction('/api/import', {payload}, {
    loading:'正在导入并校验…', message:'导入成功；战役已替换', errorMode:'dialog',
  });
  if (!result) return false;
  S.history = null;
  S.editor = null;
  S.replayFrame = null;
  S.selected.clear();
  S.target = '';
  S.intentDraft = '';
  closeDialog('filesDialog');
  navigate('live');
  return true;
}

async function handleFile(file, target) {
  if (!file) return;
  if (file.size > 25_000_000) { toast('文件超过 25 MB', true); return; }
  const raw = await file.text();
  let payload;
  try { payload = JSON.parse(raw); }
  catch {
    openImportError([{path:'$', label:'JSON 语法', message:'文件不是合法 JSON，请检查括号、引号与逗号。'}], raw, '文件无法解析为 JSON，已阻断写入。');
    return;
  }
  if (target === 'editor') {
    if (payload?.format === 'fulda-save' || payload?.format === 'fulda-m3-save') { toast('这是战役存档，不是剧本；请使用“剧本与存档”导入', true); return; }
    S.editor = {draft:payload, sourceName:file.name, validation:null, jsonDirty:false, dirty:true};
    renderEditor();
    toast('JSON 已载入编辑器；请校验后启动');
    return;
  }
  await importPayload(payload, raw);
}

/* ------------------------------------------------------------------ */
/* main event wiring                                                   */
/* ------------------------------------------------------------------ */
function bindEvents() {
  document.addEventListener('click', ev => {
    const nav = ev.target.closest('[data-nav]');
    if (nav) { ev.preventDefault(); navigate(nav.dataset.nav); return; }
    if (ev.target.closest('[data-close-dialog]')) {
      const dialog = ev.target.closest('dialog');
      if (dialog) dialog.close();
      return;
    }
    const mode = ev.target.closest('#modeTabs [data-mode]');
    if (mode) {
      if (S.busy || S.view !== 'live') return;
      const nextMode = mode.dataset.mode;
      runAction('/api/settings', {mode:nextMode}, {message:`已切换为${MODES[nextMode]}`, loading:'正在切换指挥模式…'}).then(async () => {
        if (!S.live) return;
        if (nextMode === 'spectator') {
          S.viewMode = 'all';
          await refreshLive();
        } else {
          S.viewMode = S.live.settings.side || 'blue';
          renderAll();
        }
      });
      return;
    }
    const perspective = ev.target.closest('#perspectiveTabs [data-view]');
    if (perspective) {
      S.viewMode = perspective.dataset.view;
      S.selected.clear();
      S.history = null;
      if (S.view === 'replay') enterReplay(S.replayFrame).catch(err => showError(err));
      else if (S.live) refreshLive().catch(err => showError(err));
      return;
    }
    const reportTab = ev.target.closest('[data-report-tab]');
    if (reportTab) { S.reportTab = reportTab.dataset.reportTab; renderReports(); return; }
    const mapAction = ev.target.closest('[data-map-action]');
    if (mapAction) {
      const action = mapAction.dataset.mapAction;
      const map = S.view === 'replay' ? replayMap : liveMap;
      if (action === 'zoom-in') map?.zoom(.8);
      else if (action === 'zoom-out') map?.zoom(1.25);
      else if (action === 'reset') map?.reset();
      else if (action === 'supply') { S.mapSupply = !S.mapSupply; if (S.view === 'replay') renderReplay(); else renderLive(); }
      else if (action === 'sensors') { S.mapSensors = !S.mapSensors; if (S.view === 'replay') renderReplay(); else renderLive(); }
      return;
    }
    const selectUnit = ev.target.closest('[data-select-unit]');
    if (selectUnit && !ev.target.closest('[data-check-unit]')) {
      chooseUnit(selectUnit.dataset.selectUnit, ev.shiftKey);
      return;
    }
    const check = ev.target.closest('[data-check-unit]');
    if (check) {
      const id = check.dataset.checkUnit;
      if (check.checked) S.selected.add(id); else S.selected.delete(id);
      renderDock(); renderInspector(); liveMap?.setOptions({selected:S.selected});
      return;
    }
    if (ev.target.closest('#selectAllBtn')) { selectAllUnits(); return; }
    if (ev.target.closest('#issueOrderBtn')) { issueOrders(); return; }
    if (ev.target.closest('#adviceBtn')) { requestAdvice(); return; }
    if (ev.target.closest('#adoptAllBtn')) { adoptAllAdvice(); return; }
    const adopt = ev.target.closest('[data-adopt]');
    if (adopt) { adoptAdvice(Number(adopt.dataset.adopt)); return; }
    const ignore = ev.target.closest('[data-ignore-advice]');
    if (ignore) {
      const order = S.live?.advice?.[Number(ignore.dataset.ignoreAdvice)];
      if (order) S.ignoredAdvice.add(order.unit_id);
      renderDock();
      return;
    }
    if (ev.target.closest('#intentBtn')) { submitIntent(); return; }
    const replayFrame = ev.target.closest('[data-replay-frame]');
    if (replayFrame) { stopReplay(); setReplayFrame(Number(replayFrame.dataset.replayFrame)).catch(err => showError(err)); return; }
    if (ev.target.closest('#openReportsFromRail')) { openReportsDialog('reports'); return; }
    if (ev.target.closest('#openAdjudicateBtn')) { openEventDialog('adjudicate'); return; }
    if (ev.target.closest('#openEventBtn')) { openEventDialog(); return; }
    if (ev.target.closest('#reportsBtn')) { openReportsDialog('reports'); return; }
    if (ev.target.closest('#filesBtn')) { openFilesDialog(); return; }
    if (ev.target.closest('#openEditorBtn')) { closeDialog('filesDialog'); navigate('editor'); return; }
    if (ev.target.closest('#aiBtn')) { openAiDialog(); return; }
    if (ev.target.closest('#helpBtn') || ev.target.closest('#settingsHelpBtn')) { openDialog('helpDialog'); return; }
    if (ev.target.closest('#advanceBtn')) { advanceTurn(); return; }
    if (ev.target.closest('#autoStopBtn')) { stopAuto(); return; }
    if (ev.target.closest('#replayBtn')) { navigate('replay'); return; }
    if (ev.target.closest('#replayPrev')) { stepReplay(-1); return; }
    if (ev.target.closest('#replayNext')) { stepReplay(1); return; }
    if (ev.target.closest('#replayPlay')) { toggleReplayPlay(); return; }
    if (ev.target.closest('#replayExportBtn')) { exportReplayReport(); return; }
    if (ev.target.closest('#assessmentExportBtn') || ev.target.closest('#exportSaveBtn') || ev.target.closest('#settingsExportSave')) { download('/api/export?kind=save', 'fulda-save.json'); return; }
    if (ev.target.closest('#exportScenarioBtn') || ev.target.closest('#settingsExportScenario')) { download('/api/export?kind=scenario', 'fulda-scenario.json'); return; }
    if (ev.target.closest('#newCampaignBtn') || ev.target.closest('#settingsNewBtn')) { newCampaign(); return; }
    if (ev.target.closest('#settingsImportBtn')) { $('settingsImportFile').click(); return; }
    if (ev.target.closest('#settingsSaveBtn')) { saveSettings(true); return; }
    if (ev.target.closest('#settingsResetBtn')) { renderSettings(); toast('已恢复当前已保存设置'); return; }
    if (ev.target.closest('#settingsAiBtn')) { openAiDialog(); return; }
    const difficulty = ev.target.closest('#settingsDifficulty [data-diff]');
    if (difficulty) { for (const button of $$('#settingsDifficulty [data-diff]')) button.classList.toggle('active', button === difficulty); return; }
    if (ev.target.closest('#editorValidateBtn')) { validateEditor().catch(err => showError(err)); return; }
    if (ev.target.closest('#editorStartBtn')) { startEditorCampaign().catch(err => showError(err)); return; }
    if (ev.target.closest('#editorExportBtn')) { if (S.editor) downloadBlob(JSON.stringify(S.editor.draft, null, 2), 'fulda-scenario.json'); return; }
    if (ev.target.closest('#editorImportBtn')) { $('editorFile').click(); return; }
    if (ev.target.closest('#editorResetBtn')) { resetEditorDraft(); return; }
    if (ev.target.closest('#editorAddNode')) { addEditorNode(); return; }
    if (ev.target.closest('#editorAddRoad')) { addEditorRoad(); return; }
    if (ev.target.closest('#editorAddUnit')) { addEditorUnit(); return; }
    if (ev.target.closest('#editorAddObjective')) { addEditorObjective(); return; }
    if (ev.target.closest('#editorAddDepot')) { addEditorDepot(); return; }
    if (ev.target.closest('#editorAddEvent')) { addEditorEvent(); return; }
    if (ev.target.closest('#editorFormatJson')) { formatEditorJson(); return; }
    if (ev.target.closest('#editorApplyJson')) { applyEditorJson(); return; }
    const remove = ev.target.closest('[data-remove-arr]');
    if (remove) { removeEditorItem(remove.dataset.removeArr, Number(remove.dataset.idx)); return; }
    if (ev.target.closest('#aiTestBtn')) { saveAiConfig(true); return; }
    if (ev.target.closest('#generateEventBtn')) { generateEvent(); return; }
    if (ev.target.closest('#adjudicateBtn')) { requestAdjudication(); return; }
    if (ev.target.closest('#importErrorRetry')) { closeDialog('importErrorDialog'); $('importFile').click(); return; }
    if (ev.target.closest('#errorCopy')) { copyError(); return; }
    if (ev.target.closest('#errorAi')) { closeDialog('errorDialog'); openAiDialog(); return; }
    const provider = ev.target.closest('#aiProviders [data-provider]');
    if (provider) {
      for (const button of $$('#aiProviders [data-provider]')) button.classList.toggle('active', button === provider);
      if (PROVIDERS[provider.dataset.provider]) $('aiBaseUrl').value = PROVIDERS[provider.dataset.provider];
      return;
    }
  });

  document.addEventListener('change', ev => {
    const target = ev.target;
    if (target.id === 'targetSelect') { S.target = target.value; renderLive(); renderDock(); renderInspector(); return; }
    if (target.id === 'postureSelect') { S.posture = target.value; return; }
    if (target.id === 'settingsEventRate') { $('settingsRateValue').textContent = Number(target.value).toFixed(2); return; }
    if (target.id === 'importFile') { handleFile(target.files[0], 'import').catch(err => showError(err)); target.value = ''; return; }
    if (target.id === 'settingsImportFile') { handleFile(target.files[0], 'import').catch(err => showError(err)); target.value = ''; return; }
    if (target.id === 'editorFile') { handleFile(target.files[0], 'editor').catch(err => showError(err)); target.value = ''; return; }
    if (target.closest('#view-editor') && (target.dataset.sc || target.dataset.arr || target.dataset.bound !== undefined || target.dataset.goal)) { setEditorDraftValue(target); return; }
    if (target.id === 'eventKind') {
      $('eventTitle').value = {weather:'降雨锋面', comms:'局部通信干扰', road:'道路拥堵', supply:'补给车队抵达', friction:'指挥协调摩擦'}[target.value] || '局部冲突';
    }
  });

  document.addEventListener('input', ev => {
    const target = ev.target;
    if (target.id === 'intentInput') { S.intentDraft = target.value; return; }
    if (target.id === 'settingsEventRate') { $('settingsRateValue').textContent = Number(target.value).toFixed(2); return; }
    if (target.id === 'editorJson') { S.editor && (S.editor.jsonDirty = true); $('editorJsonState').textContent = 'UNSYNCED'; $('editorJsonState').className = 'mono pact'; return; }
    if (target.closest('#view-editor') && (target.dataset.sc || target.dataset.arr || target.dataset.bound !== undefined || target.dataset.goal)) { setEditorDraftValue(target); }
  });

  $('timelineSlider').addEventListener('change', ev => {
    const max = Number(ev.target.max) || 0;
    const value = Number(ev.target.value);
    if (value < max) navigate('replay', {frame:value});
    else { ev.target.value = String(max); }
  });

  $('aiForm').addEventListener('submit', ev => { ev.preventDefault(); saveAiConfig(false); });
  $('eventForm').addEventListener('submit', ev => { ev.preventDefault(); submitEvent(); });

  for (const dialog of $$('dialog')) {
    dialog.addEventListener('click', ev => {
      if (ev.target === dialog) dialog.close();
    });
  }

  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape') {
      for (const dialog of $$('dialog[open]')) dialog.close();
    }
    if (ev.target.matches('input,textarea,select')) return;
    if (ev.key === 'ArrowLeft' && S.view === 'replay') { ev.preventDefault(); stepReplay(-1); }
    if (ev.key === 'ArrowRight' && S.view === 'replay') { ev.preventDefault(); stepReplay(1); }
    if (ev.key === ' ' && S.view === 'replay') { ev.preventDefault(); toggleReplayPlay(); }
  });

  window.addEventListener('hashchange', () => {
    const view = location.hash.replace('#','');
    if (view && view !== S.view) navigate(view);
  });

  window.addEventListener('resize', () => {
    if (S.view === 'live') liveMap?.reset(false);
  });
}

/* ------------------------------------------------------------------ */
/* action helpers                                                      */
/* ------------------------------------------------------------------ */
async function issueOrders() {
  const state = S.live;
  if (!state) return;
  if (!S.selected.size) { toast('先选择至少一支部队', true); return; }
  if (!S.target && S.posture !== 'hold') { toast('先选择一个任务地域', true); return; }
  const orders = [...S.selected].map(id => {
    const unit = state.units.find(u => u.id === id);
    if (!unit || unit.strength <= 0) return null;
    return {unit_id:id, target:S.target || unit.node, posture:S.posture, reason:`玩家明确下达的${POSTURES[S.posture]}命令`, autonomy:false};
  }).filter(Boolean);
  if (!orders.length) { toast('所选部队已失去作战能力，无法下达命令', true); return; }
  await runAction('/api/orders', {orders}, {
    message:`命令已发出（${orders.length} 条），等待下级接收`, loading:'正在下达命令…', errorMode:'toast',
  });
  S.ignoredAdvice.clear();
}

async function requestAdvice() {
  const result = await runAction('/api/advice', {target:S.target}, {
    message:'参谋方案已生成；批准后才会下达命令', loading:'参谋正在评估本方态势…', errorMode:'toast',
  });
  if (result) { S.ignoredAdvice.clear(); renderDock(); }
}

async function adoptAdvice(index) {
  const advice = S.live?.advice?.filter(order => !S.ignoredAdvice.has(order.unit_id))[index];
  if (!advice) return;
  await runAction('/api/orders', {orders:[advice]}, {
    message:'已批准该建议并下达命令', loading:'正在下达命令…', errorMode:'toast',
  });
}

async function adoptAllAdvice() {
  const advice = S.live?.advice?.filter(order => !S.ignoredAdvice.has(order.unit_id)) || [];
  if (!advice.length) return;
  await runAction('/api/orders', {orders:advice}, {
    message:`已批准全部建议（${advice.length} 条）`, loading:'正在下达命令…', errorMode:'toast',
  });
}

async function submitIntent() {
  const target = $('intentTargetSelect')?.value || S.target || '';
  const intent = $('intentInput')?.value || S.intentDraft;
  if (!intent.trim()) { toast('请输入指挥官意图', true); return; }
  S.intentDraft = intent;
  await runAction('/api/settings', {intent, intent_target:target}, {
    message:'意图已提交；下一回合由指挥官组织执行', loading:'正在提交意图…', errorMode:'toast',
  });
}

async function submitEvent() {
  const data = {
    kind:$('eventKind').value,
    side:$('eventSide').value,
    title:$('eventTitle').value,
    description:$('eventDescription').value,
    duration:Number($('eventDuration').value),
    severity:Number($('eventSeverity').value),
    visibility:$('eventVisibility').value,
  };
  const result = await runAction('/api/event', data, {
    message:'事件已排入下一结算节点', loading:'正在注入事件…', errorMode:'toast',
  });
  if (result) closeDialog('eventDialog');
}

async function generateEvent() {
  const result = await runAction('/api/generate-event', {prompt:$('eventDescription').value || '生成一个符合当前局面的事件'}, {
    message:'事件已生成并排入时间线', loading:'正在生成战场事件…', errorMode:'dialog',
  });
  if (result) closeDialog('eventDialog');
}

async function requestAdjudication() {
  const text = $('caseText').value.trim();
  if (!text) { toast('请描述需要裁决的特殊情况', true); return; }
  const result = await runAction('/api/adjudicate', {case:text}, {
    message:'裁决已记录，用于下一回合；可在战报中查看', loading:'AI 裁判正在审查特殊情况…', errorMode:'dialog',
  });
  if (result) {
    closeDialog('eventDialog');
    S.reportTab = 'adjudications';
    openReportsDialog('adjudications');
  }
}

async function newCampaign() {
  const confirmed = await confirmAction('重新开始示例战役', '重新开始会替换当前战役。已导出需要保留的存档吗？');
  if (!confirmed) return;
  const result = await runAction('/api/new', {settings:S.live?.settings}, {
    message:'示例战役已重新开始', loading:'正在初始化示例战役…', errorMode:'dialog',
  });
  if (result) {
    S.selected.clear(); S.target = ''; S.intentDraft = ''; S.history = null; S.replayFrame = null; S.editor = null;
    closeDialog('filesDialog');
    navigate('live');
  }
}

function exportReplayReport() {
  if (!S.history || !S.replayState) { toast('尚无历史回放可导出', true); return; }
  const state = S.replayState;
  const frame = S.history.frames[S.replayFrame ?? S.history.frames.length - 1];
  const report = {
    format:'fulda-after-action-report',
    version:1,
    generated_at:new Date().toISOString(),
    note:'只读战报；按当前观察方过滤，不包含未获知的敌方私有状态或 API Key。',
    scenario:{
      title:state.scenario.title, subtitle:state.scenario.subtitle,
      turn:state.turn, step:state.step, time:state.time,
      duration_turns:state.scenario.duration_turns, seed:state.settings.seed,
    },
    perspective:{side:state.view_side || state.settings.side, omniscient:Boolean(state.omniscient)},
    frame,
    timeline:S.history.frames,
    logs:state.logs,
    adjudications:state.adjudications || [],
    units:(state.units || []).map(unit => ({
      id:unit.id, name:unit.name, side:unit.side, kind:unit.kind, node:unit.node,
      strength:unit.strength, initial_strength:unit.initial_strength,
      ammo:unit.ammo, fuel:unit.fuel, organization:unit.organization,
      fatigue:unit.fatigue, communication:unit.communication,
      last_report_step:unit.last_report_step,
    })),
    contacts:state.contacts || [],
  };
  downloadBlob(JSON.stringify(report, null, 2), `fulda-after-action-T${pad2(state.turn)}.json`);
  toast('只读战报 JSON 已导出');
}

async function copyError() {
  const text = $('errorDiagnostics').textContent;
  try { await navigator.clipboard.writeText(text); toast('错误详情已复制'); }
  catch { toast('无法访问剪贴板；请手动选择文本', true); }
}
async function resetEditorDraft() {
  const confirmed = await confirmAction('载入内置剧本', '这会丢弃当前编辑器中的未保存修改，但不会替换正在运行的战役。');
  if (!confirmed) return;
  showLoading('正在载入内置剧本…');
  try {
    const draft = await api('/api/default');
    S.editor = {draft, sourceName:'fulda-1989.json', validation:null, jsonDirty:false, dirty:false};
    renderEditor();
    toast('已载入内置剧本；尚未替换当前战役');
  } catch (err) { showError(err); }
  finally { hideLoading(); }
}
function formatEditorJson() {
  try {
    const draft = JSON.parse($('editorJson').value);
    $('editorJson').value = JSON.stringify(draft, null, 2);
    S.editor.jsonDirty = true;
    $('editorJsonState').textContent = 'UNSYNCED';
    $('editorJsonState').className = 'mono pact';
    toast('JSON 已格式化；点击“应用 JSON 到表单”生效');
  } catch (err) { toast(`JSON 语法错误：${err.message}`, true); }
}
function applyEditorJson() {
  try {
    const draft = JSON.parse($('editorJson').value);
    if (!draft || typeof draft !== 'object' || Array.isArray(draft)) throw new Error('顶层必须是 JSON 对象');
    S.editor.draft = draft;
    S.editor.jsonDirty = false;
    S.editor.validation = null;
    renderEditor();
    toast('JSON 已应用到表单；请重新校验');
  } catch (err) { toast(`无法应用 JSON：${err.message}`, true); }
}

/* ------------------------------------------------------------------ */
/* boot                                                                */
/* ------------------------------------------------------------------ */
async function boot() {
  bindEvents();
  try {
    await refreshLive();
  } catch (err) {
    showError(err, {title:'无法连接本机服务', message:`${err.message}；请确认终端中的 python3 server.py 仍在运行，然后刷新页面。`, code:'ERR_LOCAL_SERVER'});
    $('mapStatus').innerHTML = '<span class="status-dot"></span><span>无法连接本机服务</span>';
    return;
  }
  const hash = location.hash.replace('#','');
  const initial = Object.keys(VIEW_META).includes(hash) ? hash : 'live';
  setViewVisible(initial);
  S.view = initial;
  await navigate(initial);
}

boot();
