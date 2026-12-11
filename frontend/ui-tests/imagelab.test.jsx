import React, { useState } from 'react';
import { act } from 'react';
import fs from 'node:fs';
import path from 'node:path';
import { test, mount, flush, click, typeInto, route, text, q, qa, eq, ok, has, lacks } from './harness.jsx';
import ImageLabPanel from '../src/components/ImageLabPanel.jsx';
import Histogram from '../src/components/Histogram.jsx';
import SpectrumChart from '../src/components/SpectrumChart.jsx';
import ResizeHandle from '../src/components/ResizeHandle.jsx';
import SpectraIntelBar from '../src/components/SpectraIntelBar.jsx';
import { usePersistentSize, readSize } from '../src/hooks/usePersistentSize.js';
import * as IL from '../src/lib/imageLab.js';
import FX from './fixtures/image_lab.json';

const read = (p) => fs.readFileSync(path.join(process.cwd(), p), 'utf8');
const AOI = { type: 'Polygon', coordinates: [[[75, 26], [75.001, 26], [75.001, 26.001], [75, 26]]] };
const near = (a, b, tol = 1e-9, msg) => ok(Math.abs(a - b) <= tol, `${msg || 'not close'}: ${a} vs ${b}`);

// ── event helpers
const ptr = (type, x, y = 0) => new window.MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 });
const fire = async (el, ev) => { await act(async () => { el.dispatchEvent(ev); }); };
const blurWith = async (el, v) => { el.value = String(v); await act(async () => { el.dispatchEvent(new window.FocusEvent('focusout', { bubbles: true })); }); await flush(10); };
const withRect = async (fn, rect = { left: 0, top: 0, width: 300, height: 80, right: 300, bottom: 80 }) => {
  const prev = window.Element.prototype.getBoundingClientRect; window.Element.prototype.getBoundingClientRect = () => rect;
  try { return await fn(); } finally { window.Element.prototype.getBoundingClientRect = prev; }
};
const spy = () => {
  const prev = globalThis.fetch, calls = [];
  globalThis.fetch = (u, init) => { calls.push({ url: String(u), body: init?.body ? JSON.parse(init.body) : null }); return prev(u, init); };
  const to = (sub) => calls.filter((c) => c.url.includes(sub));
  return { calls, to, restore: () => { globalThis.fetch = prev; } };
};

// ── mounting the panel with every route answered from the fixtures
const mountLab = async ({ routes = {}, props = {} } = {}) => {
  const cb = { overlay: [], clear: 0, adjust: [], pick: [] };
  const r = { catalog: FX.catalog, stats: FX.stats_rgb, render: FX.render, 'expression/check': FX.expr_ok, spectrum: FX.spectrum_point, scenes: FX.scenes, export: FX.export, ...routes };
  for (const [k, v] of Object.entries(r)) route(`/image-lab/${k}`, v);
  const s = spy();
  const m = await mount(<ImageLabPanel apiUrl="" drawnAOI={AOI} onShowOverlay={(u, o) => cb.overlay.push([u, o])} onClearOverlay={() => { cb.clear += 1; }}
    onAdjust={(a) => cb.adjust.push(a)} pointPickActive={false} onSetPointPickHandler={(h) => cb.pick.push(h)} {...props} />);
  const T = (id) => q(m.container, `[data-testid="${id}"]`);
  const done = async () => { await m.unmount(); s.restore(); };
  return { m, s, cb, T, done };
};
const show = async (L) => { await click(L.T('il-show')); await flush(30); };
const holdStats = () => {                                  // stats requests wait until release(); everything else goes straight through
  const prev = globalThis.fetch; let go; const gate = new Promise((r) => { go = r; });
  globalThis.fetch = (u, i) => (String(u).includes('/image-lab/stats') ? gate.then(() => prev(u, i)) : prev(u, i));
  return { release: async () => { go(); await flush(40); }, restore: () => { globalThis.fetch = prev; } };
};
const openSection = async (m, id) => { await click(q(m.container, `[data-il-section="${id}"] button`)); };

