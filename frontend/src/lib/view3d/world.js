// The stylised ground for the 3D view: roads (with pavement edges and lane markings), water, parks and land use, drawn as vectors onto a canvas that Cesium drapes over the terrain. No DOM or Cesium in here:
// the canvas context is passed in, so the drawing is testable with a recording stand-in.
// Data: OpenFreeMap vector tiles in the OpenMapTiles schema (layers transportation, water, waterway, landcover, landuse, park; fields class and brunnel; see github.com/openmaptiles/openmaptiles layers/*/*.yaml).
// HONESTY NOTES: road widths below are typical real-world values chosen for a readable picture, NOT surveyed widths; colours are a stylised palette, not a land-use survey. Zoom-14 tiles are the most detailed OpenFreeMap serves,
// so deeper levels draw the same vectors scaled up (still crisp, no new detail).
import { metersPerPixel } from './geo.js';

export const DRAPE_MIN_LEVEL = 12;          // below this the ground layer is transparent (a whole city is a few pixels, and drawing it is wasted work)
export const SOURCE_MAX_ZOOM = 14;

// ---- style (stylised palette; "overlay" tints land lightly over satellite imagery, "stylised" paints the ground solid) ----
export const GROUND_BASE = '#c8cdb4';
export const LAND_COLOURS = { wood: '#5f8a4e', grass: '#9dbd77', farmland: '#c9cf8b', sand: '#e0d3a1', wetland: '#7fae8f', rock: '#a39d93', ice: '#e8f1f5' };
export const LANDUSE_COLOURS = {
  residential: '#d8d3c5', commercial: '#d9cdbb', retail: '#e0cfb4', industrial: '#c3c0bb', parking: '#bdbdbd', garages: '#bdbab5', railway: '#b6b2ad',
  school: '#d8d4b8', university: '#d8d4b8', college: '#d8d4b8', kindergarten: '#d8d4b8', library: '#d8d4b8', hospital: '#e3cfcf', military: '#c9b8a8', quarry: '#b8a98f', dam: '#b0b0b0',
  cemetery: '#a9bf95', pitch: '#a8c98a', playground: '#b6cf8e', stadium: '#a8c98a', track: '#c7a98a', theme_park: '#a9c88b', zoo: '#a9c88b',
};
export const PARK_COLOUR = '#7fb069';
export const WATER_COLOUR = '#4f9ac7', POOL_COLOUR = '#6bc3e0';
export const ROADS = {          // class -> { w: typical width in metres, tier: draw order (higher on top), fill, casing }
  service:   { w: 3.5, tier: 0, fill: '#8d8d92', casing: '#cfccc4' },
  track:     { w: 3,   tier: 0, fill: '#b59f7e', casing: null },
  path:      { w: 1.6, tier: 0, fill: '#d9c9a6', casing: null },
  busway:    { w: 3.5, tier: 0, fill: '#8d8d92', casing: '#cfccc4' },
  minor:     { w: 5.5, tier: 1, fill: '#85858a', casing: '#cfccc4' },
  tertiary:  { w: 7,   tier: 2, fill: '#7d7d82', casing: '#cfccc4', marks: true },
  secondary: { w: 8.5, tier: 3, fill: '#76767b', casing: '#cfccc4', marks: true },
  primary:   { w: 10,  tier: 4, fill: '#707075', casing: '#cfccc4', marks: true },
  trunk:     { w: 12,  tier: 5, fill: '#6b6b70', casing: '#cfccc4', marks: true },
  motorway:  { w: 14,  tier: 6, fill: '#66666b', casing: '#cfccc4', marks: true },
};
export const RAIL = { w: 2.6, fill: '#5d5a57', tie: '#cfc7bb' };
const DEFAULT_ROAD = ROADS.minor;
export const roadStyle = (cls) => ROADS[String(cls || '').replace(/_construction$/, '')] || DEFAULT_ROAD;      // unknown classes draw as a minor road instead of vanishing
export const isRail = (cls) => cls === 'rail' || cls === 'transit';
const SKIP_ROAD_CLASSES = new Set(['ferry', 'aerialway', 'bus_guideway', 'raceway']);

