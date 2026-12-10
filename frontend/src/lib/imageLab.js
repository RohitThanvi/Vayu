/**
 * imageLab.js - the pure parts of the Image Lab (right panel of the Spectra tab): stretch choices, request bodies, histogram geometry, spectrum scaling,
 * default dates. No React, no network, so every rule is testable on its own.
 *
 * Honest by construction: a stretch only changes how values are DRAWN; "no data" stays null (never 0); a mode that cannot be computed returns null and
 * the panel says so instead of inventing a range.
 */

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export const STRETCH_MODES = [
  ['p2_p98', 'Percentile clip 2-98 %'],
  ['p1_p99', 'Percentile clip 1-99 %'],
  ['p5_p95', 'Percentile clip 5-95 %'],
  ['minmax', 'Full range (min to max)'],
  ['mean_2sd', 'Mean \u00b1 2 standard deviations'],
  ['fixed', 'Fixed (reflectance 0-0.3)'],
  ['manual', 'Manual'],
];
export const DEFAULT_STRETCH_MODE = 'p2_p98';
export const BAND_COLORS = ['#e5484d', '#3fb950', '#4c9be8'];          // R, G, B channel colours for the histograms
export const PIN_COLORS = ['#e5484d', '#4c9be8', '#f5a524', '#3fb950'];
export const MAX_PINS = 4;

const finitePair = (p) => Array.isArray(p) && p.length === 2 && p.every((x) => typeof x === 'number' && Number.isFinite(x)) && p[1] > p[0];

/**
 * min/max per channel for a stretch mode, from the /stats channels. `fixed` is the catalogue's fixed reflectance range for reflectance layers, or the
 * index preset's own range when one is chosen. Returns null when any channel cannot supply the mode (no data, no spread).
 */
export function stretchFromStats(mode, channels, fixed = null) {
  if (!Array.isArray(channels) || !channels.length) return null;
  const mins = [], maxs = [];
  for (const ch of channels) {
    const pair = mode === 'fixed' ? fixed : ch?.suggested?.[mode];
    if (!finitePair(pair)) return null;
    mins.push(pair[0]); maxs.push(pair[1]);
  }
  return { min: mins, max: maxs };
}

/** The `layer` part of a /render, /stats or /export body. Stats ignores min/max, so they are only sent when known. */
export function layerPayload(layer, stretch) {
  const out = { kind: layer.kind, gamma: stretch?.gamma ?? 1 };
  if (layer.kind === 'rgb') out.bands = [...layer.rgb];
  if (layer.kind === 'single') { out.bands = [layer.band]; out.palette = layer.palette; }
  if (layer.kind === 'expression') { out.expression = layer.expression; out.palette = layer.palette; }
  if (stretch && Array.isArray(stretch.min) && Array.isArray(stretch.max)) { out.min = [...stretch.min]; out.max = [...stretch.max]; }
  return out;
}

export function sourcePayload(aoi, source) {
  const body = { aoi_geojson: aoi, cloud_mask: !!source.cloudMask };
  if (source.sceneId) body.scene_id = source.sceneId;
  else { body.start_date = source.start; body.end_date = source.end; }
  return body;
}

/** Today (local) and N days before, as YYYY-MM-DD. */
export function defaultDates(days = 60, now = new Date()) {
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - days);
  return { start: iso(start), end: iso(now) };
}

/** A key that changes exactly when something that needs a new analysis (not just a new stretch) changes. */
export function layerKey(layer, source) {
  return JSON.stringify([layer.kind, layer.kind === 'rgb' ? layer.rgb : layer.kind === 'single' ? layer.band : layer.expression, source.sceneId || [source.start, source.end], !!source.cloudMask]);
}

// ── histogram geometry ───────────────────────────────────────────────────────
/** The x-axis of a histogram: the data range, widened so both handles are always on it. */
export function histogramAxis(hist, min, max) {
  if (hist && Number.isFinite(hist.lo) && Number.isFinite(hist.hi) && hist.hi > hist.lo) return [Math.min(hist.lo, min), Math.max(hist.hi, max)];
  const span = (max - min) || 1;
  return [min - span * 0.25, max + span * 0.25];
}
export const valueToFraction = (v, lo, hi) => (v - lo) / (hi - lo);
/** Pointer x -> value. rect is the svg's bounding box; a zero-width box (not laid out) returns null instead of dividing by it. */
export function valueFromPointer(clientX, rect, lo, hi) {
  if (!rect || !(rect.width > 0)) return null;
  return lo + clamp((clientX - rect.left) / rect.width, 0, 1) * (hi - lo);
}
/** Move one handle, keeping min < max by at least `gap`. which = 'min' | 'max'. */
export function moveHandle(which, value, min, max, gap) {
  if (which === 'min') return [Math.min(value, max - gap), max];
  return [min, Math.max(value, min + gap)];
}
/** Bar heights (0..1) for a histogram, linear or logarithmic (log1p, so empty bins stay empty). */
export function barHeights(counts, log = false) {
  if (!Array.isArray(counts) || !counts.length) return [];
  const f = log ? (c) => Math.log1p(c) : (c) => c;
  const top = Math.max(...counts.map(f));
  return top > 0 ? counts.map((c) => f(c) / top) : counts.map(() => 0);
}

// ── spectrum geometry ────────────────────────────────────────────────────────
/** A y-axis top that is a round number just above the largest reflectance (never below 0.1). */
export function niceMax(v) {
  if (!Number.isFinite(v) || v <= 0.1) return 0.1;
  const steps = [0.1, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.5, 2.0];
  return steps.find((s) => s >= v) ?? Math.ceil(v);
}
/** Split a spectrum into runs of consecutive bands that have a value, so a masked band is a gap in the line and never a dip to zero. */
export function spectrumRuns(rows) {
  const runs = []; let cur = [];
  for (const r of rows || []) {
    if (typeof r.reflectance === 'number' && Number.isFinite(r.reflectance)) cur.push(r);
    else if (cur.length) { runs.push(cur); cur = []; }
  }
  if (cur.length) runs.push(cur);
  return runs;
}

// ── map legend ───────────────────────────────────────────────────────────────
export function legendFor(layer, stretch, paletteColors, title) {
  if (layer.kind === 'rgb' || !paletteColors || !stretch) return null;
  const note = (stretch.gamma !== 1 ? `Gamma ${stretch.gamma} is applied, so the colours are not evenly spaced between the ends; ` : '') + 'values outside are drawn in the end colours.';
  return { title, min: stretch.min[0], max: stretch.max[0], palette: paletteColors, note };
}

/** CSS filter for the display-only adjustments (1 = unchanged); 'none' when nothing is adjusted. */
export function filterString({ brightness = 1, contrast = 1, saturate = 1 } = {}) {
  return brightness === 1 && contrast === 1 && saturate === 1 ? 'none' : `brightness(${brightness}) contrast(${contrast}) saturate(${saturate})`;
}

/** POST JSON; throws Error(detail) with the backend's own message. */
export async function postJson(url, body, signal) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal });
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw new Error((data && (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))) || `Request failed (${res.status})`);
  return data;
}