export function register() {
  // ───────────────────────────────────────────────────────────────────────────────────── pure helpers
  test('Image Lab helpers: stretches come from the stats, a mode that cannot be computed is null (never invented), and fixed uses the range it is given', async () => {
    const ch = FX.stats_rgb.channels;
    const p = IL.stretchFromStats('p2_p98', ch);
    eq(p.min, ch.map((c) => c.suggested.p2_p98[0])); eq(p.max, ch.map((c) => c.suggested.p2_p98[1]));
    eq(IL.stretchFromStats('fixed', ch, [0, 0.3]), { min: [0, 0, 0], max: [0.3, 0.3, 0.3] });
    eq(IL.stretchFromStats('fixed', ch, null), null); eq(IL.stretchFromStats('fixed', ch, [0.3, 0.3]), null);
    eq(IL.stretchFromStats('p2_p98', FX.stats_nodata.channels), null);
    eq(IL.stretchFromStats('p2_p98', []), null); eq(IL.stretchFromStats('bogus', ch), null);
    eq(IL.stretchFromStats('p2_p98', [ch[0], { suggested: { p2_p98: null } }, ch[2]]), null, 'one channel without a stretch means no stretch');
    eq(IL.stretchFromStats('minmax', FX.stats_ndvi.channels).min.length, 1);
  });

  test('Image Lab helpers: request bodies - a scene replaces the dates, stats go without a range, the layer carries only what its kind needs', async () => {
    eq(IL.sourcePayload(AOI, { start: '2026-10-01', end: '2026-11-30', sceneId: null, cloudMask: true }), { aoi_geojson: AOI, cloud_mask: true, start_date: '2026-10-01', end_date: '2026-11-30' });
    eq(IL.sourcePayload(AOI, { start: 'a', end: 'b', sceneId: 'S2_X', cloudMask: false }), { aoi_geojson: AOI, cloud_mask: false, scene_id: 'S2_X' });
    const rgb = { kind: 'rgb', rgb: ['B8', 'B4', 'B3'], band: 'B8', expression: 'x', palette: 'gray' };
    eq(IL.layerPayload(rgb, null), { kind: 'rgb', gamma: 1, bands: ['B8', 'B4', 'B3'] });
    eq(IL.layerPayload(rgb, { min: [0, 0, 0], max: [1, 1, 1], gamma: 1.3 }), { kind: 'rgb', gamma: 1.3, bands: ['B8', 'B4', 'B3'], min: [0, 0, 0], max: [1, 1, 1] });
    eq(IL.layerPayload({ ...rgb, kind: 'single', band: 'B11', palette: 'magma' }, { min: [0], max: [1], gamma: 1 }), { kind: 'single', gamma: 1, bands: ['B11'], palette: 'magma', min: [0], max: [1] });
    eq(IL.layerPayload({ ...rgb, kind: 'expression', expression: 'B8-B4', palette: 'viridis' }, null), { kind: 'expression', gamma: 1, expression: 'B8-B4', palette: 'viridis' });
    const k1 = IL.layerKey(rgb, { start: 'a', end: 'b', sceneId: null, cloudMask: true });
    ok(k1 !== IL.layerKey({ ...rgb, rgb: ['B4', 'B3', 'B2'] }, { start: 'a', end: 'b', sceneId: null, cloudMask: true }), 'bands change the key');
    ok(k1 !== IL.layerKey(rgb, { start: 'a', end: 'c', sceneId: null, cloudMask: true }), 'dates change the key');
    ok(k1 !== IL.layerKey(rgb, { start: 'a', end: 'b', sceneId: null, cloudMask: false }), 'the cloud mask changes the key');
    ok(k1 !== IL.layerKey(rgb, { start: 'a', end: 'b', sceneId: 'S', cloudMask: true }), 'a scene changes the key');
    eq(IL.layerKey({ ...rgb, palette: 'x' }, { start: 'a', end: 'b', sceneId: null, cloudMask: true }), k1, 'a colour ramp does not need a new analysis');
    eq(IL.defaultDates(60, new Date(2026, 11, 10)), { start: '2026-10-11', end: '2026-12-10' });
    eq(IL.defaultDates(365, new Date(2026, 0, 5)), { start: '2025-01-05', end: '2026-01-05' });
  });

  test('Image Lab helpers: histogram geometry keeps both handles on the axis, never lets min reach max, and refuses a pointer position it cannot map', async () => {
    const h = { lo: 0, hi: 1, bins: 64 };
    eq(IL.histogramAxis(h, 0.2, 0.8), [0, 1]); eq(IL.histogramAxis(h, -0.5, 1.5), [-0.5, 1.5], 'handles outside the data widen the axis');
    eq(IL.histogramAxis(null, 0.2, 0.4).map((v) => +v.toFixed(3)), [0.15, 0.45]); eq(IL.histogramAxis(null, 1, 1), [0.75, 1.25]);
    eq(IL.valueFromPointer(150, { left: 0, width: 300 }, 0, 10), 5); eq(IL.valueFromPointer(-50, { left: 0, width: 300 }, 0, 10), 0); eq(IL.valueFromPointer(999, { left: 0, width: 300 }, 0, 10), 10);
    eq(IL.valueFromPointer(5, { left: 0, width: 0 }, 0, 10), null); eq(IL.valueFromPointer(5, null, 0, 10), null);
    const mh = (...a) => IL.moveHandle(...a).map((v) => +v.toFixed(9));
    eq(mh('min', 0.9, 0.2, 0.8, 0.01), [0.79, 0.8]); eq(mh('max', 0.1, 0.2, 0.8, 0.01), [0.2, 0.21]); eq(mh('min', 0.1, 0.2, 0.8, 0.01), [0.1, 0.8]);
    eq(IL.barHeights([0, 5, 10]), [0, 0.5, 1]); eq(IL.barHeights([0, 0, 0]), [0, 0, 0]); eq(IL.barHeights([]), []);
    const lg = IL.barHeights([0, 9, 99], true); eq(lg[0], 0); near(lg[1], Math.log(10) / Math.log(100)); eq(lg[2], 1);
  });

  test('Image Lab helpers: spectrum axes, masked bands are gaps (never zero), the legend names the gamma, display filters are "none" when untouched', async () => {
    eq([0, 0.05, 0.12, 0.3, 0.31, 0.9, 1.2, NaN].map(IL.niceMax), [0.1, 0.1, 0.2, 0.3, 0.4, 1.0, 1.5, 0.1]);
    const rows = [0.1, 0.2, null, 0.3, null, null, 0.05].map((v, i) => ({ band: `B${i}`, reflectance: v }));
    eq(IL.spectrumRuns(rows).map((r) => r.map((x) => x.band)), [['B0', 'B1'], ['B3'], ['B6']]);
    eq(IL.spectrumRuns([{ band: 'B1', reflectance: 0 }]).length, 1, 'a real zero is a value'); eq(IL.spectrumRuns([{ band: 'B1', reflectance: null }]), []); eq(IL.spectrumRuns(null), []);
    const colors = ['#000', '#fff'];
    eq(IL.legendFor({ kind: 'rgb' }, { min: [0], max: [1], gamma: 1 }, colors, 'x'), null); eq(IL.legendFor({ kind: 'single' }, null, colors, 'x'), null);
    const lg1 = IL.legendFor({ kind: 'single' }, { min: [0.1], max: [0.9], gamma: 1 }, colors, 'B8'); eq([lg1.title, lg1.min, lg1.max, lg1.palette], ['B8', 0.1, 0.9, colors]); lacks(lg1.note, 'Gamma'); has(lg1.note, 'values outside are drawn in the end colours');
    has(IL.legendFor({ kind: 'single' }, { min: [0], max: [1], gamma: 1.5 }, colors, 'B8').note, 'Gamma 1.5');
    eq(IL.filterString({}), 'none'); eq(IL.filterString({ brightness: 1, contrast: 1, saturate: 1 }), 'none'); eq(IL.filterString({ brightness: 1.2, contrast: 1, saturate: 0.5 }), 'brightness(1.2) contrast(1) saturate(0.5)');
    eq([IL.clamp(5, 0, 3), IL.clamp(-1, 0, 3), IL.clamp(2, 0, 3)], [3, 0, 2]);
  });

  // ───────────────────────────────────────────────────────────────────────────────────── resize handle and saved sizes
  test('Resize handle: dragging changes the size in the right direction for each edge, clamps to the limits and releases cleanly', async () => {
    const got = []; const mk = (props) => mount(<div style={{ position: 'relative' }}><ResizeHandle value={300} min={200} max={500} onChange={(v) => got.push(v)} {...props} /></div>);
    const drag = async (m, x0, x1, y0 = 0, y1 = 0) => {
      const h = q(m.container, '[role="separator"]'); await fire(h, ptr('pointerdown', x0, y0)); await fire(window, ptr('pointermove', x1, y1)); await fire(window, ptr('pointerup', x1, y1)); return h;
    };
    let m = await mk({ axis: 'x' }); await drag(m, 100, 140); eq(got.at(-1), 340, 'left panel: dragging right grows'); await drag(m, 100, 60); eq(got.at(-1), 260); await drag(m, 100, 900); eq(got.at(-1), 500, 'max'); await drag(m, 100, -900); eq(got.at(-1), 200, 'min'); await m.unmount();
    m = await mk({ axis: 'x', grow: 'negative' }); await drag(m, 100, 60); eq(got.at(-1), 340, 'right panel: dragging left grows'); await drag(m, 100, 140); eq(got.at(-1), 260); await m.unmount();
    m = await mk({ axis: 'y', grow: 'negative' }); await drag(m, 0, 0, 400, 350); eq(got.at(-1), 350, 'bottom panel: dragging up grows'); await m.unmount();
    const wl = window.addEventListener, wr = window.removeEventListener, added = [], removed = [];
    window.addEventListener = (t, f, ...r) => { added.push(t); return wl.call(window, t, f, ...r); }; window.removeEventListener = (t, f, ...r) => { removed.push(t); return wr.call(window, t, f, ...r); };
    try { m = await mk({ axis: 'x' }); await drag(m, 100, 120); await m.unmount(); } finally { window.addEventListener = wl; window.removeEventListener = wr; }
    for (const t of ['pointermove', 'pointerup', 'pointercancel']) eq(removed.filter((x) => x === t).length, added.filter((x) => x === t).length, `every ${t} listener is removed on release`);
    ok(added.includes('pointermove'), 'the probe saw the listeners');
    m = await mk({ axis: 'x' }); const h = await drag(m, 100, 150); const n = got.length;
    await fire(window, ptr('pointermove', 400)); eq(got.length, n, 'after release the bar no longer follows the pointer'); eq(h.getAttribute('data-active'), 'false');
    await fire(h, ptr('pointerdown', 100)); eq(h.getAttribute('data-active'), 'true', 'active while dragging'); await fire(window, ptr('pointerup', 100)); await m.unmount();
  });

  test('Resize handle: keyboard (arrows move the edge, Shift is 4x, Home/End jump, Enter / double-click reset) and the separator semantics', async () => {
    const got = []; let resets = 0; const key = async (el, k, shift = false) => { await act(async () => { el.dispatchEvent(new window.KeyboardEvent('keydown', { key: k, shiftKey: shift, bubbles: true, cancelable: true })); }); };
    const run = async (props, keys) => { const m = await mount(<div><ResizeHandle value={300} min={200} max={500} onChange={(v) => got.push(v)} onReset={() => { resets += 1; }} {...props} /></div>); const h = q(m.container, '[role="separator"]'); for (const [k, s] of keys) await key(h, k, s); await m.unmount(); return h; };
    got.length = 0; await run({ axis: 'x' }, [['ArrowRight'], ['ArrowLeft'], ['ArrowRight', true], ['Home'], ['End'], ['a']]); eq(got, [316, 284, 364, 200, 500]);
    got.length = 0; await run({ axis: 'x', grow: 'negative' }, [['ArrowLeft'], ['ArrowRight']]); eq(got, [316, 284], 'right panel: Left moves the edge left = wider');
    got.length = 0; await run({ axis: 'y', grow: 'negative' }, [['ArrowUp'], ['ArrowDown']]); eq(got, [316, 284], 'bottom panel: Up = taller');
    got.length = 0; await run({ axis: 'x' }, [['ArrowRight', true], ['ArrowRight', true], ['ArrowRight', true]]); eq(got, [364, 364, 364], 'clamped, not accumulated');
    await run({ axis: 'x' }, [['Enter']]); eq(resets, 1);
    const m = await mount(<ResizeHandle value={300} min={200} max={500} onChange={() => {}} onReset={() => { resets += 1; }} label="Resize left panel" />);
    const h = q(m.container, '[role="separator"]'); await act(async () => { h.dispatchEvent(new window.MouseEvent('dblclick', { bubbles: true })); }); eq(resets, 2);
    eq([h.getAttribute('aria-orientation'), h.getAttribute('aria-valuenow'), h.getAttribute('aria-valuemin'), h.getAttribute('aria-valuemax'), h.getAttribute('aria-label'), h.tabIndex], ['vertical', '300', '200', '500', 'Resize left panel', 0]);
    await m.unmount();
    const my = await mount(<ResizeHandle axis="y" value={300} min={200} max={500} onChange={() => {}} />); eq(q(my.container, '[role="separator"]').getAttribute('aria-orientation'), 'horizontal'); await my.unmount();
  });

  test('Saved panel sizes: restored and clamped, junk and blocked storage fall back, changes are saved, reset forgets them', async () => {
    localStorage.clear();
    eq(readSize('k', 330, 260, 560), 330); localStorage.setItem('k', '400'); eq(readSize('k', 330, 260, 560), 400);
    localStorage.setItem('k', '9999'); eq(readSize('k', 330, 260, 560), 560); localStorage.setItem('k', '5'); eq(readSize('k', 330, 260, 560), 260);
    for (const junk of ['abc', '', '  ', 'NaN', 'Infinity']) { localStorage.setItem('k', junk); eq(readSize('k', 330, 260, 560), 330, `junk ${JSON.stringify(junk)}`); }
    localStorage.removeItem('k');
    let api; const Probe = ({ k = 'k2' }) => { const [v, set, reset] = usePersistentSize(k, 300, 200, 500); api = { v, set, reset }; return <span data-v>{v}</span>; };
    const m = await mount(<Probe />); eq(api.v, 300);
    await act(async () => { api.set(412.6); }); eq(api.v, 413); eq(localStorage.getItem('k2'), '413'); await act(async () => { api.set(9999); }); eq(api.v, 500); await act(async () => { api.set(1); }); eq(api.v, 200);
    await act(async () => { api.reset(); }); eq(api.v, 300); eq(localStorage.getItem('k2'), null);
    await m.unmount(); localStorage.setItem('k2', '444'); const m2 = await mount(<Probe />); eq(api.v, 444, 'restored on the next visit'); await m2.unmount();
    const real = window.localStorage; Object.defineProperty(window, 'localStorage', { configurable: true, get() { throw new Error('blocked'); } });
    try { const m3 = await mount(<Probe k="k3" />); eq(api.v, 300, 'default when storage is blocked'); await act(async () => { api.set(350); }); eq(api.v, 350, 'still resizes for this visit'); await m3.unmount(); }
    finally { Object.defineProperty(window, 'localStorage', { configurable: true, value: real }); }
    // a different key (the right panel on another tab) gets that key's own saved size
    localStorage.setItem('ka', '250'); localStorage.setItem('kb', '480');
    const Switch = ({ k }) => { const [v] = usePersistentSize(k, 300, 200, 500); return <span data-v2>{v}</span>; };
    const ms = await mount(<Switch k="ka" />); eq(text(q(ms.container, '[data-v2]')), '250'); await ms.rerender(<Switch k="kb" />); eq(text(q(ms.container, '[data-v2]')), '480'); await ms.unmount(); localStorage.clear();
  });

  // ───────────────────────────────────────────────────────────────────────────────────── histogram and spectrum chart
  test('Histogram: draws the backend bins, drags either handle to a value on the axis (final only on release), never lets them cross, and works from the keyboard', async () => {
    const ch = FX.stats_rgb.channels[0], hist = ch.histogram, [lo, hi] = IL.histogramAxis(hist, ch.p2, ch.p98), got = [];
    await withRect(async () => {
      const m = await mount(<Histogram channel={ch} min={ch.p2} max={ch.p98} onChange={(a, b, f) => got.push([a, b, f])} />);
      const bars = qa(m.container, '[data-hist-bar]'); ok(bars.length > 0 && bars.length <= 64, `bars ${bars.length}`); eq(qa(m.container, '[data-hist-pct]').length, 2);
      const mx = q(m.container, '[data-hist-handle="max"]'), mn = q(m.container, '[data-hist-handle="min"]'); eq(mx.getAttribute('role'), 'slider');
      await fire(mx, ptr('pointerdown', 250)); await fire(window, ptr('pointermove', 150));
      let [a, b, f] = got.at(-1); near(a, ch.p2); near(b, lo + 0.5 * (hi - lo), 1e-9, 'max follows the pointer'); eq(f, false);
      await fire(window, ptr('pointerup', 150)); [a, b, f] = got.at(-1); eq(f, true); near(b, lo + 0.5 * (hi - lo));
      got.length = 0; await fire(mn, ptr('pointerdown', 40)); await fire(window, ptr('pointermove', 300)); [a, b] = got.at(-1); ok(a < ch.p98 && b === ch.p98, 'min cannot reach max'); await fire(window, ptr('pointerup', 300));
      got.length = 0; await fire(mx, ptr('pointerdown', 100)); await fire(window, ptr('pointermove', -50)); [a, b] = got.at(-1); ok(b > ch.p2 && a === ch.p2, 'max cannot go below min'); await fire(window, ptr('pointerup', -50));
      got.length = 0; await act(async () => { mx.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true })); }); [a, b, f] = got.at(-1); near(b, ch.p98 + (hi - lo) / 200); eq(f, true);
      got.length = 0; await act(async () => { mn.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowLeft', shiftKey: true, bubbles: true, cancelable: true })); }); [a] = got.at(-1); near(a, ch.p2 - (hi - lo) / 20);
      got.length = 0; await act(async () => { mn.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Tab', bubbles: true })); }); eq(got.length, 0);
      got.length = 0; await fire(q(m.container, 'svg'), ptr('pointerdown', 5)); [a, b, f] = got.at(-1); ok(a < ch.p2 && b === ch.p98 && f === true, 'a click on the plot moves the nearer handle');
      await m.unmount();
    });
  });

  test('Histogram: with no histogram it says why, still has working handles on a plain axis, and the logarithmic option changes the bar heights', async () => {
    const empty = FX.stats_nodata.channels[0]; ok(empty.histogram === null && empty.histogram_note, 'fixture: no histogram and a reason');
    const got = []; const m = await mount(<Histogram channel={empty} min={0} max={1} onChange={(a, b) => got.push([a, b])} />);
    eq(qa(m.container, '[data-hist-bar]').length, 0); has(text(q(m.container, '[data-hist-note]')), 'No histogram'); eq(qa(m.container, '[role="slider"]').length, 2); await m.unmount();
    const none = await mount(<Histogram channel={{ label: 'x', histogram: null }} min={0} max={1} onChange={() => {}} />); has(text(q(none.container, '[data-hist-note]')), 'show the layer'); await none.unmount();
    const ch = FX.stats_rgb.channels[0];
    const h = (log) => mount(<Histogram channel={ch} min={ch.p2} max={ch.p98} onChange={() => {}} log={log} />);
    const lin = await h(false), lg = await h(true); const hs = (m) => qa(m.container, '[data-hist-bar]').map((b) => Number(b.getAttribute('height')));
    ok(hs(lin).length === hs(lg).length && hs(lin).some((v, i) => Math.abs(v - hs(lg)[i]) > 0.5), 'log changes the heights'); near(Math.max(...hs(lin)), Math.max(...hs(lg)), 1e-9, 'both scaled to the full height'); await lin.unmount(); await lg.unmount();
  });

  test('Spectrum chart: one line per series, a masked band is a gap and a point is only drawn where there is a value', async () => {
    const bands = FX.catalog.bands, full = FX.spectrum_point.bands, holed = full.map((r) => (['B5', 'B9'].includes(r.band) ? { ...r, reflectance: null } : r));
    const m = await mount(<SpectrumChart bands={bands} series={[{ id: 'p1', label: 'P1', color: '#e5484d', rows: full }, { id: 'p2', label: 'P2', color: '#4c9be8', rows: holed }]} />);
    eq(qa(m.container, '[data-spectrum-point^="p1:"]').length, 12); eq(qa(m.container, '[data-spectrum-point^="p2:"]').length, 10);
    ok(!q(m.container, '[data-spectrum-point="p2:B5"]') && !q(m.container, '[data-spectrum-point="p2:B9"]'), 'no point for a masked band');
    eq(qa(q(m.container, '[data-spectrum-series="p2"]'), 'polyline').length, 3, 'the line breaks at the masked bands: B1-B4, B6-B8A and B11-B12');
    eq(qa(q(m.container, '[data-spectrum-series="p1"]'), 'polyline').length, 1);
    has(text(q(m.container, '[data-spectrum-point="p1:B8"] title')), '0.'); await m.unmount();
    // vertical scale: zero sits on the x axis, the largest value on the top line (nice maximum 0.3), and a higher reflectance is drawn higher
    const sc = await mount(<SpectrumChart bands={bands} series={[{ id: 's', label: 'S', color: '#fff', rows: bands.map((b) => ({ band: b.id, wavelength_nm: b.wavelength_nm, reflectance: b.id === 'B2' ? 0 : b.id === 'B8' ? 0.3 : b.id === 'B4' ? 0.15 : null })) }]} />);
    const cy = (id) => Number(q(sc.container, `[data-spectrum-point="s:${id}"]`).getAttribute('cy')); eq([cy('B2'), cy('B4'), cy('B8')], [128, 68, 8], 'zero on the axis, 0.15 half way, 0.3 at the top'); await sc.unmount();
    const empty = await mount(<SpectrumChart bands={bands} series={[]} />); ok(q(empty.container, '[data-spectrum]'), 'axes without series'); eq(qa(empty.container, 'circle').length, 0); await empty.unmount();
    const nb = await mount(<SpectrumChart bands={[]} series={[]} />); ok(!q(nb.container, '[data-spectrum]'), 'nothing without bands'); await nb.unmount();
  });

  // ───────────────────────────────────────────────────────────────────────────────────── the panel
  test('Image Lab panel: loads the catalogue, needs a drawn area, and says so', async () => {
    const L = await mountLab({ props: { drawnAOI: null } });
    try {
      eq(L.s.to('/image-lab/catalog').length, 1); ok(L.T('il-show').disabled, 'cannot show without an area'); has(text(L.T('il-status')), 'Draw an area');
      eq(qa(L.T('il-preset'), 'option').length, FX.catalog.composites.length + 1); eq(qa(L.T('il-rgb-0'), 'option').length, 12); has(text(L.T('il-rgb-0')), 'B4 · Red · 665 nm');
      has(text(L.m.container), 'Stretch and colours change how values are drawn, not the values');
    } finally { await L.done(); }
    route('/image-lab/catalog', { __status: 500 }); const bad = await mount(<ImageLabPanel apiUrl="" drawnAOI={AOI} onShowOverlay={() => {}} onClearOverlay={() => {}} onAdjust={() => {}} />);
    has(text(q(bad.container, '[data-testid="il-catalog-error"]')), 'Could not load'); await bad.unmount();
  });

  test('Image Lab panel: Show on map draws a preview with the fixed range at once, then reads the statistics and redraws with the 2-98 % stretch', async () => {
    const L = await mountLab(); const hold = holdStats();
    try {
      await click(L.T('il-show')); await flush(30);
      eq(L.cb.overlay.length, 1, 'the picture is on the map BEFORE the statistics have arrived'); eq(L.s.to('/image-lab/render').length, 1);
      eq(L.s.to('/image-lab/render')[0].body.layer.min, [0, 0, 0]); eq(L.s.to('/image-lab/render')[0].body.layer.max, [0.3, 0.3, 0.3]); eq(L.cb.overlay[0][1].legend, null);
      has(text(L.T('il-status')), 'Preview with a fixed range'); ok(!L.T('il-stretch-mode'), 'no histogram yet'); ok(!L.T('il-show').disabled, 'the panel is usable meanwhile');
      await hold.release();
      const [st] = L.s.to('/image-lab/stats'), rds = L.s.to('/image-lab/render'); eq(rds.length, 2, 'redrawn once, with the real stretch');
      ok(L.s.calls.indexOf(rds[0]) < L.s.calls.indexOf(st) && L.s.calls.indexOf(st) < L.s.calls.indexOf(rds[1]), 'render, statistics, render');
      eq(st.body.layer, { kind: 'rgb', gamma: 1, bands: ['B4', 'B3', 'B2'] }, 'stats carry no range'); eq(st.body.aoi_geojson, AOI); eq(st.body.cloud_mask, true);
      ok(/^\d{4}-\d\d-\d\d$/.test(st.body.start_date) && /^\d{4}-\d\d-\d\d$/.test(st.body.end_date) && st.body.start_date < st.body.end_date, 'a dated window'); lacks(JSON.stringify(st.body), 'scene_id');
      const want = IL.stretchFromStats('p2_p98', FX.stats_rgb.channels); eq(rds[1].body.layer.min, want.min); eq(rds[1].body.layer.max, want.max); eq(rds[1].body.layer.bands, ['B4', 'B3', 'B2']);
      eq(L.cb.overlay.length, 2); eq(L.cb.overlay[1][0], FX.render.tile_url);
      has(text(L.T('il-status')), 'Shown on the map'); eq(L.T('il-show').textContent, 'Refresh');
      eq(qa(L.m.container, '[data-il-channel]').length, 3); eq(qa(L.m.container, '[data-histogram]').length, 3); eq(L.T('il-stretch-mode').value, 'p2_p98');
      eq([0, 1, 2].map((i) => Number(L.T(`il-min-${i}`).value)), want.min.map((v) => +v.toFixed(5))); has(text(L.T('il-stats-line')), 'Median of 2 scene(s)'); has(text(L.T('il-stats-line')), '% of the area has valid pixels');
    } finally { hold.restore(); await L.done(); }
  });

  test('Image Lab panel: a fixed or manual stretch is drawn once (statistics only add the histogram); a custom expression has no fixed range so it reads the statistics first', async () => {
    const L = await mountLab();
    try {
      await show(L); const r0 = L.s.to('/image-lab/render').length;
      await typeInto(L.T('il-stretch-mode'), 'fixed'); await flush(60); eq(L.s.to('/image-lab/render').length, r0 + 1);
      await click(L.T('il-show')); await flush(40); eq(L.s.to('/image-lab/render').length, r0 + 2, 'fixed: ONE picture on Refresh'); eq(L.T('il-stretch-mode').value, 'fixed'); eq(L.s.to('/image-lab/render').at(-1).body.layer.max, [0.3, 0.3, 0.3]);
      ok(L.s.calls.indexOf(L.s.to('/image-lab/render').at(-1)) < L.s.calls.indexOf(L.s.to('/image-lab/stats').at(-1)), 'picture first, statistics after');
      await blurWith(L.T('il-min-0'), 0.1); await flush(250); const r1 = L.s.to('/image-lab/render').length;
      await click(L.T('il-show')); await flush(40); eq(L.s.to('/image-lab/render').length, r1 + 1, 'manual: ONE picture on Refresh'); eq(L.s.to('/image-lab/render').at(-1).body.layer.min, [0.1, 0, 0]); eq(L.T('il-stretch-mode').value, 'manual'); ok(!L.T('il-error'), 'a manual range is not an error'); has(text(L.T('il-status')), 'Shown on the map');
    } finally { await L.done(); }
    const E = await mountLab({ routes: { stats: FX.stats_ndvi } });
    try {
      await click(E.T('il-kind-expression')); await flush(450); await typeInto(E.T('il-index'), 'custom'); await typeInto(E.T('il-expr'), '(B8-B4)/(B8+B4+0.1)'); await flush(450); await show(E);
      const st = E.s.to('/image-lab/stats'), rd = E.s.to('/image-lab/render'); eq([st.length, rd.length], [1, 1]); ok(E.s.calls.indexOf(st[0]) < E.s.calls.indexOf(rd[0]), 'no fixed range: statistics, then the picture');
      eq(rd[0].body.layer.min, [FX.stats_ndvi.channels[0].suggested.p2_p98[0]]); eq(E.cb.overlay.length, 1);
    } finally { await E.done(); }
  });

  test('Image Lab panel: pressing Clear while the statistics are still being read ends the run - a late answer does not redraw or bring the controls back', async () => {
    const L = await mountLab(); const hold = holdStats();
    try {
      await click(L.T('il-show')); await flush(30); eq(L.cb.overlay.length, 1); await click(L.T('il-clear')); const clears = L.cb.clear;
      await hold.release(); await flush(40);
      eq(L.cb.overlay.length, 1, 'nothing is drawn after Clear'); ok(!L.T('il-stretch-mode'), 'no histogram for a layer that was cleared'); has(text(L.T('il-status')), 'Choose a layer'); eq(L.T('il-show').textContent, 'Show on map'); eq(L.cb.clear, clears);
    } finally { hold.restore(); await L.done(); }
  });

  test('Image Lab panel: if the statistics fail after the preview, the preview stays and the message says why', async () => {
    const L = await mountLab({ routes: { stats: { __status: 502, detail: 'Statistics failed at Earth Engine: quota' } } });
    try {
      await show(L); eq(L.cb.overlay.length, 1, 'the preview is kept'); has(text(L.T('il-error')), 'shown with a fixed range'); has(text(L.T('il-error')), 'quota');
      eq(L.T('il-show').textContent, 'Refresh'); ok(!L.T('il-show').disabled); ok(!L.T('il-stretch-mode'), 'no histogram without statistics'); lacks(text(L.T('il-status')), 'Preview with');
    } finally { await L.done(); }
  });

  test('Image Lab panel: changing the stretch method, typing limits, dragging a handle and moving gamma each redraw the map once, with the right numbers, and without new statistics', async () => {
    const L = await mountLab();
    try {
      await show(L); const statsCalls = () => L.s.to('/image-lab/stats').length, renders = () => L.s.to('/image-lab/render'); const base0 = renders().length; eq(base0, 2, 'preview + refined picture');
      await typeInto(L.T('il-stretch-mode'), 'p1_p99'); await flush(60);
      const p1 = IL.stretchFromStats('p1_p99', FX.stats_rgb.channels); eq(renders().at(-1).body.layer.min, p1.min); eq(renders().at(-1).body.layer.max, p1.max); eq(renders().length, base0 + 1);
      await typeInto(L.T('il-stretch-mode'), 'fixed'); await flush(60); eq(renders().at(-1).body.layer.min, [0, 0, 0]); eq(renders().at(-1).body.layer.max, [0.3, 0.3, 0.3]);
      await blurWith(L.T('il-min-0'), 0.1); await flush(250); const last = renders().at(-1).body.layer; eq(last.min, [0.1, 0, 0]); eq(last.max, [0.3, 0.3, 0.3]); eq(L.T('il-stretch-mode').value, 'manual', 'typing a limit makes it manual');
      await blurWith(L.T('il-max-1'), 0.5); await flush(250); eq(renders().at(-1).body.layer.max, [0.3, 0.5, 0.3]);
      await blurWith(L.T('il-min-2'), 5); await flush(250); ok(renders().at(-1).body.layer.min[2] < 0.3 && renders().at(-1).body.layer.min[2] > 0.29, 'min is kept below max');
      const n = renders().length; await blurWith(L.T('il-min-0'), 'abc'); await flush(250); eq(renders().length, n, 'not a number: nothing is sent'); eq(L.T('il-min-0').value, '0.1', 'and the box shows the real value again');
      await typeInto(L.T('il-gamma'), '1.6'); await flush(700); eq(renders().at(-1).body.layer.gamma, 1.6); has(text(L.m.container), 'Gamma 1.60');
      has(text(L.T('il-gamma-note')), 'Above 1 brightens the dark values, below 1 darkens them'); has(text(L.T('il-gamma-note')), FX.catalog.limits.gamma_formula); has(FX.catalog.limits.gamma_formula, '1 / gamma');
      eq(statsCalls(), 1, 'a stretch change never re-reads the statistics');
      await typeInto(L.T('il-gamma'), '1.7'); await typeInto(L.T('il-gamma'), '1.8'); const before = renders().length; await flush(700); eq(renders().length - before, 1, 'a burst of slider moves is one request'); eq(renders().at(-1).body.layer.gamma, 1.8);
    } finally { await L.done(); }
  });

  test('Image Lab panel: dragging a histogram handle asks for the map only when released', async () => {
    const L = await mountLab();
    try {
      await show(L); const ch = FX.stats_rgb.channels[0], [lo, hi] = IL.histogramAxis(ch.histogram, ch.p2, ch.p98); const n = () => L.s.to('/image-lab/render').length; const before = n();
      await withRect(async () => {
        const h = q(qa(L.m.container, '[data-histogram]')[0], '[data-hist-handle="max"]');
        await fire(h, ptr('pointerdown', 250)); await fire(window, ptr('pointermove', 200)); await fire(window, ptr('pointermove', 160)); await flush(300); eq(n(), before, 'nothing while dragging');
        eq(L.T('il-stretch-mode').value, 'manual'); near(Number(L.T('il-max-0').value), +(lo + (160 / 300) * (hi - lo)).toFixed(5), 1e-9, 'the box follows the handle');
        await fire(window, ptr('pointerup', 160)); await flush(300);
      });
      eq(n(), before + 1, 'one request after release'); near(L.s.to('/image-lab/render').at(-1).body.layer.max[0], lo + (160 / 300) * (hi - lo), 1e-6);
    } finally { await L.done(); }
  });

  test('Image Lab panel: editing the source or the bands marks the map out of date; Update applies it; a colour ramp redraws without a new analysis', async () => {
    const L = await mountLab();
    try {
      await show(L); eq(L.T('il-show').textContent, 'Refresh');
      await typeInto(L.T('il-rgb-0'), 'B8'); eq(L.T('il-show').textContent, 'Update map'); has(text(L.T('il-status')), 'Settings changed'); eq(L.T('il-preset').value, 'custom');
      await typeInto(L.T('il-rgb-0'), 'B4'); eq(L.T('il-show').textContent, 'Refresh', 'back to what is shown'); eq(L.T('il-preset').value, 'custom');
      await click(L.T('il-cloudmask')); eq(L.T('il-show').textContent, 'Update map'); await click(L.T('il-show')); await flush(40); eq(L.s.to('/image-lab/stats').at(-1).body.cloud_mask, false); eq(L.T('il-show').textContent, 'Refresh');
      await typeInto(L.T('il-preset'), FX.catalog.composites[1].id); eq([0, 1, 2].map((i) => L.T(`il-rgb-${i}`).value), FX.catalog.composites[1].bands, 'a preset fills the three channels'); has(text(L.T('il-reveals')), FX.catalog.composites[1].citation);
      await click(L.T('il-kind-single')); await typeInto(L.T('il-band'), 'B8'); route('/image-lab/stats', FX.stats_single); await click(L.T('il-show')); await flush(40);
      const rb = L.s.to('/image-lab/render').at(-1).body.layer; eq([rb.kind, rb.bands, rb.palette], ['single', ['B8'], rb.palette]); eq(rb.min.length, 1);
      const stats0 = L.s.to('/image-lab/stats').length, r0 = L.s.to('/image-lab/render').length; await typeInto(L.T('il-palette'), 'magma'); await flush(300);
      eq(L.s.to('/image-lab/render').length, r0 + 1); eq(L.s.to('/image-lab/render').at(-1).body.layer.palette, 'magma'); eq(L.s.to('/image-lab/stats').length, stats0, 'a ramp is not a new analysis'); eq(L.T('il-show').textContent, 'Refresh');
      const lg = L.cb.overlay.at(-1)[1].legend; eq(lg.palette, FX.catalog.palettes.find((p) => p.id === 'magma').colors); eq(lg.title, 'B8');
    } finally { await L.done(); }
  });

  test('Image Lab panel: a manual stretch is not carried to a layer with a different number of channels, and a click on a colour composite sends no expression', async () => {
    const L = await mountLab();
    try {
      await show(L); await blurWith(L.T('il-min-0'), 0.1); await flush(250); eq(L.T('il-stretch-mode').value, 'manual');
      await openSection(L.m, 'inspect'); await click(L.T('il-inspect')); const handler = L.cb.pick.at(-1)(); await act(async () => { handler(26.1, 75.1); }); await flush(20);
      eq(L.s.to('/image-lab/spectrum').at(-1).body.expression, undefined, 'a colour composite is shown, so no expression is read'); lacks(JSON.stringify(L.s.to('/image-lab/spectrum').at(-1).body), 'expression');
      await click(L.T('il-kind-single')); route('/image-lab/stats', FX.stats_single); await click(L.T('il-show')); await flush(40);
      const rb = L.s.to('/image-lab/render').at(-1).body.layer; eq(rb.kind, 'single'); eq(rb.min, [FX.stats_single.channels[0].suggested.p2_p98[0]], 'one channel, from the new statistics'); eq(L.T('il-stretch-mode').value, 'p2_p98', 'back to the default method');
    } finally { await L.done(); }
  });

  test('Image Lab panel: a single scene replaces the window, and the scene list is offered with its own cloud figure', async () => {
    const L = await mountLab();
    try {
      await click(L.T('il-list-scenes')); await flush(20); eq(qa(L.T('il-scene'), 'option').length, 3); has(text(L.T('il-scene')), '2026-10-10 · 41.7% cloud'); has(text(L.T('il-scene-count')), "not your area's");
      await typeInto(L.T('il-scene'), FX.scenes.scenes[0].id); ok(L.T('il-start').disabled && L.T('il-end').disabled, 'dates are unused while a scene is chosen');
      await show(L); const b = L.s.to('/image-lab/stats').at(-1).body; eq(b.scene_id, FX.scenes.scenes[0].id); lacks(JSON.stringify(b), 'start_date');
      has(L.s.to('/image-lab/scenes')[0].body.start_date, '-'); eq(L.s.to('/image-lab/scenes').length, 1);
    } finally { await L.done(); }
    const L2 = await mountLab({ routes: { scenes: { __status: 422, detail: 'Choose a window of at most 366 days' } } });
    try { await click(L2.T('il-list-scenes')); await flush(20); has(text(L2.m.container), 'at most 366 days'); } finally { await L2.done(); }
  });

  test('Image Lab panel: index and band math - live validation, the index presets, a fixed range that keeps dates comparable, and a colour bar made from the numbers used', async () => {
    const L = await mountLab({ routes: { stats: FX.stats_ndvi } });
    try {
      await click(L.T('il-kind-expression')); await flush(450); has(text(L.T('il-expr-status')), 'Valid. Reads B4, B8'); ok(!L.T('il-show').disabled);
      route('/image-lab/expression/check', FX.expr_bad); await typeInto(L.T('il-expr'), '(B8-B4'); await flush(450); has(text(L.T('il-expr-status')), 'at character'); ok(L.T('il-show').disabled, 'an invalid expression cannot be shown'); eq(L.T('il-index').value, 'custom');
      route('/image-lab/expression/check', FX.expr_ok); await typeInto(L.T('il-index'), 'ndwi'); await flush(450); const ndwi = FX.catalog.indices.find((i) => i.id === 'ndwi');
      eq(L.T('il-expr').value, ndwi.expression); eq(L.T('il-palette').value, ndwi.default_palette); ok(!L.T('il-show').disabled);
      await show(L); const rd = L.s.to('/image-lab/render').at(-1).body.layer; eq([rd.kind, rd.expression, rd.min, rd.max, rd.palette], ['expression', ndwi.expression, [ndwi.default_min], [ndwi.default_max], ndwi.default_palette]);
      const lg = L.cb.overlay.at(-1)[1].legend; eq([lg.title, lg.min, lg.max], [ndwi.expression, ndwi.default_min, ndwi.default_max]); eq(lg.palette, FX.catalog.palettes.find((p) => p.id === ndwi.default_palette).colors);
      eq(qa(L.m.container, '[data-il-channel]').length, 1); eq(L.T('il-stretch-mode').value, 'fixed');
      await typeInto(L.T('il-expr'), '(B8-B4)/(B8+B4+0.1)'); await flush(450); await typeInto(L.T('il-stretch-mode'), 'fixed'); await click(L.T('il-show')); await flush(40);
      eq(L.T('il-stretch-mode').value, 'p2_p98', 'a custom expression has no fixed range, so it falls back and says so'); has(text(L.T('il-notice')), 'no fixed range');
      eq(L.s.to('/image-lab/render').at(-1).body.layer.min, [FX.stats_ndvi.channels[0].suggested.p2_p98[0]]);
    } finally { await L.done(); }
  });

  test('Image Lab panel: no valid pixels, no variation, and server errors are each said plainly - and nothing is drawn', async () => {
    let L = await mountLab({ routes: { stats: FX.stats_nodata } });
    try { await show(L); has(text(L.T('il-status')), 'No valid pixels'); eq(L.s.to('/image-lab/render').length, 1, 'only the preview was requested'); ok(L.cb.clear >= 1, 'and the map layer is cleared again'); eq(L.cb.overlay.length, 1); ok(!L.T('il-stretch-mode'), 'no stretch controls without data'); eq(L.T('il-show').textContent, 'Show on map'); } finally { await L.done(); }
    const flat = JSON.parse(JSON.stringify(FX.stats_rgb)); flat.channels[1].suggested = { p2_p98: null, p1_p99: null, p5_p95: null, minmax: null, mean_2sd: null };
    L = await mountLab({ routes: { stats: flat } });
    try { await show(L); has(text(L.T('il-error')), 'no variation'); eq(L.s.to('/image-lab/render').length, 1, 'no second picture'); eq(L.cb.overlay.length, 1, 'the fixed-range preview stays'); eq(L.T('il-stretch-mode').value, 'fixed', 'and the limits can be typed by hand'); has(text(L.T('il-status')), 'Shown on the map'); } finally { await L.done(); }
    L = await mountLab({ routes: { stats: { __status: 422, detail: 'No Sentinel-2 imagery found for 2026-10-01 to 2026-11-30 over this area. Try a wider window.' } } });
    try { await show(L); has(text(L.T('il-error')), 'No Sentinel-2 imagery found'); eq(L.T('il-error').getAttribute('role'), 'alert'); ok(!L.T('il-show').disabled, 'can try again'); } finally { await L.done(); }
    L = await mountLab({ routes: { render: { __status: 502, detail: 'Render failed at Earth Engine: RuntimeError: quota' } } });
    try { await show(L); has(text(L.T('il-error')), 'quota'); eq(L.cb.overlay.length, 0); } finally { await L.done(); }
    L = await mountLab({ routes: { stats: new Error('network down') } });
    try { await show(L); has(text(L.T('il-error')), 'network down'); } finally { await L.done(); }
  });

  test('Image Lab panel: display sliders go straight to the map (no request) and reset; a stale answer from an older request is ignored', async () => {
    const L = await mountLab();
    try {
      await openSection(L.m, 'display'); const n = L.s.calls.length; await typeInto(L.T('il-adj-opacity'), '0.5'); await typeInto(L.T('il-adj-brightness'), '1.2'); await typeInto(L.T('il-adj-contrast'), '1.4'); await typeInto(L.T('il-adj-saturate'), '0.3');
      eq(L.cb.adjust.at(-1), { opacity: 0.5, brightness: 1.2, contrast: 1.4, saturate: 0.3 }); eq(L.s.calls.length, n, 'no network');
      await click(L.T('il-adj-reset')); eq(L.cb.adjust.at(-1), { opacity: 1, brightness: 1, contrast: 1, saturate: 1 }); has(text(L.m.container), 'do not change the data');
    } finally { await L.done(); }
  });

  test('Image Lab panel: pick points on the map - values for the 12 bands, a spectrum, up to four pins, masked bands shown as "no value", and the click mode is released', async () => {
    const L = await mountLab();
    try {
      await openSection(L.m, 'inspect'); ok(!L.T('il-values'), 'nothing before a click'); await click(L.T('il-inspect')); eq(L.T('il-inspect').getAttribute('aria-pressed'), 'true'); const set = L.cb.pick.at(-1); eq(typeof set, 'function');
      const handler = set(); eq(typeof handler, 'function', 'the app stores the handler the panel gives it');
      await act(async () => { handler(26.123456, 75.654321); }); await flush(30);
      const sp = L.s.to('/image-lab/spectrum').at(-1).body; eq(sp.point, { lat: 26.123456, lon: 75.654321 }); eq(sp.aoi_geojson, AOI); lacks(JSON.stringify(sp), 'expression');
      eq(qa(L.T('il-values'), '[data-il-row]').length, 12); for (const r of FX.spectrum_point.bands) has(text(q(L.T('il-values'), `[data-il-row="${r.band}"]`)), r.reflectance.toFixed(4));
      has(text(q(L.m.container, '[data-il-pin="p1"]')), 'P1 26.1235, 75.6543'); ok(q(L.m.container, '[data-spectrum]')); eq(qa(L.m.container, '[data-spectrum-point^="p1:"]').length, 12);
      for (let i = 0; i < 4; i += 1) { await act(async () => { handler(26 + i / 10, 75); }); await flush(20); }
      eq(qa(L.m.container, '[data-il-pin]').map((e) => e.getAttribute('data-il-pin')), ['p2', 'p3', 'p4', 'p5'], 'the oldest pin goes first; four are kept');
      await click(q(L.m.container, '[aria-label="Remove P3"]')); eq(qa(L.m.container, '[data-il-pin]').length, 3);
      route('/image-lab/spectrum', FX.spectrum_masked); await act(async () => { handler(26.9, 75.9); }); await flush(20);
      has(text(q(L.m.container, '[data-il-pin="p6"]')), 'no valid pixel'); eq(qa(L.T('il-values'), '[data-il-row]').filter((r) => text(r).includes('no value')).length, 12); eq(qa(L.m.container, '[data-spectrum-point^="p6:"]').length, 0, 'a masked pixel draws nothing');
      route('/image-lab/spectrum', FX.spectrum_area); await click(L.T('il-area')); await flush(20); ok(q(L.m.container, '[data-il-pin="area"]'), 'area mean pin'); eq(qa(L.m.container, '[data-spectrum-point^="area:"]').length, 12);
      eq(L.s.to('/image-lab/spectrum').at(-1).body.point, undefined, 'the area mean sends no point'); await click(q(L.m.container, '[aria-label="Remove area mean"]')); ok(!q(L.m.container, '[data-il-pin="area"]'));
      await click(L.T('il-inspect')); eq(L.cb.pick.at(-1), null, 'click mode released');
    } finally { await L.done(); }
    const L2 = await mountLab({ routes: { spectrum: { __status: 422, detail: 'point needs a latitude' } } });
    try { await openSection(L2.m, 'inspect'); await click(L2.T('il-inspect')); await act(async () => { L2.cb.pick.at(-1)()(1, 2); }); await flush(20); has(text(L2.T('il-inspect-error')), 'point needs a latitude'); ok(!L2.T('il-values')); } finally { await L2.done(); }
  });

  test('Image Lab panel: with an expression layer shown, a click also reads the expression; a click mode taken over by another tool switches the button off', async () => {
    const L = await mountLab({ routes: { stats: FX.stats_ndvi, spectrum: FX.spectrum_point_expr } });
    try {
      await click(L.T('il-kind-expression')); await flush(450); await show(L); await openSection(L.m, 'inspect'); await click(L.T('il-inspect')); const handler = L.cb.pick.at(-1)(); await act(async () => { handler(26.1, 75.1); }); await flush(20);
      eq(L.s.to('/image-lab/spectrum').at(-1).body.expression, '(B8-B4)/(B8+B4)', 'the expression shown on the map is sent with the click');
      has(text(q(L.T('il-values'), '[data-il-row="expr"]')), String(FX.spectrum_point_expr.expression_value));
    } finally { await L.done(); }
    const cb = { pick: [] };
    const Host = () => { const [active, setActive] = useState(false); return (<div><button data-take onClick={() => setActive(false)}>x</button>
      <ImageLabPanel apiUrl="" drawnAOI={AOI} onShowOverlay={() => {}} onClearOverlay={() => {}} onAdjust={() => {}} pointPickActive={active} onSetPointPickHandler={(h) => { cb.pick.push(h); setActive(!!h); }} /></div>); };
    route('/image-lab/catalog', FX.catalog); const m = await mount(<Host />); await openSection(m, 'inspect');
    await click(q(m.container, '[data-testid="il-inspect"]')); eq(q(m.container, '[data-testid="il-inspect"]').getAttribute('aria-pressed'), 'true');
    await click(q(m.container, '[data-take]')); await flush(10); eq(q(m.container, '[data-testid="il-inspect"]').getAttribute('aria-pressed'), 'false', 'another tool took the click mode'); await m.unmount();
  });

  test('Image Lab panel: export links come from the backend, say what each file is, and are honest when the GeoTIFF is too big', async () => {
    const L = await mountLab();
    try {
      await openSection(L.m, 'export'); ok(L.T('il-export').disabled, 'nothing to export before a layer is shown'); await show(L); ok(!L.T('il-export').disabled);
      await typeInto(L.T('il-export-scale'), '30'); await click(L.T('il-export')); await flush(20);
      const b = L.s.to('/image-lab/export').at(-1).body; eq(b.scale, 30); eq(b.layer.bands, ['B4', 'B3', 'B2']); eq(b.layer.min.length, 3);
      const g = q(L.T('il-export-result'), '[data-il-link="geotiff"]'), p = q(L.T('il-export-result'), '[data-il-link="png"]');
      eq([g.getAttribute('href'), p.getAttribute('href')], [FX.export.geotiff_url, FX.export.png_url]); eq([g.getAttribute('target'), g.getAttribute('rel')], ['_blank', 'noopener noreferrer']);
      has(text(L.T('il-export-result')), 'not georeferenced'); has(text(L.T('il-export-result')), 'raw (unstretched) values');
      route('/image-lab/export', FX.export_no_tif); await click(L.T('il-export')); await flush(20); has(text(L.T('il-export-result')), 'GeoTIFF unavailable'); ok(!q(L.T('il-export-result'), '[data-il-link="geotiff"]')); has(text(L.T('il-export-result')), 'too large at this scale');
    } finally { await L.done(); }
  });

  test('Image Lab panel: leaving the panel removes its map layer and its click mode', async () => {
    const L = await mountLab(); await show(L); await openSection(L.m, 'inspect'); await click(L.T('il-inspect')); const c0 = L.cb.clear;
    await L.m.unmount(); ok(L.cb.clear > c0, 'overlay cleared'); eq(L.cb.pick.at(-1), null, 'click handler released'); L.s.restore();
  });

  // ───────────────────────────────────────────────────────────────────────────────────── layout and wiring
  test('Spectra bottom bar: the height is draggable on desktop (up = taller), limited, remembered, and fixed on phones', async () => {
    localStorage.clear();
    const m = await mount(<SpectraIntelBar apiUrl="" drawnAOI={null} isMobile={false} />); const body = () => q(m.container, '[data-spectra-bar-content]'), h = q(m.container, '[role="separator"]');
    eq(body().style.height, '300px'); eq(h.getAttribute('aria-orientation'), 'horizontal');
    await fire(h, ptr('pointerdown', 0, 500)); await fire(window, ptr('pointermove', 0, 440)); await fire(window, ptr('pointerup', 0, 440)); eq(body().style.height, '360px'); eq(localStorage.getItem('vayu.panel.spectraBar'), '360');
    await fire(h, ptr('pointerdown', 0, 500)); await fire(window, ptr('pointermove', 0, 5000)); await fire(window, ptr('pointerup', 0, 5000)); eq(body().style.height, '140px', 'minimum');
    await fire(h, ptr('pointerdown', 0, 500)); await fire(window, ptr('pointermove', 0, -5000)); await fire(window, ptr('pointerup', 0, -5000)); const max = Math.max(200, Math.round(window.innerHeight * 0.7)); eq(body().style.height, `${max}px`, 'maximum is 70% of the window');
    await m.unmount(); const m2 = await mount(<SpectraIntelBar apiUrl="" drawnAOI={null} isMobile={false} />); eq(q(m2.container, '[data-spectra-bar-content]').style.height, `${max}px`, 'remembered'); await m2.unmount();
    const mob = await mount(<SpectraIntelBar apiUrl="" drawnAOI={null} isMobile />); ok(!q(mob.container, '[role="separator"]'), 'no handle on phones'); eq(q(mob.container, '[data-spectra-bar-content]').style.height, '300px'); await mob.unmount();
    const collapsed = await mount(<SpectraIntelBar apiUrl="" drawnAOI={null} isMobile={false} />); await click(q(collapsed.container, 'button')); ok(!q(collapsed.container, '[role="separator"]'), 'no handle while collapsed'); await collapsed.unmount(); localStorage.clear();
  });

  test('Image Lab wiring: left and right panels are resizable, the Spectra tab shows the Image Lab (Intel Feed one click away, both kept mounted), and the lab layer sits above the Spectra layer', async () => {
    const app = read('src/App.jsx');
    ok(app.includes("usePersistentSize('vayu.panel.left', 330, 260, 560)") && app.includes("'vayu.panel.right.lab' : 'vayu.panel.right'"), 'saved sizes with limits');
    ok(app.includes('style={{ width:leftW,') && app.includes('style={{ width:rightW,') && !app.includes('width:330, flexShrink') && !app.includes('width:290, flexShrink'), 'the panels use the dragged widths');
    ok(app.includes('<ResizeHandle axis="x" value={leftW}') && app.includes('<ResizeHandle axis="x" grow="negative" value={rightW}'), 'one handle each, growing the right way');
    ok(app.includes("tab === 'Spectra' ? spectraRightEl : intelPanelEl"), 'Image Lab on the Spectra tab, Intel Feed elsewhere');
    const el = app.slice(app.indexOf('const spectraRightEl'), app.indexOf('const rightPanelEl'));
    ok(el.includes("display: spectraRightView === 'lab' ? 'block' : 'none'") && el.includes("display: spectraRightView === 'intel' ? 'block' : 'none'"), 'both panels stay mounted, one hidden');
    ok(el.includes('onShowOverlay={showLabOverlay}') && el.includes('onClearOverlay={clearLabOverlay}') && el.includes('onAdjust={adjustLabOverlay}') && el.includes('onSetPointPickHandler={setPointPickHandler}'), 'panel wired to the map');
    const show = app.slice(app.indexOf('const showLabOverlay = useCallback'), app.indexOf('const adjustLabOverlay'));
    ok(show.includes('zIndex: 6') && show.includes("tl.once('load', drop)") && show.indexOf('addTo(map)') < show.indexOf('removeLayer(old)'), 'above the Spectra layer; the old layer goes only after the new one has loaded');
    const clear = app.slice(app.indexOf('const clearLabOverlay'), app.indexOf('const handleEventClick'));
    ok(clear.includes('removeLayer(labOverlayRef.current)') && clear.includes('removeLayer(labPrevRef.current)') && clear.includes('setLabLegend(null)'), 'clearing removes both layers and the colour bar');
    ok(app.includes('function styleLabLayer') && app.includes('el.style.filter = filterString(adj)'), 'display adjustments are a CSS filter on the layer only');
  });
}
