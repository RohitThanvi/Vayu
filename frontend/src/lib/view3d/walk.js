// First-person "walk the streets" logic for the 3D view: where a step takes you, what blocks you, how the eye height follows the ground. Pure functions plus one small index class; no Cesium or DOM,
// so it is fully unit-tested. The component (Terrain3D.jsx) feeds it key/pointer input every frame and applies the result to the camera.
export const EYE_HEIGHT_M = 1.7;
export const WALK_SPEED_MS = 3;         // stylised: a little brisker than a real stroll (about 1.4 m/s) so a street does not take minutes to cross
export const RUN_SPEED_MS = 8;
export const BODY_RADIUS_M = 0.45;
export const MAX_PITCH_RAD = (85 * Math.PI) / 180;
const M_PER_DEG = 111320;               // metres per degree of latitude (spherical approximation; fine for a few hundred metres of walking)
const OVERHEAD_MIN_HEIGHT_M = 2.5;      // a building part that starts above this (a bridge, an overhang) leaves room to walk underneath

export const metersToDegrees = (dEast, dNorth, latDeg) => ({ dLon: dEast / (M_PER_DEG * Math.max(Math.cos((latDeg * Math.PI) / 180), 0.01)), dLat: dNorth / M_PER_DEG });

/** Movement in metres (east, north) for this frame. heading 0 = north, increasing clockwise (Cesium's convention). input = { forward, back, left, right, run } booleans or -1..1 numbers (touch pad). Diagonals are not faster. */
export function stepVector(headingRad, input, dt, { walk = WALK_SPEED_MS, run = RUN_SPEED_MS } = {}) {
  const axis = (v) => (v === true ? 1 : !v ? 0 : Math.max(0, Math.min(1, Number(v) || 0)));       // key (boolean) or analog touch value 0..1
  const f = axis(input.forward) - axis(input.back), r = axis(input.right) - axis(input.left);
  const fwd = Math.max(-1, Math.min(1, f)), side = Math.max(-1, Math.min(1, r)), len = Math.hypot(fwd, side);
  if (!len || !(dt > 0)) return { dEast: 0, dNorth: 0 };
  const speed = (input.run ? run : walk) * Math.min(dt, 0.1), nf = fwd / Math.max(len, 1), ns = side / Math.max(len, 1);       // dt is capped so a stalled frame cannot teleport you through a wall
  const sin = Math.sin(headingRad), cos = Math.cos(headingRad);
  return { dEast: speed * (nf * sin + ns * cos), dNorth: speed * (nf * cos - ns * sin) };
}

/** Mouse/touch look: dragging right turns right, dragging down looks down. Pitch is clamped so you cannot flip over. */
export function lookStep({ heading, pitch }, dxPx, dyPx, radPerPx = 0.0035) {
  const TWO_PI = Math.PI * 2; let h = (heading + dxPx * radPerPx) % TWO_PI; if (h < 0) h += TWO_PI;
  return { heading: h, pitch: Math.max(-MAX_PITCH_RAD, Math.min(MAX_PITCH_RAD, pitch - dyPx * radPerPx)) };
}

/** Eases the eye height toward the ground so stepping over a terrain-mesh seam or a loading tile does not jolt the view. Large jumps (a tile finally loading under you) are followed faster. */
export function smoothHeight(current, target, dt) {
  if (!Number.isFinite(current)) return target; if (!Number.isFinite(target)) return current;
  const k = 1 - Math.exp(-Math.max(dt, 0) * (Math.abs(target - current) > 3 ? 20 : 10)); return current + (target - current) * k;
}

function inRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
const CELL_DEG = 0.0005;                // ~55 m cells for the lookup grid
const cellOf = (v) => Math.floor(v / CELL_DEG);

/** Building footprints you cannot walk through. add(tileKey, buildings) takes parseBuildings() output; remove(tileKey) drops a tile that was unloaded. */
export class CollisionIndex {
  constructor() { this.cells = new Map(); this.tiles = new Map(); }
  add(tileKey, buildings) {
    this.remove(tileKey); const entries = [];
    for (const b of buildings) {
      if (!b.rings || !b.rings[0] || b.minHeight >= OVERHEAD_MIN_HEIGHT_M) continue;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const [x, y] of b.rings[0]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      const e = { rings: b.rings, bbox: [x0, y0, x1, y1] }; entries.push(e);
      for (let cx = cellOf(x0); cx <= cellOf(x1); cx++) for (let cy = cellOf(y0); cy <= cellOf(y1); cy++) { const k = `${cx}/${cy}`; if (!this.cells.has(k)) this.cells.set(k, new Set()); this.cells.get(k).add(e); }
    }
    this.tiles.set(tileKey, entries);
  }
  remove(tileKey) {
    const entries = this.tiles.get(tileKey); if (!entries) return;
    for (const e of entries) for (let cx = cellOf(e.bbox[0]); cx <= cellOf(e.bbox[2]); cx++) for (let cy = cellOf(e.bbox[1]); cy <= cellOf(e.bbox[3]); cy++) { const s = this.cells.get(`${cx}/${cy}`); if (s) { s.delete(e); if (!s.size) this.cells.delete(`${cx}/${cy}`); } }
    this.tiles.delete(tileKey);
  }
  /** Is this exact point inside a building (inner courtyards, holes, count as open)? */
  contains(lon, lat) {
    const s = this.cells.get(`${cellOf(lon)}/${cellOf(lat)}`); if (!s) return false;
    for (const e of s) { const bb = e.bbox; if (lon < bb[0] || lon > bb[2] || lat < bb[1] || lat > bb[3]) continue; if (inRing(lon, lat, e.rings[0]) && !e.rings.slice(1).some((h) => inRing(lon, lat, h))) return true; }
    return false;
  }
  /** Is a body of this radius at the point touching a building? (the centre and four points around it) */
  blocked(lon, lat, radiusM = BODY_RADIUS_M) {
    const { dLon, dLat } = metersToDegrees(radiusM, radiusM, lat);
    return this.contains(lon, lat) || this.contains(lon + dLon, lat) || this.contains(lon - dLon, lat) || this.contains(lon, lat + dLat) || this.contains(lon, lat - dLat);
  }
  get size() { let n = 0; for (const e of this.tiles.values()) n += e.length; return n; }
}

/** Move by (dEast, dNorth) metres from { lon, lat }, sliding along a wall when the direct move is blocked (try east only, then north only). Standing inside a building (e.g. it loaded around you) is never a trap: any move is allowed. */
export function moveWithCollision(index, pos, dEast, dNorth, radiusM = BODY_RADIUS_M) {
  const at = (e, n) => { const d = metersToDegrees(e, n, pos.lat); return { lon: pos.lon + d.dLon, lat: pos.lat + d.dLat }; };
  const trapped = index && index.blocked(pos.lon, pos.lat, radiusM), free = (p) => !index || trapped || !index.blocked(p.lon, p.lat, radiusM);
  const full = at(dEast, dNorth); if (free(full)) return full;
  const alongE = at(dEast, 0); if (dEast && free(alongE)) return alongE;
  const alongN = at(0, dNorth); if (dNorth && free(alongN)) return alongN;
  return { lon: pos.lon, lat: pos.lat };
}
