// Persistent tile cache for the 3D view, on top of the browser's Cache Storage API (survives page reloads and closing the 3D view). Without it every opening re-downloads the same elevation and vector tiles, which is
// the largest part of the "slow" start. It is only ever an optimisation: every failure (no Cache Storage, private mode, quota exceeded, a corrupt entry) is swallowed and the caller simply fetches from the network.
// Entries are keyed by our own synthetic URL (not the real tile URL) because OpenFreeMap's real tile URLs change with every planet build; the entry carries its save time so old data expires (maxAgeMs).
export const TILE_CACHE_NAME = 'vayu-3d-tiles-v1';
const KEY_BASE = 'https://tile-cache.vayu.invalid/';
const STAMP = 'x-vayu-cached-at';

/** `storage` is CacheStorage (window.caches); it is injected so tests can use a fake. Returns { enabled, stats, get(key) -> ArrayBuffer|null, put(key, ArrayBuffer), clear() }. */
export function createTileCache({ storage = globalThis.caches, name = TILE_CACHE_NAME, maxEntries = 1200, maxAgeMs = 7 * 24 * 3600e3, now = () => Date.now(), trimEvery = 25 } = {}) {
  const stats = { hits: 0, misses: 0, puts: 0, errors: 0, expired: 0 };
  if (!storage || typeof storage.open !== 'function') return { enabled: false, stats, get: async () => null, put: async () => {}, clear: async () => {} };
  let opened = null, sincePut = 0, trimming = null, failures = 0;
  const open = () => opened || (opened = storage.open(name).catch((e) => { opened = null; throw e; }));
  const url = (key) => KEY_BASE + key;

  async function get(key) {
    if (failures >= 5) return null;                        // a persistently broken cache (e.g. blocked storage) stops costing time
    try {
      const c = await open(), res = await c.match(url(key));
      if (!res) { stats.misses += 1; return null; }
      const ts = Number(res.headers.get(STAMP));
      if (!Number.isFinite(ts) || now() - ts > maxAgeMs || ts > now() + 3600e3) { stats.expired += 1; stats.misses += 1; c.delete(url(key)).catch(() => {}); return null; }
      const bytes = await res.arrayBuffer(); if (!bytes.byteLength) { stats.misses += 1; return null; }
      stats.hits += 1; return bytes;
    } catch { stats.errors += 1; failures += 1; stats.misses += 1; return null; }
  }

  // Cache Storage has no automatic eviction, so keep it bounded: every trimEvery writes, delete the oldest entries beyond maxEntries (keys() lists entries in the order they were added).
  async function trim(c) {
    const keys = await c.keys(); const extra = keys.length - maxEntries;
    for (let i = 0; i < extra; i++) await c.delete(keys[i]);
  }
  async function put(key, bytes) {
    if (failures >= 5 || !bytes || !bytes.byteLength) return;
    try {
      const c = await open();
      await c.put(url(key), new Response(bytes, { status: 200, headers: { 'content-type': 'application/octet-stream', [STAMP]: String(now()) } }));
      stats.puts += 1;
      if (++sincePut >= trimEvery && !trimming) { sincePut = 0; trimming = trim(c).catch(() => { stats.errors += 1; }).finally(() => { trimming = null; }); }
    } catch { stats.errors += 1; failures += 1; }      // e.g. QuotaExceededError
  }
  async function clear() { try { opened = null; await storage.delete(name); } catch { /* nothing to clear */ } }
  return { enabled: true, stats, get, put, clear };
}

/** Cache-first byte fetch. Resolves { bytes, fromCache } on success, { bytes: null, status } on an HTTP error; a network error rejects (the caller decides how to report it).
 *  Saving to the cache is fire-and-forget: it never delays or fails the load. */
export async function fetchTileBytes({ cache, key, url, signal, fetchImpl = (u, o) => fetch(u, o) }) {
  const hit = cache ? await cache.get(key) : null;
  if (hit) return { bytes: hit, fromCache: true };
  const r = await fetchImpl(url, { signal });
  if (!r.ok) return { bytes: null, status: r.status };
  const bytes = await r.arrayBuffer();
  if (cache) cache.put(key, bytes).catch(() => {});
  return { bytes, fromCache: false };
}
