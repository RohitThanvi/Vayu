import { test, eq, ok, has } from './harness.jsx';
import { createTileCache, fetchTileBytes } from '../src/lib/view3d/tilecache.js';
import { createVectorTileStore } from '../src/lib/view3d/vectorTiles.js';
import { BUILDING_ZOOM, parseBuildings } from '../src/lib/view3d/buildings.js';
import { lonLatToTile, tileCorner } from '../src/lib/view3d/geo.js';
import { VectorTile } from '@mapbox/vector-tile';
import { PbfReader as Pbf } from 'pbf';
import { DRAPE_MIN_LEVEL, GROUND_BASE, LAND_COLOURS, PARK_COLOUR, ROADS, WATER_COLOUR, drawWorldTile, prepareWorldTile, roadStyle, sourceTileFor, tileTransform } from '../src/lib/view3d/world.js';
import { createWorldDrapeProvider } from '../src/lib/view3d/terrain.js';
import { BODY_RADIUS_M, CollisionIndex, EYE_HEIGHT_M, MAX_PITCH_RAD, RUN_SPEED_MS, WALK_SPEED_MS, lookStep, metersToDegrees, moveWithCollision, smoothHeight, stepVector } from '../src/lib/view3d/walk.js';
import { fakeCacheStorage, line, mkVectorTile, poly, rect } from './vtfix.js';

const bytesOf = (...n) => new Uint8Array(n).buffer;
const T = lonLatToTile(75.787, 26.912, BUILDING_ZOOM), NW = tileCorner(BUILDING_ZOOM, T.x, T.y);
const tileBytes = () => mkVectorTile({ building: [poly(rect(NW.lon + 0.002, NW.lat - 0.004, 0.0006), { render_height: 20 }, 1)] }, BUILDING_ZOOM, T.x, T.y);

// A tile (zoom 14, around Jaipur) with one of everything the ground drawing handles. f(u, v) = lon/lat at fraction u east, v south across the tile.
const SPAN = { lon: tileCorner(BUILDING_ZOOM, T.x + 1, T.y).lon - NW.lon, lat: NW.lat - tileCorner(BUILDING_ZOOM, T.x, T.y + 1).lat };
const f = (u, v) => [NW.lon + u * SPAN.lon, NW.lat - v * SPAN.lat];
const box = (u, v, du, dv) => [f(u, v), f(u + du, v), f(u + du, v + dv), f(u, v + dv), f(u, v)];
const worldTile = () => new VectorTile(new Pbf(mkVectorTile({
  landcover: [poly(box(0.1, 0.1, 0.3, 0.3), { class: 'wood', subclass: 'forest' }, 1), poly(box(0.5, 0.1, 0.2, 0.2), { class: 'grass', subclass: 'park' }, 2)],
  landuse: [poly(box(0.1, 0.6, 0.2, 0.2), { class: 'residential' }, 3), poly(box(0.4, 0.6, 0.1, 0.1), { class: 'made_up_class' }, 4)],
  park: [poly(box(0.6, 0.6, 0.2, 0.2), { class: 'national_park' }, 5)],
  water: [poly(box(0.7, 0.7, 0.2, 0.2), { class: 'lake' }, 6), poly(box(0.05, 0.9, 0.03, 0.03), { class: 'swimming_pool' }, 7)],
  waterway: [line([f(0, 0.5), f(1, 0.5)], { class: 'river' }, 8), line([f(0, 0.55), f(1, 0.55)], { class: 'stream', brunnel: 'tunnel' }, 9)],
  transportation: [
    line([f(0, 0.2), f(1, 0.2)], { class: 'primary' }, 10), line([f(0.5, 0), f(0.5, 1)], { class: 'minor' }, 11), line([f(0, 0.3), f(1, 0.3)], { class: 'motorway', brunnel: 'tunnel' }, 12),
    line([f(0, 0.8), f(1, 0.8)], { class: 'rail' }, 13), line([f(0, 0.9), f(1, 0.9)], { class: 'ferry' }, 14), line([f(0, 0.4), f(1, 0.4)], { class: 'primary', brunnel: 'bridge' }, 15),
    line([f(0.2, 0), f(0.2, 1)], { class: 'something_new' }, 16), line([f(0.3, 0), f(0.3, 1)], { class: 'path' }, 17),
  ],
}, BUILDING_ZOOM, T.x, T.y)));
function recorder() {
  const log = []; let dash = [];
  const ctx = { fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1, lineCap: '', lineJoin: '', save() {}, restore() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {},
    fill(rule) { log.push({ op: 'fill', colour: ctx.fillStyle, alpha: ctx.globalAlpha, rule }); }, stroke() { log.push({ op: 'stroke', colour: ctx.strokeStyle, width: ctx.lineWidth, dash: [...dash] }); },
    fillRect() { log.push({ op: 'fillRect', colour: ctx.fillStyle }); }, setLineDash(d) { dash = d; } };
  return { ctx, log };
}
const lvl14 = { level: BUILDING_ZOOM, tx: T.x, ty: T.y, size: 256, latDeg: 26.9 };

