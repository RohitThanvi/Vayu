import React, { act } from 'react';
import fs from 'node:fs';
import path from 'node:path';
import { test, mount, flush, click, text, q, eq, ok, has, lacks } from './harness.jsx';
import MyLocationButton from '../src/components/MyLocationButton.jsx';
import * as ML from '../src/lib/myLocation.js';

const read = (p) => fs.readFileSync(path.join(process.cwd(), p), 'utf8');
const fix = (latitude, longitude, accuracy) => ({ coords: { latitude, longitude, accuracy } });

function fakeL() {
  const log = { circles: [], dots: [], groups: [] };
  const L = {
    layerGroup() { const g = { layers: [], removed: false, addTo(m) { g.map = m; return g; }, addLayer(l) { g.layers.push(l); return g; }, clearLayers() { g.layers = []; return g; }, remove() { g.removed = true; } }; log.groups.push(g); return g; },
    circle(ll, o) { const c = { kind: 'circle', ll, o }; log.circles.push(c); return c; },
    circleMarker(ll, o) { const c = { kind: 'dot', ll, o, popup: null, bindPopup(p) { c.popup = p; return c; } }; log.dots.push(c); return c; },
  };
  return { L, log };
}
function fakeMap() { const el = document.createElement('div'); const fits = []; return { fits, el, fitBounds(b, o) { fits.push([b, o]); }, getContainer: () => el }; }
function fakeGeo() { const g = { cleared: [], watches: 0, watchPosition(ok_, err, opts) { g.ok = ok_; g.err = err; g.opts = opts; g.watches++; return 7; }, clearWatch(id) { g.cleared.push(id); } }; return g; }
async function setup(props = {}) {
  const { L, log } = fakeL(), map = fakeMap(), geo = fakeGeo();
  const m = await mount(<MyLocationButton mapRef={{ current: map }} leaflet={L} geo={geo} secure refineMs={60000} {...props} />);
  const deliver = async (p) => { await act(async () => { geo.ok(p); }); await flush(5); };
  const fail = async (code) => { await act(async () => { geo.err({ code }); }); await flush(5); };
  return { m, L, log, map, geo, deliver, fail, btn: () => q(m.container, '[data-my-location]'), status: () => q(m.container, '[data-gps-status]') };
}

