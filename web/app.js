/* Quorum-lite frontend — vanilla JS, no build step, four tabs. */
(() => {
'use strict';

/* ------------------------------------------------------------------ icons */
const I = (d, extra = '') => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" ${extra}>${d}</svg>`;
const ICON = {
  cal: I('<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 10h18"/>'),
  reset: I('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>'),
  play: I('<path d="M7 4.5v15l12-7.5z" fill="currentColor" stroke="none"/>'),
  wallet: I('<rect x="3" y="6" width="18" height="13" rx="3"/><path d="M16 12.5h3"/>'),
  trend: I('<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>'),
  target: I('<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/>'),
  users: I('<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.2 2.7-5.2 6-5.2s6 2 6 5.2"/><circle cx="17.5" cy="9" r="2.4"/><path d="M16 14.6c2.8.2 5 1.9 5 4.6"/>'),
  search: I('<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>'),
  star: I('<path d="M12 3.6l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 9.8l5.9-.8z"/>'),
  chev: I('<path d="M6 9l6 6 6-6"/>'),
  pulse: I('<path d="M3 12h4l2.5-6 4 12L16 12h5"/>'),
  grid: I('<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/>'),
  bars: I('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
  book: I('<path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M8 4v13a3 3 0 0 0 3 3"/>'),
  bolt: I('<path d="M13 2L4 14h6l-1 8 9-12h-6z"/>'),
  sliders: I('<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>'),
  layers: I('<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>'),
  ext: I('<path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>'),
};

/* ------------------------------------------------------------------ helpers */
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = (x, dp = 2) => Number(x || 0).toLocaleString('en-US', { minimumFractionDigits: dp, maximumFractionDigits: dp });
const pct = (x, dp = 2) => `${x >= 0 ? '+' : ''}${Number(x || 0).toFixed(dp)}%`;
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : '';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const parseISO = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const fmtDate = (s) => { if (!s) return ''; const d = parseISO(s); return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`; };
const fmtShort = (s) => { const d = parseISO(s); return `${MONTHS[d.getMonth()]} ${d.getDate()}`; };
const cls = (x) => x >= 0 ? 'up' : 'down';

/* ------------------------------------------------------------------ state */
const ui = {
  tab: 'trial', sym: 'V', range: '2M', round: 2, cand: null,
  filter: 'All', search: '', sort: 'rank', research: null, researchKey: '', busy: false,
};
let S = null; // server snapshot

/* Two interchangeable backends:
 *   server : the Python engine (quorum/webapp.py) answering api/*  -> live debates, live fills
 *   static : a precomputed replay bundle in static/ (GitHub Pages)   -> step through 22 stages
 * Relative URLs only, so the same app.js works at "/" and at "/StockAnalysis/". */
const MODE = { kind: 'server', stage: 0, stages: 1, manifest: null, researchCache: null };
const pad2 = (n) => String(n).padStart(2, '0');
const RANGE_N = { '1W': 5, '2W': 10, '1M': 21, '2M': 42, '3M': 63 };

async function api(path, opts) {
  const r = await fetch(path, opts);
  let j;
  try { j = await r.json(); } catch { throw new Error('bad response ' + r.status); }
  if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}
async function detectMode() {
  try {
    const r = await fetch('api/state', { cache: 'no-store' });
    if (r.ok) { const j = await r.json(); if (j && j.screener) { MODE.kind = 'server'; return; } }
  } catch (e) { /* fall through to static */ }
  const m = await (await fetch('static/manifest.json', { cache: 'no-store' })).json();
  MODE.kind = 'static'; MODE.manifest = m; MODE.stages = m.stages;
}
async function loadState() {
  if (MODE.kind === 'server') { S = await api('api/state'); return; }
  S = await (await fetch(`static/state_${pad2(MODE.stage)}.json`, { cache: 'no-store' })).json();
}
async function loadResearchBundle() {
  if (MODE.researchCache && MODE.researchCache.stage === MODE.stage) return MODE.researchCache.data;
  const data = await (await fetch(`static/research_${pad2(MODE.stage)}.json`, { cache: 'no-store' })).json();
  MODE.researchCache = { stage: MODE.stage, data };
  return data;
}
/* static bundles store one 3M series per symbol; slice it client-side for 1W..3M */
function sliceResearch(p, range) {
  const n = RANGE_N[range] || 42;
  const all = p.series || [];
  const win = all.slice(Math.max(0, all.length - (n + 1)));
  if (win.length < 2) return null;
  const base = win[0][4], last = win[win.length - 1][4];
  return { ...p, range, price: last, change_abs: Math.round((last - base) * 100) / 100,
    change_pct: Math.round((last / base - 1) * 10000) / 100, base_date: win[0][0], prev_close: base,
    series: win.map(([d, o, h, l, c, v]) => ({ date: d, open: o, high: h, low: l, close: c, volume: v })) };
}
async function fetchResearch(sym, range) {
  if (MODE.kind === 'server') return api(`api/research/${encodeURIComponent(sym)}?range=${range}`);
  const bundle = await loadResearchBundle();
  const p = bundle[sym];
  return p ? sliceResearch(p, range) : null;
}
function toast(msg) {
  const el = document.createElement('div');
  el.className = 'toast'; el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 2600);
}
async function withBusy(fn, okMsg) {
  if (ui.busy) return;
  ui.busy = true; render();
  try {
    await fn();
    if (okMsg) toast(okMsg);
  } catch (e) { toast(String(e.message || e)); }
  ui.busy = false; render();
}

/* ------------------------------------------------------------------ router */
function tabFromHash() {
  const h = (location.hash || '#/trial').replace(/^#\/?/, '');
  const [tab, arg] = h.split('/');
  if (['trial', 'research', 'screener', 'journal'].includes(tab)) ui.tab = tab;
  if (tab === 'research' && arg) ui.sym = arg.toUpperCase();
  if (tab === 'research' && !arg && ui.sym === 'V' && S) ui.sym = S.screener[0]?.symbol || 'V';
}
window.addEventListener('hashchange', () => { tabFromHash(); ensureResearch(); render(); });

/* ------------------------------------------------------------------ chart */
function areaChart(series, opts = {}) {
  if (!series || series.length < 2) return '<div class="empty">Not enough data</div>';
  const W = 340, H = 200, padL = 4, padR = 48, padT = 12, padB = 24, volH = 32;
  const closes = series.map(d => d.close);
  const ref = opts.ref;
  let min = Math.min(...closes), max = Math.max(...closes);
  if (ref != null) { min = Math.min(min, ref); max = Math.max(max, ref); }
  const pad = (max - min) * 0.09 || 1; min -= pad; max += pad;
  const plotH = H - padT - padB - volH - 6;
  const X = (i) => padL + (W - padL - padR) * (series.length === 1 ? 0.5 : i / (series.length - 1));
  const Y = (v) => padT + plotH * (1 - (v - min) / (max - min));
  const line = closes.map((c, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(c).toFixed(1)}`).join(' ');
  const area = `${line} L ${X(closes.length - 1).toFixed(1)} ${(padT + plotH).toFixed(1)} L ${X(0).toFixed(1)} ${(padT + plotH).toFixed(1)} Z`;
  const vmax = Math.max(...series.map(d => d.volume), 1);
  const bw = Math.max(1.4, (W - padL - padR) / series.length * 0.62);
  let bars = '';
  if (!opts.noVol) series.forEach((d, i) => {
    const h = volH * (d.volume / vmax);
    const up = d.close >= d.open;
    bars += `<rect x="${(X(i) - bw / 2).toFixed(1)}" y="${(H - padB - volH + volH - h).toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="1" fill="${up ? '#2fbf8f' : '#c9485a'}" opacity=".5"/>`;
  });
  let grid = '';
  for (let k = 0; k <= 4; k++) {
    const v = min + (max - min) * k / 4, yy = Y(v);
    grid += `<line x1="${padL}" x2="${W - padR}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" stroke="#1b2a42" stroke-width="1" ${k === 0 ? '' : 'stroke-dasharray="3 4"'}/>` +
            `<text x="${W - padR + 5}" y="${(yy + 3.4).toFixed(1)}" fill="#7f93ae" font-size="9.5">${v >= 100 ? v.toFixed(0) : v.toFixed(2)}</text>`;
  }
  let refl = '';
  if (ref != null && ref >= min && ref <= max) {
    const yy = Y(ref);
    refl = `<line x1="${padL}" x2="${W - padR}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" stroke="#9db1cb" stroke-width="1" stroke-dasharray="5 4" opacity=".85"/>`;
  }
  const last = closes[closes.length - 1], lx = X(closes.length - 1), ly = Y(last);
  const pillW = 48;
  const pillX = Math.min(lx - 4, W - 4 - pillW);
  const pill = `<circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="3.4" fill="#35e0a1"/>` +
    `<rect x="${pillX.toFixed(1)}" y="${(ly - 24).toFixed(1)}" width="${pillW}" height="17" rx="6" fill="#35e0a1"/>` +
    `<text x="${(pillX + pillW / 2).toFixed(1)}" y="${(ly - 12).toFixed(1)}" text-anchor="middle" font-size="10" font-weight="700" fill="#05130d">${last.toFixed(2)}</text>`;
  let xl = '';
  const n = series.length, idxs = [0, Math.round((n - 1) / 3), Math.round(2 * (n - 1) / 3), n - 1];
  idxs.forEach((i, k) => {
    const anchor = k === 0 ? 'start' : (k === idxs.length - 1 ? 'end' : 'middle');
    xl += `<text x="${X(i).toFixed(1)}" y="${H - 6}" text-anchor="${anchor}" fill="#7f93ae" font-size="9.5">${fmtShort(series[i].date)}</text>`;
  });
  const gid = 'g' + Math.random().toString(36).slice(2, 8);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
    <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#35e0a1" stop-opacity=".32"/><stop offset="100%" stop-color="#35e0a1" stop-opacity="0"/>
    </linearGradient></defs>
    ${grid}${refl}<path d="${area}" fill="url(#${gid})"/>
    <path d="${line}" fill="none" stroke="#35e0a1" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    ${bars}${pill}${xl}</svg>`;
}

/* ------------------------------------------------------------------ shared bits */
const logoHtml = (r, cls_ = 'lg') => `<span class="${cls_}" style="background:${r.logo_bg || '#1f2937'};color:${r.logo_fg || '#fff'}">${esc(r.logo || r.symbol.slice(0, 1))}</span>`;
const sigPill = (sig) => `<span class="sig ${sig}">${sig}</span>`;
const votePill = (d) => `<span class="vote ${d}">${d.toUpperCase()}</span>`;

function rangeLabel(cfg) {
  return `${fmtDate(cfg.paper_start)} – ${fmtDate(cfg.paper_end)} · US sessions`;
}

function kpiCard() {
  const pf = S.portfolio, cfg = S.config;
  const lvl = Number(cfg.risk_level);
  const word = lvl <= 3 ? 'Conservative' : lvl <= 6 ? 'Balanced' : lvl <= 8 ? 'Growth' : 'Aggressive';
  return `<div class="card tight" style="padding:0;overflow:hidden">
    <div class="kpis">
      <div class="kpi"><div class="k">${ICON.wallet} Principal</div><div class="v">$${money(pf.principal_usd, 0)} <small>USD</small></div></div>
      <div class="kpi"><div class="k">${ICON.target} Target return</div><div class="v" style="color:var(--green)">+${cfg.target_return_pct}% <small>by ${fmtDate(cfg.target_date)}</small></div></div>
      <div class="kpi"><div class="k">${ICON.trend} Monthly goal</div><div class="v">HK$${money(cfg.profit_goal_hkd, 0)} <small>net</small></div></div>
      <div class="kpi"><div class="k">${ICON.sliders} Risk level</div>
        <div class="v" style="font-size:13px">${word} <span style="color:var(--green)">${lvl}</span>/10</div>
        <input type="range" min="1" max="10" step="1" value="${lvl}" data-act="risk" aria-label="risk level">
      </div>
    </div></div>`;
}

function agentRow(o, roundIdx) {
  const delta = o.revision_delta ? ` <span class="muted">(${o.revision_delta > 0 ? '+' : ''}${Number(o.revision_delta).toFixed(2)})</span>` : '';
  const tags = (o.tags && o.tags.length) ? `<div class="txt"><span class="lbl">Tags</span>${o.tags.map(t => `<span class="pill red tiny">${esc(t)}</span>`).join(' ')}</div>` : '';
  const resp = (roundIdx === 1 && o.response_to) ? `<div class="resp">↳ ${esc(o.response_to)}</div>` : '';
  return `<div class="agent">
    <div class="top"><span class="avatar">${esc(o.name.split(' ').map(w => w[0]).join('').slice(0, 2))}</span>
      <span class="nm">${esc(o.name)}</span>${votePill(o.decision)}
      <span class="conf">conf ${o.confidence}${delta}</span></div>
    <div class="txt"><span class="lbl">Bull</span>${esc(o.bull_case)}</div>
    <div class="txt"><span class="lbl">Bear</span>${esc(o.bear_case)}</div>
    <div class="txt"><span class="lbl">Invalidation</span>${esc(o.invalidation)}</div>
    <div class="txt"><span class="lbl">Levels</span>entry $${money(o.entry_price)} · stop $${money(o.stop_loss)} · target $${money(o.target_price)}${o.position_size_pct ? ` · size hint ${o.position_size_pct}%` : ''}</div>
    ${tags}${resp}</div>`;
}

function levelsRow(lv, price) {
  const kindTxt = { breakout: 'breakout above', pullback: 'pullback to', market: 'market (next open)' }[lv.kind] || lv.kind;
  const dist = price ? (lv.entry_trigger / price - 1) * 100 : 0;
  return `<div class="levels">
    <div class="lvl"><div class="k">Entry trigger · ${kindTxt}</div>
      <div class="v green">$${money(lv.entry_trigger)}</div>
      <div class="bar"><i style="width:${Math.max(0, Math.min(100, 50 - dist * 6))}%"></i></div>
      <div class="s">${pct(dist)} vs last · ${lv.source === 'panel' ? 'panel levels' : 'model levels'}</div></div>
    <div class="lvl"><div class="k">Stop level</div>
      <div class="v red">$${money(lv.stop_loss)}</div>
      <div class="s">${price ? ((lv.stop_loss / price - 1) * 100).toFixed(1) : ''}% below last · target $${money(lv.target_price)}</div></div>
  </div>`;
}

function journalBadge(kind) { return `<span class="jbadge ${esc(kind)}">${esc(kind)}</span>`; }

function journalList(entries) {
  if (!entries.length) return '<div class="empty">No journal entries yet.</div>';
  const groups = new Map();
  for (const e of entries) {
    const k = e.session || '—';
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(e);
  }
  let html = '';
  for (const [sess, items] of [...groups.entries()].reverse()) {
    html += `<div class="jgroup"><h3>${sess === '—' ? 'General' : fmtDate(sess)}</h3>`;
    for (const e of items) html += `<div class="jentry">${journalBadge(e.kind)}<div class="txt">${esc(e.text)}</div></div>`;
    html += '</div>';
  }
  return html;
}

/* ------------------------------------------------------------------ tab: trial */
function renderTrial() {
  const pf = S.portfolio, d = S.debate, total = S.sessions_total, done = S.sessions_done;
  const dots = Array.from({ length: total }, (_, i) => `<i class="${i < done ? 'on' : ''}"></i>`).join('');
  const goalPct = Math.max(0, Math.min(100, pf.profit_goal_progress_pct));
  const nextTxt = S.next_session ? `Next · ${fmtDate(S.next_session)}` : 'Window complete';

  let html = `<div class="hdr">
      <div><h1>Paper trading</h1><div class="sub">${ICON.cal} ${rangeLabel(S.config)}</div></div>
      <span class="pill green">Simulation</span><span class="spacer"></span>
      <button class="iconbtn" data-act="reset" title="Reset to opening debate">${ICON.reset}</button>
      <button class="iconbtn primary" data-act="advance" title="Run next session" ${S.next_session && !ui.busy ? '' : 'disabled'}>${ui.busy ? `<span class="spin">${ICON.reset}</span>` : ICON.play}</button>
    </div>
    <div class="card tight" style="padding:0;overflow:hidden"><div class="grid2">
      <div class="stat"><div class="k">${ICON.wallet} Net portfolio</div><div class="v">$${money(pf.equity)}</div><div class="s">US$${money(pf.principal_usd, 0)} at start</div></div>
      <div class="stat"><div class="k">${ICON.trend} Net P&amp;L</div><div class="v ${pf.total_pnl >= 0 ? 'green' : 'red'}">HK$${money(pf.total_pnl_hkd)}</div><div class="s">${pct(pf.total_return_pct)} total return</div></div>
      <div class="stat"><div class="k">${ICON.target} Profit goal</div><div class="v">HK$${money(pf.profit_goal_hkd, 0)}</div><div class="bar"><i style="width:${goalPct}%"></i></div><div class="s">HK$${money(pf.profit_goal_remaining_hkd)} remaining</div></div>
      <div class="stat"><div class="k">${ICON.cal} Sessions completed</div><div class="v">${done} / ${total}</div><div class="dots">${dots}</div><div class="s">${nextTxt}</div></div>
    </div></div>`;

  /* ---- AI debate card ---- */
  html += `<div class="card"><div class="card-h"><h2>AI debate</h2><span class="right">${d ? (d.opening ? 'Opening debate' : 'Session debate') : '—'}</span></div>`;
  if (!d) {
    html += `<div class="empty">No debate yet — run the first session.</div></div>`;
  } else {
    const results = d.results;
    const sel = results.find(r => r.symbol === ui.cand) || results.find(r => r.symbol === d.winner) || results[0];
    ui.cand = sel.symbol;
    const roundIdx = ui.round === 1 ? 0 : 1;
    const ops = sel.rounds[roundIdx];
    const tally = ui.round === 1 ? sel.round1_tally : sel.tally;
    const agentKeys = ['trend', 'fundamental', 'risk', 'contrarian', 'timing'];
    const screened = S.screener.length;

    html += `<div class="sub muted small" style="display:flex;align-items:center;gap:6px;margin-bottom:10px">
        ${ICON.users} 5 reviewers · 2 rounds · ${screened} screened
        <span class="pill gray tiny" style="margin-left:auto">${S.panel.mode === 'llm' ? 'LLM panel' : 'heuristic panel'}</span></div>`;
    html += `<div class="tiles">` + results.map(r => `
      <div class="tile ${r.symbol === sel.symbol ? 'sel' : ''}" data-act="cand" data-sym="${r.symbol}">
        ${logoHtml(r)}
        <div class="t">${esc(r.symbol)}</div>
        <div class="n"><b>${r.tally.enter}/5</b> ${r.final_decision}</div>
      </div>`).join('') + `</div>`;
    html += `<div class="narr">${esc(sel.narrative)}</div>`;
    html += `<div class="debate-foot">
        <div class="seg">
          <button class="${ui.round === 1 ? 'on' : ''}" data-act="round" data-round="1">Opening votes</button>
          <button class="${ui.round === 2 ? 'on' : ''}" data-act="round" data-round="2">After debate</button>
        </div>
        <span class="verdict">${ui.round === 1 ? `${tally.enter} of 5 · leaning ${tally.enter >= 4 ? 'enter' : tally.enter === 3 ? 'watch' : 'wait'}` : `${tally.enter} of 5 · ${cap(sel.final_decision)}`}</span>
      </div>`;
    html += `<div style="margin-top:10px">${levelsRow({ entry_trigger: sel.entry_trigger, stop_loss: sel.stop_loss, target_price: sel.target_price, kind: sel.entry_kind, source: 'panel' }, sel.price)}</div>`;
    if (sel.risk_veto) html += `<div class="small" style="margin-top:8px;color:var(--red)">Risk veto: ${esc(sel.risk_veto)} — size capped.</div>`;
    html += `<div style="margin-top:8px">` + agentKeys.map(k => ops[k]).filter(Boolean).map(o => agentRow(o, roundIdx)).join('') + `</div>`;
    html += `</div>`;
  }

  /* ---- positions & orders ---- */
  if (pf.positions.length || pf.orders.length) {
    html += `<div class="card"><div class="card-h"><h2>Positions</h2><span class="right">${pf.positions.length} open · ${Math.round(pf.stats.exposure_pct)}% invested</span></div>`;
    if (!pf.positions.length) html += '<div class="empty">No open positions.</div>';
    for (const p of pf.positions) {
      html += `<div class="pos">
        <div class="l1"><b>${esc(p.symbol)}</b><span class="muted small">${p.shares} sh @ $${money(p.avg_cost)}</span>
          <span class="r ${p.pnl >= 0 ? 'chg up' : 'chg down'}">${p.pnl >= 0 ? '+' : '−'}$${money(Math.abs(p.pnl))} (${p.r_multiple >= 0 ? '+' : ''}${p.r_multiple}R)</span></div>
        <div class="l2"><span>px $${money(p.price)}</span><span>${p.weight_pct}% of book</span><span>stop $${money(p.stop_loss)} (${p.stop_dist_pct}% away)</span><span>target $${money(p.target_price)} (+${p.target_dist_pct}%)</span><span>${p.entry_kind} · ${p.bars_held}d</span></div>
      </div>`;
    }
    if (pf.orders.length) {
      html += `<div class="card-h" style="margin-top:12px"><h2 style="font-size:14px">Resting orders</h2></div>`;
      for (const o of pf.orders) {
        html += `<div class="pos"><div class="l1"><b>${esc(o.symbol)}</b><span class="muted small">${o.kind} @ $${money(o.trigger)}</span><span class="r muted small">$${money(o.size_usd, 0)} · ${o.binding}</span></div>
          <div class="l2"><span>quorum ×${o.quorum_factor}</span><span>stop $${money(o.stop_loss)}</span><span>target $${money(o.target_price)}</span><span>expires ${fmtShort(o.expires_session)}</span></div></div>`;
      }
    }
    html += `</div>`;
  }

  /* ---- journal preview ---- */
  const recent = S.journal.slice(-6);
  html += `<div class="card"><div class="card-h"><h2>Journal</h2><span class="right"><a href="#/journal" style="color:var(--green);text-decoration:none">View all →</a></span></div>
    ${journalList(recent)}</div>`;
  html += `<div class="footer-note">Paper trading only — simulated fills with ${S.config.slippage_bps} bps slippage per side.
    ${S.dataset.mode === 'demo' ? 'Prices are simulated demo data.' : 'Data: ' + esc(S.dataset.source || 'bundled')}.</div>`;
  return html;
}

/* ------------------------------------------------------------------ tab: research */
async function ensureResearch() {
  if (!S || ui.tab !== 'research') return;
  const key = `${MODE.stage}|${ui.sym}|${ui.range}`;
  if (ui.researchKey === key) return;
  try {
    const r = await fetchResearch(ui.sym, ui.range);
    ui.research = r; ui.researchKey = key;
  } catch (e) { ui.research = null; ui.researchKey = key; }
}

function renderResearch() {
  const r = ui.research;
  const cfg = S.config, pf = S.portfolio;
  let html = `<div class="hdr">
      <div style="display:flex;align-items:center;gap:9px">
        <span style="width:34px;height:34px;border-radius:11px;background:var(--green);display:inline-flex;align-items:center;justify-content:center;color:#05130d">${I('<path d="M5 13l4 4 10-11" stroke-width="3"/>')}</span>
        <div><h1>Quorum</h1><div class="sub">Market closed · ${fmtDate(S.as_of)}</div></div>
      </div>
      <span class="spacer"></span>
      <button class="btn primary sm" data-act="advance" ${S.next_session && !ui.busy ? '' : 'disabled'}>${ICON.bolt} Run analysis</button>
    </div>
    <div class="small muted" style="margin:-6px 2px 10px;display:flex;align-items:center;gap:6px">
      <span style="width:7px;height:7px;border-radius:50%;background:var(--green);display:inline-block"></span>
      US close · ${fmtDate(S.as_of)} ${ICON.chev}</div>`;
  html += kpiCard();

  if (!r) { html += `<div class="card"><div class="empty">No data for ${esc(ui.sym)}.</div></div>`; return html; }

  const up = r.change_pct >= 0;
  html += `<div class="card">
    <div class="picker">
      ${logoHtml(r)}
      <select data-act="sym">${S.screener.map(x => `<option value="${x.symbol}" ${x.symbol === r.symbol ? 'selected' : ''}>${esc(x.symbol)}</option>`).join('')}</select>
      <button class="star ${r.row && r.row.starred ? 'on' : ''}" data-act="star" data-sym="${r.symbol}" title="Star">${ICON.star}</button>
      <span class="spacer"></span>
      <span class="pill ${{ Consider: 'green', Watch: 'amber', Wait: 'gray', Held: 'blue', Stale: 'red' }[r.row?.signal] || 'gray'}">${r.row ? r.row.signal : '—'}</span>
    </div>
    <div class="small muted" style="margin:2px 0 8px 2px">${esc(r.name)} · ${esc(r.sector)}</div>
    <div class="price-row"><span class="px">$${money(r.price)}</span>
      <span class="chg ${cls(r.change_pct)}">${up ? '+' : '−'}$${money(Math.abs(r.change_abs))} (${pct(r.change_pct)}) ${r.range}</span></div>
    <div class="ranges">${['1W', '2W', '1M', '2M', '3M'].map(k => `<button class="${ui.range === k ? 'on' : ''}" data-act="range" data-range="${k}">${k}</button>`).join('')}</div>
    ${areaChart(r.series, { ref: r.prev_close })}
    <div class="small muted" style="margin:2px 2px 10px">Dashed line = close before window (${fmtShort(r.base_date)}). Volume bars green/red by day.</div>
    ${levelsRow(r.levels, r.price)}
    <div class="two-col" style="margin-top:10px">
      <div class="mini"><div class="k">RSI 14</div><div class="v">${r.snap.rsi14 ?? '—'}</div></div>
      <div class="mini"><div class="k">ATR 14</div><div class="v">${r.snap.atr_pct != null ? r.snap.atr_pct + '%' : '—'}</div></div>
      <div class="mini"><div class="k">20d return</div><div class="v">${r.snap.ret_20d_pct != null ? pct(r.snap.ret_20d_pct, 1) : '—'}</div></div>
      <div class="mini"><div class="k">vs 52w high</div><div class="v">${r.snap.dist_52w_high_pct != null ? pct(r.snap.dist_52w_high_pct, 1) : '—'}</div></div>
      <div class="mini"><div class="k">SMA 20 / 50 / 200</div><div class="v" style="font-size:12px">${r.snap.sma20 || '—'} / ${r.snap.sma50 || '—'} / ${r.snap.sma200 || '—'}</div></div>
      <div class="mini"><div class="k">Volume vs 20d</div><div class="v">${r.snap.vol_ratio != null ? r.snap.vol_ratio + '×' : '—'}</div></div>
    </div>`;
  if (r.row) html += `<div class="small muted" style="margin-top:10px">${ICON.search} ${esc(r.row.reason)}</div>`;
  if (r.fundamentals) {
    const f = r.fundamentals;
    html += `<div class="card-h" style="margin-top:12px"><h2 style="font-size:14px">Fundamentals <span class="muted tiny">(demo snapshot)</span></h2></div>
      <div class="two-col">
        <div class="mini"><div class="k">Revenue growth y/y</div><div class="v">${f.rev_growth_yoy}%</div></div>
        <div class="mini"><div class="k">EPS growth y/y</div><div class="v">${f.eps_growth_yoy}%</div></div>
        <div class="mini"><div class="k">Forward P/E</div><div class="v">${f.fwd_pe}×</div></div>
        <div class="mini"><div class="k">Net margin</div><div class="v">${f.net_margin}%</div></div>
        <div class="mini"><div class="k">Analyst target</div><div class="v">$${money(f.analyst_target, 0)}</div></div>
        <div class="mini"><div class="k">Next earnings</div><div class="v" style="font-size:12px">${fmtDate(f.next_earnings)}</div></div>
      </div>`;
  }
  html += `</div>`;

  if (r.debate) {
    const d = r.debate;
    const ops = d.rounds[1];
    const keys = ['trend', 'fundamental', 'risk', 'contrarian', 'timing'];
    html += `<div class="card"><div class="card-h"><h2>Panel verdict</h2><span class="right">${fmtDate(d._session)} · ${d.headline}</span></div>
      <div class="narr">${esc(d.narrative)}</div>
      ${levelsRow({ entry_trigger: d.entry_trigger, stop_loss: d.stop_loss, target_price: d.target_price, kind: d.entry_kind, source: 'panel' }, d.price)}
      <div style="margin-top:8px">${keys.map(k => ops[k]).filter(Boolean).map(o => agentRow(o, 1)).join('')}</div></div>`;
  } else {
    html += `<div class="card"><div class="card-h"><h2>Panel verdict</h2></div><div class="empty">${esc(r.symbol)} has not been debated yet — it needs to reach the top ${cfg.debate_top_n} of the screener.</div></div>`;
  }
  return html;
}

/* ------------------------------------------------------------------ tab: screener */
const SIGNAL_ORDER = { Consider: 0, Watch: 1, Wait: 2, Held: 3, Stale: 4 };
function renderScreener() {
  const rows = S.screener;
  const counts = { All: rows.length };
  for (const r of rows) {
    counts[r.signal] = (counts[r.signal] || 0) + 1;
    if (r.starred) counts.Starred = (counts.Starred || 0) + 1;
  }
  const filters = ['All', 'Starred', 'Consider', 'Watch', 'Wait', 'Held', 'Stale'];
  let list = rows.filter(r => {
    if (ui.filter === 'All') return true;
    if (ui.filter === 'Starred') return r.starred;
    return r.signal === ui.filter;
  });
  if (ui.search) {
    const q = ui.search.toLowerCase();
    list = list.filter(r => r.symbol.toLowerCase().includes(q) || r.name.toLowerCase().includes(q));
  }
  list = [...list].sort((a, b) => {
    if (ui.sort === 'change') return (b.change_1d_pct ?? -99) - (a.change_1d_pct ?? -99);
    if (ui.sort === 'price') return (b.price ?? 0) - (a.price ?? 0);
    if (ui.sort === 'signal') return (SIGNAL_ORDER[a.signal] ?? 9) - (SIGNAL_ORDER[b.signal] ?? 9);
    return a.rank - b.rank;
  });
  return `<div class="hdr">
      <div><h1>Stock screener</h1><div class="sub">${ICON.cal} ${rows.length} US stocks · Daily closes</div></div>
      <span class="spacer"></span>
      <button class="btn primary sm" data-act="advance" ${S.next_session && !ui.busy ? '' : 'disabled'}>${ICON.bolt} Run analysis</button>
    </div>
    ${kpiCard()}
    <div class="card">
      <div class="card-h"><h2>US equities</h2>
        <select data-act="sort" style="margin-left:auto">
          <option value="rank" ${ui.sort === 'rank' ? 'selected' : ''}>Rank</option>
          <option value="change" ${ui.sort === 'change' ? 'selected' : ''}>1D change</option>
          <option value="price" ${ui.sort === 'price' ? 'selected' : ''}>Last close</option>
          <option value="signal" ${ui.sort === 'signal' ? 'selected' : ''}>Signal</option>
        </select></div>
      <div class="search">${ICON.search}<input type="search" placeholder="Search US stocks" value="${esc(ui.search)}" data-act="search"></div>
      <div class="chips">${filters.map(f => `<button class="chip ${ui.filter === f ? 'on' : ''}" data-act="filter" data-filter="${f}">${f}${counts[f] != null ? ' ' + counts[f] : ''}</button>`).join('')}</div>
      <div class="thead"><span>Stock</span><span>Last close</span><span>1D change</span><span>Signal</span><span></span></div>
      ${list.length ? list.map(r => `<div class="row" data-act="row" data-sym="${r.symbol}">
          <div class="sym">${logoHtml(r)}<div><b>${esc(r.symbol)}</b><span>${esc(r.name)}</span></div></div>
          <div><div class="px">$${money(r.price)}</div><div class="dt">${fmtShort(r.bar_date)}</div></div>
          <div class="chg ${cls(r.change_1d_pct)}">${pct(r.change_1d_pct)}</div>
          <div>${sigPill(r.signal)}</div>
          <button class="star ${r.starred ? 'on' : ''}" data-act="star" data-sym="${r.symbol}" title="Star">${ICON.star}</button>
        </div>`).join('') : '<div class="empty">No stocks match this filter.</div>'}
    </div>
    <div class="footer-note">Signals: Consider = panel quorum + trigger met · Watch = leaning but waiting, or not yet debated ·
      Wait = no edge · Held = in portfolio · Stale = data older than the current session.</div>`;
}

/* ------------------------------------------------------------------ tab: journal */
function renderJournal() {
  const pf = S.portfolio, st = pf.stats;
  const eq = pf.equity_history || [];
  const curve = eq.length > 1
    ? areaChart(eq.map(h => ({ date: h.date, close: h.equity, open: h.equity, volume: 1 })), { ref: pf.principal_usd, noVol: true })
    : '<div class="empty">Run a session to start the equity curve.</div>';
  return `<div class="hdr"><div><h1>Journal</h1><div class="sub">${ICON.book} Every debate, order, fill and mark</div></div></div>
    <div class="card tight" style="padding:0;overflow:hidden"><div class="kpis">
      <div class="kpi"><div class="k">Closed trades</div><div class="v">${st.closed_trades} <small>${st.win_rate_pct != null ? st.win_rate_pct + '% win' : ''}</small></div></div>
      <div class="kpi"><div class="k">Avg R / trade</div><div class="v">${st.avg_r != null ? (st.avg_r >= 0 ? '+' : '') + st.avg_r + 'R' : '—'}</div></div>
      <div class="kpi"><div class="k">Best / worst</div><div class="v" style="font-size:14px">${st.best_trade != null ? '$' + money(st.best_trade) : '—'} / ${st.worst_trade != null ? '$' + money(st.worst_trade) : '—'}</div></div>
      <div class="kpi"><div class="k">Max drawdown</div><div class="v">${st.max_drawdown_pct}%</div></div>
      <div class="kpi"><div class="k">Slippage paid</div><div class="v">$ ${money(pf.slippage_paid)}</div></div>
      <div class="kpi"><div class="k">Exposure</div><div class="v">${st.exposure_pct}%</div></div>
    </div></div>
    <div class="card"><div class="card-h"><h2>Equity curve</h2><span class="right">$${money(pf.equity)}</span></div>${curve}</div>
    <div class="card"><div class="card-h"><h2>Activity</h2><span class="right">${S.journal.length} entries</span></div>
      ${journalList(S.journal)}</div>`;
}

/* ------------------------------------------------------------------ shell */
function render() {
  const app = $('#app'), nav = $('#nav'), banner = $('#demo-banner');
  if (!S) { app.innerHTML = '<div class="loading">Loading…</div>'; return; }
  if (MODE.kind === 'static') {
    banner.hidden = false;
    banner.textContent = 'Static replay demo · precomputed 21 sessions, simulated prices — run "python3 scripts/quorum_cli.py serve" for the live app.';
  } else if (S.dataset.mode !== 'real') {
    banner.hidden = false;
    banner.textContent = 'Demo data · simulated prices, not real market data — run scripts/fetch_real_data.py to load real closes.';
  } else banner.hidden = true;

  let html = '';
  if (ui.tab === 'trial') html = renderTrial();
  else if (ui.tab === 'research') html = renderResearch();
  else if (ui.tab === 'screener') html = renderScreener();
  else html = renderJournal();
  app.innerHTML = html;

  const tabs = [['trial', 'Paper trial', ICON.pulse], ['research', 'Research', ICON.grid],
                ['screener', 'Screener', ICON.bars], ['journal', 'Journal', ICON.book]];
  nav.innerHTML = `<div class="inner">` + tabs.map(([k, label, icon]) =>
    `<button class="${ui.tab === k ? 'on' : ''}" data-act="tab" data-tab="${k}">${icon}<span>${label}</span></button>`).join('') + `</div>`;
}

/* ------------------------------------------------------------------ events */
document.addEventListener('click', async (ev) => {
  const el = ev.target.closest('[data-act]');
  if (!el) return;
  const act = el.dataset.act;
  if (act === 'tab') { location.hash = '#/' + el.dataset.tab; return; }
  if (act === 'cand') { ui.cand = el.dataset.sym; render(); return; }
  if (act === 'round') { ui.round = Number(el.dataset.round); render(); return; }
  if (act === 'range') { ui.range = el.dataset.range; ui.researchKey = ''; ensureResearch().then(render); render(); return; }
  if (act === 'filter') { ui.filter = el.dataset.filter; render(); return; }
  if (act === 'row') { location.hash = '#/research/' + el.dataset.sym; return; }
  if (act === 'star') {
    ev.stopPropagation();
    const sym = el.dataset.sym;
    try {
      let starred;
      if (MODE.kind === 'static') {
        starred = S.starred.includes(sym) ? S.starred.filter(x => x !== sym) : [...S.starred, sym];
        toast('Static demo: stars are not saved');
      } else {
        starred = (await api('api/star', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: sym }) })).starred;
      }
      S.starred = starred; S.screener.forEach(x => x.starred = starred.includes(x.symbol));
      if (ui.research && ui.research.row) ui.research.row.starred = starred.includes(ui.research.symbol);
      render();
    } catch (e) { toast(String(e.message || e)); }
    return;
  }
  if (act === 'advance') {
    await withBusy(async () => {
      if (MODE.kind === 'static') {
        if (MODE.stage >= MODE.stages - 1) throw new Error('Replayed all sessions - press reset');
        MODE.stage += 1; await loadState(); ui.researchKey = ''; await ensureResearch();
      } else {
        const r = await api('api/advance', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        S = r.state; ui.researchKey = ''; await ensureResearch();
      }
    }, MODE.kind === 'static' ? 'Session complete (precomputed replay)' : 'Session complete');
    return;
  }
  if (act === 'reset') {
    await withBusy(async () => {
      if (MODE.kind === 'static') { MODE.stage = 0; await loadState(); ui.researchKey = ''; await ensureResearch(); }
      else { const r = await api('api/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); S = r.state; ui.researchKey = ''; await ensureResearch(); }
    }, 'Reset to opening debate');
    return;
  }
});

document.addEventListener('input', (ev) => {
  const el = ev.target.closest('[data-act]');
  if (!el) return;
  if (el.dataset.act === 'search') { ui.search = el.value; render(); const inp = $('[data-act="search"]'); if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); } }
  if (el.dataset.act === 'risk') {
    const lvl = Number(el.value);
    S.config.risk_level = lvl;
    const word = lvl <= 3 ? 'Conservative' : lvl <= 6 ? 'Balanced' : lvl <= 8 ? 'Growth' : 'Aggressive';
    const v = el.closest('.kpi')?.querySelector('.v');
    if (v) v.innerHTML = `${word} <span style="color:var(--green)">${lvl}</span>/10`;
  }
});

document.addEventListener('change', async (ev) => {
  const el = ev.target.closest('[data-act]');
  if (!el) return;
  if (el.dataset.act === 'sym') { ui.sym = el.value; ui.researchKey = ''; location.hash = '#/research/' + ui.sym; ensureResearch().then(render); render(); }
  if (el.dataset.act === 'sort') { ui.sort = el.value; render(); }
  if (el.dataset.act === 'risk') {
    if (MODE.kind === 'static') { S.config.risk_level = Number(el.value); render(); toast('Static demo: risk level is display-only'); return; }
    try { const r = await api('api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ risk_level: Number(el.value) }) });
      S.config = r.config; render();
    } catch (e) { toast(String(e.message || e)); }
  }
});

/* ------------------------------------------------------------------ boot */
(async function boot() {
  try {
    await detectMode();
    await loadState();
    tabFromHash();
    await ensureResearch();
    render();
  } catch (e) {
    $('#app').innerHTML = `<div class="loading">Failed to load: ${esc(e.message || e)}</div>`;
  }
})();

})();