/* FULDA COMMAND — tactical CRT vector map renderer.
   Pure SVG, no external tiles. Rendering only; all rules stay in Python. */

const BASE = {w: 1000, h: 820};
const TERRAIN_NAMES = {town:'TOWN', urban:'URBAN', hills:'HILLS', forest:'FOREST', plain:'PLAIN'};
const SIDE_COLORS = {blue:'#5EB5DD', red:'#FF8D4B', neutral:'#859490'};
const KIND_NAMES = {armor:'装甲', mech:'机械化', infantry:'步兵', recon:'侦察'};

const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const r1 = value => Math.round(value * 10) / 10;

function polar(cx, cy, r, angle) {
  return [cx + Math.cos(angle) * r, cy + Math.sin(angle) * r];
}

function blobPath(cx, cy, rx, ry, seed) {
  const points = [];
  const n = 10;
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    const wobble = 1 + Math.sin(seed + i * 2.399) * 0.16 + Math.cos(seed * 1.7 + i * 1.13) * 0.08;
    points.push(polar(cx, cy, 1, a).map((v, idx) => idx === 0 ? cx + Math.cos(a) * rx * wobble : cy + Math.sin(a) * ry * wobble));
  }
  let d = `M ${r1(points[0][0])} ${r1(points[0][1])}`;
  for (let i = 1; i <= n; i++) {
    const p = points[i % n];
    const prev = points[i - 1];
    const mx = (prev[0] + p[0]) / 2;
    const my = (prev[1] + p[1]) / 2;
    d += ` Q ${r1(prev[0])} ${r1(prev[1])} ${r1(mx)} ${r1(my)}`;
  }
  return d + ' Z';
}

export class TacticalMap {
  constructor(svg, options = {}) {
    this.svg = svg;
    this.well = svg.closest('.map-well') || svg.parentElement;
    this.options = options;
    this.state = null;
    this.opts = {showSupply:false, showSensors:false, selected:new Set(), target:'', replay:false};
    this.viewBox = [0, 0, BASE.w, BASE.h];
    this.baseViewBox = [0, 0, BASE.w, BASE.h];
    this.proj = null;
    this._drag = null;
    this._moved = false;
    this._bind();
  }