export function register() {
  test('My location helpers: a fix needs a real position; unknown accuracy stays unknown, never 0', () => {
    eq(ML.readFix(fix(26.9, 75.8, 12)), { lat: 26.9, lon: 75.8, accuracy: 12 });
    eq(ML.readFix(fix(26.9, 75.8, undefined)).accuracy, null); eq(ML.readFix(fix(26.9, 75.8, null)).accuracy, null);
    eq(ML.readFix(fix(26.9, 75.8, 0)).accuracy, null); eq(ML.readFix(fix(26.9, 75.8, NaN)).accuracy, null); eq(ML.readFix(fix(26.9, 75.8, -3)).accuracy, null);
    for (const bad of [null, undefined, {}, { coords: null }, fix(null, 75, 5), fix(26, undefined, 5), fix('x', 75, 5), fix(91, 75, 5), fix(26, 181, 5), fix(-91, 0, 5), fix(NaN, 0, 5)]) eq(ML.readFix(bad), null, `rejects ${JSON.stringify(bad)}`);
    eq(ML.readFix(fix(0, 0, 5)), { lat: 0, lon: 0, accuracy: 5 });           // 0,0 is a valid place, not "missing"
  });

  test('My location helpers: a better fix means a smaller known radius', () => {
    const a = { lat: 1, lon: 1, accuracy: 50 };
    eq(ML.isBetterFix(null, a), true); eq(ML.isBetterFix(a, { ...a, accuracy: 20 }), true); eq(ML.isBetterFix(a, { ...a, accuracy: 50 }), false);
    eq(ML.isBetterFix(a, { ...a, accuracy: 80 }), false); eq(ML.isBetterFix(a, { ...a, accuracy: null }), false);
    eq(ML.isBetterFix({ ...a, accuracy: null }, a), true); eq(ML.isBetterFix({ ...a, accuracy: null }, { ...a, accuracy: null }), false);
  });

  test('My location helpers: the view covers the accuracy circle, has a floor, and is wider in degrees of longitude away from the equator', () => {
    const b = ML.viewBounds({ lat: 0, lon: 10, accuracy: 500 });
    const mLat = (b[1][0] - b[0][0]) / 2 * 111320, mLon = (b[1][1] - b[0][1]) / 2 * 111320;
    ok(Math.abs(mLat - 500) < 1 && Math.abs(mLon - 500) < 1, `500 m each way at the equator, got ${mLat} / ${mLon}`);
    const hi = ML.viewBounds({ lat: 60, lon: 10, accuracy: 500 });
    ok((hi[1][1] - hi[0][1]) > 1.9 * (b[1][1] - b[0][1]), 'at 60 degrees a degree of longitude is half as long, so the span in degrees doubles');
    const tiny = ML.viewBounds({ lat: 26.9, lon: 75.8, accuracy: 3 }), floor = (tiny[1][0] - tiny[0][0]) / 2 * 111320;
    ok(Math.abs(floor - ML.MIN_VIEW_RADIUS_M) < 0.5, `floor ${ML.MIN_VIEW_RADIUS_M} m, got ${floor}`);
    const unk = ML.viewBounds({ lat: 26.9, lon: 75.8, accuracy: null }); ok(unk.flat().every(Number.isFinite), 'unknown accuracy still gives a usable view');
    ok(ML.viewBounds({ lat: 89.9999, lon: 0, accuracy: 100 }).flat().every(Number.isFinite), 'near the pole stays finite');
  });

  test('My location helpers: wording states the 95% confidence radius, flags weak fixes and never invents one', () => {
    eq([ML.accuracyLabel(12.4), ML.accuracyLabel(1500), ML.accuracyLabel(null)], ['±12 m', '±1.5 km', 'accuracy not reported']);
    has(ML.fixMessage({ lat: 1, lon: 1, accuracy: 8 }, false), '±8 m (95% confidence)'); lacks(ML.fixMessage({ lat: 1, lon: 1, accuracy: 8 }, false), 'rough');
    has(ML.fixMessage({ lat: 1, lon: 1, accuracy: 900 }, false), 'rough position'); has(ML.fixMessage({ lat: 1, lon: 1, accuracy: null }, false), 'accuracy not reported');
    lacks(ML.fixMessage({ lat: 1, lon: 1, accuracy: null }, false), '0 m'); has(ML.fixMessage({ lat: 1, lon: 1, accuracy: 30 }, true), 'Still improving');
    has(ML.geoErrorMessage(1), 'permission was denied'); has(ML.geoErrorMessage(2), 'could not work out'); has(ML.geoErrorMessage(3), 'Timed out'); has(ML.geoErrorMessage(99), 'Could not get');
    eq(ML.coordLabel({ lat: 26.912345678, lon: 75.78 }), '26.912346, 75.780000');
  });

  test('My location: a tap asks the device for a high-accuracy position and shows that it is looking', async () => {
    const t = await setup();
    eq(t.btn().getAttribute('aria-label'), 'Show my location'); ok(!t.status(), 'no status before the tap');
    await click(t.btn());
    eq(t.geo.watches, 1); eq(t.geo.opts.enableHighAccuracy, true); eq(t.geo.opts.maximumAge, 0);
    eq(t.status().getAttribute('data-gps-status'), 'locating'); eq(t.status().getAttribute('data-tone'), 'busy'); eq(t.btn().getAttribute('data-busy'), 'true');
    eq(t.log.dots.length, 0, 'nothing is marked before there is a fix');
  });

  test('My location: the first fix is marked (dot + accuracy circle at the reported place and radius) and the map zooms to it', async () => {
    const t = await setup(); await click(t.btn());
    await t.deliver(fix(26.912345, 75.787654, 40));
    eq(t.log.circles.length, 1); eq(t.log.circles[0].ll, [26.912345, 75.787654]); eq(t.log.circles[0].o.radius, 40);
    eq(t.log.dots.length, 1); eq(t.log.dots[0].ll, [26.912345, 75.787654]);
    eq(t.map.fits.length, 1); const [b, o] = t.map.fits[0];
    ok(b[0][0] < 26.912345 && b[1][0] > 26.912345 && b[0][1] < 75.787654 && b[1][1] > 75.787654, 'the view contains the point');
    ok((b[1][0] - b[0][0]) / 2 * 111320 >= 39.9, 'and the whole accuracy circle'); eq(o.maxZoom, ML.MAX_FIT_ZOOM);
    eq(t.status().getAttribute('data-gps-status'), 'refining'); eq(t.status().getAttribute('data-tone'), 'ok'); has(text(t.status()), '±40 m (95% confidence)');
  });

  test('My location: it keeps the better fix, ignores a worse one, and stops listening once the fix is good', async () => {
    const t = await setup(); await click(t.btn());
    await t.deliver(fix(26.9, 75.8, 60)); await t.deliver(fix(26.9001, 75.8001, 30));
    eq(t.log.dots.at(-1).ll, [26.9001, 75.8001]); eq(t.log.circles.at(-1).o.radius, 30);
    const drawn = t.log.dots.length; await t.deliver(fix(26.95, 75.85, 90));
    eq(t.log.dots.length, drawn, 'a worse fix does not move the marker'); eq(t.geo.cleared.length, 0, 'still listening');
    await t.deliver(fix(26.9002, 75.8002, ML.GOOD_ACCURACY_M));
    eq(t.geo.cleared, [7], 'stops at a good fix'); eq(t.status().getAttribute('data-gps-status'), 'done'); lacks(text(t.status()), 'improving');
    eq(t.log.groups[0].layers.length, 2, 'one circle and one dot in the layer, not a pile of old ones');
  });

  test('My location: a rough fix is flagged as rough, not presented as the plot', async () => {
    const t = await setup(); await click(t.btn()); await t.deliver(fix(26.9, 75.8, 2500));
    eq(t.status().getAttribute('data-tone'), 'warn'); has(text(t.status()), 'rough position'); has(text(t.status()), '±2.5 km');
  });

  test('My location: a fix without a reported accuracy gets a dot but no circle, and says the accuracy is unknown', async () => {
    const t = await setup(); await click(t.btn()); await t.deliver(fix(26.9, 75.8, undefined));
    eq(t.log.circles.length, 0, 'no circle (radius 0 would claim a precise fix)'); eq(t.log.dots.length, 1);
    eq(t.status().getAttribute('data-tone'), 'warn'); has(text(t.status()), 'accuracy not reported'); eq(t.map.fits.length, 1);
  });

  test('My location: an unusable position is ignored (no marker, no zoom, still waiting)', async () => {
    const t = await setup(); await click(t.btn());
    await t.deliver(fix(null, null, 5)); await t.deliver({}); await t.deliver(fix(95, 10, 5));
    eq(t.log.dots.length, 0); eq(t.map.fits.length, 0); eq(t.status().getAttribute('data-gps-status'), 'locating');
  });

  test('My location: permission denied, unavailable and timeout each say so, and mark nothing', async () => {
    for (const [code, frag] of [[1, 'permission was denied'], [2, 'could not work out'], [3, 'Timed out']]) {
      const t = await setup(); await click(t.btn()); await t.fail(code);
      eq(t.status().getAttribute('data-gps-status'), 'error'); eq(t.status().getAttribute('data-tone'), 'error'); has(text(t.status()), frag);
      eq(t.log.dots.length, 0); eq(t.map.fits.length, 0); eq(t.btn().getAttribute('data-busy'), 'false'); eq(t.geo.cleared, [7], 'listening stopped');
      await t.m.unmount();
    }
  });

  test('My location: no location support, or an insecure page, is reported without calling the device', async () => {
    const { L } = fakeL(), map = fakeMap();
    const none = await mount(<MyLocationButton mapRef={{ current: map }} leaflet={L} geo={null} secure />);
    const prev = Object.getOwnPropertyDescriptor(globalThis.navigator, 'geolocation');
    await click(q(none.container, '[data-my-location]')); has(text(q(none.container, '[data-gps-status]')), 'does not offer location'); eq(q(none.container, '[data-gps-status]').getAttribute('data-tone'), 'error');
    const geo = fakeGeo(), ins = await mount(<MyLocationButton mapRef={{ current: map }} leaflet={L} geo={geo} secure={false} />);
    await click(q(ins.container, '[data-my-location]')); has(text(q(ins.container, '[data-gps-status]')), 'secure (https)'); eq(geo.watches, 0); void prev;
  });

  test('My location: if the person pans or zooms, later improvements update the marker but do not move their map', async () => {
    const t = await setup(); await click(t.btn()); await t.deliver(fix(26.9, 75.8, 80)); eq(t.map.fits.length, 1);
    await act(async () => { t.map.el.dispatchEvent(new window.Event('pointerdown', { bubbles: true })); });
    await t.deliver(fix(26.9003, 75.8003, 20));
    eq(t.map.fits.length, 1, 'no second zoom'); eq(t.log.dots.at(-1).ll, [26.9003, 75.8003], 'but the marker still improves');
    await click(t.btn()); await t.deliver(fix(26.7, 75.6, 50)); eq(t.map.fits.length, 2, 'a new tap zooms again');
  });

  test('My location: after the refine window it stops listening and keeps the best fix; an error after a fix keeps it too', async () => {
    const t = await setup({ refineMs: 40 }); await click(t.btn()); await t.deliver(fix(26.9, 75.8, 70));
    await flush(80); eq(t.geo.cleared, [7]); eq(t.status().getAttribute('data-gps-status'), 'done'); eq(t.log.dots.length, 1); lacks(text(t.status()), 'improving');
    const u = await setup(); await click(u.btn()); await u.deliver(fix(26.9, 75.8, 70)); await u.fail(3);
    eq(u.status().getAttribute('data-tone'), 'ok'); eq(u.log.dots.length, 1, 'marker kept'); lacks(text(u.status()), 'Timed out');
  });

  test('My location: the popup gives the coordinates and radius, says a GPS point is not a boundary, and Remove clears everything', async () => {
    const t = await setup(); await click(t.btn()); await t.deliver(fix(26.912345, 75.787654, 35));
    const pop = t.log.dots[0].popup; ok(pop, 'popup bound'); const pt = pop.textContent;
    has(pt, '26.912345, 75.787654'); has(pt, '±35 m (95% confidence)'); has(pt, 'not your plot\'s boundary');
    await act(async () => { pop.querySelector('[data-gps-remove]').click(); }); await flush(5);
    eq(t.log.groups[0].layers.length, 0); eq(t.log.groups[0].removed, true); eq(t.geo.cleared, [7]); ok(!t.status(), 'status gone');
  });

  test('My location: a second tap starts clean (old marker and watch removed first); unmounting cleans up', async () => {
    const t = await setup(); await click(t.btn()); await t.deliver(fix(26.9, 75.8, 50));
    await click(t.btn()); eq(t.geo.cleared, [7], 'old watch cleared'); eq(t.log.groups[0].removed, true, 'old layer removed'); eq(t.geo.watches, 2);
    await t.deliver(fix(26.8, 75.7, 50)); eq(t.log.groups[1].layers.length, 2);
    await t.m.unmount(); eq(t.log.groups[1].removed, true); eq(t.geo.cleared.length, 2);
  });

  test('My location: it only marks the spot - it never draws an analysis area or sends anything', async () => {
    const src = read('src/components/MyLocationButton.jsx');
    for (const bad of ['onAreaDrawn', 'drawGroup', 'aoiBounds', 'fetch(', 'XMLHttpRequest', 'localStorage']) ok(!src.includes(bad), `no ${bad}`);
    const t = await setup(); await click(t.btn()); await t.deliver(fix(26.9, 75.8, 20)); eq(t.log.groups.length, 1, 'only its own layer group');
  });

  test('My location wiring: the button sits left of the place search and the search box keeps its position', () => {
    const app = read('src/App.jsx'), bar = app.slice(app.indexOf('function PlaceSearchBar'), app.indexOf('// ── Progress'));
    ok(app.includes("import MyLocationButton from './components/MyLocationButton';")); ok(bar.includes('<MyLocationButton mapRef={mapRef} />'));
    ok(bar.indexOf('<MyLocationButton') < bar.indexOf('<input'), 'on the left, so it never sits over the map\'s zoom and draw controls at the right edge'); ok(/top: isMobile \? 54 : 58/.test(bar));
  });
}
