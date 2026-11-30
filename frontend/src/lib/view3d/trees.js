// Procedural trees for the stylised world. OpenStreetMap/OpenFreeMap has no individual trees, so trees are PLACED, not surveyed: a jittered grid inside mapped wooded land (landcover wood), orchards (farmland/orchard)
// and parks (park layer, and grass of subclass park/garden/village_green/recreation_ground), kept off roads, water and buildings. The same tile always gives the same trees. Pure (no Cesium or DOM).
// Field values follow OpenMapTiles' landcover/park layers (github.com/openmaptiles/openmaptiles).
import { roadStyle } from './world.js';

export const TREE_SPACING_M = { wood: 13, orchard: 9, park: 26 };
const PARKY_GRASS = new Set(['park', 'garden', 'village_green', 'recreation_ground']);
export const TREE_PALETTE = ['#3f7d3a', '#4c8c42', '#5b9a4a', '#3a6e3a', '#6aa04f', '#466f35'];
/** What kind of tree area is this land feature? null = no trees (e.g. plain grass, fields, sand, residential). */
export function treeAreaKind(f) {
  if (f.kind === 'landcover') { if (f.cls === 'wood') return 'wood'; if (f.cls === 'farmland' && f.sub === 'orchard') return 'orchard'; if (f.cls === 'grass' && PARKY_GRASS.has(f.sub)) return 'park'; return null; }
  if (f.kind === 'park') return 'park';
  return null;
}

const hash = (a, b, c) => { let h = (Math.imul(a | 0, 374761393) + Math.imul(b | 0, 668265263) + Math.imul(c | 0, 2147483647)) | 0; h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) >>> 0) / 4294967296; };
function inParts(x, y, parts) {          // even-odd across all rings of one feature: holes stay holes
  let inside = false;
  for (const a of parts) for (let i = 0, j = a.length - 2; i < a.length; j = i, i += 2) {
    const xi = a[i], yi = a[i + 1], xj = a[j], yj = a[j + 1];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
function segmentGrid(roads, mPerUnit, extent) {
  const CELL = 128, grid = new Map(), cell = (v) => Math.floor(v / CELL);
  for (const r of roads) {
    const reach = (roadStyle(r.cls).w / 2 + 2.2) / mPerUnit;                          // half the road plus pavement and a margin, in tile units
    for (const a of r.parts) for (let i = 0; i + 3 < a.length; i += 2) {
      const seg = { x1: a[i], y1: a[i + 1], x2: a[i + 2], y2: a[i + 3], reach };
      for (let cx = cell(Math.min(seg.x1, seg.x2) - reach); cx <= cell(Math.max(seg.x1, seg.x2) + reach); cx++) for (let cy = cell(Math.min(seg.y1, seg.y2) - reach); cy <= cell(Math.max(seg.y1, seg.y2) + reach); cy++) { const k = `${cx}/${cy}`; if (!grid.has(k)) grid.set(k, []); grid.get(k).push(seg); }
    }
  }
  return { near(x, y) {
    const list = grid.get(`${cell(x)}/${cell(y)}`); if (!list) return false;
    for (const s of list) { const dx = s.x2 - s.x1, dy = s.y2 - s.y1, l2 = dx * dx + dy * dy, t = l2 ? Math.max(0, Math.min(1, ((x - s.x1) * dx + (y - s.y1) * dy) / l2)) : 0, ex = s.x1 + t * dx - x, ey = s.y1 + t * dy - y; if (ex * ex + ey * ey < s.reach * s.reach) return true; }
    return false;
  } };
}
const unitsToLonLat = (z, x, y, ux, uy, extent) => { const n = 2 ** z; return { lon: ((x + ux / extent) / n) * 360 - 180, lat: (Math.atan(Math.sinh(Math.PI * (1 - (2 * (y + uy / extent)) / n))) * 180) / Math.PI }; };

/** Trees for one source tile. prepared = prepareWorldTile(tile); avoid(lon, lat) -> true where a tree must not stand (e.g. on a building). Returns [{ lon, lat, h (m), r (crown radius, m), shade (palette index) }], at most maxTrees, spread over the whole tile. */
export function placeTrees(prepared, { z, x, y, latDeg, avoid = () => false, maxTrees = 800 }) {
  if (!prepared || maxTrees <= 0) return [];
  const extent = prepared.extent || 4096, mPerUnit = (40075016.686 * Math.cos((latDeg * Math.PI) / 180)) / 2 ** z / extent, roads = segmentGrid(prepared.roads, mPerUnit, extent);
  // Too much tree land for the cap? Widen the grid spacing for ALL areas at once (decided from the bounding boxes), so candidates cover the whole tile evenly instead of filling the first columns scanned.
  const areas = prepared.land.map((f) => ({ f, kind: treeAreaKind(f) })).filter((a) => a.kind);
  const est = areas.reduce((n, { f, kind }) => { const st = TREE_SPACING_M[kind] / mPerUnit; return n + ((f.bbox[2] - f.bbox[0]) / st) * ((f.bbox[3] - f.bbox[1]) / st); }, 0);
  const widen = est > maxTrees * 3 ? Math.sqrt(est / (maxTrees * 3)) : 1, cand = [], limit = maxTrees * 8;
  for (const { f, kind } of areas) {
    const step = (TREE_SPACING_M[kind] * widen) / mPerUnit, bb = f.bbox, gx0 = Math.floor(bb[0] / step), gx1 = Math.ceil(bb[2] / step), gy0 = Math.floor(bb[1] / step), gy1 = Math.ceil(bb[3] / step);
    for (let gx = gx0; gx <= gx1 && cand.length < limit; gx++) for (let gy = gy0; gy <= gy1 && cand.length < limit; gy++) {
      const ux = (gx + 0.5 + (hash(gx, gy, x * 31 + y) - 0.5) * 0.7) * step, uy = (gy + 0.5 + (hash(gy, gx, y * 17 + x) - 0.5) * 0.7) * step;
      if (ux < 0 || uy < 0 || ux > extent || uy > extent || !inParts(ux, uy, f.parts) || roads.near(ux, uy)) continue;
      if (prepared.water.some((w) => ux >= w.bbox[0] && ux <= w.bbox[2] && uy >= w.bbox[1] && uy <= w.bbox[3] && inParts(ux, uy, w.parts))) continue;
      cand.push({ ux, uy, gx, gy });
    }
  }
  const stride = cand.length > maxTrees ? cand.length / maxTrees : 1, out = [];          // still over the cap (bounding boxes overestimate): keep every k-th candidate so coverage stays even
  for (let i = 0; i < cand.length && out.length < maxTrees; i += stride) {
    const c = cand[Math.floor(i)], p = unitsToLonLat(z, x, y, c.ux, c.uy, extent); if (avoid(p.lon, p.lat)) continue;
    const h = 5 + hash(c.gx, c.gy, 7) * 7; out.push({ lon: p.lon, lat: p.lat, h, r: 1.6 + h * 0.22, shade: Math.floor(hash(c.gx, c.gy, 11) * TREE_PALETTE.length) });
  }
  return out;
}
