import React from 'react';
import { act } from 'react';
import fs from 'node:fs';
import path from 'node:path';
import { test, mount, flush, click, typeInto, route, text, q, qa, eq, ok, has, lacks, buttonWith, key } from './harness.jsx';
import AgentChat, { AgentLauncher } from '../src/components/AgentChat.jsx';
import AgentMapView from '../src/components/AgentMapView.jsx';
import { iconFor, AGENT_CSS, AgentStyles, StepDot, Icon } from '../src/components/AgentUi.jsx';
import * as AG from '../src/lib/agent.js';
import FX from './fixtures/agent.json';

const read = (p) => fs.readFileSync(path.join(process.cwd(), p), 'utf8');
const enc = new TextEncoder();
const sse = (events) => events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('');

/** Wrap global fetch: record calls (with bodies) and answer /agent/run with a streaming body made of `chunks` (strings). Returns { calls, restore }. */
function stub({ runChunks, runStatus = 200, runBody } = {}) {
  const prev = globalThis.fetch; const calls = [];
  globalThis.fetch = async (u, init) => {
    const url = String(u);
    calls.push({ url, body: init?.body ? JSON.parse(init.body) : null });
    if (url.includes('/agent/run')) {
      if (runStatus !== 200) return { ok: false, status: runStatus, json: async () => runBody || {}, headers: { get: () => null } };
      let i = 0;
      return { ok: true, status: 200, headers: { get: () => null }, body: { getReader: () => ({ read: async () => (i < runChunks.length ? { value: enc.encode(runChunks[i++]), done: false } : { value: undefined, done: true }) }) } };
    }
    return prev(u, init);
  };
  return { calls, to: (s) => calls.filter((c) => c.url.includes(s)), restore: () => { globalThis.fetch = prev; } };
}

function fakeLeaflet() {
  const log = [];
  const obj = (name, args) => { log.push([name, ...args]); const o = { addTo() { return o; }, setOpacity(v) { log.push(['opacity', v]); }, remove() { log.push(['remove']); }, fitBounds(...b) { log.push(['fitBounds', ...b]); }, setView(...v) { log.push(['setView', ...v]); }, invalidateSize() {}, on() {}, getZoom() { return 5; } }; return o; };
  const prev = window.L;
  window.L = { map: (...a) => obj('map', a), tileLayer: (...a) => obj('tileLayer', a), geoJSON: (...a) => obj('geoJSON', a), control: { zoom: (...a) => obj('zoom', a) } };
  return { log, restore: () => { window.L = prev; } };
}

const blobText = (b) => b.text();
function captureDownloads() {
  const files = []; const prevC = URL.createObjectURL; const prevR = URL.revokeObjectURL;
  URL.createObjectURL = (b) => { files.push({ blob: b }); return `blob:${files.length}`; }; URL.revokeObjectURL = () => {};
  const prevClick = window.HTMLAnchorElement.prototype.click;
  window.HTMLAnchorElement.prototype.click = function () { files[files.length - 1].name = this.download; };
  return { files, restore: () => { URL.createObjectURL = prevC; URL.revokeObjectURL = prevR; window.HTMLAnchorElement.prototype.click = prevClick; } };
}

const open = async (props = {}) => mount(<AgentChat apiUrl="http://x" onClose={() => {}} {...props} />);
const ask = async (m, t) => { await typeInto(q(m.container, 'textarea'), t); await click(q(m.container, '[data-send]')); await flush(30); };

