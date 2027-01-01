/* DOM-less smoke test for web/app.js.
 *
 * Usage: node tests/js_smoke.mjs <fixtures-dir>
 *   <fixtures-dir>/state.json     -> GET /api/state response
 *   <fixtures-dir>/research.json  -> { "SYM|range": payload } for GET /api/research
 *
 * Stubs just enough DOM to boot the app, render every tab, and click the main
 * actions. Fails loudly on exceptions or on rendered "undefined"/"NaN".
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const dir = process.argv[2];
if (!dir) { console.error('usage: node tests/js_smoke.mjs <fixtures-dir>'); process.exit(2); }
const state = JSON.parse(fs.readFileSync(path.join(dir, 'state.json'), 'utf8'));
const research = JSON.parse(fs.readFileSync(path.join(dir, 'research.json'), 'utf8'));
const appJs = fs.readFileSync(path.resolve(import.meta.dirname, '..', 'web', 'app.js'), 'utf8');

const problems = [];
const els = new Map();
function makeEl(sel) {
  return {
    sel, innerHTML: '', hidden: false, textContent: '', value: '',
    focus() {}, setSelectionRange() {}, remove() {},
    closest() { return null; }, querySelector() { return null; },
  };
}
function getEl(sel) {
  if (!els.has(sel)) els.set(sel, makeEl(sel));
  return els.get(sel);
}
const handlers = {};
const document = {
  querySelector: (s) => getEl(s),
  createElement: () => makeEl('dyn'),
  body: { appendChild() {} },
  addEventListener: (type, fn) => { (handlers[type] ||= []).push(fn); },
};
const window = { addEventListener: (type, fn) => { (handlers['win:' + type] ||= []).push(fn); } };
const location = { hash: '#/trial' };
let stateCalls = 0;
const fetch = async (url, opts = {}) => {
  const method = opts.method || 'GET';
  if (url === '/api/state') { stateCalls++; return { ok: true, json: async () => state }; }
  if (url.startsWith('/api/research/')) {
    const [sym, qs] = url.replace('/api/research/', '').split('?');
    const range = new URLSearchParams(qs || '').get('range') || '2M';
    const payload = research[`${sym}|${range}`];
    return { ok: true, json: async () => payload };
  }
  if (method === 'POST') {
    return { ok: true, json: async () => ({ ok: true, state, starred: state.starred, config: state.config }) };
  }
  return { ok: true, json: async () => ({}) };
};

const sandbox = {
  window, document, location, fetch, console,
  setTimeout, clearTimeout, URLSearchParams, Math, JSON, Number, String, Array, Object, Map, Set,
  encodeURIComponent, Intl, Date, Error, Promise,
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
try {
  vm.runInContext(appJs, sandbox, { filename: 'app.js' });
} catch (e) {
  console.error('BOOT FAILED:', e.stack || e);
  process.exit(1);
}

const tick = (ms = 30) => new Promise((r) => setTimeout(r, ms));
const fire = (type, ev) => (handlers[type] || []).forEach((fn) => fn(ev));
const app = () => getEl('#app').innerHTML;

function check(label, html) {
  for (const bad of ['undefined', 'NaN', '[object Object]', 'null%']) {
    if (html.includes(bad)) problems.push(`${label}: rendered contains "${bad}"`);
  }
  if (html.length < 200) problems.push(`${label}: suspiciously short render (${html.length} chars)`);
}

await tick(80);
check('trial', app());
if (!app().includes('Paper trading')) problems.push('trial: missing title');
if (!app().includes('AI debate')) problems.push('trial: missing debate card');

// switch tabs through the hash router
for (const [hash, needle] of [['#/screener', 'Stock screener'], ['#/journal', 'Journal'], ['#/research/AMZN', 'Quorum']]) {
  location.hash = hash;
  fire('win:hashchange');
  await tick(80);
  check(hash, app());
  if (!app().includes(needle)) problems.push(`${hash}: missing "${needle}"`);
}

// interactions: round toggle, candidate select, range switch, filter, sort, star, advance, reset
const click = async (dataset) => {
  const el = { dataset, closest: () => el };
  try { await fire('click', { target: el, stopPropagation() {} }); } catch (e) { problems.push(`click ${JSON.stringify(dataset)} threw: ${e.message}`); }
  await tick(40);
};
await click({ act: 'round', round: '1' });
await click({ act: 'round', round: '2' });
await click({ act: 'cand', sym: 'AMZN' });
await click({ act: 'range', range: '1M' });
await click({ act: 'range', range: '2M' });
await click({ act: 'filter', filter: 'Watch' });
await click({ act: 'filter', filter: 'Starred' });
await click({ act: 'filter', filter: 'All' });
await click({ act: 'star', sym: 'PLTR' });
await click({ act: 'advance' });
await click({ act: 'reset' });
check('after interactions', app());

// input + change events
try { fire('input', { target: { closest: () => ({ dataset: { act: 'search' }, value: 'V' }) } }); } catch (e) { problems.push('search input threw: ' + e.message); }
try { fire('input', { target: { closest: () => ({ dataset: { act: 'risk' }, value: '8', closest: () => null }) } }); } catch (e) { problems.push('risk input threw: ' + e.message); }
try { fire('change', { target: { closest: () => ({ dataset: { act: 'sym' }, value: 'MSFT' }) } }); } catch (e) { problems.push('sym change threw: ' + e.message); }
try { fire('change', { target: { closest: () => ({ dataset: { act: 'sort' }, value: 'change' }) } }); } catch (e) { problems.push('sort change threw: ' + e.message); }
await tick(60);
check('final', app());

if (problems.length) {
  console.error('SMOKE FAILURES:');
  for (const p of problems) console.error(' - ' + p);
  process.exit(1);
}
console.log(`js smoke OK: rendered ${app().length} chars, ${stateCalls} state fetch(es), no undefined/NaN`);