// ---- decode: one pass per source tile, cached, so a zoom-14 tile that backs dozens of deeper imagery tiles is decoded once ----
const cacheByTile = new WeakMap();
function decode(feature, extent) {
  const parts = feature.loadGeometry(), out = []; let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const part of parts) {
    const a = new Float32Array(part.length * 2);
    for (let i = 0; i < part.length; i++) { const x = part[i].x, y = part[i].y; a[2 * i] = x; a[2 * i + 1] = y; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    if (part.length >= 2) out.push(a);
  }
  return out.length ? { parts: out, bbox: [x0, y0, x1, y1] } : null;
}
/** Everything the ground drawing needs from one parsed OpenFreeMap tile. */
export function prepareWorldTile(tile) {
  if (!tile) return null;
  const hit = cacheByTile.get(tile); if (hit) return hit;
  const layers = tile.layers || {}, ext = (l) => (l && l.extent) || 4096;
  const out = { extent: ext(layers.transportation || layers.water || layers.landcover || layers.landuse || layers.park), land: [], water: [], waterways: [], roads: [], rails: [] };
  const each = (name, fn) => { const l = layers[name]; if (!l) return; for (let i = 0; i < l.length; i++) { const f = l.feature(i); fn(f, f.properties || {}, l.extent || 4096); } };
  each('landcover', (f, p, e) => { if (f.type !== 3) return; const g = decode(f, e); if (g) out.land.push({ kind: 'landcover', cls: p.class, sub: p.subclass, ...g }); });
  each('landuse', (f, p, e) => { if (f.type !== 3 || !LANDUSE_COLOURS[p.class]) return; const g = decode(f, e); if (g) out.land.push({ kind: 'landuse', cls: p.class, ...g }); });
  each('park', (f, p, e) => { if (f.type !== 3) return; const g = decode(f, e); if (g) out.land.push({ kind: 'park', cls: p.class, ...g }); });
  each('water', (f, p, e) => { if (f.type !== 3) return; const g = decode(f, e); if (g) out.water.push({ cls: p.class, ...g }); });
  each('waterway', (f, p, e) => { if (f.type !== 2 || p.brunnel === 'tunnel') return; const g = decode(f, e); if (g) out.waterways.push({ cls: p.class, ...g }); });
  each('transportation', (f, p, e) => {
    if (f.type !== 2 || p.brunnel === 'tunnel' || p.indoor === 1 || SKIP_ROAD_CLASSES.has(p.class)) return;      // underground and indoor ways are not on the surface
    const g = decode(f, e); if (!g) return;
    if (isRail(p.class)) out.rails.push({ cls: p.class, bridge: p.brunnel === 'bridge', ...g }); else out.roads.push({ cls: p.class, bridge: p.brunnel === 'bridge', ...g });
  });
  out.roads.sort((a, b) => (roadStyle(a.cls).tier - roadStyle(b.cls).tier) || (Number(a.bridge) - Number(b.bridge)));
  cacheByTile.set(tile, out); return out;
}

// ---- draw ----
/** Maps the source tile's extent coordinates into one imagery tile. level is the imagery level; the source is zoom min(level, 14), so k = 2^(level - z) imagery tiles share one source tile. */
export function tileTransform({ level, tx, ty, size = 256, extent = 4096 }) {
  const z = Math.min(level, SOURCE_MAX_ZOOM), k = 2 ** (level - z), sx = Math.floor(tx / k), sy = Math.floor(ty / k), w = extent / k;
  return { z, x: sx, y: sy, k, x0: (tx - sx * k) * w, y0: (ty - sy * k) * w, w, scale: size / w };
}
/** Source tile (z, x, y) needed to draw imagery tile (level, tx, ty). */
export const sourceTileFor = (level, tx, ty) => { const z = Math.min(level, SOURCE_MAX_ZOOM), k = 2 ** (level - z); return { z, x: Math.floor(tx / k), y: Math.floor(ty / k) }; };

const hits = (bb, x0, y0, x1, y1) => !(bb[2] < x0 || bb[0] > x1 || bb[3] < y0 || bb[1] > y1);
function trace(ctx, parts, tf, close) {
  for (const a of parts) {
    ctx.moveTo((a[0] - tf.x0) * tf.scale, (a[1] - tf.y0) * tf.scale);
    for (let i = 2; i < a.length; i += 2) ctx.lineTo((a[i] - tf.x0) * tf.scale, (a[i + 1] - tf.y0) * tf.scale);
    if (close) ctx.closePath();
  }
}
const fillPolys = (ctx, list, tf, win, colour, alpha) => {
  ctx.fillStyle = colour; ctx.globalAlpha = alpha; ctx.beginPath(); let n = 0;
  for (const f of list) if (hits(f.bbox, win[0], win[1], win[2], win[3])) { trace(ctx, f.parts, tf, true); n += 1; }
  if (n) ctx.fill('evenodd'); ctx.globalAlpha = 1; return n;
};

/** Draw the ground for imagery tile (level, tx, ty) onto ctx (size x size pixels). `prepared` is prepareWorldTile(...) of the matching source tile (null = nothing to draw, e.g. open sea).
 *  mode 'stylised': solid ground colours. mode 'overlay': land is only lightly tinted so the satellite image underneath still shows; roads and water stay solid. Returns counts, for diagnostics. */