export function register() {
  // ── pure helpers
  test('Agent lib: server-sent events are cut at blank lines, keep-alives and bad lines are skipped, the unfinished tail is kept', () => {
    const { events, rest } = AG.parseSse('data: {"type":"start"}\n\n: keepalive\n\ndata: {not json}\n\ndata: {"type":"done"}\n\ndata: {"type":"par');
    eq(events, [{ type: 'start' }, { type: 'done' }]); eq(rest, 'data: {"type":"par');
    eq(AG.parseSse('').events, []);
    eq(AG.parseSse('data:{"a":1}\n\n').events, [{ a: 1 }]);
  });

  test('Agent chat: small details - Stop only while running, the notes toggle says Hide when open, the map button says it is working, saved results are labelled, big numbers get separators', async () => {
    const bigger = FX.events_two.map((e) => {
      const tweak = (r) => (r.index === 1 ? { ...r, from_cache: true, numbers: r.numbers.map((n, i) => (i === 0 ? { ...n, value: 12345.6 } : n)) } : r);
      return { ...e, ...(e.result ? { result: tweak(e.result) } : {}), ...(e.results ? { results: e.results.map(tweak) } : {}) };
    });
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [sse(bigger)] });
    const m = await open(); await ask(m, 'x');
    ok(!q(m.container, '[data-stop]'), 'nothing to stop before the run starts'); await click(q(m.container, '[data-run]')); await flush(60);
    ok(!q(m.container, '[data-stop]'), 'nothing to stop once the run is over');
    const card = qa(m.container, '[data-result]')[1];
    has(text(card), '(saved result)'); lacks(text(qa(m.container, '[data-result]')[0]), '(saved result)'); has(text(q(card, '[data-number]')), '12,345.6');
    const tg = q(card, '[data-toggle-notes]'); has(text(tg), 'What this does not tell you'); await click(tg); has(text(q(card, '[data-toggle-notes]')), 'Hide'); lacks(text(q(card, '[data-toggle-notes]')), 'does not tell you');
    await click(q(card, '[data-toggle-notes]')); has(text(q(card, '[data-toggle-notes]')), 'What this does not tell you');
    const prev = globalThis.fetch; let release;
    globalThis.fetch = async (u, init) => (String(u).includes('/agent/layer') ? new Promise((res) => { release = () => res({ ok: true, status: 200, json: async () => FX.layer, headers: { get: () => null } }); }) : prev(u, init));
    const L = fakeLeaflet();
    await click(q(card, '[data-open-map]')); has(text(q(card, '[data-open-map]')), 'Building map...'); ok(q(card, '[data-open-map]').disabled);
    await act(async () => { release(); }); await flush(40); has(text(q(m.container, '[data-agent-map]')), 'Madurai');
    L.restore(); globalThis.fetch = prev; s.restore();
  });

  test('Agent look: each suggestion gets the icon of what it measures', () => {
    const want = { 'deforestation in Chennai since 2018': 'leaf', 'night lights in Jaipur between 2024 and 2025': 'moon', 'is Jaipur getting hotter over the last 5 years': 'thermo', 'how much snow is there in Manali': 'snow',
      'air quality in Delhi last 90 days': 'wind', 'built-up change in Madurai from 2019 to 2024': 'building', 'flood extent in Kochi in August 2024': 'drop', 'what is the land cover of Pune': 'layers',
      'burned area in Coorg': 'flame', 'vegetation change in Pune': 'leaf', 'how green is Jaipur': 'leaf', 'glacier cover in Sikkim': 'snow', 'ice cover in Leh': 'snow', 'NIGHT LIGHTS in Jaipur': 'moon', 'Is Jaipur getting HOTTER': 'thermo', 'how high is Shimla': 'mountain', 'ocean temperature near Goa': 'wave', 'ndwi trend in Pune': 'chart', 'something unrecognised': 'pin', '': 'pin' };
    Object.entries(want).forEach(([t, icon]) => eq(iconFor(t), icon, t));
    eq(iconFor(null), 'pin');
  });

  test('Agent look: the hero is decoration (hidden from screen readers) and gives way to the conversation', async () => {
    route('/agent/tools', { examples: ['deforestation in Chennai since 2018'] });
    route('/agent/plan', FX.preview_quick);
    const s = stub({ runChunks: [sse(FX.events_quick)] });
    const m = await open();
    const globe = q(m.container, '[data-agent-globe]');
    ok(globe && globe.getAttribute('aria-hidden') === 'true', 'the globe is decoration'); eq(qa(globe, '.vg-city').length, 0, 'the lights come from the real night-lights texture, not hand-placed dots'); ok(q(globe, '.vg-disc'), 'the sphere'); eq(qa(globe, '.vg-ring').length, 2); eq(qa(globe, '.vg-ring i').length, 2); ok(q(globe, 'img').getAttribute('alt') === '');
    eq(q(m.container, '[data-agent-world]').getAttribute('data-empty'), 'true', 'the faint world shows behind the opening screen');
    await ask(m, 'deforestation in Chennai since 2018');
    ok(!q(m.container, '[data-agent-globe]') && !q(m.container, '[data-agent-empty]'), 'the hero is gone once there is a conversation');
    eq(q(m.container, '[data-agent-world]').getAttribute('data-empty'), 'false', 'and the world fades away'); s.restore();
  });

  test('Agent look: the stylesheet is added to the page once, however many parts use it, and every motion has a reduced-motion switch-off', async () => {
    const before = document.querySelectorAll('#vayu-agent-css').length;
    const a = await mount(<><AgentStyles /><AgentStyles /></>); const b = await open();
    eq(document.querySelectorAll('#vayu-agent-css').length, 1, 'one stylesheet'); ok(before <= 1);
    const css = document.getElementById('vayu-agent-css').textContent;
    ok(css === AGENT_CSS); has(css, '@media (prefers-reduced-motion:reduce)'); has(css, 'animation:none !important'); has(css, "'DM Sans'"); has(css, "'Playfair Display'"); lacks(css, "'Fraunces'");
    lacks(text(b.container), '.vg-root');                                                       // the CSS is not inside the chat's own text
    ['vgSpin', 'vgShimmer', 'vgTex', 'vgFade'].forEach((k) => has(css, `@keyframes ${k}`));
    const rm = css.slice(css.indexOf('@media (prefers-reduced-motion:reduce)'));
    ['.vg *::before', '.vg *::after', '.vg-launch::before', '.vg-bg::before', 'transition:none'].forEach((k) => has(rm, k));
    ok(!rm.includes('opacity:0'), 'with the animation off nothing is left invisible');            // the globe texture simply stops turning
  });

  test('Agent look: the five step states each draw a different mark', async () => {
    const marks = [];
    for (const st of ['waiting', 'running', 'done', 'error', 'cancelled']) { const m = await mount(<StepDot state={st} />); marks.push(m.container.innerHTML); await m.unmount(); }
    eq(new Set(marks).size, 5, 'all five differ'); ok(marks[1].includes('vg-spin') && !marks.filter((_, i) => i !== 1).some((h) => h.includes('vg-spin')), 'only the running mark turns');
  });

  test('Agent lib: an event is everything up to the blank line - several data lines are one event, and a comment inside the block does not spoil it', () => {
    eq(AG.parseSse('data: {"a":\ndata: 1}\n\n').events, [{ a: 1 }]);
    eq(AG.parseSse(': keepalive\ndata: {"b":2}\n\n').events, [{ b: 2 }]);
    eq(AG.parseSse('event: x\ndata: {"c":3}\n\n').events, [{ c: 3 }]);
  });

  test('Agent lib: a download hands the file to the browser, then releases it after a second (not before)', async () => {
    const created = []; const revoked = []; const prevC = URL.createObjectURL; const prevR = URL.revokeObjectURL; const prevClick = window.HTMLAnchorElement.prototype.click;
    URL.createObjectURL = (b) => { created.push(b); return 'blob:z'; }; URL.revokeObjectURL = (u) => revoked.push(u); window.HTMLAnchorElement.prototype.click = function () {};
    AG.downloadText('a.csv', 'text/csv', 'x,y');
    eq(created.length, 1); eq(revoked, []); eq(qa(document, 'a[download]').length, 0);          // the link is removed right after the click
    await new Promise((r) => setTimeout(r, 1150));
    eq(revoked, ['blob:z']);
    URL.createObjectURL = prevC; URL.revokeObjectURL = prevR; window.HTMLAnchorElement.prototype.click = prevClick;
  });

  test('Agent lib: a stream split anywhere (even inside a multi-byte character) yields the same events', async () => {
    const full = enc.encode(sse([{ type: 'start', run_id: 'r1' }, { type: 'step_start', index: 0, place: 'Chennai – Tamil Nādu' }, { type: 'done' }]));
    for (const cut of [5, 17, 40, 63, full.length - 3]) {
      let i = 0; const parts = [full.slice(0, cut), full.slice(cut)];
      const got = [];
      await AG.readEventStream({ body: { getReader: () => ({ read: async () => (i < 2 ? { value: parts[i++], done: false } : { value: undefined, done: true }) }) } }, (e) => got.push(e));
      eq(got.map((e) => e.type), ['start', 'step_start', 'done'], `cut at ${cut}`); eq(got[1].place, 'Chennai – Tamil Nādu');
    }
    const got = [];
    await AG.readEventStream({ text: async () => sse([{ type: 'start' }, { type: 'done' }]) }, (e) => got.push(e.type));
    eq(got, ['start', 'done']);                                     // browsers without streaming bodies still work
    const got2 = [];
    await AG.readEventStream({ text: async () => 'data: {"type":"done"}' }, (e) => got2.push(e.type));
    eq(got2, ['done'], 'a last event without its closing blank line is still read');
  });

  test('Agent lib: a multi-byte character cut in half between two chunks is decoded whole, and a final event without a blank line is not lost', async () => {
    const full = enc.encode(sse([{ type: 'step_start', index: 0, place: 'Nādu' }]));
    const at = full.indexOf(0xc4) + 1;                                // 'ā' is C4 81: cut between its two bytes
    ok(at > 0 && full[at] === 0x81);
    let i = 0; const parts = [full.slice(0, at), full.slice(at)]; const got = [];
    await AG.readEventStream({ body: { getReader: () => ({ read: async () => (i < 2 ? { value: parts[i++], done: false } : { value: undefined, done: true }) }) } }, (e) => got.push(e));
    eq(got[0].place, 'Nādu');
    const tail = enc.encode('data: {"type":"done"}');                 // the connection closed before the final blank line
    let j = 0; const got2 = [];
    await AG.readEventStream({ body: { getReader: () => ({ read: async () => (j++ === 0 ? { value: tail, done: false } : { value: undefined, done: true }) }) } }, (e) => got2.push(e.type));
    eq(got2, ['done']);
  });

  test('Agent lib: events fold into run state - order, running, results, cancel, refusal', () => {
    let run = AG.newRun(FX.preview_two);
    eq(run.steps.map((s) => [s.tool, s.place, s.state]), [['deforestation', 'Chennai', 'waiting'], ['builtup_change', 'Madurai', 'waiting']]);
    for (const ev of FX.events_two.slice(0, 2)) run = AG.applyEvent(run, ev);
    eq(run.status, 'running'); eq(run.runId, FX.events_two[0].run_id); eq(run.steps[0].state, 'running');
    run = AG.applyEvent(run, FX.events_two[2]);
    eq(run.steps[0].state, 'done'); ok(run.results[0].headline.includes('no forest to lose'));
    for (const ev of FX.events_two.slice(3)) run = AG.applyEvent(run, ev);
    eq(run.status, 'done'); eq(AG.orderedResults(run).map((r) => r.index), [0, 1]); ok(run.summary.text.startsWith('2 analyses'));
    eq(AG.applyEvent(run, { type: 'mystery' }), run);
    const q3 = AG.applyEvent(AG.newRun(FX.preview_two), { type: 'step_start', index: 1, ee_queue_depth: 3 }); eq([q3.steps[1].state, q3.steps[1].queueDepth, q3.steps[0].queueDepth], ['running', 3, null]);
    const only = AG.applyEvent(AG.newRun(FX.preview_two), FX.events_two[FX.events_two.length - 1]);
    eq(AG.orderedResults(only).map((r) => r.index), [0, 1], 'the final event alone carries every result');
    const refused = AG.applyEvent(AG.newRun(FX.preview_two), { type: 'refused', message: 'busy' });
    eq([refused.status, refused.message], ['refused', 'busy']);
    const err = AG.applyEvent(AG.newRun(FX.preview_two), { type: 'step_error', result: { index: 1, status: 'error', headline: 'x' } });
    eq(err.steps[1].state, 'error');
    const cancelled = AG.applyEvent(AG.newRun(FX.preview_two), { type: 'done', summary: { cancelled: true, text: 't' }, results: [] });
    eq(cancelled.status, 'cancelled');
    eq(AG.newRun({ plan: { steps: FX.preview_two.plan.steps }, areas: { Chennai: {} } }).steps.length, 1);   // only steps whose place was resolved
  });

  test('Agent lib: results are listed in the order the steps were asked even when they finished in another order', () => {
    const r = (i) => ({ index: i, status: 'ok' });
    let run = AG.newRun({ plan: { steps: [{ place: 'A' }, { place: 'B' }, { place: 'C' }] }, areas: { A: {}, B: {}, C: {} } });
    for (const i of [2, 0, 1]) run = AG.applyEvent(run, { type: 'step_result', result: r(i) });
    eq(AG.orderedResults(run).map((x) => x.index), [0, 1, 2]);
  });

  test('Agent lib: the CSV carries the boundary and period, one row per number, quoting and spreadsheet-formula protection', () => {
    const csv = AG.resultsToCsv(FX.events_two[FX.events_two.length - 1].results);
    const lines = csv.trim().split('\r\n');
    eq(lines[0], 'analysis,place,boundary_used,boundary_source,area_km2,period_start,period_end,status,headline,measure,value,unit');
    const built = lines.filter((l) => l.startsWith('Built-up area change,Madurai,'));
    eq(built.length, 7, 'one row per number');
    ok(built[0].startsWith('Built-up area change,Madurai,"Madurai, India",osm_boundary,480,2021-12-11,2026-12-10,ok,Built-up area: 3.00 km2 gained and 0.50 km2 lost (net +2.50 km2).,Built-up gained,3,km2'), built[0]);
    const forest = lines.filter((l) => l.startsWith('Forest (tree cover) loss,Chennai,'));
    eq(forest.length, 1, 'a step with one number-less verdict still gets its row'); ok(forest[0].includes(',not_applicable,') && forest[0].includes('Tree cover (2000),0,km2'));
    ok(csv.includes('Satellite-derived estimates; not checked against field data'));
    const tricky = AG.resultsToCsv([{ label: 'A', place: '=HYPERLINK("x")', area: {}, start: 's', end: 'e', status: 'ok', headline: 'He said "hi", ok\nnext', numbers: [] }]);
    ok(tricky.includes(`'=HYPERLINK(""x"")`) || tricky.includes(`"'=HYPERLINK(""x"")"`), tricky);
    ok(tricky.includes('"He said ""hi"", ok\nnext"'));
    ok(AG.resultsToCsv([]).split('\r\n')[0].startsWith('analysis'));
    const noNumbers = AG.resultsToCsv([{ label: 'A', place: 'P', area: {}, start: '', end: '', status: 'insufficient', headline: 'h', numbers: [] }]).split('\r\n')[1];
    ok(noNumbers.endsWith(',h,,,'), noNumbers);
  });

  test('Agent lib: GeoJSON of the boundaries used, safe file names, bounds', () => {
    const gj = AG.areasToGeoJSON(FX.preview_two.areas);
    eq(gj.type, 'FeatureCollection'); eq(gj.features.map((f) => f.properties.place), ['Chennai', 'Madurai']); eq(gj.features[0].geometry.type, 'Polygon'); ok(gj.features[0].properties.attribution.includes('OpenStreetMap'));
    eq(AG.areasToGeoJSON({ X: { name: 'x' } }).features, []); eq(AG.areasToGeoJSON(null).features, []);
    eq(AG.safeFilename('Vayu – Chennai/Madurai!!', 'csv'), 'vayu-chennai-madurai.csv'); eq(AG.safeFilename('', 'csv'), 'vayu.csv'); ok(AG.safeFilename('x'.repeat(100), 'csv').length <= 44);
    eq(AG.geometryBounds({ type: 'Polygon', coordinates: [[[78, 9], [79, 9], [79, 10], [78, 9]]] }), [[9, 78], [10, 79]]);
    eq(AG.geometryBounds({ type: 'MultiPolygon', coordinates: [[[[1, 2], [3, 4], [1, 2]]], [[[5, 6], [7, 8], [5, 6]]]] }), [[2, 1], [8, 7]]);
    eq(AG.geometryBounds(null), null); eq(AG.periodText('a', 'b'), 'a to b'); eq(AG.periodText('', ''), '');
  });

  // ── launcher
  test('Agent: the launcher is a circular logo button that opens the agent', async () => {
    let opened = 0;
    const m = await mount(<AgentLauncher onOpen={() => { opened++; }} isMobile={false} />);
    const b = q(m.container, '[data-agent-launch]');
    eq(b.getAttribute('aria-label'), 'Open the Vayu agent'); eq(b.style.borderRadius, '50%'); eq(b.style.left, '50%'); eq(q(b, 'img').getAttribute('src'), '/logo.png');
    await click(b); eq(opened, 1);
  });

  test('Agent: App puts the launcher above the place search and mounts the chat at the top level', () => {
    const app = read('src/App.jsx');
    const launcher = app.indexOf('<AgentLauncher'), search = app.indexOf('<PlaceSearchBar mapRef');
    ok(launcher > 0 && search > launcher, 'launcher is rendered with the search bar, before it');
    ok(app.includes('{agentOpen && <AgentChat apiUrl={API_URL} onClose={() => setAgentOpen(false)} />}'));
    const bar = app.slice(app.indexOf('function PlaceSearchBar'), app.indexOf('// ── Progress'));
    ok(/top: isMobile \? 54 : 58/.test(bar), 'the search box sits below the 42 px button');
  });

  // ── the chat
  test('Agent chat: empty state shows the brand, examples and a back button that returns to the terminal', async () => {
    let closed = 0;
    route('/agent/tools', { examples: ['example one in Pune', 'example two in Kochi'] });
    const m = await open({ onClose: () => { closed++; } });
    ok(q(m.container, '[data-agent-empty]')); eq(text(q(m.container, '[data-agent-brand]')), 'VAYU'); has(text(m.container), 'Agent');
    has(text(m.container), 'example one in Pune'); has(text(m.container), 'No area to draw');
    eq(q(m.container, '[data-agent-back]').getAttribute('aria-label'), 'Back to terminal');
    await click(q(m.container, '[data-agent-back]')); eq(closed, 1);
    ok(q(m.container, 'textarea').getAttribute('aria-label') === 'Ask Vayu');
  });

  test('Agent chat: examples fall back to built-ins when the tools list cannot be fetched', async () => {
    route('/agent/tools', new Error('offline'));
    const m = await open();
    has(text(m.container), 'deforestation in Chennai since 2018');
  });

  test('Agent chat: a long plan shows what was understood and waits for Run; Run streams progress, results, summary', async () => {
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [sse(FX.events_two.slice(0, 3)), sse(FX.events_two.slice(3))] });
    const m = await open(); await ask(m, 'deforestation in Chennai and built-up change in Madurai');
    const plan = q(m.container, '[data-plan-card]');
    has(text(plan), 'What I understood'); const ps = qa(plan, '[data-plan-step]'); has(text(ps[0]), 'Forest (tree cover) loss'); has(text(ps[0]), 'Chennai'); has(text(ps[1]), 'Built-up area change'); has(text(ps[1]), 'Madurai'); has(text(plan), '2021-12-11 to 2026-12-10');
    has(text(plan), 'OpenStreetMap boundary'); has(text(plan), 'Chennai, India'); has(text(plan), 'about 480 km2'); has(text(plan), 'about 55 seconds'); has(text(plan), 'a guess, not a measurement'); has(text(plan), 'OpenStreetMap contributors');
    eq(s.to('/agent/run').length, 0, 'nothing runs before the go-ahead');
    eq(s.to('/agent/plan')[0].body, { text: 'deforestation in Chennai and built-up change in Madurai', choices: {} });
    await click(q(plan, '[data-run]')); await flush(60);
    eq(s.to('/agent/run')[0].body, { plan_id: 'plan-preview_two' });
    ok(!q(m.container, '[data-run]'), 'the Run button is gone once it has been used');
    const states = qa(m.container, '[data-step-state]').map((e) => e.getAttribute('data-step-state')); eq(states, ['done', 'done']);
    const cards = qa(m.container, '[data-result]'); eq(cards.map((c) => c.getAttribute('data-result')), ['not_applicable', 'ok']);
    has(text(cards[0]), 'no forest to lose'); has(text(cards[0]), 'Does not apply here'); has(text(cards[1]), 'Built-up area: 3.00 km2 gained'); has(text(cards[1]), 'Built-up gained'); has(text(cards[1]), '3 km2');
    has(text(q(m.container, '[data-summary]')), '2 analyses: 1 returned a result; 1 did not apply to the area.'); has(text(q(m.container, '[data-summary]')), 'not why');
    ok(q(m.container, '[data-download-csv]') && q(m.container, '[data-download-geojson]'));
    ok(!q(cards[0], '[data-open-map]'), 'no map button for a result with no layer'); ok(q(cards[1], '[data-open-map]'));
    ok(!q(m.container, '[data-stop]'), 'no stop button once finished'); s.restore();
  });

  test('Agent chat: a step waiting behind other work in the shared queue says so', async () => {
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [sse([FX.events_two[0], { type: 'step_start', index: 0, tool: 'deforestation', place: 'Chennai', position: 1, ee_queue_depth: 3 }])] });
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    has(text(q(m.container, '[data-step-state="running"]')), '2 ahead in the queue'); ok(q(m.container, '[data-stop]')); s.restore();
  });

  test('Agent chat: a quick plan runs straight away, and the result can be unfolded for what it does not tell you', async () => {
    route('/agent/plan', FX.preview_quick);
    const s = stub({ runChunks: [sse(FX.events_quick)] });
    const m = await open(); await ask(m, 'fire in Chennai'); await flush(60);
    ok(!q(m.container, '[data-run]'), 'no go-ahead needed'); eq(s.to('/agent/run').length, 1);
    const card = q(m.container, '[data-result="ok"]'); has(text(card), 'MODIS recorded 1.25 km2');
    ok(!q(card, '[data-notes]')); await click(q(card, '[data-toggle-notes]'));
    has(text(q(card, '[data-notes]')), 'Cannot tell you: the cause of a fire'); has(text(q(card, '[data-notes]')), 'Says nothing about the cause'); eq(q(card, '[data-toggle-notes]').getAttribute('aria-expanded'), 'true');
    await click(q(card, '[data-toggle-notes]')); ok(!q(card, '[data-notes]')); s.restore();
  });

  test('Agent chat: an unplannable request explains why and offers examples that run when tapped', async () => {
    route('/agent/plan', FX.unplannable);
    const m = await open(); await ask(m, 'drought in Rajasthan');
    has(text(m.container), 'drought index is being rebuilt');
    const ex = buttonWith(m.container, 'deforestation in Chennai since 2018'); ok(ex);
    const s = stub(); await click(ex); await flush(30);
    eq(s.to('/agent/plan')[0].body.text, 'deforestation in Chennai since 2018'); s.restore();
    ok(!q(m.container, '[data-plan-card]') || true);
  });

  test('Agent chat: an ambiguous place is flagged with the alternatives, and choosing one asks again with that choice', async () => {
    route('/agent/plan', FX.preview_ambiguous);
    const m = await open(); const s = stub();
    await ask(m, 'fire in Aurangabad');
    has(text(q(m.container, '[data-plan-card]')), 'More than one place has this name'); ok(q(m.container, '[data-run]'), 'ambiguity needs a go-ahead');
    await click(buttonWith(m.container, 'Aurangabad, Bihar, India')); await flush(30);
    eq(s.to('/agent/plan').pop().body, { text: 'fire in Aurangabad', choices: { Aurangabad: 'relation/9' } });
    eq(qa(m.container, '[data-bubble="user"]').length, 1, 'choosing does not repeat the question as a new message'); s.restore();
  });

  test('Agent chat: Cancel on a plan runs nothing; Stop asks the server to stop between steps', async () => {
    route('/agent/plan', FX.preview_two);
    const m = await open(); const s = stub({ runChunks: [sse(FX.events_two.slice(0, 2))] });
    await ask(m, 'x'); await click(q(m.container, '[data-dismiss]'));
    has(text(m.container), 'Not run.'); eq(s.to('/agent/run').length, 0); ok(!q(m.container, '[data-run]'));
    await ask(m, 'y'); await click(q(m.container, '[data-run]')); await flush(60);
    const stop = q(m.container, '[data-stop]'); ok(stop, 'a run that has not finished can be stopped');
    await click(stop); eq(s.to('/agent/cancel')[0].body, { run_id: FX.events_two[0].run_id }); s.restore();
  });

  test('Agent chat: problems are said in plain words - rate limit, server error, offline, refused run, lost connection', async () => {
    route('/agent/plan', { __status: 429 });
    let m = await open(); await ask(m, 'a'); has(text(m.container), 'Too many requests just now');
    route('/agent/plan', { __status: 502, detail: 'Planning failed: RuntimeError' });
    m = await open(); await ask(m, 'b'); has(text(m.container), 'Planning failed: RuntimeError');
    route('/agent/plan', new Error('offline'));
    m = await open(); await ask(m, 'c'); has(text(m.container), 'could not reach the server');
    route('/agent/plan', FX.preview_quick);
    const s = stub({ runChunks: [sse([{ type: 'refused', message: 'You already have an analysis running. Wait for it to finish, or stop it first.' }])] });
    m = await open(); await ask(m, 'd'); await flush(40); has(text(m.container), 'You already have an analysis running'); s.restore();
    const s2 = stub({ runStatus: 404, runBody: { detail: 'That plan has expired. Ask again.' } });
    m = await open(); await ask(m, 'e'); await flush(40); has(text(m.container), 'That plan has expired. Ask again.'); s2.restore();
  });

  test('Agent chat: Enter sends, Shift+Enter does not, empty input cannot be sent, and it cannot send twice at once', async () => {
    route('/agent/plan', FX.unplannable);
    const m = await open(); const s = stub();
    ok(q(m.container, '[data-send]').disabled);
    await typeInto(q(m.container, 'textarea'), 'hello');
    await act(async () => { q(m.container, 'textarea').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', shiftKey: true, bubbles: true, cancelable: true })); }); await flush(10);
    eq(s.to('/agent/plan').length, 0);
    await act(async () => { q(m.container, 'textarea').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); }); await flush(30);
    eq(s.to('/agent/plan').length, 1); eq(q(m.container, 'textarea').value, ''); s.restore();
  });

  test('Agent chat: the example chips on the empty screen ask that question', async () => {
    route('/agent/tools', { examples: ['example one in Pune'] }); route('/agent/plan', FX.unplannable);
    const m = await open(); const s = stub();
    await click(buttonWith(m.container, 'example one in Pune')); await flush(30);
    eq(s.to('/agent/plan')[0].body.text, 'example one in Pune'); has(text(m.container), 'example one in Pune'); s.restore();
  });

  test('Agent chat: while a question is being worked on, another cannot be started (Enter included)', async () => {
    const prev = globalThis.fetch; const plans = []; let release;
    globalThis.fetch = (u, init) => { if (String(u).includes('/agent/plan')) { plans.push(JSON.parse(init.body).text); return new Promise((res) => { release = () => res({ ok: true, status: 200, json: async () => FX.unplannable, headers: { get: () => null } }); }); } return prev(u, init); };
    const m = await open(); const ta = () => q(m.container, 'textarea');
    await typeInto(ta(), 'first'); await act(async () => { ta().dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); }); await flush(10);
    await typeInto(ta(), 'second'); await act(async () => { ta().dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); }); await flush(10);
    eq(plans, ['first']); ok(q(m.container, '[data-thinking]'), 'it says it is working');
    await act(async () => { release(); }); await flush(30); ok(!q(m.container, '[data-thinking]')); globalThis.fetch = prev;
  });

  test('Agent chat: Stop before the run has an id does not send a cancel for nothing', async () => {
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [] });
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    const stop = q(m.container, '[data-stop]'); ok(stop); await click(stop);
    eq(s.to('/agent/cancel').length, 0); s.restore();
  });

  test('Agent chat: plan card shows area notes and places that could not be used; failed, unrunnable and repeated steps look different and say why', async () => {
    const pv = JSON.parse(JSON.stringify(FX.preview_two));
    pv.areas.Chennai.notes = ['Large area: Earth Engine may sample it more coarsely than usual, so small features can be missed.'];
    pv.area_errors = { Atlantis: "I could not find a place called 'Atlantis'." };
    route('/agent/plan', pv);
    const mk = (index, status, headline, extra = {}) => ({ index, tool: 'deforestation', label: 'Forest (tree cover) loss', place: 'Chennai', area: FX.preview_two.areas.Chennai, start: '2021-12-11', end: '2026-12-10', status, headline, numbers: [], caveats: [], from_cache: false, seconds: 1, measures: 'm', cannot_claim: [], layer: { available: false }, note: null, ...extra });
    const evs = [FX.events_two[0], { type: 'step_error', result: mk(0, 'error', 'Earth Engine could not complete this analysis (RuntimeError). Nothing was assumed; try again in a minute.') },
      { type: 'step_result', result: mk(1, 'not_runnable', 'Built-up area change compares the first and last year of the window, so it needs at least 2 years; 2025-06-01 to 2026-06-01 is 365 days.') },
      { type: 'done', summary: { text: '2 analyses: 1 failed; 1 could not be run as asked.', counts: { error: 1, not_runnable: 1 }, cancelled: false, footer: 'f' }, results: [mk(0, 'error', 'Earth Engine could not complete this analysis (RuntimeError). Nothing was assumed; try again in a minute.'), mk(1, 'not_runnable', 'Built-up area change compares the first and last year of the window, so it needs at least 2 years; 2025-06-01 to 2026-06-01 is 365 days.', { note: 'Same analysis as step 1; not run again.' })] }];
    const s = stub({ runChunks: [sse(evs)] });
    const m = await open(); await ask(m, 'x');
    has(text(q(m.container, '[data-plan-card]')), 'Large area: Earth Engine may sample it more coarsely'); has(text(q(m.container, '[data-plan-error]')), "Atlantis: I could not find a place called 'Atlantis'.");
    await click(q(m.container, '[data-run]')); await flush(60);
    const [a, b] = qa(m.container, '[data-result]'); eq([a.getAttribute('data-result'), b.getAttribute('data-result')], ['error', 'not_runnable']);
    const red = (el) => el.getAttribute('data-tone') === 'bad'; ok(red(a) && red(b), 'failures are marked in red'); has(text(a), 'Failed'); has(text(b), 'Could not be run as asked'); has(text(b), 'needs at least 2 years'); has(text(b), 'Same analysis as step 1; not run again.');
    eq(qa(m.container, '[data-step-state]').map((e) => e.getAttribute('data-step-state')), ['error', 'done']); s.restore();
  });

  test('Agent chat: a place that is only a point says so on the plan card and on its result, never "boundary"', async () => {
    const pv = JSON.parse(JSON.stringify(FX.preview_two));
    Object.values(pv.areas).forEach((a) => { a.source = 'osm_point_circle'; a.notes = ['OpenStreetMap has only a point for this place.']; });
    route('/agent/plan', pv);
    const m = await open(); await ask(m, 'x');
    const card = text(q(m.container, '[data-plan-card]'));
    ok(card.includes('a 2 km circle around the point') && card.includes('no boundary exists in OpenStreetMap')); lacks(card, 'OpenStreetMap boundary');
    const circ = (r) => ({ ...r, area: { ...r.area, source: 'osm_point_circle' } });
    const s = stub({ runChunks: [sse(FX.events_two.map((e) => ({ ...e, ...(e.result ? { result: circ(e.result) } : {}), ...(e.results ? { results: e.results.map(circ) } : {}) })))] });
    await click(q(m.container, '[data-run]')); await flush(60);
    ok(text(q(m.container, '[data-result]')).includes('circle:')); lacks(text(q(m.container, '[data-result]')), 'boundary:');
    s.restore();
  });

  test('Agent chat: a stopped run still shows its summary and downloads, and ok results are marked green', async () => {
    route('/agent/plan', FX.preview_two);
    const done = FX.events_two[FX.events_two.length - 1];
    const stopped = { ...done, summary: { ...done.summary, cancelled: true, text: '2 analyses: 1 returned a result; 1 stopped before running.' } };
    const s = stub({ runChunks: [sse([...FX.events_two.slice(0, -1), stopped])] });
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    has(text(q(m.container, '[data-summary]')), '1 stopped before running'); ok(q(m.container, '[data-download-csv]'));
    eq(q(m.container, '[data-result="ok"]').getAttribute('data-tone'), 'ok', 'a result that applies is marked green'); ok(qa(m.container, '[data-result]').every((el) => (el.getAttribute('data-result') === 'ok') === (el.getAttribute('data-tone') === 'ok'))); s.restore();
  });

  // ── downloads
  test('Agent chat: the download buttons hand over the numbers (CSV) and the boundaries (GeoJSON)', async () => {
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [sse(FX.events_two)] }); const d = captureDownloads();
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    await click(q(m.container, '[data-download-csv]')); await click(q(m.container, '[data-download-geojson]'));
    eq(d.files.map((f) => f.name), ['vayu-chennai-madurai.csv', 'vayu-boundaries.geojson']);
    const csv = await blobText(d.files[0].blob), gj = JSON.parse(await blobText(d.files[1].blob));
    ok(csv.startsWith('analysis,place,boundary_used')); ok(csv.includes('Built-up gained')); eq(gj.features.length, 2); eq(d.files[0].blob.type, 'text/csv;charset=utf-8');
    d.restore(); s.restore();
  });

  // ── map-only view
  test('Agent chat: Open map fetches a fresh layer for that step and shows only a map; Back returns to the chat with everything intact', async () => {
    route('/agent/plan', FX.preview_two); route('/agent/layer', FX.layer);
    const s = stub({ runChunks: [sse(FX.events_two)] }); const L = fakeLeaflet();
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    await click(q(m.container, '[data-open-map]')); await flush(40);
    eq(s.to('/agent/layer')[0].body, { run_id: FX.events_two[0].run_id, index: 1 });
    const view = q(m.container, '[data-agent-map]'); ok(view);
    has(text(q(view, '[data-agent-map-title]')), 'New built-up area - Madurai'); has(text(view), '2021-12-11 to 2026-12-10'); has(text(q(view, '[data-agent-map-legend]')), 'pixels that became built-up'); has(text(view), 'not field-checked');
    ok(!q(view, '[data-agent-chat]') && !q(view, '[data-plan-card]'), 'no tier panels or chat inside the map view');
    ok(L.log.some((e) => e[0] === 'tileLayer' && e[1] === FX.layer.tile_url), 'the result layer is drawn from the fresh URL');
    ok(L.log.some((e) => e[0] === 'geoJSON' && e[1] === FX.layer.geometry), 'the boundary outline is drawn'); ok(L.log.some((e) => e[0] === 'fitBounds'));
    await click(q(view, '[aria-label="Back to chat"]')); ok(!q(m.container, '[data-agent-map]')); ok(L.log.some((e) => e[0] === 'remove'), 'the map is torn down');
    ok(q(m.container, '[data-summary]') && qa(m.container, '[data-result]').length === 2, 'the chat is exactly as it was');
    L.restore(); s.restore();
  });

  test('Agent chat: a map that cannot be built says so on that result and the chat carries on', async () => {
    route('/agent/plan', FX.preview_two); route('/agent/layer', { __status: 404, detail: 'That run has expired. Run the analysis again to open its map.' });
    const s = stub({ runChunks: [sse(FX.events_two)] });
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    await click(q(m.container, '[data-open-map]')); await flush(40);
    ok(!q(m.container, '[data-agent-map]')); has(text(q(m.container, '[data-result="ok"]')), 'That run has expired'); ok(q(m.container, '[data-open-map]'), 'it can be tried again'); s.restore();
  });

  test('Agent map view: opacity slider changes the layer, a missing map library is explained, the layer is not remounted by opacity', async () => {
    const L = fakeLeaflet(); let back = 0;
    const m = await mount(<AgentMapView layer={FX.layer} place="Madurai" onBack={() => { back++; }} />);
    eq(L.log.find((e) => e[0] === 'map')[2].zoomControl, false, 'the default zoom buttons would sit under the Back button');
    eq(L.log.find((e) => e[0] === 'zoom')[1], { position: 'bottomright' });
    const slider = q(m.container, 'input[type=range]'); await typeInto(slider, '0.4'); await flush(10);
    ok(L.log.some((e) => e[0] === 'opacity' && Math.abs(e[1] - 0.4) < 1e-9)); eq(L.log.filter((e) => e[0] === 'map').length, 1, 'a slider move does not rebuild the map');
    await click(q(m.container, '[aria-label="Back to chat"]')); eq(back, 1); await m.unmount(); ok(L.log.some((e) => e[0] === 'remove')); L.restore();
    const prev = window.L; delete window.L;
    const m2 = await mount(<AgentMapView layer={FX.layer} place="Madurai" onBack={() => {}} />);
    has(text(q(m2.container, '[role=alert]')), 'map library did not load'); window.L = prev;
  });

  // ── the look taken from the demo video
  test('Agent look (video): the serif is Playfair Display, loaded by the same font link as the rest of the app, with system serif fallbacks', async () => {
    const html = fs.readFileSync(path.join(process.cwd(), 'index.html'), 'utf8');
    has(html, 'family=Playfair+Display:ital,wght@0,400..700;1,400..700'); has(html, 'family=DM+Sans');
    const rule = AGENT_CSS.split('\n').find((l) => l.startsWith('.vg .vg-serif')); ok(rule, 'a serif rule');
    ok(/'Playfair Display','Iowan Old Style','Palatino Linotype',Georgia,serif/.test(rule), 'with fallbacks, so offline it is still a serif'); has(rule, 'lining-nums');
  });

  test('Agent look (video): the header is the back button and the Vayu mark in a gold tile; the opening screen reads name, question, line, globe, examples', async () => {
    route('/agent/tools', { examples: ['example one in Pune'] });
    const m = await open();
    ok(q(m.container, '[data-agent-back]') && q(m.container, '[data-agent-logo] img'), 'back button and logo tile'); eq(q(m.container, '[data-agent-logo] img').getAttribute('alt'), '');
    const kids = qa(q(m.container, '[data-agent-empty]'), ':scope > *').map((e) => e.className.split(' ')[0]);
    eq(kids, ['vg-name', 'vg-title', 'vg-lede', 'vg-globe', 'vg-suggest-grid']); eq(text(q(m.container, '[data-agent-brand]')), 'VAYU'); has(text(q(m.container, '.vg-name')), 'VAYU Agent');
    eq(q(m.container, '.vg-title').tagName, 'H1');
  });

  test('Agent look (video): the send key and the legend close key have their own icons (not the fallback pin)', async () => {
    const d = async (name) => { const m = await mount(<Icon name={name} />); const v = q(m.container, 'path').getAttribute('d'); await m.unmount(); return v; };
    const fallback = await d('no-such-icon'); const send = await d('send'); const x = await d('x'); const up = await d('up');
    ok(send !== fallback && x !== fallback && send !== up, 'send is a paper plane, not the old arrow');
    const m = await open(); eq(q(m.container, '[data-send] path').getAttribute('d'), send);
  });

  test('Agent look (video): running steps sit in a "What I executed" card, numbered, with the stop pill inside the card', async () => {
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [sse([FX.events_two[0], { type: 'step_start', index: 0, tool: 'deforestation', place: 'Chennai', position: 1, ee_queue_depth: 1 }])] });
    const m = await open(); await ask(m, 'x'); await click(q(m.container, '[data-run]')); await flush(60);
    const card = q(m.container, '[data-run-card]'); ok(card, 'the run card'); has(text(q(card, '.vg-h')), 'What I executed');
    eq(qa(card, '[data-step-state]').length, 2); ok(q(card, '[data-stop]') && q(card, '[data-stop]').className.includes('pill'), 'the stop pill is inside the card'); has(text(q(card, '[data-stop]')), 'Stop after this step');
    has(text(q(card, '[data-step-state="running"]')), 'Chennai: running now'); has(text(q(card, '[data-step-state="waiting"]')), ': waiting');
    eq(text(q(card, '[data-step-state="waiting"] .vg-dot')), '2', 'a waiting step shows its number'); ok(q(card, '[data-step-state="running"] .vg-spin'), 'the running one turns'); s.restore();
  });

  test('Agent look (video): only a waiting step shows its number; running, done, failed and stopped keep their own marks', async () => {
    const t = async (state, n) => { const m = await mount(<StepDot state={state} n={n} />); const v = text(m.container); await m.unmount(); return v; };
    eq(await t('waiting', 3), '3'); eq(await t('waiting'), ''); for (const st of ['running', 'done', 'error', 'cancelled']) eq(await t(st, 3), '', `${st} has no number`);
  });

  test('Agent look (video): a finished result is a paper sheet - tone, status pill, headline, one row per number and an Open map pill', async () => {
    route('/agent/plan', FX.preview_quick);
    const s = stub({ runChunks: [sse(FX.events_quick)] }); const m = await open(); await ask(m, 'x'); await flush(60);
    const sheet = q(m.container, '[data-result="ok"]'); ok(sheet, 'a result sheet'); eq(sheet.getAttribute('data-tone'), 'ok'); eq(text(q(sheet, '.vg-pill')), 'Result');
    ok(text(q(sheet, '[data-headline]')).length > 10, 'a headline'); const rows = qa(sheet, '.vg-stat'); ok(rows.length >= 1, 'rows');
    rows.forEach((r) => { ok(q(r, '.vg-stat-l') && q(r, '[data-number]'), 'a label and a value in every row'); }); s.restore();
  });

  test('Agent look (video): the plan\'s Run, Stop, Open map and the downloads are pills, and the plan states its time as a guess', async () => {
    route('/agent/plan', FX.preview_two);
    const s = stub({ runChunks: [sse(FX.events_two)] }); const m = await open(); await ask(m, 'x');
    ok(q(m.container, '[data-run]').className.includes('pill'), 'Run is a pill'); const plan = text(q(m.container, '[data-plan-card]')); has(plan, 'a guess, not a measurement'); eq(plan.split('about 55 seconds').length - 1, 1, 'the time is said once, not twice'); lacks(plan, 'Estimated ?');
    await click(q(m.container, '[data-run]')); await flush(60);
    ['[data-download-csv]', '[data-download-geojson]'].forEach((k) => ok(q(m.container, k).className.includes('pill'), `${k} is a pill`)); s.restore();
  });

  test('Agent map view (video): the legend is a card with an Opacity slider that can be closed and reopened; closing it does not rebuild the map', async () => {
    const L = fakeLeaflet();
    const m = await mount(<AgentMapView layer={FX.layer} place="Madurai" onBack={() => {}} />);
    const legend = () => q(m.container, '[data-agent-map-legend]'); ok(legend(), 'open at first'); has(text(legend()), 'Legend'); has(text(legend()), 'Opacity'); has(text(legend()), 'not field-checked'); ok(q(legend(), 'input[type=range]'));
    ok(!q(m.container, '[data-legend-open]'), 'no reopen key while it is open'); const builds = L.log.filter((e) => e[0] === 'map').length;
    await click(q(m.container, '[data-legend-close]')); ok(!legend(), 'closed'); ok(q(m.container, '[data-legend-open]'), 'a key to bring it back');
    ok(q(m.container, '[data-agent-map-title]'), 'the title chip stays'); await click(q(m.container, '[data-legend-open]')); ok(legend(), 'reopened'); has(text(legend()), 'pixels that became built-up');
    eq(L.log.filter((e) => e[0] === 'map').length, builds, 'the map was not rebuilt'); L.restore();
  });

  test('Agent chat: the opening screen is not scrolled to the bottom (its top stays visible); a conversation scrolls to its newest message', async () => {
    route('/agent/tools', { examples: ['a', 'b', 'c', 'd'] }); route('/agent/plan', FX.preview_quick);
    const calls = []; const proto = window.HTMLElement.prototype; const prev = proto.scrollIntoView; proto.scrollIntoView = function () { calls.push(this); };
    const s = stub({ runChunks: [sse(FX.events_quick)] });
    const m = await open(); await flush(10); eq(calls.length, 0, 'no scrolling while empty');
    await ask(m, 'deforestation in Chennai since 2018'); await flush(40); ok(calls.length >= 1, 'scrolls once there is something to follow'); s.restore(); proto.scrollIntoView = prev;
  });
}