  _bind() {
    this.svg.addEventListener('click', ev => {
      if (this._moved) return;
      const hit = ev.target.closest('[data-unit],[data-contact],[data-node]');
      if (!hit) return;
      if (hit.hasAttribute('data-unit')) this.options.onUnit?.(hit.getAttribute('data-unit'), ev);
      else if (hit.hasAttribute('data-contact')) this.options.onContact?.(hit.getAttribute('data-contact'), ev);
      else this.options.onNode?.(hit.getAttribute('data-node'), ev);
    });
    this.svg.addEventListener('keydown', ev => {
      if (ev.key !== 'Enter' && ev.key !== ' ') return;
      const hit = ev.target.closest?.('[data-unit],[data-contact],[data-node]');
      if (!hit) return;
      ev.preventDefault();
      if (hit.hasAttribute('data-unit')) this.options.onUnit?.(hit.getAttribute('data-unit'), ev);
      else if (hit.hasAttribute('data-contact')) this.options.onContact?.(hit.getAttribute('data-contact'), ev);
      else this.options.onNode?.(hit.getAttribute('data-node'), ev);
    });
    this.well.addEventListener('pointerdown', ev => {
      if (ev.button !== 0 || ev.target.closest('.map-tools')) return;
      this._drag = {x:ev.clientX, y:ev.clientY, box:[...this.viewBox], id:ev.pointerId};
      this._moved = false;
      this.well.classList.add('dragging');
      this.well.setPointerCapture?.(ev.pointerId);
    });
    this.well.addEventListener('pointermove', ev => {
      if (this.proj) {
        const local = this._localPoint(ev);
        if (local) this.options.onCoord?.(this._inverse(local.x, local.y));
      }
      if (!this._drag) return;
      const dx = ev.clientX - this._drag.x;
      const dy = ev.clientY - this._drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 4) this._moved = true;
      const rect = this.svg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const bw = this._drag.box[2], bh = this._drag.box[3];
      let x = this._drag.box[0] - dx / rect.width * bw;
      let y = this._drag.box[1] - dy / rect.height * bh;
      x = Math.max(-40, Math.min(BASE.w - bw + 40, x));
      y = Math.max(-40, Math.min(BASE.h - bh + 40, y));
      this.viewBox = [x, y, bw, bh];
      this._applyViewBox();
    });
    const stop = ev => {
      if (!this._drag) return;
      this._drag = null;
      this.well.classList.remove('dragging');
      try { this.well.releasePointerCapture?.(ev.pointerId); } catch {}
    };
    this.well.addEventListener('pointerup', stop);
    this.well.addEventListener('pointercancel', stop);
    this.well.addEventListener('wheel', ev => {
      ev.preventDefault();
      this.zoom(ev.deltaY < 0 ? 0.88 : 1.12, this._localPoint(ev));
    }, {passive:false});
    this.well.addEventListener('dblclick', ev => {
      if (!ev.target.closest('.map-tools')) this.reset();
    });
  }

  _localPoint(ev) {
    const rect = this.svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return {x:(ev.clientX - rect.left) / rect.width * BASE.w, y:(ev.clientY - rect.top) / rect.height * BASE.h};
  }

  _applyViewBox() {
    this.svg.setAttribute('viewBox', this.viewBox.map(v => r1(v)).join(' '));
  }

  setProjection(bounds, state) {
    const pad = 62;
    const west = Number(bounds[0]), south = Number(bounds[1]), east = Number(bounds[2]), north = Number(bounds[3]);
    const lat0 = (south + north) / 2;
    const cos = Math.max(0.2, Math.cos(lat0 * Math.PI / 180));
    const kmW = Math.max(1, (east - west) * 111.32 * cos);
    const kmH = Math.max(1, (north - south) * 111.32);
    const scale = Math.min((BASE.w - pad * 2) / kmW, (BASE.h - pad * 2) / kmH);
    const ox = (BASE.w - kmW * scale) / 2;
    const oy = (BASE.h - kmH * scale) / 2;
    this.proj = {west, south, east, north, lat0, cos, kmW, kmH, scale, ox, oy};
    return this.proj;
  }

  px(lon, lat) {
    const p = this.proj;
    if (!p) return [BASE.w / 2, BASE.h / 2];
    return [p.ox + (lon - p.west) * 111.32 * p.cos * p.scale, p.oy + (p.north - lat) * 111.32 * p.scale];
  }

  _inverse(x, y) {
    const p = this.proj;
    if (!p) return {lon:0, lat:0};
    return {lon:p.west + (x - p.ox) / (111.32 * p.cos * p.scale), lat:p.north - (y - p.oy) / (111.32 * p.scale)};
  }

  setOptions(next = {}) {
    this.opts = {...this.opts, ...next};
    if (this.state) this.render(this.state, this.opts);
  }

  render(state, opts = {}) {
    this.state = state;
    this.opts = {...this.opts, ...opts};
    if (opts.resetView) this.reset(false);
    const scenario = state.scenario || {};
    const bounds = scenario.bounds || [0, 0, 1, 1];
    if (this.lastScenarioTitle !== undefined && this.lastScenarioTitle !== scenario.title) this.reset(false);
    this.lastScenarioTitle = scenario.title;
    this.setProjection(bounds, state);
    const selected = this.opts.selected || new Set();
    const target = this.opts.target || '';
    this.compact = (this.well?.clientWidth || 1000) < 560;
    const nodes = scenario.nodes || [];
    const roads = scenario.roads || [];
    const control = state.control || {};
    const objectives = new Map((scenario.objectives || []).map(o => [o.node, o]));
    const depots = state.depots || [];
    const units = (state.units || []).filter(u => Number(u.strength) > 0);
    const contacts = (state.contacts || []).filter(c => c && c.lon !== undefined);
    const detectionKm = Number(scenario.rules?.detection_km || 16);
    const nodeById = new Map(nodes.map(n => [n.id, n]));

    let out = [];
    out.push(this._defs());

    // Base well and survey grid.
    out.push(`<rect x="-200" y="-200" width="1400" height="1100" fill="#0A0F10"/>`);
    out.push(`<rect x="0" y="0" width="1000" height="820" fill="url(#map-grid)"/>`);
    out.push(`<rect x="0" y="0" width="1000" height="820" fill="url(#map-microgrid)" opacity=".65"/>`);
    out.push(this._frame());

    // Terrain contours, only decorative but tied to real node positions.
    const terrainNodes = nodes.filter(n => ['forest','hills','urban','town'].includes(n.terrain));
    terrainNodes.forEach((n, i) => {
      const [x, y] = this.px(n.lon, n.lat);
      const base = n.terrain === 'urban' ? 28 : n.terrain === 'town' ? 24 : 44;
      const rx = base * (n.terrain === 'forest' ? 1.25 : 1);
      const ry = base * 0.68;
      const count = n.terrain === 'forest' ? 3 : 2;
      for (let k = 0; k < count; k++) {
        const opacity = k === 0 ? 0.34 : 0.18;
        out.push(`<path d="${blobPath(x, y, rx + k * 17, ry + k * 11, i * 2.7 + k)}" fill="none" stroke="#1B495E" stroke-width=".85" opacity="${opacity}"/>`);
      }
      if (n.terrain === 'forest') out.push(`<path d="${blobPath(x, y, rx * .8, ry * .8, i * 3.1)}" fill="url(#forest-dots)" opacity=".4"/>`);
      if (n.terrain === 'urban') out.push(`<path d="${blobPath(x, y, rx * .55, ry * .55, i * 1.9)}" fill="url(#urban-hatch)" opacity=".45"/>`);
    });

    // Geographic sector captions for the built-in Fulda theatre only. Custom
    // scenarios get the generic tactical frame without borrowed place labels.
    if (/富尔达|fulda/i.test(scenario.title || '')) {
      out.push(`<text x="92" y="580" fill="#5F7D7A" font-family="Source Code Pro, monospace" font-size="13" letter-spacing="7" opacity=".65">VOGELSBERG</text>`);
      out.push(`<text x="730" y="650" fill="#6A6654" font-family="Source Code Pro, monospace" font-size="15" letter-spacing="8" opacity=".55" transform="rotate(-18 730 650)">RHÖN</text>`);
      out.push(`<text x="78" y="46" fill="#5F7D7A" font-family="Source Code Pro, monospace" font-size="8" letter-spacing="2">BUNDESREPUBLIK DEUTSCHLAND</text>`);
      out.push(`<text x="790" y="46" fill="#8A6A52" font-family="Source Code Pro, monospace" font-size="8" letter-spacing="2">DEUTSCHE DEMOKRATISCHE REPUBLIK</text>`);
      out.push(`<text x="362" y="380" fill="#6C8E88" font-family="Source Code Pro, monospace" font-size="8" letter-spacing="3" opacity=".55" transform="rotate(-90 362 380)">FULDA CORRIDOR / A7</text>`);
    }

    // FEBA from known control transitions.
    const feba = this._feba(nodes, roads, control);
    if (feba.length > 1) {
      out.push(`<polyline points="${feba.map(p => `${r1(p.x)},${r1(p.y)}`).join(' ')}" fill="none" stroke="#FF8D4B" stroke-width="1.35" stroke-dasharray="6 4" opacity=".82"/>`);
      feba.forEach(p => {
        out.push(`<line x1="${r1(p.x - p.nx * 4)}" y1="${r1(p.y - p.ny * 4)}" x2="${r1(p.x + p.nx * 4)}" y2="${r1(p.y + p.ny * 4)}" stroke="#FF8D4B" stroke-width="1.2" opacity=".7"/>`);
      });
      const top = [...feba].sort((a, b) => a.y - b.y)[0];
      out.push(`<text x="${r1(top.x + 8)}" y="${r1(top.y - 6)}" fill="#FF8D4B" font-family="Source Code Pro, monospace" font-size="8" letter-spacing=".5">FEBA // 1989</text>`);
    }

    // Roads.
    roads.forEach((road, i) => {
      const a = nodeById.get(road.a), b = nodeById.get(road.b);
      if (!a || !b) return;
      const [x1, y1] = this.px(a.lon, a.lat);
      const [x2, y2] = this.px(b.lon, b.lat);
      const q = Number(road.quality || 1);
      const dash = q < 0.72 ? ' stroke-dasharray="4 3"' : '';
      out.push(`<line x1="${r1(x1)}" y1="${r1(y1)}" x2="${r1(x2)}" y2="${r1(y2)}" stroke="#2E6B82" stroke-width="${r1(3.4 + q * 1.8)}" opacity=".32"${dash}/>`);
      out.push(`<line x1="${r1(x1)}" y1="${r1(y1)}" x2="${r1(x2)}" y2="${r1(y2)}" stroke="#5EB5DD" stroke-width="${r1(1 + q * 1.1)}" opacity="${q < .72 ? .4 : .58}"${dash}><title>${esc(a.name)} – ${esc(b.name)} · 道路系数 ${q.toFixed(2)}</title></line>`);
    });

    // Supply overlay: depots and their known supported sectors.
    if (this.opts.showSupply) {
      depots.forEach((d, i) => {
        const n = nodeById.get(d.node);
        if (!n) return;
        const [x, y] = this.px(n.lon, n.lat);
        const color = SIDE_COLORS[d.side] || SIDE_COLORS.neutral;
        const targets = nodes.filter(nn => nn.id !== n.id && control[nn.id] === d.side)
          .map(nn => ({nn, dist:Math.hypot(nn.lon - n.lon, nn.lat - n.lat)}))
          .sort((a, b) => a.dist - b.dist).slice(0, 2);
        targets.forEach(t => {
          const [tx, ty] = this.px(t.nn.lon, t.nn.lat);
          out.push(`<line x1="${r1(x)}" y1="${r1(y)}" x2="${r1(tx)}" y2="${r1(ty)}" stroke="${color}" stroke-width=".8" stroke-dasharray="2 4" opacity=".45"/>`);
        });
        out.push(`<g opacity=".95"><rect x="${r1(x - 7)}" y="${r1(y - 7)}" width="14" height="14" fill="#0A0F10" stroke="${color}" stroke-width="1.2" transform="rotate(45 ${r1(x)} ${r1(y)})"/><text x="${r1(x + 11)}" y="${r1(y + 3)}" fill="${color}" font-family="Source Code Pro, monospace" font-size="7.5">${esc(d.side === 'blue' ? 'NATO DEPOT' : 'PACT DEPOT')} · ${esc(d.node)}</text></g>`);
      });
    }

    // Sensor rings.
    if (this.opts.showSensors) {
      const sensorUnits = selected.size ? units.filter(u => selected.has(u.id)) : units.filter(u => u.kind === 'recon');
      sensorUnits.forEach(u => {
        const [x, y] = this.px(u.lon, u.lat);
        const radius = detectionKm * 0.9 * this.proj.scale;
        out.push(`<circle cx="${r1(x)}" cy="${r1(y)}" r="${r1(radius)}" fill="${SIDE_COLORS[u.side]}" fill-opacity=".035" stroke="${SIDE_COLORS[u.side]}" stroke-width="1" stroke-dasharray="4 5" opacity=".7"/>`);
        out.push(`<text x="${r1(x + radius * .72)}" y="${r1(y - radius * .72)}" fill="${SIDE_COLORS[u.side]}" font-family="Source Code Pro, monospace" font-size="7" opacity=".7">SENSOR ${detectionKm}KM</text>`);
      });
    }

    // Objective and selected-node range rings.
    const focus = selected.size ? units.find(u => selected.has(u.id)) : null;
    const focusNode = target ? nodeById.get(target) : null;
    const focusPoint = focus ? this.px(focus.lon, focus.lat) : focusNode ? this.px(focusNode.lon, focusNode.lat) : [500, 410];
    out.push(`<g opacity=".55"><circle cx="${r1(focusPoint[0])}" cy="${r1(focusPoint[1])}" r="${r1(10 * this.proj.scale * .9)}" fill="none" stroke="#263330" stroke-width="1" stroke-dasharray="4 4"/><circle cx="${r1(focusPoint[0])}" cy="${r1(focusPoint[1])}" r="${r1(20 * this.proj.scale * .9)}" fill="none" stroke="#263330" stroke-width="1" stroke-dasharray="2 6"/><text x="${r1(focusPoint[0] + 10 * this.proj.scale * .9 + 4)}" y="${r1(focusPoint[1])}" fill="#5D706C" font-family="Source Code Pro, monospace" font-size="7">10KM</text><text x="${r1(focusPoint[0] + 20 * this.proj.scale * .9 + 4)}" y="${r1(focusPoint[1])}" fill="#5D706C" font-family="Source Code Pro, monospace" font-size="7">20KM</text></g>`);

    // Objective diamonds and nodes with collision-aware labels.
    const labelBoxes = [];
    const orderedNodes = [...nodes].sort((a, b) => {
      const ao = objectives.has(a.id) ? 0 : 1, bo = objectives.has(b.id) ? 0 : 1;
      return ao - bo || a.lat - b.lat;
    });
    orderedNodes.forEach((n, idx) => {
      const [x, y] = this.px(n.lon, n.lat);
      const side = control[n.id] || n.control || 'neutral';
      const color = SIDE_COLORS[side] || SIDE_COLORS.neutral;
      const objective = objectives.get(n.id);
      const isTarget = n.id === target;
      const r = (n.terrain === 'urban' ? 9 : n.terrain === 'town' ? 8 : n.terrain === 'hills' ? 7 : 6) + (this.compact ? 2 : 0);
      const label = this._nodeLabel(n, objective, side, x, y, idx, labelBoxes, isTarget);
      out.push(`<g class="map-node" data-node="${esc(n.id)}" tabindex="0" role="button" aria-label="${esc(n.name)}，${TERRAIN_NAMES[n.terrain] || n.terrain}，${side === 'blue' ? '北约控制' : side === 'red' ? '华约控制' : '控制未知'}${objective ? '，关键目标 +' + objective.points : ''}">`);
      out.push(`<title>${esc(n.name)} · ${TERRAIN_NAMES[n.terrain] || n.terrain} · ${side === 'blue' ? 'NATO' : side === 'red' ? 'PACT' : 'UNKNOWN'}${objective ? ' · OBJ +' + objective.points : ''}</title>`);
      if (isTarget) {
        out.push(`<circle cx="${r1(x)}" cy="${r1(y)}" r="20" fill="none" stroke="#C0E8FF" stroke-width="1" stroke-dasharray="3 2"/><circle cx="${r1(x)}" cy="${r1(y)}" r="16" fill="none" stroke="#C0E8FF" stroke-width=".6" opacity=".45"/>`);
        out.push(`<path d="M ${r1(x - 14)} ${r1(y)} H ${r1(x - 9)} M ${r1(x + 9)} ${r1(y)} H ${r1(x + 14)} M ${r1(x)} ${r1(y - 14)} V ${r1(y - 9)} M ${r1(x)} ${r1(y + 9)} V ${r1(y + 14)}" stroke="#C0E8FF" stroke-width="1"/>`);
      }
      if (objective) out.push(`<path d="M ${r1(x)} ${r1(y - 13)} L ${r1(x + 13)} ${r1(y)} L ${r1(x)} ${r1(y + 13)} L ${r1(x - 13)} ${r1(y)} Z" fill="none" stroke="${color}" stroke-width="1" opacity=".85"/>`);
      out.push(`<circle cx="${r1(x)}" cy="${r1(y)}" r="${r}" fill="#0A0F10" stroke="${color}" stroke-width="${isTarget ? 2.2 : 1.5}"/>`);
      out.push(`<circle cx="${r1(x)}" cy="${r1(y)}" r="1.4" fill="${color}"/>`);
      out.push(`<circle cx="${r1(x)}" cy="${r1(y)}" r="14" fill="transparent"/>`);
      out.push(label);
      out.push(`</g>`);
    });

    // Friendly units and contacts share node slots so tokens do not cover each other.
    const slots = new Map();
    const allMarkers = [...units.map(u => ({...u, _kind:'unit'})), ...contacts.map(c => ({...c, _kind:'contact'}))];
    allMarkers.sort((a, b) => (a.side === b.side ? String(a.id).localeCompare(String(b.id)) : a.side === 'blue' ? -1 : 1));
    allMarkers.forEach(m => {
      const nodeId = m.node;
      const slot = slots.get(nodeId) || 0;
      slots.set(nodeId, slot + 1);
      out.push(this._marker(m, nodeId, slot, selected));
    });

    // Selected unit routes (committed orders) and target rings.
    units.forEach(u => {
      if (!selected.has(u.id)) return;
      const [x, y] = this.px(u.lon, u.lat);
      const route = Array.isArray(u.route) && u.route.length ? u.route : (u.order && u.order.target ? [u.order.target] : []);
      if (!route.length) return;
      const points = [[x, y], ...route.map(id => nodeById.get(id)).filter(Boolean).map(n => this.px(n.lon, n.lat))];
      if (points.length < 2) return;
      const color = SIDE_COLORS[u.side];
      out.push(`<path d="${points.map((p, i) => `${i ? 'L' : 'M'} ${r1(p[0])} ${r1(p[1])}`).join(' ')}" fill="none" stroke="${color}" stroke-width="1.7" stroke-dasharray="6 3" marker-end="url(#arrow-${u.side})" opacity=".9"/>`);
      route.forEach(id => {
        const n = nodeById.get(id);
        if (!n) return;
        const [tx, ty] = this.px(n.lon, n.lat);
        out.push(`<circle cx="${r1(tx)}" cy="${r1(ty)}" r="9" fill="none" stroke="${color}" stroke-width="1" stroke-dasharray="2 2" opacity=".8"/>`);
      });
    });

    // Scale bar and coordinate readout.
    const tenKm = 10 * this.proj.scale;
    out.push(`<g opacity=".72"><path d="M 58 772 h ${r1(tenKm)} m 0 -4 v 8 M ${r1(58 + tenKm / 2)} 768 v 8" stroke="#859490" stroke-width="1" fill="none"/><text x="58" y="764" fill="#859490" font-family="Source Code Pro, monospace" font-size="8">10 KM SCALE</text></g>`);

    this.svg.innerHTML = out.join('');
    this._applyViewBox();
  }

  _defs() {
    return `<defs>
      <pattern id="map-grid" width="50" height="50" patternUnits="userSpaceOnUse"><path d="M50 0H0V50" fill="none" stroke="#7BD1FA" stroke-width=".45" opacity=".075"/></pattern>
      <pattern id="map-microgrid" width="10" height="10" patternUnits="userSpaceOnUse"><path d="M10 0H0V10" fill="none" stroke="#7BD1FA" stroke-width=".25" opacity=".035"/></pattern>
      <pattern id="forest-dots" width="7" height="7" patternUnits="userSpaceOnUse"><circle cx="1.4" cy="2.2" r=".7" fill="#7BD1FA" opacity=".5"/><circle cx="4.6" cy="5.2" r=".55" fill="#7BD1FA" opacity=".34"/></pattern>
      <pattern id="urban-hatch" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M0 6L6 0M-1 1L1-1M5 7L7 5" stroke="#7BD1FA" stroke-width=".45" opacity=".5"/></pattern>
      <marker id="arrow-blue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#5EB5DD"/></marker>
      <marker id="arrow-red" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#FF8D4B"/></marker>
    </defs>`;
  }

  _frame() {
    const frame = 'M 18 18 Q 500 6 982 18 Q 994 410 982 802 Q 500 814 18 802 Q 6 410 18 18 Z';
    return `<g aria-hidden="true">
      <path d="${frame}" fill="none" stroke="#FF8D4B" stroke-opacity=".18" stroke-width="1" transform="translate(1.2 0)"/>
      <path d="${frame}" fill="none" stroke="#5EB5DD" stroke-opacity=".42" stroke-width="1"/>
      <path d="M 28 38 L 46 38 M 37 29 L 37 47" stroke="#7BD1FA" stroke-width="1.1" opacity=".8"/>
      <path d="M 954 38 L 972 38 M 963 29 L 963 47" stroke="#7BD1FA" stroke-width="1.1" opacity=".8"/>
      <path d="M 28 780 L 46 780 M 37 771 L 37 789" stroke="#7BD1FA" stroke-width="1.1" opacity=".8"/>
      <path d="M 954 780 L 972 780 M 963 771 L 963 789" stroke="#7BD1FA" stroke-width="1.1" opacity=".8"/>
    </g>`;
  }

  _feba(nodes, roads, control) {
    const byId = new Map(nodes.map(n => [n.id, n]));
    const points = [];
    roads.forEach(road => {
      const a = byId.get(road.a), b = byId.get(road.b);
      if (!a || !b) return;
      const ca = control[a.id] || a.control, cb = control[b.id] || b.control;
      if (!((ca === 'blue' && cb === 'red') || (ca === 'red' && cb === 'blue'))) return;
      const [x1, y1] = this.px(a.lon, a.lat);
      const [x2, y2] = this.px(b.lon, b.lat);
      const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
      const len = Math.hypot(x2 - x1, y2 - y1) || 1;
      points.push({x:mx, y:my, nx:-(y2 - y1) / len, ny:(x2 - x1) / len});
    });
    return points.sort((a, b) => a.y - b.y);
  }

  _nodeLabel(n, objective, side, x, y, idx, boxes, isTarget) {
    const primary = `${objective ? '★ ' : ''}${n.name}`;
    const secondary = objective ? `${TERRAIN_NAMES[n.terrain] || n.terrain} · OBJ +${objective.points}${side === 'blue' ? ' · NATO' : side === 'red' ? ' · PACT' : ''}` : `${TERRAIN_NAMES[n.terrain] || n.terrain}${side === 'blue' ? ' · NATO' : side === 'red' ? ' · PACT' : ''}`;
    if (this.compact && !objective && !isTarget) return '';
    const w = Math.max(primary.length * (this.compact ? 17.5 : 9.2), secondary.length * (this.compact ? 9.5 : 6.2)) + 8;
    const h = objective ? (this.compact ? 32 : 23) : 14;
    const right = {dx:15, dy:5, anchor:'start'}, left = {dx:-15, dy:5, anchor:'end'};
    const candidates = x > 560 ? [
      left, right,
      {dx:0, dy:-16, anchor:'middle'}, {dx:0, dy:30, anchor:'middle'},
      {dx:-15, dy:-22, anchor:'end'}, {dx:15, dy:-22, anchor:'start'},
      {dx:-15, dy:34, anchor:'end'}, {dx:15, dy:34, anchor:'start'},
      {dx:-15, dy:-38, anchor:'end'}, {dx:15, dy:-38, anchor:'start'},
    ] : [
      right, left,
      {dx:0, dy:-16, anchor:'middle'}, {dx:0, dy:30, anchor:'middle'},
      {dx:15, dy:-22, anchor:'start'}, {dx:-15, dy:-22, anchor:'end'},
      {dx:15, dy:34, anchor:'start'}, {dx:-15, dy:34, anchor:'end'},
      {dx:15, dy:-38, anchor:'start'}, {dx:-15, dy:-38, anchor:'end'},
    ];
    let best = null, placedFree = false;
    for (const c of candidates) {
      const bx = c.anchor === 'start' ? x + c.dx : c.anchor === 'end' ? x + c.dx - w : x + c.dx - w / 2;
      const by = y + c.dy - 10;
      const box = {x:bx, y:by, w, h};
      if (box.x < 38 || box.y < 34 || box.x + box.w > 962 || box.y + box.h > 790) continue;
      const clash = boxes.some(b => !(box.x + box.w < b.x || box.x > b.x + b.w || box.y + box.h < b.y || box.y > b.y + b.h));
      if (!clash) {best = {c, box}; placedFree = true; break;}
      if (!best) best = {c, box};
    }
    if (!best) best = {c:candidates[0], box:{x:x + 12, y:y - 8, w, h}};
    // Non-objective labels are omitted rather than drawn on top of a neighbour.
    if (!placedFree && !objective && !isTarget) return '';
    boxes.push(best.box);
    const {c} = best;
    const textX = c.anchor === 'start' ? x + c.dx : c.anchor === 'end' ? x + c.dx : x + c.dx;
    const textY = y + c.dy;
    const color = isTarget ? '#C0E8FF' : side === 'red' ? '#FFEDE6' : '#DFE3E4';
    const primarySize = this.compact ? 21 : (objective ? 12 : 10);
    const secondarySize = this.compact ? 13 : 8.5;
    let label = `<text x="${r1(textX)}" y="${r1(textY)}" text-anchor="${c.anchor}" fill="${color}" font-family="Source Code Pro, monospace" font-size="${primarySize}"${isTarget ? ' font-weight="600"' : ''} stroke="#0A0F10" stroke-width="2.4" paint-order="stroke">${esc(primary)}</text>`;
    if (objective) label += `<text x="${r1(textX)}" y="${r1(textY + 10)}" text-anchor="${c.anchor}" fill="${side === 'blue' ? '#5EB5DD' : side === 'red' ? '#FF8D4B' : '#859490'}" font-family="Source Code Pro, monospace" font-size="${secondarySize}" stroke="#0A0F10" stroke-width="2" paint-order="stroke">${esc(secondary)}</text>`;
    return label;
  }

  _marker(m, nodeId, slot, selected) {
    const [nx, ny] = this.px(m.lon, m.lat);
    const col = slot % 2, row = Math.floor(slot / 2);
    let x = nx + (col ? 21 : -43);
    let y = ny - 10 + row * 23;
    if (x < 42) x = nx + 17;
    if (x > 938) x = nx - 47;
    if (y < 38) y = ny + 18 + row * 23;
    if (y > 766) y = ny - 24 - row * 23;
    const friendly = m._kind === 'unit';
    const color = m.side === 'red' ? '#FF8D4B' : '#5EB5DD';
    const bright = friendly && selected.has(m.id) ? '#C0E8FF' : color;
    const age = m.last_turn !== undefined ? Math.max(0, (this.state?.turn || 0) - m.last_turn) : 0;
    const isContact = !friendly;
    const showLabel = isContact || selected.has(m.id);
    const label = isContact ? `${m.id}? · T${age}` : `${m.id} · ${Math.round(m.strength)}`;
    const compact = friendly && !showLabel ? `<text x="27" y="10" fill="${bright}" font-family="Source Code Pro, monospace" font-size="7" stroke="#0A0F10" stroke-width="2" paint-order="stroke" opacity=".9">${Math.round(m.strength)}</text>` : '';
    let symbol = '';
    if (m.kind === 'armor') symbol = `<ellipse cx="13" cy="8" rx="6" ry="3.2" fill="none" stroke="${bright}" stroke-width="1"/>`;
    else if (m.kind === 'mech') symbol = `<ellipse cx="13" cy="8" rx="5.4" ry="2.9" fill="none" stroke="${bright}" stroke-width=".9"/>`;
    if (m.kind === 'infantry') symbol = `<path d="M8.5 4.8L17.5 11.2M17.5 4.8L8.5 11.2" stroke="${bright}" stroke-width="1.1"/>`;
    if (m.kind === 'mech') symbol += `<path d="M8.5 5L17.5 11M17.5 5L8.5 11" stroke="${bright}" stroke-width=".75"/>`;
    if (m.kind === 'recon') symbol = `<path d="M8 11L18 5" stroke="${bright}" stroke-width="1.2"/><circle cx="18" cy="5" r="1.3" fill="${bright}"/>`;
    const shape = m.side === 'red'
      ? `<polygon points="13,1 25,16 1,16" fill="#24120A" fill-opacity=".88" stroke="${bright}" stroke-width="1.3"${isContact ? ' stroke-dasharray="3 2"' : ''}/><path d="M6 11H20" stroke="${bright}" stroke-width=".8"/>`
      : `<rect x="1" y="1" width="24" height="14" fill="#08171D" fill-opacity=".9" stroke="${bright}" stroke-width="1.3"${isContact ? ' stroke-dasharray="3 2"' : ''}/><path d="M1 1H9" stroke="${bright}" stroke-width="2"/>`;
    const selection = friendly && selected.has(m.id)
      ? `<rect x="-3" y="-3" width="32" height="21" fill="none" stroke="#C0E8FF" stroke-width="1.2"/>` : '';
    const uncertainty = isContact
      ? `<circle cx="13" cy="8" r="${r1(18 + age * 5)}" fill="rgba(255,141,75,.045)" stroke="#FF8D4B" stroke-width=".8" stroke-dasharray="2 3" opacity=".8"/>` : '';
    return `<g data-${friendly ? 'unit' : 'contact'}="${esc(m.id)}" transform="translate(${r1(x)},${r1(y)}) scale(${this.compact ? 1.55 : 1.14})" tabindex="0" role="button" aria-label="${esc(friendly ? m.name : m.name + '，接触，情报年龄 ' + age + ' 回合')}" opacity="${isContact ? .88 : 1}">
      <title>${esc(friendly ? m.name : m.name + ' · 接触情报 ' + age + ' 回合')}</title>
      ${uncertainty}${selection}${shape}${symbol}${compact}
      ${showLabel ? `<text x="27" y="10" fill="${bright}" font-family="Source Code Pro, monospace" font-size="8.5" stroke="#0A0F10" stroke-width="2" paint-order="stroke">${esc(label)}</text>` : ''}
    </g>`;
  }

  zoom(factor, anchor = null) {
    const w = Math.max(240, Math.min(1550, this.viewBox[2] * factor));
    const h = w * (BASE.h / BASE.w);
    const aw = anchor ? anchor.x : this.viewBox[0] + this.viewBox[2] / 2;
    const ah = anchor ? anchor.y : this.viewBox[1] + this.viewBox[3] / 2;
    const rx = (aw - this.viewBox[0]) / this.viewBox[2];
    const ry = (ah - this.viewBox[1]) / this.viewBox[3];
    let x = aw - rx * w, y = ah - ry * h;
    x = Math.max(-40, Math.min(BASE.w - w + 40, x));
    y = Math.max(-40, Math.min(BASE.h - h + 40, y));
    this.viewBox = [x, y, w, h];
    this._applyViewBox();
  }

  reset(apply = true) {
    this.viewBox = [...this.baseViewBox];
    if (apply) this._applyViewBox();
  }
}