export function register() {
  // ------------------------------------------------------------------ persistent tile cache
  test('tile cache: a miss, then a put, then a hit returns the same bytes; stats count them', async () => {
    const c = createTileCache({ storage: fakeCacheStorage() });
    eq(await c.get('a/1'), null); await c.put('a/1', bytesOf(1, 2, 3, 4));
    eq([...new Uint8Array(await c.get('a/1'))], [1, 2, 3, 4]); eq([c.stats.hits, c.stats.misses, c.stats.puts], [1, 1, 1]);
  });
  test('tile cache: entries older than maxAgeMs are treated as missing and deleted', async () => {
    let t = 1_000_000; const st = fakeCacheStorage(), c = createTileCache({ storage: st, maxAgeMs: 1000, now: () => t });
    await c.put('k', bytesOf(9)); t += 999; ok(await c.get('k'), 'still fresh'); t += 2; eq(await c.get('k'), null); eq(c.stats.expired, 1); await new Promise((r) => setTimeout(r, 5)); eq(st.log.deletes, 1);
  });
  test('tile cache: stays bounded - the oldest entries beyond maxEntries are deleted', async () => {
    const st = fakeCacheStorage(), c = createTileCache({ storage: st, maxEntries: 3, trimEvery: 1 });
    for (let i = 0; i < 7; i++) { await c.put(`k${i}`, bytesOf(i + 1)); await new Promise((r) => setTimeout(r, 2)); }
    const keys = [...st.stores.get('vayu-3d-tiles-v1').keys()]; ok(keys.length <= 4, `bounded: ${keys.length}`); ok(!keys.some((k) => k.endsWith('/k0')), 'oldest is gone'); ok(keys.some((k) => k.endsWith('/k6')), 'newest kept');
  });
  test('tile cache: no Cache Storage, a blocked one, or a full one never throws and never blocks loading', async () => {
    const none = createTileCache({ storage: undefined }); eq(none.enabled, false); eq(await none.get('x'), null); await none.put('x', bytesOf(1));
    const blocked = createTileCache({ storage: fakeCacheStorage({ failOpen: true }) }); eq(await blocked.get('x'), null); await blocked.put('x', bytesOf(1)); ok(blocked.stats.errors >= 2);
    const full = createTileCache({ storage: fakeCacheStorage({ failPut: new Error('QuotaExceededError') }) }); await full.put('x', bytesOf(1)); eq(full.stats.errors, 1);
    let calls = 0; const counting = { open: async () => { calls += 1; throw new Error('no'); } }, c = createTileCache({ storage: counting });
    for (let i = 0; i < 20; i++) await c.get('x'); ok(calls <= 5, `gives up after repeated failures, opened ${calls} times`);
  });
  test('tile fetch: cache-first (no network on a hit), HTTP errors reported by status, a failing cache never fails the load', async () => {
    const c = createTileCache({ storage: fakeCacheStorage() }); let n = 0;
    const net = async () => { n += 1; return { ok: true, status: 200, arrayBuffer: async () => bytesOf(7, 7) }; };
    let r = await fetchTileBytes({ cache: c, key: 'z', url: 'https://t/1', fetchImpl: net }); eq([r.fromCache, n], [false, 1]); await new Promise((q) => setTimeout(q, 5));
    r = await fetchTileBytes({ cache: c, key: 'z', url: 'https://t/1', fetchImpl: net }); eq([r.fromCache, n, [...new Uint8Array(r.bytes)]], [true, 1, [7, 7]]);
    r = await fetchTileBytes({ cache: c, key: 'bad', url: 'u', fetchImpl: async () => ({ ok: false, status: 503 }) }); eq([r.bytes, r.status], [null, 503]);
    const broken = createTileCache({ storage: fakeCacheStorage({ failOpen: true }) }); r = await fetchTileBytes({ cache: broken, key: 'q', url: 'u', fetchImpl: net }); eq(r.bytes.byteLength, 2);
    let threw = false; try { await fetchTileBytes({ cache: c, key: 'neterr', url: 'u', fetchImpl: async () => { throw new TypeError('Failed to fetch'); } }); } catch { threw = true; } ok(threw, 'network errors reject');
  });

  // ------------------------------------------------------------------ shared vector tile store
  test('vector tiles: one download and one parse per tile, even for concurrent callers; empty tiles are null, other HTTP errors reject', async () => {
    const urls = []; const body = tileBytes();
    const fetchImpl = async (u) => { urls.push(u); if (u.includes('/404/')) return { ok: false, status: 404 }; if (u.includes('/500/')) return { ok: false, status: 500 }; return { ok: true, status: 200, arrayBuffer: async () => body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength) }; };
    const s = createVectorTileStore({ fetchImpl, getTemplate: async () => 'https://ofm.test/{z}/{x}/{y}.pbf' });
    const [a, b] = await Promise.all([s.get(BUILDING_ZOOM, T.x, T.y), s.get(BUILDING_ZOOM, T.x, T.y)]); ok(a && a === b, 'same parsed tile'); await s.get(BUILDING_ZOOM, T.x, T.y);
    eq(urls.length, 1); has(urls[0], `/${BUILDING_ZOOM}/${T.x}/${T.y}.pbf`);
    eq(parseBuildings(a, BUILDING_ZOOM, T.x, T.y).length, 1, 'parseBuildings accepts the parsed tile');
    eq(await s.get(14, 404, 404), null);
    let msg = ''; try { await s.get(14, 500, 500); } catch (e) { msg = e.message; } has(msg, 'HTTP 500');
  });
  test('vector tiles: a second store (a reopened 3D view) is served from the persistent cache with zero network requests', async () => {
    const storage = fakeCacheStorage(), body = tileBytes(); let n = 0;
    const fetchImpl = async () => { n += 1; return { ok: true, status: 200, arrayBuffer: async () => body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength) }; };
    const mk = () => createVectorTileStore({ cache: createTileCache({ storage }), fetchImpl, getTemplate: async () => 'https://ofm.test/{z}/{x}/{y}' });
    const s1 = mk(); await s1.get(BUILDING_ZOOM, T.x, T.y); eq(n, 1); await new Promise((r) => setTimeout(r, 10));
    const s2 = mk(), t = await s2.get(BUILDING_ZOOM, T.x, T.y); eq(n, 1, 'no new request'); eq(s2.stats.cache, 1); eq(parseBuildings(t, BUILDING_ZOOM, T.x, T.y).length, 1);
  });

  // ------------------------------------------------------------------ ground drawing (roads, water, parks, land use)
  test('world: decoding keeps surface features only - tunnels, ferries and unknown land-use classes are dropped, rails are separate, unknown road classes are kept', () => {
    const p = prepareWorldTile(worldTile());
    eq([p.land.length, p.water.length, p.waterways.length, p.roads.length, p.rails.length], [4, 2, 1, 5, 1], 'land = wood, park-grass, residential, park; waterway tunnel dropped; roads = primary, minor, bridge, something_new, path');
    ok(!p.roads.some((r) => r.cls === 'motorway' || r.cls === 'ferry'), 'tunnel and ferry not drawn on the surface');
    eq(roadStyle('something_new'), ROADS.minor, 'unknown classes draw as a minor road'); eq(roadStyle('primary_construction'), ROADS.primary);
    const tile = worldTile(); ok(prepareWorldTile(tile) === prepareWorldTile(tile), 'decoded once per tile'); eq(prepareWorldTile(null), null);
  });
  test('world: imagery tile -> source tile maths (levels above 14 reuse the zoom-14 tile and draw a window of it)', () => {
    eq(sourceTileFor(13, 10, 20), { z: 13, x: 10, y: 20 }); eq(sourceTileFor(16, 4 * 7 + 1, 4 * 9 + 2), { z: 14, x: 7, y: 9 }); eq(sourceTileFor(14, 3, 4), { z: 14, x: 3, y: 4 });
    const t = tileTransform({ level: 16, tx: 4 * 7 + 1, ty: 4 * 9 + 2, size: 256, extent: 4096 }); eq([t.x, t.y, t.k, t.x0, t.y0, t.w, t.scale], [7, 9, 4, 1024, 2048, 1024, 0.25]);
    const u = tileTransform({ level: 14, tx: 5, ty: 6, size: 256, extent: 4096 }); eq([u.x0, u.y0, u.w, u.scale], [0, 0, 4096, 1 / 16]);
  });
  test('world: stylised ground paints a base, then land, water, rail and roads in that order; roads get edges, asphalt, then lane markings, with higher tiers on top and bridges last', () => {
    const { ctx, log } = recorder(), st = drawWorldTile(ctx, prepareWorldTile(worldTile()), { ...lvl14, mode: 'stylised' });
    eq(log[0], { op: 'fillRect', colour: GROUND_BASE }); const fills = log.filter((l) => l.op === 'fill');
    ok(fills.every((l) => l.rule === 'evenodd'), 'polygon holes stay holes'); eq(fills[0].colour, LAND_COLOURS.wood); eq(fills[0].alpha, 1);
    ok(fills.some((l) => l.colour === PARK_COLOUR) && fills.some((l) => l.colour === WATER_COLOUR), 'park and water drawn');
    const lastLand = log.map((l, i) => (l.op === 'fill' && l.colour !== WATER_COLOUR && l.alpha !== undefined && l.colour !== '#6bc3e0' ? i : -1)).filter((i) => i >= 0).pop(), firstWater = log.findIndex((l) => l.op === 'fill' && l.colour === WATER_COLOUR);
    ok(lastLand < firstWater, 'water is drawn over land');
    const strokes = log.filter((l) => l.op === 'stroke'), idx = (colour, from = 0) => strokes.findIndex((l, i) => i >= from && l.colour === colour);
    const minorFill = idx(ROADS.minor.fill), primaryEdge = idx(ROADS.primary.casing, minorFill), primaryFill = idx(ROADS.primary.fill, primaryEdge), bridgeEdge = idx('#4a4a4e');
    ok(minorFill >= 0 && primaryEdge > minorFill && primaryFill > primaryEdge, 'minor asphalt, then the primary road edge over it, then primary asphalt');
    ok(bridgeEdge > primaryFill, 'the bridge is drawn after the ordinary road of the same class');
    ok(!strokes.some((l) => l.colour === 'rgba(255,255,255,0.8)'), 'at zoom 14 a primary road is ~1 px wide: no lane markings yet'); eq(st.rails, 1); eq(st.roads, 5);
    const deep = recorder(), k = 2 ** 3; drawWorldTile(deep.ctx, prepareWorldTile(worldTile()), { level: 17, tx: T.x * k + 3, ty: T.y * k + 1, size: 256, latDeg: 26.9, mode: 'overlay' });
    const marks = deep.log.filter((l) => l.op === 'stroke' && l.colour === 'rgba(255,255,255,0.8)'); ok(marks.length >= 1 && marks.every((l) => l.dash.length === 2), 'zoomed in, the primary road gets dashed lane markings');
  });
  test('world: overlay mode keeps the satellite visible (no base fill, land only tinted) but roads and water stay solid; tiles away from the features draw nothing', () => {
    const { ctx, log } = recorder(); drawWorldTile(ctx, prepareWorldTile(worldTile()), { ...lvl14, mode: 'overlay' });
    ok(!log.some((l) => l.op === 'fillRect'), 'no solid base'); ok(log.filter((l) => l.op === 'fill' && l.colour !== WATER_COLOUR && l.colour !== '#6bc3e0').every((l) => l.alpha < 0.5), 'land is a light tint');
    ok(log.filter((l) => l.op === 'fill' && l.colour === WATER_COLOUR).every((l) => l.alpha >= 0.9), 'water is nearly solid'); ok(log.some((l) => l.op === 'stroke' && l.colour === ROADS.primary.fill), 'roads are drawn');
    const far = recorder(), st = drawWorldTile(far.ctx, prepareWorldTile(worldTile()), { level: 16, tx: 4 * T.x + 3, ty: 4 * T.y + 3, size: 256, latDeg: 26.9, mode: 'overlay' });
    ok(st.roads < 5, `culling: the window in the far corner skips most roads (drew ${st.roads})`);
    const none = recorder(); eq(drawWorldTile(none.ctx, null, { ...lvl14, mode: 'overlay' }), { land: 0, water: 0, roads: 0, rails: 0 }); eq(none.log.length, 0); const sea = recorder(); drawWorldTile(sea.ctx, null, { ...lvl14, mode: 'stylised' }); eq(sea.log.length, 1, 'only the base');
  });
  test('world: road widths follow real-world metres at the tile\'s scale (wider when zoomed in), with a minimum so they stay visible', () => {
    const w = (level) => { const r = recorder(), k = 2 ** (level - 14); drawWorldTile(r.ctx, prepareWorldTile(worldTile()), { level, tx: T.x * k + Math.floor(k / 2), ty: T.y * k + Math.floor(0.2 * k), size: 256, latDeg: 26.9, mode: 'overlay' }); return r.log.filter((l) => l.op === 'stroke' && l.colour === ROADS.primary.fill).map((l) => l.width); };
    const near = w(18)[0], mid = w(16)[0]; ok(near > mid * 3, `deeper zoom draws wider: ${near} vs ${mid}`); ok(w(14)[0] >= 1, 'never thinner than 1 px');
  });
  test('world drape provider: transparent (shared, no work) below the minimum level; deeper levels ask the store for the zoom-14 ancestor; a failed tile is drawn empty and reported; minimumLevel is never set', async () => {
    let made = null; const C = { UrlTemplateImageryProvider: class { constructor(o) { made = o; } } }, asked = [], res = [];
    const cv = (n) => ({ width: 256, getContext: () => recorder().ctx, n }); let n = 0;
    const store = { get: async (z, x, y) => { asked.push([z, x, y]); if (x === 999) throw new Error('HTTP 500'); return worldTile(); } };
    const p = createWorldDrapeProvider(C, store, { mode: 'overlay', makeCanvas: () => cv(n++), onResult: (r) => res.push(r) });
    ok(!('minimumLevel' in made), 'minimumLevel stays unset (it makes Cesium load thousands of tiles)'); eq(made.maximumLevel, 18);
    const a = await p.requestImage(0, 0, 0), b = await p.requestImage(5, 3, DRAPE_MIN_LEVEL - 1); ok(a === b, 'one shared transparent canvas'); eq(asked.length, 0);
    await p.requestImage(4 * T.x + 1, 4 * T.y + 2, 16); eq(asked, [[14, T.x, T.y]]); await p.requestImage(999 * 4, 8, 16); eq(res.map((r) => r.ok), [true, false]); has(res[1].message, 'HTTP 500');
  });

  // ------------------------------------------------------------------ walk mode logic
  const LAT = 26.912, LON = 75.787;
  const at = (eM, nM) => { const d = metersToDegrees(eM, nM, LAT); return [LON + d.dLon, LAT + d.dLat]; };                 // local metres -> lon/lat
  const bld = (e0, n0, e1, n1, extra = {}) => ({ id: 1, rings: [[at(e0, n0), at(e1, n0), at(e1, n1), at(e0, n1), at(e0, n0)]], height: 10, minHeight: 0, ...extra });
  const dist = (v) => Math.hypot(v.dEast, v.dNorth), near = (a, b, tol = 1e-9) => Math.abs(a - b) < tol;
  test('walk: movement follows the heading (0 = north, clockwise), strafes, and diagonals are not faster', () => {
    const f = stepVector(0, { forward: true }, 0.1); ok(near(f.dEast, 0) && near(f.dNorth, WALK_SPEED_MS * 0.1), 'north at heading 0');
    const e = stepVector(Math.PI / 2, { forward: true }, 0.1); ok(near(e.dEast, WALK_SPEED_MS * 0.1) && near(e.dNorth, 0), 'east at heading 90 deg');
    const b = stepVector(0, { back: true }, 0.1); ok(near(b.dNorth, -WALK_SPEED_MS * 0.1), 'backwards');
    const r = stepVector(0, { right: true }, 0.1); ok(near(r.dEast, WALK_SPEED_MS * 0.1) && near(r.dNorth, 0), 'strafe right at heading 0 is east');
    const r2 = stepVector(Math.PI / 2, { right: true }, 0.1); ok(near(r2.dNorth, -WALK_SPEED_MS * 0.1), 'strafe right while facing east is south');
    ok(near(dist(stepVector(0.7, { forward: true, right: true }, 0.1)), WALK_SPEED_MS * 0.1), 'diagonal speed equals straight speed');
    ok(near(dist(stepVector(0, { forward: true, run: true }, 0.1)), RUN_SPEED_MS * 0.1), 'running'); eq(dist(stepVector(0, { forward: true, back: true }, 0.1)), 0, 'opposite keys cancel');
    eq(dist(stepVector(0, {}, 0.1)), 0); eq(dist(stepVector(0, { forward: true }, 0)), 0); ok(near(dist(stepVector(0, { forward: true }, 5)), WALK_SPEED_MS * 0.1), 'a stalled frame (dt 5 s) is capped, so you cannot jump through a wall');
    ok(near(dist(stepVector(0, { forward: 0.5 }, 0.1)), WALK_SPEED_MS * 0.05), 'analog touch input scales the speed');
  });
  test('walk: looking wraps the heading, clamps the pitch, and dragging down looks down', () => {
    const a = lookStep({ heading: 0.1, pitch: 0 }, -100, 0); ok(a.heading > 5.5 && a.heading < Math.PI * 2, `wrapped: ${a.heading}`);
    const b = lookStep({ heading: 0, pitch: 0 }, 0, 100000); eq(b.pitch, -MAX_PITCH_RAD); const c = lookStep({ heading: 0, pitch: 0 }, 0, -100000); eq(c.pitch, MAX_PITCH_RAD); ok(lookStep({ heading: 0, pitch: 0 }, 0, 50).pitch < 0, 'drag down = look down');
    ok(lookStep({ heading: 0, pitch: 0 }, 100, 0).heading > 0, 'drag right = turn right');
  });
  test('walk: eye height eases toward the ground, follows big jumps faster, and ignores missing data', () => {
    const s = smoothHeight(100, 101, 0.016); ok(s > 100 && s < 101, `eased ${s}`); ok(smoothHeight(100, 110, 0.016) - 100 > (smoothHeight(100, 101, 0.016) - 100) * 10 * 0.9, 'a big jump is followed faster');
    ok(near(smoothHeight(100, 105, 5), 105, 1e-6), 'converges'); eq(smoothHeight(NaN, 7, 0.016), 7); eq(smoothHeight(5, NaN, 0.016), 5); eq(smoothHeight(5, 5, 0.016), 5); eq(EYE_HEIGHT_M, 1.7);
  });
  test('walk collision: a building blocks you, holes (courtyards) and overhead parts do not, and unloading a tile frees it', () => {
    const idx = new CollisionIndex(), withHole = bld(20, 0, 40, 20); withHole.rings.push([at(25, 5), at(25, 15), at(35, 15), at(35, 5), at(25, 5)]);
    idx.add('t1', [bld(0, 0, 10, 10), withHole, bld(50, 0, 60, 10, { minHeight: 4 })]);
    eq(idx.size, 2, 'the elevated part (bridge/overhang) is not an obstacle'); ok(idx.contains(...at(5, 5))); ok(!idx.contains(...at(-5, 5))); ok(!idx.contains(...at(30, 10)), 'courtyard is open'); ok(idx.contains(...at(22, 10)), 'but the ring around it is solid');
    ok(!idx.contains(...at(55, 5)), 'you can walk under an elevated part'); ok(idx.blocked(...at(-0.3, 5)), 'touching: within body radius'); ok(!idx.blocked(...at(-2, 5)));
    idx.remove('t1'); ok(!idx.contains(...at(5, 5))); eq(idx.size, 0); idx.remove('nope');
  });
  test('walk collision: you stop at a wall, slide along it, cannot cut a corner, and are never trapped inside a building that loaded around you', () => {
    const idx = new CollisionIndex(); idx.add('t', [bld(0, 0, 10, 10)]);
    const p0 = { lon: at(-3, 5)[0], lat: at(-3, 5)[1] };
    let p = p0; for (let i = 0; i < 60; i++) p = moveWithCollision(idx, p, 0.3, 0);                      // walk east into the west wall
    ok(!idx.contains(p.lon, p.lat) && p.lon > p0.lon, 'moved, but stopped outside'); ok(!idx.blocked(p.lon, p.lat), 'never overlapping');
    const slide = moveWithCollision(idx, p, 0.3, 0.3); ok(slide.lat > p.lat && near(slide.lon, p.lon, 1e-12), 'diagonal into a wall slides north');
    let q = p; for (let i = 0; i < 80; i++) q = moveWithCollision(idx, q, 0.3, 0.3); ok(!idx.blocked(q.lon, q.lat), 'sliding all the way past the corner stays outside');
    const inside = { lon: at(5, 5)[0], lat: at(5, 5)[1] }, out = moveWithCollision(idx, inside, 0, 2); ok(out.lat > inside.lat, 'inside a building you can still walk out');
    const free = moveWithCollision(null, p0, 1, 1); ok(free.lon > p0.lon && free.lat > p0.lat, 'no index = free movement'); eq(BODY_RADIUS_M, 0.45);
  });
}
