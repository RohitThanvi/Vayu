// Test fixtures for the 3D view: a fake CacheStorage and a vector-tile builder (several layers in one tile, like OpenFreeMap's).
import geojsonvt from 'geojson-vt';
import vtpbf from 'vt-pbf';

export function fakeCacheStorage({ failOpen = false, failPut = null } = {}) {
  const stores = new Map(), log = { opens: 0, puts: 0, deletes: 0 };
  const mk = (map) => ({
    async match(u) { const r = map.get(String(u.url || u)); return r ? r.clone() : undefined; },
    async put(u, r) { if (failPut) throw failPut; log.puts += 1; map.delete(String(u.url || u)); map.set(String(u.url || u), r); },
    async delete(u) { log.deletes += 1; return map.delete(String(u.url || u)); },
    async keys() { return [...map.keys()].map((url) => ({ url })); },
  });
  return { log, stores,
    async open(name) { log.opens += 1; if (failOpen) throw new Error('storage blocked'); if (!stores.has(name)) stores.set(name, new Map()); return mk(stores.get(name)); },
    async delete(name) { return stores.delete(name); } };
}

/** layers: { building: [GeoJSON Feature, ...], transportation: [...] } -> Uint8Array of an MVT tile at z/x/y (features in lon/lat). */
export function mkVectorTile(layers, z, x, y) {
  const out = {};
  for (const [name, features] of Object.entries(layers)) {
    const idx = new geojsonvt({ type: 'FeatureCollection', features }, { maxZoom: Math.max(z, 14), indexMaxZoom: Math.max(z, 14), tolerance: 0 });
    out[name] = idx.getTile(z, x, y);
  }
  return vtpbf.fromGeojsonVt(out, { version: 2 });
}
export const poly = (ring, props = {}, id) => ({ type: 'Feature', id, properties: props, geometry: { type: 'Polygon', coordinates: [ring] } });
export const line = (coords, props = {}, id) => ({ type: 'Feature', id, properties: props, geometry: { type: 'LineString', coordinates: coords } });
export const rect = (lon, lat, dLon, dLat = dLon) => [[lon, lat], [lon + dLon, lat], [lon + dLon, lat + dLat], [lon, lat + dLat], [lon, lat]];
