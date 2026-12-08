/* FULDA COMMAND v0.2 — M3/M4/M5/M6 command shell with M2 MapLibre map. */
import {mount} from './map/index.js';

const $ = id => document.getElementById(id);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const attr = value => esc(value).replace(/`/g, '&#96;');
const pad = n => String(n).padStart(2, '0');
const fmt = n => Math.round(Number(n) || 0);
const SIDES = {blue:'北约', red:'华约'};
const sideName = value => value === 'draw' ? '平局' : SIDES[value] || value;
const controlName = value => ({blue:'北约', red:'华约', neutral:'中立', unknown:'未知'}[value] || value);
const MODES = {manual:'直接指挥', advisor:'参谋辅助', intent:'意图指挥', spectator:'AI 对战'};
const PHASES = ['MORNING','AFTERNOON','EVENING','NIGHT'];
const STATUS = {ready:'就绪', disordered:'失序', retreating:'退却', destroyed:'摧毁'};
const STATUS_TONE = {ready:'ok', disordered:'warn', retreating:'warn', destroyed:'bad'};
const ROLE_LABEL = {forces:'主战', support:'支援', artillery:'炮兵'};
const otherSide = side => side === 'blue' ? 'red' : 'blue';
function equipmentTotal(unit) { return Object.values(unit?.equipment || {}).reduce((sum, value) => sum + (Number(value) || 0), 0); }
function unitGlyph(unit) {
  const e = unit?.equipment || {};
  if ((e.recon || 0) >= 8) return '◉';
  if ((e.tanks || 0) >= 20) return '▲';
  if ((e.infantry || 0) >= 20) return '▣';
  return '◆';
}
function statusChip(status) {
  const key = STATUS[status] ? status : 'ready';
  return `<span class="status-chip status-${key}">${esc(STATUS[key])}</span>`;
}
function meter(label, value, max, tone = '') {
  const pct = Math.max(0, Math.min(100, (Number(value) || 0) / Math.max(1, Number(max) || 1) * 100));
  return `<span class="u-bar ${tone}"><i style="width:${pct.toFixed(1)}%"></i><b>${label} ${fmt(value)}</b></span>`;
}
function unitBars(unit, maxStrength = 100, {compact = true} = {}) {
  const total = equipmentTotal(unit);
  const max = Math.max(1, maxStrength || 100);
  return `<span class="u-bars ${compact ? 'compact' : ''}">
    ${meter('兵', total, max, 'strength')}
    ${meter('组', unit.organization, 100, (unit.organization || 0) < 35 ? 'warn' : '')}
    ${meter('疲', unit.fatigue, 100, (unit.fatigue || 0) > 65 ? 'bad' : '')}
    ${meter('弹', unit.ammo, 100, (unit.ammo || 0) < 30 ? 'warn' : '')}
  </span>`;
}
function unitName(id) {
  return (S.state?.units || []).find(unit => unit.id === id)?.name || id;
}
function objectiveAt(cellId) {
  return (S.state?.objectives || []).find(item => item.cell_id === cellId);
}
function objectiveLabel(cellId) {
  const id = objectiveAt(cellId)?.id;
  return ({'OBJ-HUENFELD':'Hünfeld','OBJ-FULDA':'Fulda','OBJ-PETERSBERG':'Petersberg',
    'OBJ-NIESIG':'Niesig','OBJ-MARBACH':'Marbach','OBJ-MICHELSROMBACH':'Michelsrombach'}[id]) || id || cellId;
}

const S = {
  state:null, session:null, history:null, battles:[], narrative:null, selected:new Set(), target:'',
  action:'move', battleId:'', previewAction:null, map:null, replayMap:null,
  view:'live', replayFrame:0, advice:null, busy:false, auto:false, autoStep:0, autoTimer:null, toastTimer:null, support:new Set(), artillery:new Set(), eligible:null, settings:null, global:false,
  mapId:'fulda-huenfeld', mapVersion:'0.2.0-m1', maps:[], arrows:[], previewResult:null,
  battleFocus:'', captionQueue:[], captionTimer:null, captionCurrent:null, captionTotal:0, captionIndex:0, unitFilter:'all', victoryHandled:false, phaseSummary:null,
};

class V2Error extends Error {
  constructor(message, code='', status=0, payload=null) {
    super(message); this.code = code; this.status = status; this.payload = payload;
  }
}
async function api(path, data) {
  const init = data === undefined ? {method:'GET'} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)};
  const response = await fetch(path, init);
  const text = await response.text();
  let payload = null;
  if (text) { try { payload = JSON.parse(text); } catch { payload = {error:{message:text}}; } }
  if (!response.ok) {
    const error = payload?.error;
    throw new V2Error(typeof error === 'string' ? error : error?.message || `请求失败（HTTP ${response.status}）`,
      typeof error === 'object' ? error?.code || '' : '', response.status, payload);
  }
  return payload;
}
function toast(message, isError = false) {
  clearTimeout(S.toastTimer);
  $('v2Toast').textContent = message;
  $('v2Toast').className = `toast${isError ? ' error' : ''}`;
  $('v2Toast').hidden = false;
  S.toastTimer = setTimeout(() => { $('v2Toast').hidden = true; }, isError ? 7000 : 3500);
}
function captionCountLabel() {
  return S.captionTotal > 1 ? `${Math.min(S.captionIndex, S.captionTotal)}/${S.captionTotal}` : '';
}
function pushCaption(kicker, text, {tone = 'info', duration = 5200, priority = 1} = {}) {
  if (!text) return;
  const host = $('v2Caption');
  if (S.captionCurrent && priority > (S.captionCurrent.priority || 0)) {
    // Keep the interrupted caption in the deck: the subtitle bar rotates
    // through every pending item instead of silently dropping it.
    S.captionQueue.unshift(S.captionCurrent);
    S.captionCurrent = null;
    clearTimeout(S.captionTimer);
    if (host) host.hidden = true;
  }
  S.captionQueue.push({kicker, text, tone, duration, priority});
  S.captionQueue = S.captionQueue.slice(-8).sort((a, b) => b.priority - a.priority);
  S.captionTotal += 1;
  if (S.captionCurrent) {
    if ($('v2CaptionCount')) $('v2CaptionCount').textContent = captionCountLabel();
    clearTimeout(S.captionTimer);
    S.captionTimer = setTimeout(() => {
      S.captionCurrent = null;
      if ($('v2Caption')) $('v2Caption').hidden = true;
      pumpCaption();
    }, 3000);
  } else {
    pumpCaption();
  }
}
function pumpCaption() {
  const host = $('v2Caption');
  if (!host || S.captionCurrent) return;
  const next = S.captionQueue.shift();
  if (!next) {
    host.hidden = true;
    if ($('v2CaptionCount')) $('v2CaptionCount').textContent = '';
    S.captionTotal = 0;
    S.captionIndex = 0;
    return;
  }
  S.captionCurrent = next;
  S.captionIndex += 1;
  $('v2CaptionKicker').textContent = next.kicker || '';
  $('v2CaptionText').textContent = next.text;
  $('v2CaptionCount').textContent = captionCountLabel();
  host.className = `v2-caption ${next.tone || 'info'}`;
  host.hidden = false;
  clearTimeout(S.captionTimer);
  const autoSwitch = S.captionQueue.length > 0;
  const hold = autoSwitch ? Math.min(3600, next.duration || 5200) : (next.duration || 5200);
  S.captionTimer = setTimeout(() => {
    S.captionCurrent = null;
    host.hidden = true;
    pumpCaption();
  }, hold);
}

function clearCaptions() {
  clearTimeout(S.captionTimer);
  S.captionCurrent = null;
  S.captionQueue = [];
  S.captionTotal = 0;
  S.captionIndex = 0;
  const host = $('v2Caption');
  if (host) host.hidden = true;
  if ($('v2CaptionCount')) $('v2CaptionCount').textContent = '';
}
function battleResultText(battle) {
  const place = objectiveLabel(battle.cell_id);
  const destroyed = (battle.destroyed?.blue || 0) + (battle.destroyed?.red || 0);
  const snapshots = battle.snapshots || {};
  const retreat = Object.values(snapshots.after || {}).filter(item => ['retreating', 'disordered'].includes(item.status)).length;
  const bits = [`${place} — ${battle.winner === 'draw' ? '平局' : sideName(battle.winner) + '胜利'}`];
  if (destroyed) bits.push(`${destroyed} 个单位被歼灭`);
  if (retreat) bits.push(`${retreat} 个单位失序/溃退`);
  return bits.join('；');
}
function detectPresentationCues(previousState, previousBattles, previousHistory = null) {
  if (!previousState) return;
  const cues = [];
  const prevBattles = new Map((previousBattles || []).map(battle => [battle.id, battle]));
  const freshBattles = (S.battles || []).filter(battle =>
    battle.status === 'resolved' && prevBattles.get(battle.id)?.status !== 'resolved');
  freshBattles.sort((a, b) => {
    const score = battle => (objectiveAt(battle.cell_id) ? 100 : 0) +
      ((battle.destroyed?.blue || 0) + (battle.destroyed?.red || 0)) * 10 + battleRetreatCount(battle);
    return score(b) - score(a);
  });
  for (const battle of freshBattles.slice(0, 2)) {
    cues.push({kicker:'交战结算', text:battleResultText(battle), tone:'battle', priority:5, duration:7200});
  }
  const prevObjectives = new Map((previousState.objectives || []).map(item => [item.cell_id, item.control]));
  for (const item of S.state?.objectives || []) {
    const before = prevObjectives.get(item.cell_id);
    if (before !== undefined && before !== 'unknown' && before !== item.control && item.control !== 'unknown') {
      cues.push({kicker:'目标变化', text:`${item.id} — ${controlName(before)} → ${controlName(item.control)} · +${item.points}`, tone:'objective', priority:4, duration:6000});
    }
  }
  if (S.history?.victory?.winner && S.history.victory.winner !== 'pending' && previousHistory?.victory?.winner !== S.history.victory.winner) {
    cues.push({kicker:'战役结束', text:`${sideName(S.history.victory.winner)}胜利 · ${S.history.victory.reason || '结束'}`, tone:'victory', priority:6, duration:8000});
  }
  const prevPhase = previousState.clock?.phase_index;
  if (prevPhase !== undefined && S.state.clock?.phase_index !== prevPhase) {
    cues.push({kicker:'阶段推进', text:`D${S.state.clock.day} · ${PHASES[S.state.clock.phase_index] || ''} · 增援/目标结算完成`, tone:'phase', priority:3, duration:5200});
  }
  const prevRevision = previousState.revision || 0;
  const newEvent = (S.state.events || []).filter(event => (event.release_revision || 0) > prevRevision && isBattlefieldEvent(event)).pop();
  if (newEvent && cues.length < 2) cues.push({kicker:'战场事件', text:newEvent.title || newEvent.summary || '战场事件已更新', tone:'event', priority:2, duration:5600});
  for (const cue of cues.sort((a, b) => b.priority - a.priority).slice(0, 4)) pushCaption(cue.kicker, cue.text, cue);
}
function loading(text) { $('v2LoadingText').textContent = text || '正在结算…'; $('v2Loading').hidden = false; }
function doneLoading() { $('v2Loading').hidden = true; }
function showError(error) {
  if (S.auto) stopAuto();
  $('v2ErrorCode').textContent = error?.code || (error?.status ? `ERR_${error.status}` : 'ERR');
  $('v2ErrorMessage').textContent = error?.message || '本机服务未返回有效响应';
  $('v2ErrorDetail').textContent = error?.payload ? JSON.stringify(error.payload, null, 2) : '';
  $('v2ErrorDialog').showModal();
}
function closeDialog(id) {
  const dialog = $(id); if (dialog.open) dialog.close();
  if (id === 'v2BattleDialog') { S.battleFocus = ''; updateMapOverlays(); }
}
function confirmV2(message) {
  return new Promise(resolve => {
    $('v2ConfirmMessage').textContent = message;
    const dialog = $('v2ConfirmDialog');
    const ok = $('v2ConfirmOk');
    let settled = false;
    const finish = value => {
      if (settled) return; settled = true;
      ok.removeEventListener('click', accept);
      dialog.removeEventListener('close', cancel);
      if (dialog.open) dialog.close();
      resolve(value);
    };
    const accept = () => finish(true);
    const cancel = () => finish(false);
    ok.addEventListener('click', accept); dialog.addEventListener('close', cancel, {once:true});
    dialog.showModal();
  });
}

/* ------------------------------------------------------------------ */
/* action state, movement arrows, event labels                         */
/* ------------------------------------------------------------------ */
function unitCellSnapshot() {
  return new Map((S.state?.units || []).map(unit => [unit.id, unit.cell_id]));
}
function clearPreviewState() {
  S.previewAction = null;
  S.previewResult = null;
  const button = $('v2SubmitBtn');
  if (button) button.disabled = true;
  try { S.map?.showPreview(null); } catch { /* map may be loading */ }
}
function clearActionContext() {
  clearPreviewState();
  S.support.clear();
  S.artillery.clear();
  S.eligible = null;
  S.advice = null;
  S.battleId = '';
  S.battleFocus = '';
}
function battleParticipantIds(view) {
  if (!view) return new Set();
  const ids = view.blue_forces ? [...view.blue_forces, ...view.red_forces,
    ...(view.blue_support || []), ...(view.red_support || []),
    ...(view.blue_artillery || []), ...(view.red_artillery || [])]
    : [...(view.own_forces || []), ...(view.own_support || []), ...(view.own_artillery || [])];
  return new Set(ids);
}
function retreatIdsFromBattles(previousBattles, afterBattles, before, afterState) {
  const beforeMap = new Map((previousBattles || []).map(battle => [battle.id, battle]));
  const afterMap = new Map((afterState?.units || []).map(unit => [unit.id, unit]));
  const result = [];
  for (const afterBattle of afterBattles || []) {
    const beforeBattle = beforeMap.get(afterBattle.id);
    if (afterBattle.status !== 'resolved' || beforeBattle?.status === 'resolved') continue;
    for (const id of battleParticipantIds(afterBattle)) {
      const old = before.get(id), now = afterMap.get(id);
      if (old && now && old !== now.cell_id) result.push(id);
    }
  }
  return result;
}
function uniqueRoute(cells) {
  const seen = new Set(), result = [];
  for (const cell of cells || []) if (!seen.has(cell)) { seen.add(cell); result.push(cell); }
  return result;
}
function bearingBetween(from, to) {
  if (!from || !to) return 0;
  const rad = Math.PI / 180;
  const lat1 = from[1] * rad, lat2 = to[1] * rad;
  const dLon = (to[0] - from[0]) * rad;
  const y = Math.sin(dLon) * Math.cos(lat2);
  const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
  return (Math.atan2(y, x) / rad + 360) % 360;
}
function recordMovementArrows(before, afterState, {retreatIds = [], move = null, participants = null} = {}) {
  const after = new Map((afterState?.units || []).map(unit => [unit.id, unit]));
  const arrows = [];
  for (const [id, fromCell] of before) {
    const unit = after.get(id);
    if (!unit || unit.cell_id === fromCell) continue;
    if (participants && !participants.has(id)) continue;
    let route = [fromCell, unit.cell_id];
    if (move && move.unitId === id && move.route?.length) {
      const candidate = uniqueRoute(move.route);
      const endIndex = candidate.indexOf(unit.cell_id);
      route = endIndex >= 0 ? candidate.slice(0, endIndex + 1) : [fromCell, unit.cell_id];
    }
    arrows.push({unit_id: id, side: unit.side, kind: retreatIds.includes(id) ? 'retreat' : 'move', cells: route});
  }
  S.arrows = arrows;
  updateMapOverlays();
}
function eventKindLabel(kind) {
  return ({
    weather: '天气', m3_weather_permille: '天气',
    comms: '通信', communications: '通信', m3_communications_permille: '通信',
    road: '道路', bridge: '桥梁', m3_road_permille: '道路',
    phase: '阶段交接', objective: '目标得分', recon: '侦察',
    'battle-prepared': '交战建立', 'battle-submitted': '编组提交', 'battle-resolved': '交战结算',
    move: '机动', 'move-interrupted': '接敌机动',
    reinforcement_arrived: '增援到达', victory: '战役结束',
    retreat: '退却',
  }[kind] || String(kind || '事件'));
}
function eventEffectLabel(event) {
  const parts = Object.entries(event?.effects || {}).map(([key, value]) => {
    if (key === 'm3_weather_permille') return `机动成本 ${value}‰`;
    if (key === 'm3_communications_permille') return `通信效率 ${value}‰`;
    if (key === 'm3_road_permille') return `道路效率 ${value}‰`;
    if (key === 'ap_spent') return `AP -${value}`;
    if (key === 'distance_m') return `距离 ${fmt(value)} km`;
    if (key === 'points') return `积分 +${value}`;
    return `${key} ${value}`;
  });
  return parts.join(' · ') || '无直接数值效果';
}
function eventClockLabel(event) {
  const clock = event?.clock || {};
  return `D${clock.day ?? '?'} · ${PHASES[clock.phase_index ?? 0] || '?'} · R${event?.release_revision ?? '?'}`;
}
function eventStatus(event, currentPhase = null) {
  const current = currentPhase ?? S.state?.clock?.phase_index ?? 0;
  const expires = Number(event?.expires_phase ?? current + 1);
  return expires > current ? 'ACTIVE' : 'EXPIRED';
}
function eventTone(kind) {
  const value = String(kind || '');
  if (/weather/.test(value)) return 'weather';
  if (/comms|communication/.test(value)) return 'comms';
  if (/road|bridge/.test(value)) return 'road';
  if (/battle/.test(value)) return 'battle';
  if (/objective/.test(value)) return 'objective';
  if (/reinforcement/.test(value)) return 'reinforcement';
  return 'log';
}
function eventIcon(kind) {
  return ({weather:'☁', comms:'⌁', road:'▰', battle:'⚔', objective:'⚑', reinforcement:'＋', log:'·'}[eventTone(kind)] || '·');
}
function eventCard(event, {compact = false, currentPhase = null} = {}) {
  const status = eventStatus(event, currentPhase);
  const scope = (event.scope || []).join(', ') || '全战区';
  const visibility = event.visibility === 'public' ? '公开' : event.visibility === 'blue' ? '仅北约' : event.visibility === 'red' ? '仅华约' : event.visibility || '公开';
  const title = event.title || event.summary || eventKindLabel(event.kind);
  const tone = eventTone(event.kind);
  return `<div class="event-card ${tone} ${status === 'EXPIRED' ? 'expired' : ''}">
    <span class="event-icon" aria-hidden="true">${eventIcon(event.kind)}</span>
    <div class="event-content">
      <div class="event-head"><span class="event-kind">${esc(eventKindLabel(event.kind))}</span><span class="mono ${status === 'ACTIVE' ? 'primary' : 'dim'}">${status}</span></div>
      <div class="event-title">${esc(title)}</div>
      ${event.summary && event.summary !== title ? `<p class="event-summary">${esc(event.summary)}</p>` : ''}
      <div class="event-effect">${esc(eventEffectLabel(event))}</div>
      <div class="event-meta">
        <span>${esc(eventClockLabel(event))}</span>
        <span>至 ${PHASES[Math.max(0, (event.expires_phase || 1) - 1)] || `P${event.expires_phase}`}</span>
        <span>${esc(visibility)}</span>
        ${compact ? '' : `<span>${esc(scope)}</span>`}
        ${event.severity ? `<span>强度 ${event.severity}‰</span>` : ''}
      </div>
    </div>
  </div>`;
}

function isBattlefieldEvent(event) {
  const kind = String(event?.kind || '');
  return kind === 'weather' || kind === 'comms' || kind === 'road' || kind === 'bridge'
    || kind.startsWith('m3_') || Object.keys(event?.effects || {}).some(key => key.startsWith('m3_'));
}
function eventFeed(events = [], {limit = 12, currentPhase = null} = {}) {
  const sorted = events.slice().sort((a, b) => (b.release_revision || 0) - (a.release_revision || 0));
  const battlefield = sorted.filter(isBattlefieldEvent);
  const active = battlefield.filter(event => eventStatus(event, currentPhase) === 'ACTIVE').slice(0, limit);
  const expired = battlefield.filter(event => eventStatus(event, currentPhase) !== 'ACTIVE').slice(0, Math.max(0, limit - active.length));
  const log = sorted.filter(event => !isBattlefieldEvent(event)).slice(0, limit);
  return `<div class="event-section-label"><span>当前战场事件</span><span class="mono dim">${active.length} ACTIVE</span></div>
    ${active.length ? active.map(event => eventCard(event, {currentPhase})).join('') : '<div class="v2-empty">当前没有进行中的天气/通信/道路事件。</div>'}
    ${expired.length ? `<div class="event-section-label dim"><span>已结束</span><span class="mono dim">${expired.length}</span></div>${expired.map(event => eventCard(event, {currentPhase})).join('')}` : ''}
    ${log.length ? `<div class="event-section-label"><span>作战日志</span><span class="mono dim">${log.length}</span></div><div class="event-log">${log.map(event => `<div class="event-log-line"><span class="mono dim">${esc(eventKindLabel(event.kind))}</span><span>${esc(event.summary || '—')}</span><span class="mono dim">${esc(eventClockLabel(event))}</span></div>`).join('')}</div>` : ''}`;
}


/* ------------------------------------------------------------------ */
/* session / load / map                                                */
/* ------------------------------------------------------------------ */
async function loadNarrative() {
  try { S.narrative = await api('/api/v2/narrative'); }
  catch { S.narrative = null; }
}
async function loadSession() {
  S.session = await api('/api/v2/session');
  S.mapId = S.state?.map_id || S.mapId;
  S.mapVersion = S.state?.map_version || S.mapVersion;
}
function buildPhaseSummary(previous, current, previousHistory = null) {
  if (!previous || !current) return null;
  const previousUnits = new Map((previous.units || []).map(unit => [unit.id, unit]));
  const currentUnits = new Map((current.units || []).map(unit => [unit.id, unit]));
  const previousObjectives = new Map((previous.objectives || []).map(item => [item.cell_id, item]));
  const objectives = (current.objectives || []).filter(item => {
    const before = previousObjectives.get(item.cell_id);
    return before && before.control !== item.control;
  }).map(item => {
    const before = previousObjectives.get(item.cell_id);
    return {id:item.id, before:before.control, after:item.control, points:item.points};
  });
  const moves = [];
  const losses = [];
  const arrivals = [];
  for (const unit of current.units || []) {
    const before = previousUnits.get(unit.id);
    if (!before) { arrivals.push(unit); continue; }
    if (before.cell_id !== unit.cell_id) moves.push({id:unit.id, name:unit.name, from:before.cell_id, to:unit.cell_id, side:unit.side});
    const loss = equipmentTotal(before) - equipmentTotal(unit);
    if (loss > 0) losses.push({id:unit.id, name:unit.name, side:unit.side, loss});
  }
  return {
    phase: current.clock?.phase_index ?? 0,
    day: current.clock?.day ?? 1,
    scoreBefore: previousHistory?.scores || {blue:0, red:0},
    scoreAfter: S.history?.scores || {blue:0, red:0},
    objectives, moves, losses, arrivals,
  };
}
async function loadState() {
  const suffix = S.global && S.session?.mode === 'spectator' ? '?view=all' : '';
  const previousRevision = S.state?.revision;
  const previousState = S.state;
  const previousBattles = S.battles;
  const previousHistory = S.history;
  const previousPhase = previousState?.clock?.phase_index;
  const [state, battles, history] = await Promise.all([
    api('/api/v2/state' + suffix), api('/api/v2/battles' + suffix), api('/api/v2/history' + suffix),
  ]);
  S.state = state;
  S.battles = battles.battles || [];
  S.history = history;
  if (previousState && previousPhase !== undefined && state.clock.phase_index > previousPhase) {
    S.phaseSummary = buildPhaseSummary(previousState, state, previousHistory);
  } else if (!previousState || state.clock.phase_index < previousPhase) {
    S.phaseSummary = null;
  }
  if ((history?.victory?.winner || 'pending') === 'pending') S.victoryHandled = false;
  S.mapId = state.map_id; S.mapVersion = state.map_version;
  if (previousRevision !== undefined && previousRevision !== state.revision) clearPreviewState();
  S.selected = new Set([...S.selected].filter(id => state.units.some(u => u.id === id)));
  if (S.battleId) {
    const battle = S.battles.find(item => item.id === S.battleId);
    if (!battle || battle.status === 'resolved') {
      S.battleId = ''; S.support.clear(); S.artillery.clear(); S.eligible = null;
    }
  }
  if (S.battleFocus && !S.battles.some(item => item.id === S.battleFocus)) S.battleFocus = '';
  if (S.advice && !['manual', 'advisor'].includes(S.session?.mode || 'manual')) S.advice = null;
  if (S.map) {
    S.map.setObservation(state);
    updateMapOverlays();
    S.map.setSelection([...S.selected]);
  }
  try { detectPresentationCues(previousState, previousBattles, previousHistory); }
  catch (error) { console.warn('presentation cue failed', error); }
  renderAll();
}
async function mountMap(container, state, replay = false) {
  const component = await mount(container, {
    mapPackage:{mapId:state.map_id, mapVersion:state.map_version},
    onSelect: info => {
      if (info.unit_ids && info.unit_ids.length) { S.selected = new Set(info.unit_ids); renderUnits(); renderInspector(); renderActions(); }
      if (info.contact_id) {
        const contact = S.state.contacts.find(c => c.id === info.contact_id);
        if (contact && S.map) { S.target = S.map.cellAt(contact.position); clearPreviewState(); }
        toast('接触情报：已把接触所在格设为目标；位置带有误差');
      }
    },
    onTarget: info => {
      S.target = info.cell_id;
      clearPreviewState();
      if ($('v2Preview')) $('v2Preview').textContent = `目标格 ${info.cell_id} · 选择任务后预览`;
      renderInspector();
    },
    onStatus: info => {
      if (info.kind === 'error') { $('v2MapStatus').textContent = '地图错误：' + info.message; showError(new V2Error(info.message, 'MAP_ERROR')); }
      else $('v2MapStatus').textContent = info.message || '';
    },
  });
  component.setObservation(state, {replay});
  return component;
}
async function boot() {
  bind();
  loading('正在载入 M1 地图与 M3 状态…');
  try {
    await loadSession();
    await loadNarrative();
    await loadSettings();
    await loadState();
    S.map = await mountMap($('v2Map'), S.state);
    await loadState();
    renderAll();
    const initial = location.hash.replace('#', '');
    if (['replay','assessment','editor','settings'].includes(initial)) navigate(initial);
    else if (!location.hash) history.replaceState({view:'live'}, '', '#live');
    const bootVictory = S.history?.victory;
    if (bootVictory && bootVictory.winner !== 'pending') {
      pushCaption('战役结束', `${sideName(bootVictory.winner)}胜利 · ${bootVictory.reason || '战役结束'}`,
        {tone:'victory', duration:9000, priority:6});
    } else {
      pushCaption(S.session?.mode === 'spectator' ? 'AI 对战' : '战役就绪',
        S.session?.mode === 'spectator' ? '双方规则 AI 接管；点击“AI 行动方”或“自动推进”观看交战、溃退与占点。' : `当前剧本：${S.state.map_id}；侦察、交战和占点会以字幕提示关键变化。`,
        {tone:'info', duration:7000, priority:1});
    }
    toast('v0.2 M3 战役已就绪');
  } catch (error) {
    showError(error);
  } finally { doneLoading(); }
}

/* ------------------------------------------------------------------ */
/* render                                                              */
/* ------------------------------------------------------------------ */
function phaseName() {
  const clock = S.state?.clock;
  if (!clock) return 'D?';
  return `D${clock.day} · ${PHASES[clock.phase_index % PHASES.length]}`;
}
function updateHeader() {
  if (!S.state) return;
  $('v2Clock').textContent = phaseName();
  $('v2Revision').textContent = `R${String(S.state.revision).padStart(4, '0')}`;
  $('v2Score').innerHTML = `<span class="nato">NATO ${S.history?.scores?.blue ?? 0}</span><span class="dim"> : </span><span class="pact">${S.history?.scores?.red ?? 0} PACT</span>`;
  const observer = S.state.observer_side;
  const observerName = observer === 'global' ? '全球观察' : SIDES[observer] || observer;
  $('v2SessionChip').textContent = `${observerName} · ${MODES[S.session?.mode || 'manual']}`;
  $('v2TurnBadge').textContent = observer === 'global'
    ? `GLOBAL OBSERVER · R${S.state.revision}`
    : `${S.state.clock.active_side === observer ? 'YOUR ACTION' : 'AI ACTION'} · R${S.state.revision}`;
  $('v2BattleBadge').hidden = S.battles.length === 0;
  $('v2BattleBadge').textContent = `${S.battles.length} BATTLES`;
  $('v2MapMeta').textContent = `${S.state.map_id} / ${S.state.map_version} · ${S.state.units.length} ${observer === 'global' ? 'TRACKED UNITS' : 'OWN UNITS'}`;
  $('v2Subtitle').textContent = `V0.2 · ${S.state.map_id} · ${S.state.clock.day}D/${S.state.clock.phase_index}P · R${S.state.revision}`;
  $('v2Side').value = S.session?.side || S.state.observer_side;
  $('v2Mode').value = S.session?.mode || 'manual';
  const live = S.view === 'live';
  const finished = S.history?.victory?.winner && S.history.victory.winner !== 'pending';
  const canAct = ['manual', 'advisor'].includes(S.session?.mode || 'manual');
  $('v2EndSideBtn').disabled = S.busy || S.auto || !live || finished || !canAct || S.state.clock.active_side !== S.state.observer_side;
  $('v2AiTurnBtn').disabled = S.busy || S.auto || !live || finished || (canAct && S.state.clock.active_side === S.state.observer_side);
  $('v2GlobalBtn').disabled = S.busy || S.auto || !live || S.session?.mode !== 'spectator';
  $('v2GlobalBtn').classList.toggle('btn-primary', S.global);
  $('v2GlobalBtn').querySelector('span').textContent = S.global ? '单边观察' : '全局观察';
  $('v2AutoBtn').disabled = !live || finished || (S.busy && !S.auto);
  $('v2AutoBtn').classList.toggle('btn-primary', S.auto);
  $('v2AutoBtn').querySelector('span').textContent = S.auto ? '暂停自动推进' : '自动推进';
  const banner = $('v2AutoBanner');
  if (banner) {
    banner.hidden = !S.auto;
    if (S.auto) $('v2AutoBannerText').textContent = `自动推进运行中 · 第 ${S.autoStep || 1} 步 · ${phaseName()} · ${S.state.clock.active_side === S.state.observer_side ? '本方行动' : 'AI 行动'} · 当前请求完成后暂停`;
  }
  $('v2EventBtn').disabled = S.busy || !live;
  $('v2AdjudicateBtn').disabled = S.busy || !live;
  for (const button of $$('[data-v2-action]')) button.disabled = S.busy || S.auto || !live || !canAct;
}
function renderAll() {
  updateHeader();
  renderNarrative();
  renderPhaseSummary();
  renderUnits();
  renderInspector();
  renderObjectives();
  renderBattles();
  renderEvents();
  renderActions();
  renderIntentPanel();
  const active = {live:'v2-live', replay:'v2-replay', assessment:'v2-assessment', editor:'v2-editor', settings:'v2-settings'}[S.view];
  for (const section of $$('.v2-view')) section.hidden = section.id !== active;
  for (const button of $$('#v2Nav [data-v2-nav]')) button.setAttribute('aria-current', String(button.dataset.v2Nav === S.view));
}
function kindOf(unit) {
  const e = unit.equipment || {};
  if ((e.recon || 0) >= 8) return '侦察';
  if ((e.tanks || 0) >= 20) return '装甲';
  if ((e.infantry || 0) >= 20 && (e.tanks || 0) < 5) return '步兵';
  return '机械化';
}
function renderNarrative() {
  const host = $('v2Narrative');
  if (!host) return;
  const story = S.narrative;
  if (!story?.acts?.length) { host.hidden = true; return; }
  host.hidden = false;
  const phase = S.state?.clock?.phase_index ?? 0;
  const finished = S.history?.victory?.winner && S.history.victory.winner !== 'pending';
  const act = [...story.acts].reverse().find(item => Number(item.phase) <= phase) || story.acts[0];
  const finale = finished ? story.finale : null;
  host.innerHTML = `<div class="section-head"><h2>演示幕表</h2><span class="mono dim">FULDA ARC</span></div>
    <div class="narrative-card"><div class="narrative-kicker">${esc(act.kicker || '')}</div><div class="narrative-title">${esc(act.title || '')}</div><p>${esc(act.text || '')}</p></div>
    ${finale ? `<div class="narrative-card finale"><div class="narrative-kicker">${esc(finale.kicker || '档案')}</div><div class="narrative-title">${esc(finale.title || '')}</div><p>${esc(finale.text || '')}</p></div>` : ''}
    <p class="micro dim">固定幕表；局部战果由本地规则 AI 推演。</p>`;
}
function renderPhaseSummary() {
  const host = $('v2PhaseSummary');
  if (!host) return;
  const summary = S.phaseSummary;
  if (!summary) { host.hidden = true; return; }
  host.hidden = false;
  const before = summary.scoreBefore || {blue:0, red:0};
  const after = summary.scoreAfter || {blue:0, red:0};
  const objectiveRows = summary.objectives.length ? summary.objectives.map(item =>
    `<span class="phase-chip objective"><b>${esc(item.id)}</b><em>${esc(controlName(item.before))} → ${esc(controlName(item.after))}</em><small>+${item.points}</small></span>`).join('') : '<span class="micro dim">本阶段目标控制无变化</span>';
  const moveRows = summary.moves.length ? summary.moves.slice(0, 6).map(item =>
    `<span class="phase-chip move"><b>${esc(item.id)}</b><em>${esc(item.from)} → ${esc(item.to)}</em></span>`).join('') + (summary.moves.length > 6 ? `<span class="micro dim">+${summary.moves.length - 6}</span>` : '') : '<span class="micro dim">本阶段无单位移动</span>';
  const lossRows = summary.losses.length ? summary.losses.slice(0, 6).map(item =>
    `<span class="phase-chip loss"><b>${esc(item.id)}</b><em>-${item.loss}</em></span>`).join('') + (summary.losses.length > 6 ? `<span class="micro dim">+${summary.losses.length - 6}</span>` : '') : '<span class="micro dim">无装备损失</span>';
  const arrivals = summary.arrivals.length ? summary.arrivals.map(unit => `<span class="phase-chip arrival"><b>${esc(unit.id)}</b><em>${esc(unit.name)}</em></span>`).join('') : '<span class="micro dim">无新增单位</span>';
  host.innerHTML = `<div class="section-head"><h2>阶段变化</h2><span class="mono dim">D${summary.day} / P${summary.phase}</span><button type="button" class="icon-btn phase-close" data-v2-phase-close aria-label="收起阶段变化"><svg><use href="#i-close"></use></svg></button></div>
    <div class="phase-summary">
      <div class="phase-score"><span>积分</span><b>${before.blue ?? 0}→${after.blue ?? 0}</b><b class="pact">${before.red ?? 0}→${after.red ?? 0}</b></div>
      <div class="phase-block"><span class="micro dim">目标易手</span><div class="phase-chips">${objectiveRows}</div></div>
      <div class="phase-block"><span class="micro dim">推进 / 退却</span><div class="phase-chips">${moveRows}</div></div>
      <div class="phase-block"><span class="micro dim">装备损失</span><div class="phase-chips">${lossRows}</div></div>
      <div class="phase-block"><span class="micro dim">增援</span><div class="phase-chips">${arrivals}</div></div>
    </div>`;
}
function renderUnits() {
  const units = S.state?.units || [];
  const maxStrength = Math.max(1, ...units.map(equipmentTotal));
  const counts = units.reduce((acc, unit) => { acc[unit.status] = (acc[unit.status] || 0) + 1; return acc; }, {});
  const visible = S.unitFilter === 'abnormal' ? units.filter(unit => unit.status !== 'ready') : units;
  const legend = units.length ? `<div class="unit-legend"><span><i class="status-dot ok"></i>就绪 ${counts.ready || 0}</span><span><i class="status-dot warn"></i>失序/退却 ${(counts.disordered || 0) + (counts.retreating || 0)}</span><span><i class="status-dot bad"></i>摧毁 ${counts.destroyed || 0}</span><button type="button" class="unit-filter ${S.unitFilter === 'abnormal' ? 'active' : ''}" data-v2-unit-filter="abnormal">${S.unitFilter === 'abnormal' ? '显示全部' : '只看异常'}</button><span class="dim">兵力条按当前最大编制归一</span></div>` : '';
  $('v2Units').innerHTML = legend + (visible.length ? visible.map(unit => {
    const selected = S.selected.has(unit.id);
    const side = unit.side || S.state.observer_side;
    return `<button type="button" class="v2-unit status-${attr(unit.status)} ${selected ? 'selected' : ''} ${unit.status === 'destroyed' ? 'destroyed' : ''}" data-v2-unit="${attr(unit.id)}" data-status="${attr(unit.status)}">
      <span class="u-symbol ${attr(side)}" aria-hidden="true">${unitGlyph(unit)}</span>
      <span class="u-main">
        <span class="u-line"><span class="u-name">${esc(unit.name)}</span>${statusChip(unit.status)}</span>
        <span class="u-meta">${esc(unit.id)} · ${kindOf(unit)} · ${esc(unit.cell_id)}</span>
        ${unitBars(unit, maxStrength)}
      </span>
      <span class="u-ap">${unit.ap}<small>AP / ${unit.max_ap}</small></span>
    </button>`;
  }).join('') : '<div class="v2-empty">当前筛选下没有单位。</div>');
  $('v2SelectedCount').textContent = `${S.selected.size} SELECTED`;
  const selectedUnits = units.filter(u => S.selected.has(u.id));
  $('v2ApLabel').textContent = `AP ${selectedUnits.reduce((n, u) => n + u.ap, 0)}`;
}

function renderInspector() {
  const units = (S.state?.units || []).filter(u => S.selected.has(u.id));
  const host = $('v2Inspector');
  if (!units.length) {
    host.innerHTML = `<div class="section-head"><h2>遥测</h2><span class="mono dim">NO SELECTION</span></div>
      <div class="v2-empty">选择一支部队查看 AP、装备、指挥官与授权。发起交战前先选择本方部队，再在地图上点目标格。</div>
      ${S.advice ? `<div class="section-head" style="margin-top:8px"><h2>参谋方案</h2><span class="mono dim">NOT EXECUTED</span></div><p class="micro">${esc(S.advice.summary)}</p>${(S.advice.actions || []).slice(0, 6).map(item => `<div class="dev-card"><div class="dev-head"><span class="mono primary">${esc(item.action.unit_ids[0])} · ${esc(item.action.kind)}</span><span class="mono dim">AP ${item.preview?.estimated_ap ?? '?'}</span></div><p class="dev-body">${esc((item.action.target?.cell_id || (item.action.target?.battle_id || '—')))}</p></div>`).join('')}<button type="button" class="btn btn-primary wide-btn" id="v2AdoptAdvice">批准并提交全部建议</button>` : ''}`;
    return;
  }
  host.innerHTML = `<div class="section-head"><h2>${esc(units.length === 1 ? units[0].name : `${units.length} 支部队`)}</h2><span class="mono dim">${esc(units[0].cell_id)}</span></div>
    ${units.map(unit => `<div class="dev-card unit-inspector status-${attr(unit.status)}"><div class="dev-head"><span class="mono secondary">${esc(unit.id)} · ${kindOf(unit)}</span><span class="mono primary">AP ${unit.ap}/${unit.max_ap} ${statusChip(unit.status)}</span></div>
      ${unitBars(unit, Math.max(1, ...(S.state?.units || []).map(equipmentTotal)), {compact:false})}
      <div class="dev-fields"><span>装备</span><b>${esc(Object.entries(unit.equipment || {}).filter(([,v]) => v).map(([k,v]) => `${k} ${v}`).join(' · ') || '—')}</b>
      <span>组织 / 疲劳</span><b>${fmt(unit.organization)} / ${fmt(unit.fatigue)}</b>
      <span>弹药 / 燃油</span><b>${fmt(unit.ammo)} / ${fmt(unit.fuel)}</b>
      <span>状态</span><b>${statusChip(unit.status)}</b>
      <span>授权</span><b>${esc(unit.authority)}</b>
      <span>指挥官</span><b>${esc(unit.commander?.id || '—')} · ${fmt((unit.commander?.competence || 0) * 100)}</b></div></div>`).join('')}
    ${S.advice ? `<div class="section-head" style="margin-top:8px"><h2>参谋方案</h2><span class="mono dim">NOT EXECUTED</span></div><p class="micro">${esc(S.advice.summary)}</p>` : ''}`;
}
function renderObjectives() {
  const host = $('v2Objectives');
  if (!host) return;
  const objectives = S.state?.objectives || [];
  const depots = S.state?.depots || [];
  host.innerHTML = `<div class="section-head"><h2>目标与补给</h2><span class="mono dim">M3</span></div>` +
    (objectives.map(o => `<button type="button" class="v2-objective" data-v2-objective="${attr(o.cell_id)}"><span class="mono primary">${esc(o.id)}</span><span class="mono dim">+${o.points} · ${esc(controlName(o.control))}</span><span class="micro">${esc(o.cell_id)}</span></button>`).join('') || '<div class="v2-empty">暂无公开目标。</div>') +
    `<div class="micro dim" style="margin-top:6px">补给站：${depots.map(d => `${d.side === 'blue' ? 'NATO' : 'PACT'} ${esc(d.cell_id)}`).join(' · ') || '—'}</div>`;
}

function battleChangeRows(battle) {
  const before = battle.snapshots?.before || {};
  const after = battle.snapshots?.after || {};
  const ids = [...new Set([...Object.keys(before), ...Object.keys(after)])];
  return ids.map(id => ({before: before[id], after: after[id]})).filter(row => row.before || row.after);
}
function battleRetreatCount(battle) {
  const after = battle.snapshots?.after || {};
  return Object.values(after).filter(item => ['retreating', 'disordered'].includes(item.status)).length;
}
function battleChangeChips(battle, limit = 4) {
  const rows = battleChangeRows(battle).filter(row => row.before && row.after &&
    (row.before.equipment !== row.after.equipment || row.before.status !== row.after.status));
  if (!rows.length) return '';
  return `<div class="battle-change-row">${rows.slice(0, limit).map(row => {
    const delta = row.after.equipment - row.before.equipment;
    const side = row.after.side || row.before.side;
    return `<span class="battle-change status-${attr(row.after.status)} ${attr(side)}"><b>${esc(row.after.id)}</b> ${row.before.equipment}→${row.after.equipment}${delta < 0 ? ` <em>${delta}</em>` : ''} ${statusChip(row.after.status)}</span>`;
  }).join('')}${rows.length > limit ? `<span class="micro dim">+${rows.length - limit}</span>` : ''}</div>`;
}
function battleSides(battle) {
  const global = battle.blue_forces !== undefined;
  const destroyed = battle.destroyed || {};
  return {global, destroyed, retreat: battleRetreatCount(battle)};
}

function renderBattles() {
  const host = $('v2Battles');
  if (!host) return;
  if (!S.battles.length) {
    host.innerHTML = `<div class="section-head"><h2>多营交战</h2><span class="mono dim">M4</span></div><div class="v2-empty">没有已报告的进行中交战。侦察获得接触后，可选择部队并“发起交战”。</div>`;
    return;
  }
  const canAct = ['manual', 'advisor'].includes(S.session?.mode || 'manual');
  const global = S.state?.observer_side === 'global';
  const cards = S.battles.map(battle => {
    const isGlobal = battle.blue_forces !== undefined;
    const resolved = battle.status === 'resolved';
    const losses = battle.losses || {};
    const lossText = Object.entries(losses).flatMap(([side, parts]) => Object.entries(parts || {}).filter(([, v]) => v).map(([k, v]) => `${side}:${k} -${v}`)).join(' · ') || '—';
    const forceCount = isGlobal ? (battle.blue_forces.length + battle.red_forces.length) : (battle.own_forces?.length || 0);
    const supportCount = isGlobal ? (battle.blue_support.length + battle.red_support.length) : (battle.own_support?.length || 0);
    const artilleryCount = isGlobal ? (battle.blue_artillery.length + battle.red_artillery.length) : (battle.own_artillery?.length || 0);
    const power = battle.power ? `<p class="mono dim" style="font-size:8px">战力 B ${battle.power.blue ?? '?'} / R ${battle.power.red ?? '?'}</p>` : '';
    const sides = isGlobal ? `<p class="mono dim" style="font-size:8px">NATO 主战 ${battle.blue_forces.length} · 支援 ${battle.blue_support.length} · 炮兵 ${battle.blue_artillery.length}<br>PACT 主战 ${battle.red_forces.length} · 支援 ${battle.red_support.length} · 炮兵 ${battle.red_artillery.length}</p>` : '';
    const changes = resolved ? battleChangeChips(battle) : '';
    const enemy = isGlobal ? 'red' : otherSide(S.session?.side || S.state.observer_side);
    const decision = resolved ? `<div class="battle-decision"><span>歼灭 <b>${battle.destroyed?.[enemy] ?? 0}</b></span><span>溃退 <b>${battleRetreatCount(battle)}</b></span><span>目标 <b>${esc(controlName(objectiveAt(battle.cell_id)?.control || 'unknown'))}</b></span></div>` : '';
    return `<div class="v2-battle-card ${S.battleId === battle.id ? 'selected' : ''}" data-v2-battle="${attr(battle.id)}">
      <div class="battle-head"><span class="mono primary">${esc(battle.id.slice(-10))}</span><span class="mono ${resolved ? 'primary' : 'pact'}">${esc(battle.status.toUpperCase())}${resolved ? ' · ' + esc(sideName(battle.winner)) : ''}</span></div>
      <p>格 ${esc(battle.cell_id)} · 主战 ${forceCount} · 支援 ${supportCount} · 炮兵 ${artilleryCount}<br>${isGlobal ? '' : `本方已提交 ${battle.own_submitted ? '是' : '否'} / 对方已提交 ${battle.enemy_submitted ? '是' : '否'}`}</p>
      ${sides}
      ${isGlobal ? '' : (battle.own_units?.length ? `<p class="mono dim" style="font-size:8px">${battle.own_units.map(u => `${esc(u.id)} ${esc(STATUS[u.status] || u.status)} org ${fmt(u.organization)} fat ${fmt(u.fatigue)} ammo ${u.ammo}`).join('<br>')}</p>` : '')}
      ${resolved ? `<p class="mono dim" style="font-size:8px">损失 ${esc(lossText)}<br>歼灭 本方 ${battle.destroyed?.[isGlobal ? 'blue' : (S.session?.side || S.state.observer_side)] ?? 0} / 对方 ${battle.destroyed?.[isGlobal ? 'red' : otherSide(S.session?.side || S.state.observer_side)] ?? 0} · 裁决 ${Math.round((battle.adjudication?.modifier || 0) * 100)}% · ${esc(battle.adjudication?.reason || '')}</p>${changes}${decision}${power}` : ''}
      ${isGlobal || !canAct || resolved ? '' : `<button type="button" class="btn btn-small" data-v2-battle-select="${attr(battle.id)}">选择编组</button><button type="button" class="btn btn-small" data-v2-battle-ai="${attr(battle.id)}" title="规则 AI 代为本方选择编组并提交">AI 代打</button>`}
      ${isGlobal || !canAct || resolved ? `<button type="button" class="btn btn-small" data-v2-battle-select="${attr(battle.id)}">查看战报</button>` : ''}
    </div>`;
  }).join('');
  const selectedBattle = S.battleId ? S.battles.find(b => b.id === S.battleId) : null;
  const isGlobalBattle = selectedBattle && selectedBattle.blue_forces !== undefined;
  const selectable = S.battleId && S.eligible && selectedBattle?.status !== 'resolved' && !isGlobalBattle && canAct;
  let picker = '';
  if (selectable) {
    const costs = S.eligible.costs || {};
    const roles = S.eligible.roles || {};
    const units = S.state?.units || [];
    const nameFor = uid => units.find(u => u.id === uid)?.name || uid;
    const group = (key, label, cost, dataAttr, selected) => (S.eligible[key] || []).map(uid => `<label class="check-label"><span>${label} ${esc(nameFor(uid))}<small class="mono dim"> · ${cost} AP</small></span><input type="checkbox" ${dataAttr}="${attr(uid)}" ${selected.has(uid) ? 'checked' : ''}></label>`).join('');
    const unavailable = (S.eligible.unavailable || []).map(row => `<div class="dev-card unavailable"><div class="dev-head"><span class="mono error">${esc(nameFor(row.unit_id))}</span><span class="mono dim">${esc(row.unit_id)}</span></div><p class="dev-body">${esc((row.reasons || []).join('；'))}</p></div>`).join('');
    const disabled = Object.entries(roles).filter(([, role]) => !role.enabled).map(([key, role]) => `<span class="role-chip disabled" title="${attr(role.reason)}">${esc(role.label)} · 禁用</span>`).join('');
    picker = `<div class="section-head" style="margin-top:6px"><h2>参战编组</h2><span class="mono dim">M4</span></div>
      <p class="micro dim">投入成本：主战 ${costs.main ?? 1} AP · 支援 ${costs.support ?? 1} AP · 炮兵 ${costs.artillery ?? 1} AP。不可用原因来自 AP、疲劳、组织、距离与路线校验。</p>
      ${group('forces', '主战', costs.main ?? 1, 'data-v2-force', S.selected)}
      ${group('support', '支援', costs.support ?? 1, 'data-v2-support', S.support)}
      ${group('artillery', '炮兵', costs.artillery ?? 1, 'data-v2-artillery', S.artillery)}
      ${(S.eligible.support || []).length || (S.eligible.artillery || []).length ? '' : '<div class="micro dim">当前没有可用的支援/炮兵分队。</div>'}
      ${unavailable ? `<div class="section-head" style="margin-top:6px"><h2>不可用部队</h2><span class="mono dim">${S.eligible.unavailable.length}</span></div>${unavailable}` : ''}
      <div class="role-row">${disabled}</div>`;
  }
  host.innerHTML = `<div class="section-head"><h2>多营交战</h2><span class="mono dim">${S.battles.length} VIEW</span></div>` + cards + picker;
}
function battleBeatsHtml(battle) {
  if (battle.status !== 'resolved') return '';
  const global = battle.blue_forces !== undefined;
  const before = Object.values(battle.snapshots?.before || {}).length;
  const destroyed = (battle.destroyed?.blue || 0) + (battle.destroyed?.red || 0);
  const retreat = battleRetreatCount(battle);
  const blueMain = global ? (battle.blue_forces || []).length : (battle.own_forces || []).length;
  const redMain = global ? (battle.red_forces || []).length : '?';
  const blueSupport = global ? (battle.blue_support || []).length : (battle.own_support || []).length;
  const blueArtillery = global ? (battle.blue_artillery || []).length : (battle.own_artillery || []).length;
  const losses = Object.entries(battle.losses || {}).flatMap(([side, parts]) =>
    Object.entries(parts || {}).filter(([, value]) => value).map(([kind, value]) => `${sideName(side)} ${kind} -${value}`)).join('；') || '无装备损失';
  const beats = [
    ['01 发现', `${objectiveLabel(battle.cell_id)} / ${battle.cell_id}，${before} 个参战单位进入视野。`],
    ['02 决策', `NATO 主战 ${blueMain} · 支援 ${blueSupport} · 炮兵 ${blueArtillery}；PACT 主战 ${redMain}。`],
    ['03 射击', `战力 ${battle.power?.blue ?? '?'} : ${battle.power?.red ?? '?'}；永久损失：${losses}。`],
    ['04 评估', `${sideName(battle.winner)}胜；歼灭 ${destroyed} 个单位。`],
    ['05 后果', `${retreat} 个单位失序/退却；${objectiveLabel(battle.cell_id)} 方向控制由本阶段结算更新。`],
  ];
  return `<div class="battle-beats">${beats.map(([title, text]) => `<div class="battle-beat"><b>${esc(title)}</b><p>${esc(text)}</p></div>`).join('')}</div>`;
}
function battleSnapshotColumn(side, entries) {
  if (!entries.length) return '<div class="v2-empty">没有可报告的单位快照。</div>';
  return entries.map(item => {
    const before = item.before || item.after;
    const after = item.after || item.before;
    const delta = after.equipment - before.equipment;
    const maxStrength = Math.max(1, before.equipment);
    return `<div class="br-unit status-${attr(after.status)} ${attr(side)}">
      <div class="br-unit-top"><span class="br-id">${esc(after.id)}</span><span class="br-name">${esc(unitName(after.id))}</span>${statusChip(after.status)}<span class="br-role">${esc(ROLE_LABEL[after.role] || after.role)}</span></div>
      <div class="br-unit-line"><span>兵力 <b>${before.equipment}</b> → <b>${after.equipment}</b>${delta < 0 ? ` <em>${delta}</em>` : ''}</span><span>组织 ${fmt(before.organization)}→${fmt(after.organization)}</span><span>疲劳 ${fmt(before.fatigue)}→${fmt(after.fatigue)}</span><span>弹药 ${before.ammo}→${after.ammo}</span></div>
      <div class="br-unit-bars">${meter('兵', after.equipment, maxStrength, 'strength')}${meter('组', after.organization, 100, (after.organization || 0) < 35 ? 'warn' : '')}${meter('疲', after.fatigue, 100, (after.fatigue || 0) > 65 ? 'bad' : '')}${meter('弹', after.ammo, 100, (after.ammo || 0) < 30 ? 'warn' : '')}</div>
    </div>`;
  }).join('');
}
function openBattleReport(battleId) {
  pauseAutoForDialog();
  const battle = S.battles.find(item => item.id === battleId);
  if (!battle) { toast('当前报告中没有该交战', true); return; }
  const resolved = battle.status === 'resolved';
  const global = battle.blue_forces !== undefined;
  const losses = battle.losses || {};
  const lossRows = ['blue', 'red'].flatMap(side => {
    const parts = losses[side] || {};
    const rows = Object.entries(parts).filter(([, value]) => value);
    return rows.length ? rows.map(([kind, value]) => `<tr><td>${esc(SIDES[side])}</td><td>${esc(kind)}</td><td class="mono pact">-${fmt(value)}</td></tr>`) : [];
  }).join('') || '<tr><td colspan="3" class="dim">未记录装备损失。</td></tr>';
  const before = battle.snapshots?.before || {};
  const after = battle.snapshots?.after || {};
  const ids = [...new Set([...Object.keys(before), ...Object.keys(after)])];
  const sideFor = id => (after[id] || before[id])?.side;
  const blueRows = ids.filter(id => sideFor(id) === 'blue').map(id => ({before: before[id], after: after[id]}));
  const redRows = ids.filter(id => sideFor(id) === 'red').map(id => ({before: before[id], after: after[id]}));
  const ownOnlyRows = blueRows.concat(redRows); // side views contain only own snapshots
  const roster = global
    ? `<div class="battle-roster-grid"><div><span class="micro dim">NATO 编组</span>${battleSnapshotColumn('blue', blueRows)}</div><div><span class="micro dim">PACT 编组</span>${battleSnapshotColumn('red', redRows)}</div></div>`
    : `<div class="battle-roster-grid single"><div><span class="micro dim">本方编组变化</span>${battleSnapshotColumn(S.session?.side || S.state.observer_side, ownOnlyRows)}</div><div class="battle-enemy-summary"><span class="micro dim">对方战果</span><p class="mono">歼灭 <b>${battle.destroyed?.[otherSide(S.session?.side || S.state.observer_side)] ?? 0}</b> · 损失装备 ${fmt(Object.values(losses[otherSide(S.session?.side || S.state.observer_side)] || {}).reduce((a, b) => a + b, 0))}</p><p class="micro dim">对方私有编组不在地图/战报中展开。</p></div></div>`;
  const forceRows = global ? `<div class="battle-force-grid">
      <div><span class="micro dim">NATO 编组</span><p class="mono">主战 ${battle.blue_forces.length} · 支援 ${battle.blue_support.length} · 炮兵 ${battle.blue_artillery.length}</p></div>
      <div><span class="micro dim">PACT 编组</span><p class="mono">主战 ${battle.red_forces.length} · 支援 ${battle.red_support.length} · 炮兵 ${battle.red_artillery.length}</p></div>
    </div>` : `<p class="micro">本方编组：主战 ${battle.own_forces?.length || 0} · 支援 ${battle.own_support?.length || 0} · 炮兵 ${battle.own_artillery?.length || 0}。对方私有编组在提交前不可见。</p>`;
  const power = battle.power ? `<p class="micro">战力对比：NATO ${battle.power.blue ?? '?'} / PACT ${battle.power.red ?? '?'}</p>` : '';
  const adjudication = battle.adjudication || {};
  const objective = objectiveAt(battle.cell_id);
  const retreat = battleRetreatCount(battle);
  const reportEnemy = global ? (battle.winner === 'red' ? 'blue' : 'red') : otherSide(S.session?.side || S.state.observer_side);
  const resultStrip = `<div class="battle-verdict-strip">
    <div><span>结果</span><b class="${resolved ? 'primary' : 'pact'}">${esc(resolved ? sideName(battle.winner) : '待定')}</b></div>
    <div><span>歼灭</span><b class="pact">${battle.destroyed?.[reportEnemy] ?? 0}</b><small>对方</small></div>
    <div><span>溃退</span><b>${retreat}</b><small>单位</small></div>
    <div><span>目标</span><b>${esc(objective?.id || '—')}</b><small>${esc(controlName(objective?.control || 'unknown'))}</small></div>
  </div>`;
  $('v2BattleReport').innerHTML = `
    <div class="battle-report-head">
      <div><span class="eyebrow">${resolved ? 'M4 BATTLE RESOLVED' : 'M4 BATTLE IN PROGRESS'} · ${global ? 'OBSERVER VIEW' : 'OWN VIEW'}</span><h3>${esc(objectiveLabel(battle.cell_id))}</h3><p class="micro dim">${esc(battle.cell_id)} · ${resolved ? '战前 → 战后状态与装备变化' : '编组提交中'}</p></div>
      <div class="battle-report-verdict"><span class="micro dim">胜负</span><b class="${resolved ? 'primary' : 'pact'}">${esc(resolved ? sideName(battle.winner) : '待定')}</b></div>
    </div>
    ${resultStrip}
    ${battleBeatsHtml(battle)}
    ${roster}
    ${forceRows}
    ${power}
    <div class="section-head" style="margin-top:4px"><h2>装备损失</h2><span class="mono dim">PERMANENT</span></div>
    <table class="v2-table"><thead><tr><th>阵营</th><th>装备</th><th>永久损失</th></tr></thead><tbody>${lossRows}</tbody></table>
    <div class="section-head" style="margin-top:9px"><h2>一次性混合裁决</h2><span class="mono dim">M6/M4</span></div>
    <p class="micro">修正 ${Math.round((adjudication.modifier || 0) * 100)}% · 阵营 ${esc(adjudication.side || '—')} · ${esc(adjudication.reason || '未应用额外裁决')}</p>
    <p class="micro dim">回放只读取已存档结果，不重新请求模型或重掷骰子。</p>
    <div class="battle-report-map-action"><button type="button" class="btn btn-small" data-v2-battle-map="${attr(battle.id)}">在地图上查看参战单位与箭头</button><span class="micro dim">保留高亮直到下一次行动或关闭实时视图</span></div>`;
  S.battleFocus = battle.id;
  if (S.map?.focusCell) S.map.focusCell(battle.cell_id);
  else if (S.map?.map && S.map?.cellCenter) {
    const center = S.map.cellCenter(battle.cell_id);
    if (center) S.map.map.easeTo({center, zoom: 12.9, duration: 600});
  }
  updateMapOverlays();
  const reportDialog = $('v2BattleDialog');
  reportDialog.showModal();
  reportDialog.scrollTop = 0;
  if (resolved) pushCaption('交战复盘', battleResultText(battle), {tone:'battle', priority:6, duration:7000});
}

async function autoBattle(battleId) {
  if (S.auto) { toast('先暂停自动推进，再让 AI 代打该交战', true); return; }
  if (S.busy || S.view !== 'live') { if (S.view !== 'live') toast('回放/评估视图为只读', true); return; }
  const battle = S.battles.find(item => item.id === battleId);
  if (!battle || battle.status === 'resolved') { toast('该交战已结算', true); return; }
  if (!await confirmV2('让规则 AI 代为本方选择主战/支援/炮兵并提交此交战？')) return;
  const before = unitCellSnapshot();
  const pendingBattles = S.battles.filter(item => item.status !== 'resolved');
  S.busy = true; updateHeader(); loading('规则 AI 正在提交本方交战编组…');
  try {
    const result = await api('/api/v2/battle/' + encodeURIComponent(battleId) + '/ai-submit', {});
    await loadState();
    const retreatIds = retreatIdsFromBattles(pendingBattles, S.battles, before, S.state);
    recordMovementArrows(before, S.state, {retreatIds});
    if (finishCampaignIfVictory()) return;
    toast(result.ok ? 'AI 已提交本方编组' : 'AI 没有可提交的编组，请手动选择', !result.ok);
  } catch (error) { showError(error); }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}
function renderEvents() {
  const events = (S.state?.events || []).slice().sort((a, b) =>
    (b.release_revision || 0) - (a.release_revision || 0) ||
    (b.clock?.phase_index || 0) - (a.clock?.phase_index || 0));
  const deviations = S.state?.deviations || [];
  const deviationCard = d => {
    const resources = Object.entries(d.resource_delta || {}).map(([k, v]) => `${k} ${v > 0 ? '+' : ''}${v}`).join(' · ') || '—';
    return `<div class="dev-card"><div class="dev-head"><span class="mono error">${esc(d.reason_code || d.actual_action)}</span><span class="mono dim">${esc(d.communications)} · 延迟 ${d.report_delay_minutes ?? 0}m</span></div>
      <p class="dev-body">${esc(d.intent)}</p>
      <p class="mono dim" style="font-size:8px">动作 ${esc(d.actual_action)} · AP ${d.ap_delta >= 0 ? '+' : ''}${d.ap_delta} · 时间 ${d.minutes_delta >= 0 ? '+' : ''}${d.minutes_delta}m · 资源 ${esc(resources)}<br>接触 ${esc((d.known_contact_ids || []).join(', ') || '无')} · 权限 ${esc(d.authority)}</p></div>`;
  };
  const activeEvents = events.filter(event => isBattlefieldEvent(event) && eventStatus(event) === 'ACTIVE').length;
  $('v2Events').innerHTML = `<div class="section-head"><h2>事件与偏差</h2><span class="mono dim">${activeEvents} ACTIVE / ${events.length} EVENTS</span></div>
    ${eventFeed(events, {limit: 8})}
    ${events.length > 8 ? `<p class="micro dim">事件卡优先显示战场事件；更早记录保存在历史帧。</p>` : ''}
    ${deviations.length ? `<div class="section-head" style="margin-top:8px"><h2>执行偏差</h2><span class="mono dim">${deviations.length}</span></div>${deviations.slice(-4).reverse().map(deviationCard).join('')}` : ''}`;
}
function renderIntentPanel() {
  const panel = $('v2IntentPanel');
  if (!panel) return;
  const intent = S.session?.intent || {};
  panel.classList.toggle('visible', (S.session?.mode || 'manual') === 'intent');
  $('v2IntentText').value = intent.text || '';
  $('v2IntentRisk').value = intent.risk || 'medium';
  $('v2IntentReserve').value = intent.reserve_ap ?? 1;
  $('v2IntentProhibitions').value = intent.prohibitions || '';
  $('v2IntentPriority').value = intent.priority || 'normal';
  const objectives = S.state?.objectives || [];
  const allowed = new Set(intent.allowed_cells || []);
  $('v2IntentTarget').innerHTML = '<option value="">不限</option>' + objectives.map(o => `<option value="${attr(o.cell_id)}" ${intent.target === o.cell_id ? 'selected' : ''}>${esc(o.id)} · ${esc(o.cell_id)}</option>`).join('');
  $('v2IntentAllowed').innerHTML = objectives.map(o => `<option value="${attr(o.cell_id)}" ${allowed.has(o.cell_id) ? 'selected' : ''}>${esc(o.id)} · ${esc(o.cell_id)}</option>`).join('');
}

async function saveIntent() {
  if (S.view !== 'live') { toast('回放/评估视图为只读', true); return; }
  const intent = {text:$('v2IntentText').value, target:$('v2IntentTarget').value,
    risk:$('v2IntentRisk').value, reserve_ap:Number($('v2IntentReserve').value),
    prohibitions:$('v2IntentProhibitions').value, priority:$('v2IntentPriority').value,
    allowed_cells:[...$('v2IntentAllowed').selectedOptions].map(option => option.value)};
  try {
    await api('/api/v2/intent', {intent});
    await loadSession();
    toast('意图已保存；AI 行动方将按该约束规划');
  } catch (error) { showError(error); }
}

function renderActions() {
  for (const button of $$('[data-v2-action]')) button.classList.toggle('active', button.dataset.v2Action === S.action);
  const needsTarget = ['move','prepare_battle'].includes(S.action);
  const hasSelection = S.selected.size > 0;
  $('v2ActionHint').textContent = !hasSelection
    ? '先选择至少一支本方部队，再选择任务。'
    : S.action === 'submit_force'
      ? '选择交战与本方主战部队；支援编组通过服务端资格检查。'
      : needsTarget ? '已选部队；请在地图上点击目标格。' : '已选部队；该行动不需要目标格。';
  const live = S.view === 'live';
  const finished = S.history?.victory?.winner && S.history.victory.winner !== 'pending';
  const canAct = ['manual', 'advisor'].includes(S.session?.mode || 'manual');
  const resolved = S.battleId && S.battles.find(b => b.id === S.battleId)?.status === 'resolved';
  $('v2PreviewBtn').disabled = S.busy || S.auto || !live || !canAct || resolved || (!S.selected.size && S.action !== 'end_side');
  $('v2SubmitBtn').disabled = S.busy || S.auto || !live || !S.previewAction;
  $('v2AdviceBtn').disabled = S.busy || S.auto || !live || !['manual', 'advisor'].includes(S.session?.mode || 'manual');
}
function updateMapOverlays() {
  if (!S.map || !S.state) return;
  const features = [];
  for (const objective of S.state.objectives || []) {
    const coordinates = S.map.cellCenter(objective.cell_id);
    if (coordinates) features.push({type:'Feature', geometry:{type:'Point', coordinates}, properties:{kind:'objective', objective_id:objective.id, side:objective.control}});
  }
  for (const depot of S.state.depots || []) {
    const coordinates = S.map.cellCenter(depot.cell_id);
    if (coordinates) features.push({type:'Feature', geometry:{type:'Point', coordinates}, properties:{kind:'depot', side:depot.side}});
  }
  for (const battle of S.battles) {
    const coordinates = S.map.cellCenter(battle.cell_id);
    if (coordinates) features.push({type:'Feature', geometry:{type:'Point', coordinates}, properties:{kind:'battle', battle_id:battle.id}});
  }
  for (const arrow of S.arrows || []) {
    if (S.battleFocus) continue;
    const coordinates = (arrow.cells || []).map(cell => S.map.cellCenter(cell)).filter(Boolean);
    if (coordinates.length < 2) continue;
    const end = coordinates[coordinates.length - 1], previous = coordinates[coordinates.length - 2];
    // Stop the head just short of the destination so it never covers the unit icon.
    const tip = [previous[0] + (end[0] - previous[0]) * .72, previous[1] + (end[1] - previous[1]) * .72];
    const line = [...coordinates.slice(0, -1), tip];
    features.push({type:'Feature', geometry:{type:'LineString', coordinates:line},
      properties:{kind:'arrow', arrow_kind:arrow.kind, side:arrow.side, unit_id:arrow.unit_id}});
    features.push({type:'Feature', geometry:{type:'Point', coordinates:tip},
      properties:{kind:'arrow-head', arrow_kind:arrow.kind, side:arrow.side, unit_id:arrow.unit_id,
        heading:bearingBetween(previous, end)}});
  }
  for (const event of S.state.events || []) {
    if (!event.scope?.length) continue;
    if (/^(phase|objective|recon|battle|move|reinforcement|victory)/.test(String(event.kind))) continue;
    for (const cell of event.scope) {
      const coordinates = S.map.cellCenter(cell);
      if (coordinates) features.push({type:'Feature', geometry:{type:'Point', coordinates},
        properties:{kind:'event', event_kind:event.kind, summary:event.summary, active:eventStatus(event) === 'ACTIVE'}});
    }
  }
  const focusBattle = S.battleFocus ? S.battles.find(item => item.id === S.battleFocus) : null;
  if (focusBattle) {
    const cell = S.map.cellCenter(focusBattle.cell_id);
    if (cell) features.push({type:'Feature', geometry:{type:'Point', coordinates:cell}, properties:{kind:'battle-focus', battle_id:focusBattle.id}});
    const roles = [];
    if (focusBattle.blue_forces) {
      for (const [side, forceKey, supportKey, artilleryKey] of [
        ['blue', 'blue_forces', 'blue_support', 'blue_artillery'],
        ['red', 'red_forces', 'red_support', 'red_artillery'],
      ]) {
        for (const [role, key] of [['forces', forceKey], ['support', supportKey], ['artillery', artilleryKey]]) {
          for (const id of focusBattle[key] || []) roles.push({id, side, role});
        }
      }
    } else {
      const side = S.session?.side || S.state.observer_side;
      for (const [role, key] of [['forces', 'own_forces'], ['support', 'own_support'], ['artillery', 'own_artillery']]) {
        for (const id of focusBattle[key] || []) roles.push({id, side, role});
      }
    }
    const seen = new Set();
    const attackArrowSides = new Set();
    for (const item of roles) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      const unit = (S.state.units || []).find(entry => entry.id === item.id);
      if (!unit) continue;
      const unitCell = S.map.cellCenter(unit.cell_id);
      if (unitCell) features.push({type:'Feature', geometry:{type:'Point', coordinates:unitCell},
        properties:{kind:'battle-participant', side:item.side, unit_id:item.id, role:item.role}});
      if (item.role !== 'forces' || attackArrowSides.has(item.side) || unit.cell_id === focusBattle.cell_id || !unitCell || !cell) continue;
      attackArrowSides.add(item.side);
      const tip = [unitCell[0] + (cell[0] - unitCell[0]) * .72, unitCell[1] + (cell[1] - unitCell[1]) * .72];
      features.push({type:'Feature', geometry:{type:'LineString', coordinates:[unitCell, tip]},
        properties:{kind:'arrow', arrow_kind:'attack', side:item.side, unit_id:item.id}});
      features.push({type:'Feature', geometry:{type:'Point', coordinates:tip},
        properties:{kind:'arrow-head', arrow_kind:'attack', side:item.side, unit_id:item.id, heading:bearingBetween(unitCell, cell)}});
    }
    const retreats = (S.arrows || []).filter(arrow => arrow.kind === 'retreat' && seen.has(arrow.unit_id) && !attackArrowSides.has('retreat-' + arrow.side));
    for (const arrow of retreats) {
      const key = 'retreat-' + arrow.side;
      if (attackArrowSides.has(key)) continue;
      attackArrowSides.add(key);
      const coordinates = (arrow.cells || []).map(cell => S.map.cellCenter(cell)).filter(Boolean);
      if (coordinates.length < 2) continue;
      const previous = coordinates[coordinates.length - 2], end = coordinates[coordinates.length - 1];
      const tip = [previous[0] + (end[0] - previous[0]) * .72, previous[1] + (end[1] - previous[1]) * .72];
      features.push({type:'Feature', geometry:{type:'LineString', coordinates:[...coordinates.slice(0, -1), tip]},
        properties:{kind:'arrow', arrow_kind:'retreat', side:arrow.side, unit_id:arrow.unit_id}});
      features.push({type:'Feature', geometry:{type:'Point', coordinates:tip},
        properties:{kind:'arrow-head', arrow_kind:'retreat', side:arrow.side, unit_id:arrow.unit_id, heading:bearingBetween(previous, end)}});
    }
  }
  try { S.map.showOverlays({revision:S.state.revision, features}); } catch { /* map may still be loading */ }
}

/* ------------------------------------------------------------------ */
/* session and actions                                                 */
/* ------------------------------------------------------------------ */
async function loadSettings() {
  S.settings = await api('/api/v2/settings');
}

async function saveSettings() {
  if (S.view !== 'live' && S.view !== 'settings') { toast('当前视图不能修改战役设置', true); return; }
  const payload = {difficulty:$('v2SettingDifficulty').value, autonomy:$('v2SettingAutonomy').checked,
    event_rate:Number($('v2SettingEventRate').value) / 100};
  try {
    await api('/api/v2/settings', {expected_revision:S.state.revision, payload});
    await loadSettings();
    toast('战役设置已保存');
    openSettings();
  } catch (error) { showError(error); }
}

function pauseAutoForDialog() {
  if (S.auto) { stopAuto(); toast('自动推进已暂停'); }
}
function stopAuto() {
  S.auto = false;
  if (S.autoTimer) { clearTimeout(S.autoTimer); S.autoTimer = null; }
  updateHeader();
  requestAnimationFrame(() => S.map?.resize());
}

function presentResolvedBattle(battle) {
  if (!battle) return;
  stopAuto();
  pushCaption('交战结算', battleResultText(battle), {tone:'battle', priority:8, duration:6500});
  openBattleReport(battle.id);
}
function finishCampaignIfVictory() {
  const victory = S.history?.victory;
  if (!victory || victory.winner === 'pending') { S.victoryHandled = false; return false; }
  if (S.victoryHandled) return true;
  S.victoryHandled = true;
  stopAuto();
  const text = `${sideName(victory.winner)}胜利 · ${victory.reason || '战役结束'}`;
  pushCaption('战役结束', text, {tone:'victory', priority:10, duration:10000});
  toast(`战役结束：${text}`);
  if (S.view === 'live') {
    setTimeout(() => {
      if (S.view === 'live' && S.history?.victory?.winner !== 'pending') navigate('assessment');
    }, 1200);
  }
  return true;
}
async function runAuto() {
  let steps = 0;
  while (S.auto && S.view === 'live' && steps < 40) {
    steps += 1;
    S.autoStep = steps;
    const resolvedBefore = new Set((S.battles || []).filter(battle => battle.status === 'resolved').map(battle => battle.id));
    updateHeader();
    while (S.auto && S.busy) await new Promise(resolve => setTimeout(resolve, 150));
    if (!S.auto || S.view !== 'live') return;
    let ok = true;
    try {
      if (['manual', 'advisor'].includes(S.session?.mode) && S.state.clock.active_side === S.state.observer_side) ok = await endSide();
      else ok = await aiTurn();
    } catch (error) { showError(error); stopAuto(); return; }
    if (ok === false) { stopAuto(); return; }
    if (finishCampaignIfVictory()) { stopAuto(); return; }
    const freshBattles = (S.battles || []).filter(battle =>
      battle.status === 'resolved' && !resolvedBefore.has(battle.id));
    if (freshBattles.length) {
      freshBattles.sort((a, b) => {
        const score = battle => (objectiveAt(battle.cell_id) ? 100 : 0) +
          ((battle.destroyed?.blue || 0) + (battle.destroyed?.red || 0)) * 10 + battleRetreatCount(battle);
        return score(b) - score(a);
      });
      presentResolvedBattle(freshBattles[0]);
      return;
    }
    if (!S.auto || S.view !== 'live') return;
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  if (S.auto) { toast('自动推进已到 40 步上限，已暂停', true); stopAuto(); }
}

async function toggleAuto() {
  if (S.view !== 'live') { toast('回放/评估视图为只读', true); return; }
  if (S.auto) { stopAuto(); toast('自动推进已暂停'); return; }
  S.auto = true; S.autoStep = 1; updateHeader(); requestAnimationFrame(() => S.map?.resize()); toast('自动推进开始；可随时点击横幅或顶部按钮暂停');
  await runAuto();
}

async function toggleGlobal() {
  if (S.session?.mode !== 'spectator') { toast('全局观察只在 AI 对战/观战模式可用', true); return; }
  if (S.busy) return;
  if (S.auto) stopAuto();
  S.global = !S.global; S.selected.clear(); S.target = ''; clearActionContext(); S.arrows = [];
  try {
    await loadState();
    toast(S.global ? '全局观察：双方单位与控制' : '单边观察：本方迷雾');
  } catch (error) { showError(error); }
}

async function applySession() {
  if (S.busy) return;
  if (S.auto) stopAuto();
  const data = {side:$('v2Side').value, mode:$('v2Mode').value};
  S.busy = true; updateHeader();
  loading('正在切换会话…');
  try {
    await api('/api/v2/session', data);
    await loadSession();
    await loadNarrative();
    await loadSettings();
    if (S.session?.mode !== 'spectator') S.global = false;
    S.selected.clear(); S.target = ''; clearActionContext(); S.arrows = [];
    await loadState();
    toast(`会话：${SIDES[data.side]} / ${MODES[data.mode]}`);
  } catch (error) { showError(error); }
  finally { S.busy = false; doneLoading(); updateHeader(); }
}
function buildAction(kind) {
  if (!S.state) throw new V2Error('尚未读取战役状态');
  if (kind === 'end_side') {
    return {command_id:`ui-end-${Date.now()}`, expected_revision:S.state.revision, kind:'end_side', unit_ids:[]};
  }
  if (!S.selected.size && kind !== 'submit_force') throw new V2Error('先选择至少一支本方部队');
  const action = {command_id:`ui-${kind}-${Date.now()}`, expected_revision:S.state.revision, kind, unit_ids:[...S.selected]};
  if (kind === 'move' || kind === 'prepare_battle') {
    if (!S.target) throw new V2Error('先在地图上选择目标格');
    action.target = {cell_id:S.target};
  }
  if (kind === 'submit_force') {
    if (!S.battleId) throw new V2Error('先选择一场交战');
    action.target = {battle_id:S.battleId};
    if (S.battles.find(b => b.id === S.battleId)?.status === 'resolved') throw new V2Error('该交战已结算，只能查看战报');
    if (!action.unit_ids.length) throw new V2Error('选择本方主战部队');
    const constraints = {};
    if (S.support.size) constraints.support_ids = [...S.support];
    if (S.artillery.size) constraints.artillery_ids = [...S.artillery];
    if (Object.keys(constraints).length) action.constraints = constraints;
  }
  return action;
}
async function previewAction() {
  if (S.busy || S.view !== 'live') return;
  S.busy = true;
  try {
    const action = buildAction(S.action);
    const preview = await api('/api/v2/action-preview', action);
    S.previewAction = action;
    S.previewResult = preview;
    $('v2Preview').textContent = `${S.action.toUpperCase()} · AP ${preview.estimated_ap} · 路线 ${preview.route?.length || 0} 格 · ${preview.known_risks?.join(' / ') || '规则预览'}`;
    $('v2SubmitBtn').disabled = false;
    if (S.action === 'move') S.map?.showPreview(preview);
  } catch (error) {
    clearPreviewState();
    $('v2Preview').textContent = error.message;
    S.map?.showPreview(null);
    if (error.code !== 'invalid_request') showError(error);
  } finally { S.busy = false; updateHeader(); renderActions(); }
}
async function submitAdvice() {
  if (!S.advice?.actions?.length || S.busy || S.view !== 'live') return;
  if (!['manual', 'advisor'].includes(S.session?.mode)) { toast('当前模式不能提交参谋建议', true); return; }
  if (!await confirmV2(`提交 ${S.advice.actions.length} 条参谋建议？`)) return;
  const total = S.advice.actions.length;
  let completed = 0;
  const before = unitCellSnapshot();
  const previousBattles = S.battles.slice();
  S.busy = true; loading(`提交参谋方案 ${completed}/${total}…`);
  try {
    for (const item of S.advice.actions) {
      const current = await api('/api/v2/state');
      const action = {...item.action, expected_revision:current.revision};
      await api('/api/v2/actions', action);
      completed += 1;
      loading(`提交参谋方案 ${completed}/${total}…`);
    }
    S.advice = null; await loadState();
    recordMovementArrows(before, S.state, {retreatIds: retreatIdsFromBattles(previousBattles, S.battles, before, S.state)});
    toast('参谋建议已逐条提交');
  } catch (error) {
    showError(error);
    toast(`参谋方案已执行 ${completed}/${total} 条；失败后停止`, true);
  }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}

async function submitAction() {
  if (S.busy || S.view !== 'live') { if (S.view !== 'live') toast('回放/评估视图为只读', true); return; }
  const before = unitCellSnapshot();
  const action = S.previewAction || buildAction(S.action);
  const move = action.kind === 'move' && S.previewResult?.route?.length
    ? {unitId: action.unit_ids[0], route: [...S.previewResult.route]} : null;
  const battleBefore = action.kind === 'submit_force'
    ? S.battles.find(battle => battle.id === action.target?.battle_id) : null;
  const pendingBattles = S.battles.filter(battle => battle.status !== 'resolved');
  S.busy = true; updateHeader(); loading('正在提交行动并结算…');
  try {
    const result = await api('/api/v2/actions', action);
    if (result.ai_turn?.error) toast('对方 AI：' + result.ai_turn.error, true);
    const battleErrors = (result.battle_auto || []).filter(row => row.error);
    if (battleErrors.length) toast('自动交战未完成：' + battleErrors.map(row => row.error).join('；'), true);
    S.target = ''; S.selected.clear(); clearActionContext();
    await loadState();
    const retreatIds = battleBefore
      ? retreatIdsFromBattles([battleBefore], S.battles, before, S.state)
      : retreatIdsFromBattles(pendingBattles, S.battles, before, S.state);
    recordMovementArrows(before, S.state, {move, retreatIds});
    if (finishCampaignIfVictory()) return;
    toast(`行动已提交 · revision ${result.revision}`);
  } catch (error) { showError(error); }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}
async function endSide() {
  if (S.busy || S.view !== 'live') { if (S.view !== 'live') toast('回放/评估视图为只读', true); return false; }
  if (finishCampaignIfVictory()) return true;
  const before = unitCellSnapshot();
  const previousBattles = S.battles.slice();
  S.busy = true; updateHeader(); loading('结束本方行动；服务端运行对方规则 AI…');
  try {
    const action = buildAction('end_side');
    const result = await api('/api/v2/actions', action);
    S.selected.clear(); S.target = ''; clearActionContext();
    await loadState(); await loadSession(); await loadSettings();
    recordMovementArrows(before, S.state, {retreatIds: retreatIdsFromBattles(previousBattles, S.battles, before, S.state)});
    if (finishCampaignIfVictory()) return true;
    const base = result.ai_turn?.error ? 'AI 行动未完成：' + result.ai_turn.error : result.ai_turn?.awaiting_defense ? 'AI 已发起交战；等待防守方提交编组' : '阶段交接完成';
    const extra = result.auto_event ? ' · 自动事件：' + (result.auto_event.summary || '已触发') + '（' + eventKindLabel(result.auto_event.kind) + '）' : '';
    toast(base + extra);
    return true;
  } catch (error) { showError(error); return false; }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}
async function aiTurn() {
  if (S.busy || S.view !== 'live') { if (S.view !== 'live') toast('回放/评估视图为只读', true); return false; }
  if (finishCampaignIfVictory()) return true;
  const before = unitCellSnapshot();
  const previousBattles = S.battles.slice();
  S.busy = true; updateHeader(); loading('规则 AI 正在规划并执行当前行动方…');
  try {
    const result = await api('/api/v2/ai-turn', {});
    S.selected.clear(); S.target = ''; clearActionContext();
    await loadState(); await loadSession(); await loadSettings();
    recordMovementArrows(before, S.state, {retreatIds: retreatIdsFromBattles(previousBattles, S.battles, before, S.state)});
    if (finishCampaignIfVictory()) return true;
    toast(result.awaiting_defense ? 'AI 已发起交战；等待防守方提交编组' : `AI 行动方：${SIDES[result.side]} · ${result.results?.length || 0} 个行动 · ${result.communications_delayed ? '通信延迟排队' : '已执行'}`);
    return true;
  } catch (error) { showError(error); return false; }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}
async function advisor() {
  if (S.busy || S.view !== 'live') return;
  S.busy = true; loading('生成参谋方案（只读）…');
  try {
    const intent = (S.session?.mode === 'intent') ? {text:$('v2IntentText').value, target:$('v2IntentTarget').value, risk:$('v2IntentRisk').value, reserve_ap:Number($('v2IntentReserve').value), prohibitions:$('v2IntentProhibitions').value} : S.session?.intent;
    S.advice = await api('/api/v2/advice', {intent});
    S.selected.clear();
    renderUnits(); renderInspector(); renderActions();
    toast('参谋方案已生成；未执行任何行动');
  } catch (error) { showError(error); }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}

/* ------------------------------------------------------------------ */
/* views: replay, assessment, editor, settings                         */
/* ------------------------------------------------------------------ */
async function openReplay() {
  S.view = 'replay';
  S.history = await api('/api/v2/history' + (S.global ? '?view=all' : ''));
  $('v2ReplaySlider').max = Math.max(0, S.history.frames.length - 1);
  $('v2ReplaySlider').value = S.history.frames.length - 1;
  if (!S.replayMap) {
    S.replayMap = await mountMap($('v2ReplayMap'), S.state, true);
    requestAnimationFrame(() => { S.replayMap.resize(); S.replayMap.resetCamera(); });
    setTimeout(() => { S.replayMap?.resize(); S.replayMap?.resetCamera(); }, 600);
  }
  await setReplayFrame(S.history.frames.length - 1);
  setTimeout(() => { S.replayMap?.resize(); S.replayMap?.resetCamera(); }, 900);
  renderAll();
}
async function setReplayFrame(index) {
  if (!S.history) return;
  index = Math.max(0, Math.min(index, S.history.frames.length - 1));
  S.replayFrame = index;
  const frame = S.history.frames[index];
  const state = await api('/api/v2/state?frame=' + index + (S.global ? '&view=all' : ''));
  S.replayMap?.setObservation(state, {replay:true});
  $('v2ReplaySlider').value = String(index);
  $('v2ReplayLabel').textContent = `R${String(frame.revision).padStart(4, '0')} · D${frame.day} P${frame.phase_index}`;
  $('v2ReplayInfo').innerHTML = `<div class="v2-metric-grid"><div class="v2-metric"><b>${frame.control.blue}</b><span>NATO 控制</span></div><div class="v2-metric"><b>${frame.control.red}</b><span>PACT 控制</span></div><div class="v2-metric"><b>${frame.ap}</b><span>本方 AP</span></div><div class="v2-metric"><b>${frame.ready}</b><span>就绪单位</span></div></div>
    <table class="v2-table" style="margin-top:7px"><thead><tr><th>指标</th><th>值</th></tr></thead><tbody>
    <tr><td>revision</td><td>R${frame.revision}</td></tr><tr><td>行动方</td><td>${esc(SIDES[frame.active_side])}</td></tr>
    <tr><td>失序 / 退却 / 摧毁</td><td>${frame.disordered} / ${frame.retreating} / ${frame.destroyed}</td></tr>
    <tr><td>事件 / 偏差</td><td>${frame.events} / ${frame.deviations}</td></tr></tbody></table>
    <div class="section-head" style="margin-top:9px"><h2>本帧事件</h2><span class="mono dim">${(state.events || []).length}</span></div>
    ${eventFeed(state.events || [], {limit:6, currentPhase:frame.phase_index})}`;
}
function curveSvg(frames) {
  const points = frames.slice(-24);
  const max = Math.max(1, ...points.map(f => Math.max(f.control?.blue || 0, f.control?.red || 0, f.ap || 0)));
  const path = (key) => points.map((f, i) => `${10 + i * (280 / Math.max(1, points.length - 1))},${86 - (Number(f[key] || 0) / max) * 70}`).join(' ');
  return `<svg viewBox="0 0 300 100" class="v2-spark" role="img" aria-label="控制与 AP 曲线"><polyline points="${path('ap')}" fill="none" stroke="#8fbfd9" stroke-width="1.3"/><polyline points="${points.map((f,i)=>`${10+i*(280/Math.max(1,points.length-1))},${86-((f.control?.blue||0)/max)*70}`).join(' ')}" fill="none" stroke="#c0e8ff" stroke-width="1.6"/><polyline points="${points.map((f,i)=>`${10+i*(280/Math.max(1,points.length-1))},${86-((f.control?.red||0)/max)*70}`).join(' ')}" fill="none" stroke="#d29a72" stroke-width="1.6"/></svg>`;
}
function radarSvg(units) {
  const org = units.length ? units.reduce((n,u)=>n+u.organization,0)/units.length : 0;
  const ap = units.length ? units.reduce((n,u)=>n+u.ap/Math.max(1,u.max_ap),0)/units.length*100 : 0;
  const values = [Math.min(100, (S.history?.scores?.blue || 0) * 8), ap, org, Math.min(100, (S.history?.scores?.blue || 0) / Math.max(1, (S.history?.scores?.blue||0)+(S.history?.scores?.red||0))*100)];
  const names = ['积分','AP','组织','控制'];
  const pt = (v,i) => { const a = -Math.PI/2 + i*Math.PI/2, r = 8 + v*.35; return `${75+Math.cos(a)*r},${55+Math.sin(a)*r}`; };
  return `<svg viewBox="0 0 150 110" class="v2-radar" role="img" aria-label="指挥效能雷达">${[25,50,75].map(r=>`<circle cx="75" cy="55" r="${r*.38}" fill="none" stroke="#2a3437"/>`).join('')}${names.map((n,i)=>`<line x1="75" y1="55" x2="${pt(100,i).split(',')[0]}" y2="${pt(100,i).split(',')[1]}" stroke="#2a3437"/><text x="${pt(112,i).split(',')[0]}" y="${pt(112,i).split(',')[1]}" fill="#78868a" font-size="7">${n}</text>`).join('')}<polygon points="${values.map(pt).join(' ')}" fill="rgba(192,232,255,.12)" stroke="#c0e8ff" stroke-width="1.2"/></svg>`;
}
async function openAssessment() {
  S.view = 'assessment';
  S.history = await api('/api/v2/history' + (S.global ? '?view=all' : ''));
  const current = S.history.frames[S.history.frames.length - 1] || {};
  const side = S.session?.side || S.state?.observer_side || 'blue';
  const units = S.state?.units || [];
  const objectives = S.state?.objectives || [];
  const depots = S.state?.depots || [];
  const objectiveRows = objectives.map(o => `<tr><td class="mono primary">${esc(o.id)}</td><td>${esc(controlName(o.control))}</td><td>+${o.points}</td><td class="mono dim">${esc(o.cell_id)}</td></tr>`).join('') || '<tr><td colspan="4" class="dim">没有公开目标。</td></tr>';
  const resolvedBattles = S.battles.filter(b => b.status === 'resolved');
  const battleRows = resolvedBattles.map(b => {
    const losses = Object.entries(b.losses || {}).flatMap(([lossSide, parts]) => Object.entries(parts || {}).filter(([, value]) => value).map(([kind, value]) => `${lossSide}:${kind} -${value}`)).join(' · ') || '—';
    return `<tr><td class="mono">${esc(b.id.slice(-8))}</td><td>${esc(sideName(b.winner))}</td><td>${esc(losses)}</td></tr>`;
  }).join('') || '<tr><td colspan="3" class="dim">尚无已结算交战。</td></tr>';
  const story = S.narrative?.finale ? `<section class="panel narrative-assessment" style="grid-column:1/-1"><div class="section-head"><h2>演示幕表 / 结算</h2><span class="mono dim">FULDA ARC</span></div><div class="narrative-card finale"><div class="narrative-kicker">${esc(S.narrative.finale.kicker || '档案')}</div><div class="narrative-title">${esc(S.narrative.finale.title || '')}</div><p>${esc(S.narrative.finale.text || '')}</p></div><p class="micro dim">固定幕表；上方裁定是本地规则 AI 的战场结果，不替代小说档案。</p></section>` : '';
  $('v2Assessment').innerHTML = story + `
    <section class="panel"><div class="section-head"><h2>战役裁定</h2><span class="mono dim">${esc(S.history.victory.winner)}</span></div>
      <div class="v2-metric-grid"><div class="v2-metric"><b>${S.history.scores.blue}</b><span>NATO 积分</span></div><div class="v2-metric"><b>${S.history.scores.red}</b><span>PACT 积分</span></div>
      <div class="v2-metric"><b>${current.control?.blue ?? 0}</b><span>NATO 已知控制</span></div><div class="v2-metric"><b>${current.control?.red ?? 0}</b><span>PACT 已知控制</span></div></div>
      <p class="micro">观察方 ${esc(SIDES[side])}。胜负原因：${esc(S.history.victory.reason || 'pending')}。</p></section>
    <section class="panel"><div class="section-head"><h2>关键地域与补给</h2><span class="mono dim">OBJECTIVES</span></div>
      <table class="v2-table"><thead><tr><th>目标</th><th>控制</th><th>分值</th><th>格</th></tr></thead><tbody>${objectiveRows}</tbody></table>
      <p class="micro" style="margin-top:6px">补给站：${depots.map(d => `${d.side === 'blue' ? 'NATO' : 'PACT'} ${d.cell_id}`).join(' · ') || '—'}</p></section>
    <section class="panel"><div class="section-head"><h2>积分 / 控制 / AP 曲线</h2><span class="mono dim">${S.history.frames.length} FRAMES</span></div>${curveSvg(S.history.frames)}<p class="micro">浅蓝：AP · 冰青：NATO 已知控制 · 橙：PACT 已知控制。</p></section>
    <section class="panel"><div class="section-head"><h2>指挥效能雷达</h2><span class="mono dim">OBSERVER VIEW</span></div>${radarSvg(units)}</section>
    <section class="panel"><div class="section-head"><h2>本方单位态势</h2><span class="mono dim">${units.length} UNITS</span></div>
      <table class="v2-table"><thead><tr><th>单位</th><th>AP</th><th>组织</th><th>疲劳</th><th>状态</th></tr></thead><tbody>${units.map(u => `<tr><td>${esc(u.name)}</td><td>${u.ap}/${u.max_ap}</td><td>${fmt(u.organization)}</td><td>${fmt(u.fatigue)}</td><td>${STATUS[u.status] || u.status}</td></tr>`).join('')}</tbody></table></section>
    <section class="panel"><div class="section-head"><h2>战损 / 交战复盘</h2><span class="mono dim">M4 · ${resolvedBattles.length}</span></div><table class="v2-table"><thead><tr><th>交战</th><th>胜方</th><th>永久损失</th></tr></thead><tbody>${battleRows}</tbody></table></section>
    <section class="panel" style="grid-column:1/-1"><div class="section-head"><h2>历史帧</h2><span class="mono dim">${S.history.frames.length} FRAMES</span></div>
      <table class="v2-table"><thead><tr><th>帧</th><th>阶段</th><th>行动方</th><th>AP</th><th>控制</th><th>事件</th></tr></thead><tbody>${S.history.frames.slice(-12).map(f => `<tr><td>R${f.revision}</td><td>D${f.day} P${f.phase_index}</td><td>${esc(SIDES[f.active_side])}</td><td>${f.ap}</td><td>${f.control.blue}B / ${f.control.red}R</td><td>${f.events}</td></tr>`).join('')}</tbody></table></section>`;
  renderAll();
}
async function ensureAuthoring() {
  if (S.session?.mode === 'spectator' || S.session?.authoring) return true;
  if (!await confirmV2('剧本编辑与完整剧本导出会显示双方真实初始部署，属于作者权限。确认在本会话开启？')) return false;
  try {
    await api('/api/v2/authoring', {enabled:true, confirm:'AUTHORING'});
    await loadSession();
    toast('作者权限已开启；仅限本浏览器会话');
    return true;
  } catch (error) { showError(error); return false; }
}
async function exportScenario() {
  if (!await ensureAuthoring()) return;
  download('/api/v2/scenario?full=1', 'fulda-scenario-v2.json');
}
async function openEditor() {
  if (!await ensureAuthoring()) { S.view = 'live'; renderAll(); return; }
  S.view = 'editor';
  $('v2AuthoringState').hidden = false;
  const scenario = await api('/api/v2/scenario?full=1');
  $('v2ScenarioJson').value = JSON.stringify(scenario, null, 2);
  const cellList = $('v2CellList');
  if (cellList && S.map?.cells) cellList.innerHTML = [...S.map.cells.keys()].map(id => `<option value="${attr(id)}"></option>`).join('');
  renderEditorSummary(scenario);
  $('v2EditorResult').className = 'validation-box';
  $('v2EditorResult').textContent = '编辑后点击“校验”；安装会替换当前 v0.2 战役。';
  renderAll();
}
function renderEditorSummary(scenario) {
  const host = $('v2EditorSummary');
  if (!host) return;
  if (!scenario) { host.innerHTML = '<div class="validation-box invalid">JSON 语法错误：无法渲染结构表。</div>'; return; }
  const events = S.settings?.event_library || [];
  host.innerHTML = `<div class="section-head"><h2>剧本结构</h2><span class="mono dim">M6 PACKAGE</span></div>
    <table class="v2-table"><tbody><tr><td>ID / 标题</td><td>${esc(scenario.id)} · <input id="v2EditTitle" value="${attr(scenario.title)}"></td></tr><tr><td>地图 / 标记</td><td>${esc(scenario.map_id)} / ${esc(scenario.map_version)} · ${scenario.synthetic ? 'SYNTHETIC' : 'HISTORICAL'}</td></tr>
    <tr><td>单位 / 目标 / 增援</td><td>${scenario.units.length} / ${scenario.objectives.length} / ${scenario.reinforcements.length} · <input id="v2EditSeed" type="number" value="${scenario.seed}" readonly></td></tr>
    <tr><td>回合上限 / 胜利分</td><td><input id="v2EditMaxPhases" type="number" min="1" max="99" value="${scenario.profile.max_phases}"> / <input id="v2EditScore" type="number" min="1" max="999" value="${scenario.profile.score_to_win}"></td></tr></tbody></table>
    <div class="v2-editor-columns"><table class="v2-table"><thead><tr><th>单位</th><th>阵营</th><th>格</th><th>AP</th><th>操作</th></tr></thead><tbody>${scenario.units.map(u => `<tr><td><input data-edit-unit-name="${attr(u.id)}" value="${attr(u.name)}"> <span class="mono dim">${esc(u.id)}</span></td><td><select data-edit-unit-side="${attr(u.id)}"><option value="blue" ${u.side === 'blue' ? 'selected' : ''}>北约</option><option value="red" ${u.side === 'red' ? 'selected' : ''}>华约</option></select></td><td><input list="v2CellList" data-edit-unit-cell="${attr(u.id)}" value="${attr(u.cell_id)}"></td><td><input type="number" min="0" max="4" data-edit-unit="${attr(u.id)}" value="${u.ap}"></td><td><button type="button" class="btn btn-small" data-v2-delete-unit="${attr(u.id)}">删</button></td></tr>`).join('')}</tbody></table>
    <table class="v2-table"><thead><tr><th>目标</th><th>格</th><th>分</th><th>操作</th></tr></thead><tbody>${scenario.objectives.map(o => `<tr><td>${esc(o.id)}</td><td><input list="v2CellList" data-edit-objective-cell="${attr(o.id)}" value="${attr(o.cell_id)}"></td><td><input type="number" min="1" max="1000" data-edit-objective="${attr(o.id)}" value="${o.points}"></td><td><button type="button" class="btn btn-small" data-v2-delete-objective="${attr(o.id)}">删</button></td></tr>`).join('')}</tbody></table>
    <table class="v2-table"><thead><tr><th>事件库</th><th>类型</th><th>强度</th><th>概率</th><th>冷却</th><th>范围（格逗号）</th><th>操作</th></tr></thead><tbody>${events.map((e,i) => `<tr><td><input data-edit-event-title="${i}" value="${attr(e.title)}"></td><td><input data-edit-event-kind="${i}" value="${attr(e.kind)}"></td><td><input type="number" min="100" max="2000" data-edit-event-severity="${i}" value="${e.severity}"></td><td><input type="number" min="0" max="1" step="0.05" data-edit-event-chance="${i}" value="${e.chance ?? 1}"></td><td><input type="number" min="0" max="99" data-edit-event-cooldown="${i}" value="${e.cooldown ?? 0}"></td><td><input data-edit-event-scope="${i}" value="${attr((e.scope || []).join(','))}"></td><td><button type="button" class="btn btn-small" data-v2-delete-event="${i}">删</button></td></tr>`).join('') || '<tr><td colspan="6">—</td></tr>'}</tbody></table>
    <table class="v2-table"><thead><tr><th>增援</th><th>阵营</th><th>阶段</th><th>格</th><th>操作</th></tr></thead><tbody>${scenario.reinforcements.map((r,i) => `<tr><td>${esc(r.unit.id)} <input data-edit-reinforcement-name="${i}" value="${attr(r.unit.name)}"></td><td><select data-edit-reinforcement-side="${i}"><option value="blue" ${r.unit.side === 'blue' ? 'selected' : ''}>北约</option><option value="red" ${r.unit.side === 'red' ? 'selected' : ''}>华约</option></select></td><td><input type="number" min="1" max="99" data-edit-reinforcement-phase="${i}" value="${r.phase}"></td><td><input list="v2CellList" data-edit-reinforcement-cell="${i}" value="${attr(r.unit.cell_id)}"></td><td><button type="button" class="btn btn-small" data-v2-delete-reinforcement="${i}">删</button></td></tr>`).join('') || '<tr><td colspan="5">—</td></tr>'}</tbody></table>
    <table class="v2-table"><thead><tr><th>补给站</th><th>阵营</th><th>格</th><th>操作</th></tr></thead><tbody>${Object.entries(scenario.depots).flatMap(([side, items]) => items.map((d,i) => `<tr><td><select data-edit-depot-side="${side}-${i}"><option value="blue" ${side==='blue'?'selected':''}>北约</option><option value="red" ${side==='red'?'selected':''}>华约</option></select></td><td><input list="v2CellList" data-edit-depot-cell="${side}-${i}" value="${attr(d.cell_id)}"></td><td>${esc(d.anchor?.kind || 'offroad')}</td><td><button type="button" class="btn btn-small" data-v2-delete-depot="${side}-${i}">删</button></td></tr>`)).join('')}</tbody></table>
    <table class="v2-table"><thead><tr><th>战术节点</th><th>地名</th><th>地形</th><th>控制</th><th>经度</th><th>纬度</th><th>角色</th><th>操作</th></tr></thead><tbody>${(scenario.tactical_nodes || []).map((n,i) => `<tr><td><input data-edit-node-id="${i}" value="${attr(n.id)}"></td><td><input data-edit-node-name="${i}" value="${attr(n.name)}"></td><td><input data-edit-node-terrain="${i}" value="${attr(n.terrain)}"></td><td><input data-edit-node-control="${i}" value="${attr(n.control)}"></td><td><input type="number" step="0.0001" data-edit-node-lon="${i}" value="${n.lon}"></td><td><input type="number" step="0.0001" data-edit-node-lat="${i}" value="${n.lat}"></td><td><input data-edit-node-role="${i}" value="${attr(n.role)}"></td><td><button type="button" class="btn btn-small" data-v2-delete-node="${i}">删</button></td></tr>`).join('') || '<tr><td colspan="8">—</td></tr>'}</tbody></table>
    <table class="v2-table"><thead><tr><th>道路</th><th>起点节点</th><th>终点节点</th><th>通行系数</th><th>操作</th></tr></thead><tbody>${(scenario.tactical_roads || []).map((r,i) => `<tr><td><input data-edit-road-id="${i}" value="${attr(r.id)}"></td><td><input data-edit-road-a="${i}" value="${attr(r.a)}"></td><td><input data-edit-road-b="${i}" value="${attr(r.b)}"></td><td><input type="number" min="0.1" max="5" step="0.05" data-edit-road-coefficient="${i}" value="${r.coefficient}"></td><td><button type="button" class="btn btn-small" data-v2-delete-road="${i}">删</button></td></tr>`).join('') || '<tr><td colspan="5">—</td></tr>'}</tbody></table></div>
    <section class="panel" style="margin-top:8px"><div class="section-head"><h2>M1 地图格 / 剧本战术路网</h2><span class="mono dim">${S.map?.cells?.size || 0} CELLS</span></div><p class="micro">部署格通过单位/目标/补给输入或地图格候选选择。战术节点会映射到最近的 M1 真实格；战术道路把两端接入剧本层机动边，改变预览与执行路线，但不改写地图包几何。保存后需重新校验/安装才会生效。</p><table class="v2-table"><thead><tr><th>格</th><th>地表</th><th>中心</th></tr></thead><tbody>${[...(S.map?.cells?.values() || [])].map(c => `<tr><td>${esc(c.id)}</td><td>${esc(c.terrain)}</td><td>${c.center_m.map(fmt).join(' / ')}</td></tr>`).join('')}</tbody></table></section>`;
}

function editorScenario() {
  try { return JSON.parse($('v2ScenarioJson').value); } catch (error) { showError(new V2Error('JSON 语法错误：' + error.message)); return null; }
}

function writeEditorScenario(scenario) {
  $('v2ScenarioJson').value = JSON.stringify(scenario, null, 2);
  renderEditorSummary(scenario);
}

function addEditorUnit() {
  const scenario = editorScenario(); if (!scenario) return;
  const base = copyJson(scenario.units.find(u => u.side === 'blue') || scenario.units[0]);
  const index = scenario.units.length + 1;
  const id = 'new-unit-' + index;
  base.id = id; base.name = '新增单位 ' + index; base.formation_id = 'formation-' + id;
  base.reported_revision = 0; base.ap = 4; base.max_ap = 4;
  scenario.units.push(base);
  scenario.positions[id] = {kind: 'offroad'};
  scenario.unit_profiles[id] = {mobility: 'tracked', ammo_capacity: 100, fuel_capacity: 100};
  writeEditorScenario(scenario);
}

function addEditorObjective() {
  const scenario = editorScenario(); if (!scenario) return;
  const cell = scenario.objectives[0]?.cell_id || scenario.units[0].cell_id;
  scenario.objectives.push({id: 'new-obj-' + (scenario.objectives.length + 1), cell_id: cell, points: 1});
  writeEditorScenario(scenario);
}

function addEditorDepot() {
  const scenario = editorScenario(); if (!scenario) return;
  const cell = scenario.depots.blue[0]?.cell_id || scenario.units[0].cell_id;
  scenario.depots.blue.push({cell_id: cell, anchor: {kind: 'offroad'}});
  writeEditorScenario(scenario);
}

function addEditorNode() {
  const scenario = editorScenario(); if (!scenario) return;
  scenario.tactical_nodes = scenario.tactical_nodes || [];
  const n = scenario.tactical_nodes.length + 1;
  scenario.tactical_nodes.push({id:'node-'+n, name:'新节点 '+n, terrain:'plain', control:'neutral', lon:9.67, lat:50.55, role:'tactical'});
  writeEditorScenario(scenario);
}
function addEditorRoad() {
  const scenario = editorScenario(); if (!scenario) return;
  if (scenario.tactical_nodes.length < 2) { toast('先添加至少两个节点', true); return; }
  scenario.tactical_roads = scenario.tactical_roads || [];
  const r = scenario.tactical_roads.length + 1;
  scenario.tactical_roads.push({id:'road-'+r, a:scenario.tactical_nodes[0].id, b:scenario.tactical_nodes[1].id, coefficient:1.0});
  writeEditorScenario(scenario);
}

function addEditorEvent() {
  if (!S.settings) S.settings = {event_library:[]};
  const library = S.settings.event_library || [];
  library.push({id: 'new-event-' + (library.length + 1), kind: 'weather', title: '新增事件', description: '', duration: 1, severity: 1200, visibility: 'public', chance: 1, cooldown: 0, scope: []});
  S.settings.event_library = library;
  renderEditorSummary(editorScenario());
}
async function saveEditorEvents() {
  try {
    const events = (S.settings?.event_library || []).map(e => ({...e}));
    for (const input of $$('[data-edit-event-title]')) events[Number(input.dataset.editEventTitle)].title = input.value;
    for (const input of $$('[data-edit-event-kind]')) events[Number(input.dataset.editEventKind)].kind = input.value;
    for (const input of $$('[data-edit-event-severity]')) events[Number(input.dataset.editEventSeverity)].severity = Number(input.value);
    for (const input of $$('[data-edit-event-chance]')) events[Number(input.dataset.editEventChance)].chance = Number(input.value);
    for (const input of $$('[data-edit-event-cooldown]')) events[Number(input.dataset.editEventCooldown)].cooldown = Number(input.value);
    for (const input of $$('[data-edit-event-scope]')) events[Number(input.dataset.editEventScope)].scope = input.value.split(',').map(v=>v.trim()).filter(Boolean);
    await api('/api/v2/events/library', {events});
    await loadSettings(); renderEditorSummary(editorScenario()); toast('事件库已保存');
  } catch (error) { showError(error); }
}

function addEditorReinforcement() {
  const scenario = editorScenario(); if (!scenario) return;
  const base = copyJson(scenario.units.find(u => u.side === 'blue') || scenario.units[0]);
  const id = 'new-reinforcement-' + (scenario.reinforcements.length + 1);
  base.id = id; base.name = '新增增援 ' + id; base.formation_id = 'formation-' + id;
  scenario.reinforcements.push({phase: 2, unit: base, profile: {mobility: 'tracked', ammo_capacity: 100, fuel_capacity: 100}, anchor: {kind: 'offroad'}});
  writeEditorScenario(scenario);
}

function copyJson(value) { return JSON.parse(JSON.stringify(value)); }

function applyEditorTables() {
  let scenario;
  try { scenario = JSON.parse($('v2ScenarioJson').value); } catch (error) { showError(new V2Error('JSON 语法错误：' + error.message)); return; }
  scenario.title = $('v2EditTitle').value;
  scenario.profile.max_phases = Number($('v2EditMaxPhases').value);
  scenario.profile.score_to_win = Number($('v2EditScore').value);
  for (const input of $$('[data-edit-unit]')) {
    const unit = scenario.units.find(u => u.id === input.dataset.editUnit);
    if (unit) unit.ap = Number(input.value);
  }
  for (const input of $$('[data-edit-unit-name]')) {
    const unit = scenario.units.find(u => u.id === input.dataset.editUnitName);
    if (unit) unit.name = input.value;
  }
  for (const input of $$('[data-edit-unit-cell]')) {
    const unit = scenario.units.find(u => u.id === input.dataset.editUnitCell);
    if (unit) unit.cell_id = input.value;
  }
  for (const input of $$('[data-edit-unit-side]')) {
    const unit = scenario.units.find(u => u.id === input.dataset.editUnitSide);
    if (unit) unit.side = input.value;
  }
  for (const input of $$('[data-edit-objective-cell]')) {
    const objective = scenario.objectives.find(o => o.id === input.dataset.editObjectiveCell);
    if (objective) objective.cell_id = input.value;
  }
  for (const input of $$('[data-edit-reinforcement-name]')) {
    const r = scenario.reinforcements[Number(input.dataset.editReinforcementName)]; if (r) r.unit.name = input.value;
  }
  for (const input of $$('[data-edit-reinforcement-phase]')) {
    const r = scenario.reinforcements[Number(input.dataset.editReinforcementPhase)]; if (r) r.phase = Number(input.value);
  }
  for (const input of $$('[data-edit-reinforcement-cell]')) {
    const r = scenario.reinforcements[Number(input.dataset.editReinforcementCell)]; if (r) r.unit.cell_id = input.value;
  }
  for (const input of $$('[data-edit-reinforcement-side]')) {
    const r = scenario.reinforcements[Number(input.dataset.editReinforcementSide)]; if (r) r.unit.side = input.value;
  }
  for (const input of $$('[data-edit-node-id]')) {
    const n = scenario.tactical_nodes[Number(input.dataset.editNodeId)];
    if (n) n.id = input.value;
  }
  for (const input of $$('[data-edit-node-name]')) { const n=scenario.tactical_nodes[Number(input.dataset.editNodeName)]; if(n)n.name=input.value; }
  for (const input of $$('[data-edit-node-terrain]')) { const n=scenario.tactical_nodes[Number(input.dataset.editNodeTerrain)]; if(n)n.terrain=input.value; }
  for (const input of $$('[data-edit-node-control]')) { const n=scenario.tactical_nodes[Number(input.dataset.editNodeControl)]; if(n)n.control=input.value; }
  for (const input of $$('[data-edit-node-lon]')) { const n=scenario.tactical_nodes[Number(input.dataset.editNodeLon)]; if(n)n.lon=Number(input.value); }
  for (const input of $$('[data-edit-node-lat]')) { const n=scenario.tactical_nodes[Number(input.dataset.editNodeLat)]; if(n)n.lat=Number(input.value); }
  for (const input of $$('[data-edit-node-role]')) { const n=scenario.tactical_nodes[Number(input.dataset.editNodeRole)]; if(n)n.role=input.value; }
  for (const input of $$('[data-edit-road-id]')) { const r=scenario.tactical_roads[Number(input.dataset.editRoadId)]; if(r)r.id=input.value; }
  for (const input of $$('[data-edit-road-a]')) { const r=scenario.tactical_roads[Number(input.dataset.editRoadA)]; if(r)r.a=input.value; }
  for (const input of $$('[data-edit-road-b]')) { const r=scenario.tactical_roads[Number(input.dataset.editRoadB)]; if(r)r.b=input.value; }
  for (const input of $$('[data-edit-road-coefficient]')) { const r=scenario.tactical_roads[Number(input.dataset.editRoadCoefficient)]; if(r)r.coefficient=Number(input.value); }
  const events = S.settings?.event_library || [];
  for (const input of $$('[data-edit-event-title]')) { if(events[Number(input.dataset.editEventTitle)]) events[Number(input.dataset.editEventTitle)].title=input.value; }
  for (const input of $$('[data-edit-event-kind]')) { if(events[Number(input.dataset.editEventKind)]) events[Number(input.dataset.editEventKind)].kind=input.value; }
  for (const input of $$('[data-edit-event-severity]')) { if(events[Number(input.dataset.editEventSeverity)]) events[Number(input.dataset.editEventSeverity)].severity=Number(input.value); }
  for (const input of $$('[data-edit-event-chance]')) { if(events[Number(input.dataset.editEventChance)]) events[Number(input.dataset.editEventChance)].chance=Number(input.value); }
  for (const input of $$('[data-edit-event-cooldown]')) { if(events[Number(input.dataset.editEventCooldown)]) events[Number(input.dataset.editEventCooldown)].cooldown=Number(input.value); }
  for (const input of $$('[data-edit-event-scope]')) { if(events[Number(input.dataset.editEventScope)]) events[Number(input.dataset.editEventScope)].scope=input.value.split(',').map(v=>v.trim()).filter(Boolean); }
  S.settings.event_library = events;
  const depots = {blue: [], red: []};
  for (const input of $$('[data-edit-depot-cell]')) {
    const key = input.dataset.editDepotCell;
    const sideControl = document.querySelector(`[data-edit-depot-side="${key}"]`);
    const side = sideControl ? sideControl.value : key.split('-').slice(0, -1).join('-');
    if (!depots[side]) depots[side] = [];
    depots[side].push({cell_id: input.value, anchor: {kind: 'offroad'}});
  }
  scenario.depots = depots;
  for (const input of $$('[data-edit-objective]')) {
    const objective = scenario.objectives.find(o => o.id === input.dataset.editObjective);
    if (objective) objective.points = Number(input.value);
  }
  $('v2ScenarioJson').value = JSON.stringify(scenario, null, 2);
  const cellList = $('v2CellList');
  if (cellList && S.map?.cells) cellList.innerHTML = [...S.map.cells.keys()].map(id => `<option value="${attr(id)}"></option>`).join('');
  renderEditorSummary(scenario);
  toast('结构表已写回 JSON；请校验后安装');
}

async function validateEditor(install = false) {
  let scenario;
  try { scenario = JSON.parse($('v2ScenarioJson').value); }
  catch (error) { $('v2EditorResult').className = 'validation-box invalid'; $('v2EditorResult').textContent = 'JSON 语法错误：' + error.message; return; }
  loading('校验 M3 剧本包…');
  try {
    if (install) {
      applyEditorTables();
      scenario = JSON.parse($('v2ScenarioJson').value);
    }
    const result = await api('/api/v2/scenario/validate', {scenario});
    $('v2EditorResult').className = 'validation-box valid';
    $('v2EditorResult').textContent = `校验通过 · ${result.stats.units} 单位 / ${result.stats.objectives} 目标 / ${result.stats.map_id}`;
    if (install) {
      if (!await confirmV2('安装会替换当前 v0.2 战役，且不自动备份。确认继续？')) return;
      await api('/api/v2/events/library', {events:S.settings?.event_library || []});
      const current = await api('/api/v2/state');
      await api('/api/v2/scenario', {expected_revision:current.revision, payload:scenario});
      await loadState(); await loadSettings(); S.view = 'live'; renderAll(); toast('新剧本已安装');
    }
  } catch (error) {
    $('v2EditorResult').className = 'validation-box invalid';
    const details = error.payload?.error?.errors || [];
    $('v2EditorResult').innerHTML = `<strong>${esc(error.message)}</strong>` + (details.length ? '<ul>' + details.map(item => `<li><code>${esc(item.path)}</code> — ${esc(item.message)}</li>`).join('') + '</ul>' : '');
  } finally { doneLoading(); }
}
async function resetCampaign() {
  if (S.busy) return;
  if (!await confirmV2('重置会清空当前进度、交战、事件、增援和回放，并从已安装剧本重新开始。设置项会保留。确认继续？')) return;
  if (S.auto) stopAuto();
  S.busy = true; updateHeader(); loading('正在重置当前战役…');
  try {
    await api('/api/v2/reset', {expected_revision:S.state.revision});
    S.victoryHandled = false;
    S.selected.clear(); S.target = ''; S.arrows = []; clearActionContext();
    await loadState(); await loadSession(); await loadSettings();
    if (S.view === 'settings') openSettings();
    toast('战役已重置');
  } catch (error) { showError(error); }
  finally { S.busy = false; doneLoading(); updateHeader(); renderActions(); }
}
async function startAiDemo() {
  if (S.busy) return;
  if (!await confirmV2('切换到 AI 对战 + 全局观察，并从当前状态自动推进双方？')) return;
  const side = document.querySelector('#v2Side'), mode = document.querySelector('#v2Mode');
  side.value = 'blue'; mode.value = 'spectator';
  await applySession();
  if (S.session?.mode !== 'spectator') return;
  navigate('live');
  if (S.state?.observer_side !== 'global') await toggleGlobal();
  if (!S.auto) await toggleAuto();
}
function openSettings() {
  S.view = 'settings';
  const apiInfo = S.session?.api || {};
  const storage = S.session?.storage?.database || '—';
  $('v2Settings').innerHTML = `
    <section class="panel"><div class="section-head"><h2>会话与地图</h2><span class="mono dim">V0.2</span></div>
      <table class="v2-table"><tbody><tr><td>地图</td><td>${esc(S.state?.map_id)} / ${esc(S.state?.map_version)}</td></tr>
      <tr><td>观察方 / 模式</td><td>${esc(SIDES[S.session?.side || 'blue'])} / ${esc(MODES[S.session?.mode || 'manual'])}</td></tr>
      <tr><td>revision</td><td>R${S.state?.revision}</td></tr><tr><td>阶段</td><td>${esc(phaseName())}</td></tr>
      <tr><td>存档</td><td>${esc(storage)}</td></tr></tbody></table></section>
    <section class="panel"><div class="section-head"><h2>战役设置</h2><span class="mono dim">M3/M5/M6</span></div>
      <div class="form-row"><label class="field"><span class="field-label">难度</span><select id="v2SettingDifficulty"><option value="tutorial" ${S.settings?.settings?.difficulty === 'tutorial' ? 'selected' : ''}>教学</option><option value="standard" ${S.settings?.settings?.difficulty === 'standard' ? 'selected' : ''}>标准</option><option value="hard" ${S.settings?.settings?.difficulty === 'hard' ? 'selected' : ''}>困难</option></select></label>
      <label class="field"><span class="field-label">随机种子</span><input value="${attr(S.settings?.seed ?? '')}" readonly></label></div>
      <div class="form-row"><label class="check-label"><span>允许有限自主整补</span><input type="checkbox" id="v2SettingAutonomy" ${S.settings?.settings?.autonomy ? 'checked' : ''}></label><label class="field"><span class="field-label">自动事件概率 %</span><input id="v2SettingEventRate" type="number" min="0" max="100" value="${Math.round((S.settings?.settings?.event_rate ?? 0.5) * 100)}"></label><span class="micro dim">待应用混合裁决：${S.settings?.pending_adjudication ? `${esc(S.settings.pending_adjudication.side)} ${Math.round(S.settings.pending_adjudication.modifier * 100)}% · ${esc(S.settings.pending_adjudication.reason)}` : '无'}</span></div>
      <button type="button" class="btn btn-primary wide-btn" id="v2SettingsApply">应用战役设置</button>
      <p class="micro">种子是开局参数，运行中只读；难度影响 M4 损失（当前对象：${esc(SIDES[S.settings?.settings?.difficulty_side || 'blue'])}），自主权影响 M5 整补，自动事件概率用于 M6 阶段结束时的随机事件判定。</p></section>
    <section class="panel"><div class="section-head"><h2>规则 AI / 模型</h2><span class="mono dim">M5</span></div>
      <table class="v2-table"><tbody><tr><td>模型</td><td>${apiInfo.ready ? '已启用' : '未启用 / 规则 AI'}</td></tr><tr><td>地址</td><td>${esc(apiInfo.base_url || '—')}</td></tr><tr><td>模型 ID</td><td>${esc(apiInfo.model || '—')}</td></tr><tr><td>Key</td><td>${apiInfo.has_key ? '会话内存中' : '未配置'}</td></tr><tr><td>本局调用 / tokens</td><td>${S.session?.usage?.calls ?? 0} / ${((S.session?.usage?.input_tokens || 0) + (S.session?.usage?.output_tokens || 0)).toLocaleString()}</td></tr></tbody></table>
      <div class="button-grid"><button type="button" class="btn" id="v2SettingsAi">配置接口</button><button type="button" class="btn" id="v2SettingsEvents">事件导演</button><button type="button" class="btn" id="v2SettingsAiDemo">AI 对战演示</button></div></section>
    <section class="panel"><div class="section-head"><h2>数据</h2><span class="mono dim">M3/M6</span></div>
      <div class="button-grid"><button type="button" class="btn" id="v2SettingsExportScenario">导出剧本</button><button type="button" class="btn" id="v2SettingsExportSave">导出完整存档</button><a class="btn" href="/api/v2/package" download>导出便携包</a><button type="button" class="btn" id="v2SettingsFiles">导入</button><button type="button" class="btn btn-danger" id="v2SettingsReset">重置战役</button></div>
      <p class="micro">完整存档含双方私有状态；JSON 与便携 ZIP 导入都会校验，失败不会替换当前战役。便携包导入要求本机已安装同版本 M1 地图。</p></section>
    <section class="panel"><div class="section-head"><h2>实现边界</h2><span class="mono dim">READ ME</span></div>
      <p class="micro">M1 真实地理、M3 行动点/控制区、M4 多营交战、M5 规则指挥、M6 合成序章剧本包已接入本页。部署和数值仍是软件验收数据，不是历史 OOB。</p></section>`;
  renderAll();
}

/* ------------------------------------------------------------------ */
/* dialogs and events                                                  */
/* ------------------------------------------------------------------ */
function openAi() {
  pauseAutoForDialog();
  const info = S.session?.api || {};
  $('v2AiBase').value = info.base_url || 'https://api.deepseek.com/v1';
  $('v2AiModel').value = info.model || '';
  $('v2AiEnabled').checked = Boolean(info.enabled);
  $('v2AiLimit').value = info.call_limit || 120;
  $('v2AiKey').value = '';
  $('v2AiClear').checked = false;
  $('v2AiUsage').textContent = `Key 仅保存在本机服务会话内存；模型规划仍要经过 M3/M4 合法行动校验。`;
  $('v2AiDialog').showModal();
}
async function saveAi(test = false) {
  const data = {base_url:$('v2AiBase').value.trim(), model:$('v2AiModel').value.trim(), enabled:$('v2AiEnabled').checked, call_limit:Number($('v2AiLimit').value)};
  if ($('v2AiKey').value || $('v2AiClear').checked) data.api_key = $('v2AiClear').checked ? '' : $('v2AiKey').value;
  loading('保存模型设置…');
  try {
    await api('/api/config', data); await loadSession();
    if (test) await api('/api/test', {});
    closeDialog('v2AiDialog'); toast(test ? '连接测试成功' : '模型设置已保存');
    if (S.view === 'settings') openSettings();
  } catch (error) { showError(error); }
  finally { doneLoading(); }
}
function openFiles() { pauseAutoForDialog(); $('v2FilesDialog').showModal(); }
function openAdjudication() {
  pauseAutoForDialog();
  $('v2AdjudicateSide').value = S.session?.side || 'blue';
  $('v2AdjudicateModifier').value = 0;
  $('v2AdjudicateReason').value = '';
  $('v2AdjudicateCase').value = '';
  $('v2AdjudicateDialog').showModal();
}
async function submitAdjudication() {
  if (S.view !== 'live') { toast('回放/评估视图为只读', true); return; }
  const data = {side:$('v2AdjudicateSide').value, modifier:Number($('v2AdjudicateModifier').value) / 100,
    reason:$('v2AdjudicateReason').value, case:$('v2AdjudicateCase').value};
  try {
    await api('/api/v2/adjudicate', data);
    await loadSettings();
    closeDialog('v2AdjudicateDialog'); toast('裁决已记录；只应用于下一场战斗');
  } catch (error) { showError(error); }
}
function openEvents() {
  pauseAutoForDialog();
  const templates = S.settings?.event_library || [];
  $('v2EventTemplate').innerHTML = '<option value="">自定义</option>' + templates.map((e, i) => `<option value="${i}">${esc(e.title)} · ${esc(eventKindLabel(e.kind))}</option>`).join('');
  $('v2EventTemplate').value = '';
  $('v2EventKind').value = 'weather';
  $('v2EventTitle').value = '夏季雷暴锋面';
  $('v2EventDuration').value = 1;
  $('v2EventSeverity').value = 1200;
  $('v2EventVisibility').value = 'public';
  $('v2EventScope').value = '';
  $('v2EventProposalNote').textContent = '提议不会自动注入；确认后才会写入。';
  $('v2EventDialog').showModal();
}
async function proposeEvent() {
  try {
    const result = await api('/api/v2/event/propose', {});
    const proposal = result.proposal || {};
    $('v2EventKind').value = proposal.kind === 'bridge' ? 'bridge' : proposal.kind || 'weather';
    $('v2EventTitle').value = proposal.title || '';
    $('v2EventDuration').value = proposal.duration || 1;
    $('v2EventSeverity').value = proposal.severity || 1100;
    $('v2EventVisibility').value = proposal.visibility || 'public';
    $('v2EventScope').value = (proposal.scope || []).join(',');
    $('v2EventProposalNote').textContent = `规则 AI 提议（未注入）：${result.rationale || ''}`;
  } catch (error) { showError(error); }
}
function applyEventTemplate() {
  const index = Number($('v2EventTemplate').value);
  const template = Number.isInteger(index) && S.settings?.event_library?.[index];
  if (!template) return;
  const kind = String(template.kind || '');
  $('v2EventKind').value = /communications|comms/.test(kind) ? 'comms' : /bridge/.test(kind) ? 'bridge' : /road/.test(kind) ? 'road' : 'weather';
  $('v2EventTitle').value = template.title || '';
  $('v2EventDuration').value = template.duration || 1;
  $('v2EventSeverity').value = template.severity || 1100;
  $('v2EventVisibility').value = template.visibility || 'public';
  $('v2EventScope').value = (template.scope || []).join(',');
}
async function injectEvent() {
  if (!['live', 'settings'].includes(S.view)) { closeDialog('v2EventDialog'); toast('当前视图为只读', true); return; }
  const data = {kind:$('v2EventKind').value, title:$('v2EventTitle').value,
    duration:Number($('v2EventDuration').value), severity:Number($('v2EventSeverity').value),
    visibility:$('v2EventVisibility').value, side:S.session?.side || 'blue',
    scope:$('v2EventScope').value.split(',').map(v=>v.trim()).filter(Boolean)};
  try {
    const event = await api('/api/v2/event', data);
    closeDialog('v2EventDialog'); await loadState();
    toast(`事件已注入：${event.summary || data.title}（${eventKindLabel(event.kind || data.kind)}）；将在当前阶段生效`);
  } catch (error) { showError(error); }
}
function download(path, filename) { const a = document.createElement('a'); a.href = path; a.download = filename || ''; document.body.appendChild(a); a.click(); a.remove(); }
function showImportError(error) {
  const detail = error?.payload?.error?.errors || [];
  $('v2ImportErrorLead').textContent = `当前战役未被替换；失败原因：${error?.message || '未知导入错误'}`;
  $('v2ImportErrorDetail').innerHTML = detail.length ? '<table class="v2-table"><thead><tr><th>路径</th><th>原因</th></tr></thead><tbody>' + detail.map(item => `<tr><td><code>${esc(item.path)}</code></td><td>${esc(item.message)}</td></tr>`).join('') + '</tbody></table>' : `<p>${esc(error?.message || '未知错误')}</p>`;
  $('v2ImportErrorDialog').showModal();
}

function arrayBufferToBase64(buffer) {
  let binary = '';
  const bytes = new Uint8Array(buffer);
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  return btoa(binary);
}

async function importPayload(file) {
  if (!file) return;
  if (!['live', 'settings'].includes(S.view)) { toast('当前视图为只读，不能导入', true); return; }
  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  const isZip = /\.zip$/i.test(file.name) || (bytes[0] === 0x50 && bytes[1] === 0x4b);
  try {
    if (isZip) {
      if (!await confirmV2('导入便携资源包会校验地图清单/路径/校验值并替换当前剧本。继续？')) return;
      const current = await api('/api/v2/state');
      await api('/api/v2/package/import', {expected_revision:current.revision, package_base64:arrayBufferToBase64(buffer)});
    } else {
      let payload;
      try { payload = JSON.parse(new TextDecoder().decode(bytes)); }
      catch (error) {
        throw new V2Error('JSON 语法错误：' + error.message, 'JSON_SYNTAX', 0,
          {error:{code:'JSON_SYNTAX', message:'导入文件不是合法 JSON', errors:[{path:'$', message:error.message}]}});
      }
      if (payload.format === 'fulda-m3-scenario') {
        if (!await confirmV2('导入 M3 剧本会替换当前战役。继续？')) return;
        const current = await api('/api/v2/state');
        await api('/api/v2/scenario', {expected_revision:current.revision, payload});
      } else if (payload.format === 'fulda-m3-save') {
        if (!await confirmV2('导入 M3 存档会替换当前战役。继续？')) return;
        const current = await api('/api/v2/state');
        await api('/api/v2/save', {expected_revision:current.revision, payload});
      } else throw new V2Error('只接受 fulda-m3-scenario、fulda-m3-save 或便携 ZIP', 'VERSION_MISMATCH', 0,
        {error:{code:'VERSION_MISMATCH', message:'文件格式不受支持', errors:[{path:'$.format', message:'需要 fulda-m3-scenario / fulda-m3-save / .zip 便携包'}]}});
    }
    closeDialog('v2FilesDialog'); await loadState(); await loadSettings(); S.view = 'live'; renderAll(); toast('导入成功');
  } catch (error) {
    if (error instanceof V2Error) showImportError(error);
    else showImportError(new V2Error(String(error), 'IMPORT_FAILED', 0, {error:{code:'IMPORT_FAILED', message:String(error), errors:[{path:'$', message:String(error)}]}}));
  }
}

/* ------------------------------------------------------------------ */
/* bindings                                                            */
/* ------------------------------------------------------------------ */
function navigate(view, {fromHash = false} = {}) {
  if (!['live', 'replay', 'assessment', 'editor', 'settings'].includes(view)) return;
  if (!fromHash && location.hash !== '#' + view) history.pushState({view}, '', '#' + view);
  const previous = S.view;
  if (view !== 'live') { stopAuto(); clearPreviewState(); S.battleFocus = ''; }
  const restoreOnError = error => { S.view = previous; renderAll(); showError(error); };
  if (view === 'live') {
    if (!S.state) return;
    if (S.view === 'replay') { S.replayMap?.skipEvents(); }
    S.view = 'live'; renderAll(); S.map?.resize();
  } else if (view === 'replay') openReplay().catch(restoreOnError);
  else if (view === 'assessment') openAssessment().catch(restoreOnError);
  else if (view === 'editor') openEditor().catch(restoreOnError);
  else if (view === 'settings') openSettings();
}
function bind() {
  document.addEventListener('click', event => {
    const nav = event.target.closest('[data-v2-nav]');
    if (nav) { event.preventDefault(); navigate(nav.dataset.v2Nav); return; }
    if (event.target.closest('[data-v2-close]')) { closeDialog(event.target.closest('dialog').id); return; }
    if (event.target.closest('[data-v2-phase-close]')) { S.phaseSummary = null; renderPhaseSummary(); return; }
    if (event.target.closest('[data-v2-unit-filter]')) { S.unitFilter = S.unitFilter === 'abnormal' ? 'all' : 'abnormal'; renderUnits(); return; }
    const unit = event.target.closest('[data-v2-unit]');
    if (unit) {
      const id = unit.dataset.v2Unit;
      if (S.selected.has(id) && event.shiftKey) S.selected.delete(id);
      else if (event.shiftKey) S.selected.add(id);
      else S.selected = new Set([id]);
      clearPreviewState();
      renderUnits(); renderInspector(); renderActions(); S.map?.setSelection([...S.selected]);
      return;
    }
    const action = event.target.closest('[data-v2-action]');
    if (action) {
      S.action = action.dataset.v2Action; clearPreviewState();
      renderActions(); return;
    }
    const mapBattle = event.target.closest('[data-v2-battle-map]');
    if (mapBattle) { const id = mapBattle.dataset.v2BattleMap; closeDialog('v2BattleDialog'); S.battleFocus = id; S.map?.focusCell?.(S.battles.find(b => b.id === id)?.cell_id); updateMapOverlays(); pushCaption('交战聚焦', '地图已保留参战单位高亮与攻击/退却箭头。', {tone:'battle', priority:5, duration:5000}); return; }
    const aiBattle = event.target.closest('[data-v2-battle-ai]');
    if (aiBattle) { autoBattle(aiBattle.dataset.v2BattleAi); return; }
    const battle = event.target.closest('[data-v2-battle-select]');
    if (battle) {
      if (S.auto) pauseAutoForDialog();
      const id = battle.dataset.v2BattleSelect;
      const view = S.battles.find(b => b.id === id);
      if (view?.status === 'resolved') { S.support.clear(); S.artillery.clear(); S.eligible = null; openBattleReport(id); return; }
      S.battleId = id;
      if (view) S.selected = new Set(view.own_forces);
      S.action = 'submit_force';
      clearPreviewState(); S.support.clear(); S.artillery.clear(); S.eligible = null;
      renderAll(); S.map?.setSelection([...S.selected]);
      if (view) api('/api/v2/battle/' + S.battleId + '/eligible').then(data => { S.eligible = data.eligible; renderBattles(); }).catch(error => toast(error.message, true));
      return;
    }
    if (event.target.closest('[data-v2-objective]')) { S.target = event.target.closest('[data-v2-objective]').dataset.v2Objective; clearPreviewState(); renderInspector(); toast('目标格已设为行动目标'); return; }
    if (event.target.closest('#v2ApplySession')) { applySession(); return; }
    if (event.target.closest('#v2SaveIntent')) { saveIntent(); return; }
    if (event.target.closest('#v2AutoBtn') || event.target.closest('#v2AutoPause')) { toggleAuto(); return; }
    if (event.target.closest('#v2AdjudicateBtn')) { openAdjudication(); return; }
    if (event.target.closest('#v2GlobalBtn')) { toggleGlobal(); return; }
    if (event.target.closest('#v2ImportRetry')) { closeDialog('v2ImportErrorDialog'); $('v2ImportFile').click(); return; }
    if (event.target.closest('[data-ai-preset]')) { const preset = event.target.closest('[data-ai-preset]').dataset.aiPreset; const map = {deepseek:['https://api.deepseek.com/v1','deepseek-chat'],openai:['https://api.openai.com/v1','gpt-4o-mini'],openrouter:['https://openrouter.ai/api/v1',''],ollama:['http://127.0.0.1:11434/v1','']}; $('v2AiBase').value = map[preset][0]; if (map[preset][1]) $('v2AiModel').value = map[preset][1]; return; }
    if (event.target.closest('#v2SettingsApply')) { saveSettings(); return; }
    if (event.target.closest('#v2SettingsReset')) { resetCampaign(); return; }
    if (event.target.closest('#v2SettingsAiDemo')) { startAiDemo(); return; }
    if (event.target.closest('#v2PreviewBtn')) { previewAction(); return; }
    if (event.target.closest('#v2SubmitBtn')) { submitAction(); return; }
    if (event.target.closest('#v2EndSideBtn')) { endSide(); return; }
    if (event.target.closest('#v2AiTurnBtn')) { aiTurn(); return; }
    if (event.target.closest('#v2AdviceBtn')) { advisor(); return; }
    if (event.target.closest('#v2AdoptAdvice')) { submitAdvice(); return; }
    if (event.target.closest('#v2ResetCamera')) { S.map?.resetCamera({oblique:false}); return; }
    if (event.target.closest('#v2ObliqueCamera')) { S.map?.resetCamera({oblique:true}); return; }
    if (event.target.closest('#v2ToggleControl')) { S.map?.setLayerVisibility('control', !(S.map?.visibility?.control ?? true)); return; }
    if (event.target.closest('#v2AiBtn') || event.target.closest('#v2SettingsAi')) { openAi(); return; }
    if (event.target.closest('#v2FilesBtn') || event.target.closest('#v2SettingsFiles')) { openFiles(); return; }
    if (event.target.closest('#v2EventBtn') || event.target.closest('#v2SettingsEvents')) { openEvents(); return; }
    if (event.target.closest('#v2EventPropose')) { proposeEvent(); return; }
    if (event.target.closest('#v2HelpBtn')) { pauseAutoForDialog(); $('v2HelpDialog').showModal(); return; }
    if (event.target.closest('#v2ExportScenario') || event.target.closest('#v2SettingsExportScenario')) { exportScenario(); return; }
    if (event.target.closest('#v2ExportSave') || event.target.closest('#v2SettingsExportSave')) { download('/api/v2/save?full=1', 'fulda-save-v2.json'); return; }
    if (event.target.closest('#v2OpenEditor')) { closeDialog('v2FilesDialog'); navigate('editor'); return; }
    if (event.target.closest('#v2EditorReload')) { openEditor().catch(showError); return; }
    if (event.target.closest('#v2EditorAddUnit')) { addEditorUnit(); return; }
    if (event.target.closest('#v2EditorAddObjective')) { addEditorObjective(); return; }
    if (event.target.closest('#v2EditorAddDepot')) { addEditorDepot(); return; }
    if (event.target.closest('#v2EditorAddReinforcement')) { addEditorReinforcement(); return; }
    if (event.target.closest('#v2EditorAddNode')) { addEditorNode(); return; }
    if (event.target.closest('#v2EditorAddRoad')) { addEditorRoad(); return; }
    if (event.target.closest('[data-v2-delete-node]')) { const i=Number(event.target.closest('[data-v2-delete-node]').dataset.v2DeleteNode); const scenario=editorScenario(); if(scenario){scenario.tactical_nodes.splice(i,1);writeEditorScenario(scenario);} return; }
    if (event.target.closest('[data-v2-delete-road]')) { const i=Number(event.target.closest('[data-v2-delete-road]').dataset.v2DeleteRoad); const scenario=editorScenario(); if(scenario){scenario.tactical_roads.splice(i,1);writeEditorScenario(scenario);} return; }
    if (event.target.closest('#v2EditorAddEvent')) { addEditorEvent(); return; }
    if (event.target.closest('#v2EditorSaveEvents')) { saveEditorEvents(); return; }
    if (event.target.closest('[data-v2-delete-event]')) { const i=Number(event.target.closest('[data-v2-delete-event]').dataset.v2DeleteEvent); S.settings.event_library.splice(i,1); renderEditorSummary(editorScenario()); return; }
    if (event.target.closest('[data-v2-delete-reinforcement]')) { const i=Number(event.target.closest('[data-v2-delete-reinforcement]').dataset.v2DeleteReinforcement); const scenario=editorScenario(); if(scenario){scenario.reinforcements.splice(i,1); writeEditorScenario(scenario);} return; }
    if (event.target.closest('[data-v2-delete-depot]')) { const key=event.target.closest('[data-v2-delete-depot]').dataset.v2DeleteDepot; const scenario=editorScenario(); if(scenario){const parts=key.split('-');const side=parts.slice(0,-1).join('-');const idx=Number(parts[parts.length-1]);scenario.depots[side].splice(idx,1);writeEditorScenario(scenario);} return; }
    if (event.target.closest('[data-v2-delete-unit]')) { const scenario=editorScenario(); if(scenario){const id=event.target.closest('[data-v2-delete-unit]').dataset.v2DeleteUnit; scenario.units=scenario.units.filter(u=>u.id!==id); delete scenario.positions[id]; delete scenario.unit_profiles[id]; writeEditorScenario(scenario);} return; }
    if (event.target.closest('[data-v2-delete-objective]')) { const scenario=editorScenario(); if(scenario){const id=event.target.closest('[data-v2-delete-objective]').dataset.v2DeleteObjective; scenario.objectives=scenario.objectives.filter(o=>o.id!==id); writeEditorScenario(scenario);} return; }
    if (event.target.closest('#v2EditorApplyTable')) { applyEditorTables(); return; }
    if (event.target.closest('#v2EditorValidate')) { validateEditor(false); return; }
    if (event.target.closest('#v2EditorInstall')) { validateEditor(true); return; }
    if (event.target.closest('#v2ReplayPrev')) { setReplayFrame(S.replayFrame - 1).catch(showError); return; }
    if (event.target.closest('#v2ReplayNext')) { setReplayFrame(S.replayFrame + 1).catch(showError); return; }
    if (event.target.closest('#v2ReplayLive')) { navigate('live'); return; }
    if (event.target.closest('#v2AiTest')) { saveAi(true); return; }
  });
  document.addEventListener('change', event => {
    if (event.target.id === 'v2ReplaySlider') { setReplayFrame(Number(event.target.value)).catch(showError); }
    if (event.target.id === 'v2ImportFile') { importPayload(event.target.files[0]); event.target.value = ''; }
    if (event.target.dataset.v2Support) { if (event.target.checked) S.support.add(event.target.dataset.v2Support); else S.support.delete(event.target.dataset.v2Support); clearPreviewState(); }
    if (event.target.dataset.v2Artillery) { if (event.target.checked) S.artillery.add(event.target.dataset.v2Artillery); else S.artillery.delete(event.target.dataset.v2Artillery); clearPreviewState(); }
    if (event.target.dataset.v2Force) { const id = event.target.dataset.v2Force; if (event.target.checked) S.selected.add(id); else S.selected.delete(id); clearPreviewState(); renderUnits(); }
  });
  $('v2AiForm').addEventListener('submit', event => { event.preventDefault(); saveAi(false); });
  $('v2EventForm').addEventListener('submit', event => { event.preventDefault(); injectEvent(); });
  $('v2AdjudicateForm').addEventListener('submit', event => { event.preventDefault(); submitAdjudication(); });
  $('v2EventTemplate').addEventListener('change', applyEventTemplate);
  for (const dialog of $$('dialog')) dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
  window.addEventListener('hashchange', () => {
    const view = location.hash.replace('#','');
    if (view && view !== S.view) navigate(view, {fromHash:true});
  });
  window.addEventListener('popstate', () => {
    const view = location.hash.replace('#','');
    if (view && view !== S.view) navigate(view, {fromHash:true});
  });
}

window.__FULDA_V2__ = {S, api};
boot();
