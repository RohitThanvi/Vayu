import { test, eq, ok, has } from './harness.jsx';
import { createTileCache, fetchTileBytes } from '../src/lib/view3d/tilecache.js';
import { createVectorTileStore } from '../src/lib/view3d/vectorTiles.js';
import { BUILDING_ZOOM, parseBuildings } from '../src/lib/view3d/buildings.js';
import { lonLatToTile, tileCorner } from '../src/lib/view3d/geo.js';
import { fakeCacheStorage, mkVectorTile, poly, rect } from './vtfix.js';

const bytesOf = (...n) => new Uint8Array(n).buffer;
const T = lonLatToTile(75.787, 26.912, BUILDING_ZOOM), NW = tileCorner(BUILDING_ZOOM, T.x, T.y);
const tileBytes = () => mkVectorTile({ building: [poly(rect(NW.lon + 0.002, NW.lat - 0.004, 0.0006), { render_height: 20 }, 1)] }, BUILDING_ZOOM, T.x, T.y);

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
}