export function drawWorldTile(ctx, prepared, { level, tx, ty, size = 256, latDeg = 0, mode = 'stylised' }) {
  const stats = { land: 0, water: 0, roads: 0, rails: 0 };
  const stylised = mode === 'stylised';
  if (stylised) { ctx.fillStyle = GROUND_BASE; ctx.fillRect(0, 0, size, size); }
  if (!prepared) return stats;
  const tf = tileTransform({ level, tx, ty, size, extent: prepared.extent }), mpp = metersPerPixel(latDeg, level) * 256 / size;
  const pxOf = (m, minPx) => Math.max(m / mpp, minPx), margin = 40 / tf.scale, win = [tf.x0 - margin, tf.y0 - margin, tf.x0 + tf.w + margin, tf.y0 + tf.w + margin];
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.setLineDash([]);
  const landA = stylised ? 1 : 0.3;
  // land: land cover first, then land use, then parks on top
  for (const kind of ['landcover', 'landuse', 'park']) {
    const byColour = new Map();
    for (const f of prepared.land) { if (f.kind !== kind) continue; const c = kind === 'park' ? PARK_COLOUR : kind === 'landuse' ? LANDUSE_COLOURS[f.cls] : LAND_COLOURS[f.cls]; if (!c) continue; if (!byColour.has(c)) byColour.set(c, []); byColour.get(c).push(f); }
    for (const [c, list] of byColour) stats.land += fillPolys(ctx, list, tf, win, c, kind === 'park' ? landA * 0.85 : landA);
  }
  // water
  const pools = prepared.water.filter((f) => f.cls === 'swimming_pool'), lakes = prepared.water.filter((f) => f.cls !== 'swimming_pool');
  stats.water += fillPolys(ctx, lakes, tf, win, WATER_COLOUR, 0.92) + fillPolys(ctx, pools, tf, win, POOL_COLOUR, 1);
  ctx.strokeStyle = WATER_COLOUR; ctx.globalAlpha = 0.92;
  for (const f of prepared.waterways) {
    if (!hits(f.bbox, win[0], win[1], win[2], win[3])) continue;
    ctx.lineWidth = pxOf(f.cls === 'river' ? 14 : f.cls === 'canal' ? 8 : 2.5, 1.2); ctx.beginPath(); trace(ctx, f.parts, tf, false); ctx.stroke(); stats.water += 1;
  }
  ctx.globalAlpha = 1;
  // rail: a dark line with pale ties (dashes across the line read as sleepers)
  for (const f of prepared.rails) {
    if (!hits(f.bbox, win[0], win[1], win[2], win[3])) continue;
    ctx.strokeStyle = RAIL.fill; ctx.lineWidth = pxOf(RAIL.w, 1.4); ctx.setLineDash([]); ctx.beginPath(); trace(ctx, f.parts, tf, false); ctx.stroke();
    const tie = pxOf(RAIL.w, 1.4); if (tie >= 2.5) { ctx.strokeStyle = RAIL.tie; ctx.lineWidth = tie * 0.45; ctx.setLineDash([tie * 0.35, tie * 1.2]); ctx.beginPath(); trace(ctx, f.parts, tf, false); ctx.stroke(); ctx.setLineDash([]); }
    stats.rails += 1;
  }
  // roads: for each tier (and bridges last within it) draw pavement edges, then the asphalt, then lane markings, so a higher tier covers the lower roads it crosses
  const visible = prepared.roads.filter((f) => hits(f.bbox, win[0], win[1], win[2], win[3]));
  const groups = new Map(); for (const f of visible) { const key = roadStyle(f.cls).tier * 2 + (f.bridge ? 1 : 0); if (!groups.has(key)) groups.set(key, []); groups.get(key).push(f); }
  for (const key of [...groups.keys()].sort((a, b) => a - b)) {
    const list = groups.get(key), bridge = key % 2 === 1;
    const pass = (styleFor, widthFor, dash) => {
      for (const f of list) { const st = roadStyle(f.cls), c = styleFor(st, f); if (!c) continue; ctx.strokeStyle = c; ctx.lineWidth = widthFor(st); ctx.setLineDash(dash ? dash(st) : []); ctx.beginPath(); trace(ctx, f.parts, tf, false); ctx.stroke(); }
    };
    pass((st) => (bridge ? '#4a4a4e' : st.casing), (st) => pxOf(st.w + (bridge ? 2.4 : 3), st.w / mpp + 1));
    pass((st) => st.fill, (st) => pxOf(st.w, 1));
    pass((st) => (st.marks && st.w / mpp >= 5 ? 'rgba(255,255,255,0.8)' : null), () => Math.max(0.9, 0.25 / mpp), (st) => [Math.max(2, 3 / mpp), Math.max(3, 5 / mpp)]);
    ctx.setLineDash([]); stats.roads += list.length;
  }
  ctx.restore(); return stats;
}
