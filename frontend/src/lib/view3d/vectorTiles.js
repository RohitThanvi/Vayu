// One shared store for OpenFreeMap vector tiles. A single zoom-14 tile holds buildings, roads, water, parks and land cover, so it is downloaded ONCE (cache-first, de-duplicated while in flight) and parsed ONCE
// (small LRU of parsed tiles), then read by the building, road/water drape and tree code. Layer names and fields follow the OpenMapTiles schema (github.com/openmaptiles/openmaptiles, layers/*/*.yaml).
import { PbfReader } from 'pbf';
import { VectorTile } from '@mapbox/vector-tile';
import { LRU } from './geo.js';
import { fetchTileBytes } from './tilecache.js';
import { getTileTemplate, tileUrl } from './buildings.js';

/** getTemplate() -> OpenFreeMap tile URL template (read from its TileJSON). Missing tiles (404/204: open sea, empty land) resolve to null, not an error; other HTTP errors and network errors reject. */
export function createVectorTileStore({ cache = null, fetchImpl, getTemplate = getTileTemplate, parsedSize = 24 } = {}) {
  const parsed = new LRU(parsedSize), pending = new Map(), ctl = new AbortController(); const stats = { network: 0, cache: 0, empty: 0 };
  async function get(z, x, y) {
    const key = `ofm/${z}/${x}/${y}`, hit = parsed.get(key); if (hit !== undefined) return hit;
    if (pending.has(key)) return pending.get(key);
    const p = (async () => {
      const tpl = await getTemplate();
      const r = await fetchTileBytes({ cache, key, url: tileUrl(tpl, z, x, y), signal: ctl.signal, fetchImpl });
      if (!r.bytes) { if (r.status === 404 || r.status === 204) { stats.empty += 1; parsed.set(key, null); return null; } throw new Error(`vector tile HTTP ${r.status}`); }
      stats[r.fromCache ? 'cache' : 'network'] += 1;
      const tile = new VectorTile(new PbfReader(r.bytes)); parsed.set(key, tile); return tile;
    })().finally(() => pending.delete(key));
    pending.set(key, p); return p;
  }
  return { get, stats, close: () => ctl.abort() };
}
