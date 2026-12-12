/**
 * agent.js - pure helpers behind the Vayu agent chat: reading the server-sent event stream, folding events into a run's state, and making the downloadable files.
 * No React and no network here, so all of it is tested directly (ui-tests/agent.test.jsx).
 */

/** Cut a text buffer into complete server-sent events. Returns { events, rest }: `events` are parsed JSON objects (keep-alive comments and malformed lines are skipped), `rest` is the unfinished tail. */
export function parseSse(buffer) {
  const events = [];
  const parts = buffer.split('\n\n');
  const rest = parts.pop();
  for (const block of parts) {
    const data = block.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).replace(/^ /, '')).join('\n');
    try { events.push(JSON.parse(data)); } catch { /* a malformed event is skipped, never guessed at */ }
  }
  return { events, rest };
}

/** Read a fetch Response as events, calling onEvent for each as it arrives. Streams when the browser allows it, otherwise reads the whole body. */
export async function readEventStream(response, onEvent) {
  if (response.body && typeof response.body.getReader === 'function') {
    const reader = response.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (value) buf += dec.decode(value, { stream: !done });
      const { events, rest } = parseSse(buf);
      buf = rest;
      events.forEach(onEvent);
      if (done) break;
    }
    if (buf.trim()) parseSse(buf + '\n\n').events.forEach(onEvent);
    return;
  }
  parseSse(`${await response.text()}\n\n`).events.forEach(onEvent);
}

// ── run state ────────────────────────────────────────────────────────────────────────────────────
/** A run's state from the plan preview: every step waiting. */
export function newRun(preview) {
  const steps = (preview.plan?.steps || []).filter((s) => preview.areas && preview.areas[s.place]);
  return { runId: null, status: 'starting', order: [], steps: steps.map((s) => ({ ...s, state: 'waiting', queueDepth: null })), results: {}, summary: null, message: null };
}

/** Fold one server event into a run (returns a new object). Unknown events change nothing. */
export function applyEvent(run, ev) {
  const steps = run.steps.map((s) => ({ ...s }));
  switch (ev.type) {
    case 'start':
      return { ...run, runId: ev.run_id, order: ev.order || [], status: 'running', steps };
    case 'step_start': {
      if (steps[ev.index]) { steps[ev.index].state = 'running'; steps[ev.index].queueDepth = ev.ee_queue_depth ?? null; }
      return { ...run, steps };
    }
    case 'step_result':
    case 'step_error': {
      const r = ev.result;
      if (steps[r.index]) steps[r.index].state = r.status === 'cancelled' ? 'cancelled' : ev.type === 'step_error' ? 'error' : 'done';
      return { ...run, steps, results: { ...run.results, [r.index]: r } };
    }
    case 'done':
      return { ...run, steps, status: ev.summary?.cancelled ? 'cancelled' : 'done', summary: ev.summary, results: Object.fromEntries((ev.results || []).map((r) => [r.index, r])) };
    case 'refused':
      return { ...run, steps, status: 'refused', message: ev.message };
    default:
      return run;
  }
}

export const orderedResults = (run) => Object.values(run.results).sort((a, b) => a.index - b.index);

export const STATUS_WORDS = {
  ok: 'Result', not_applicable: 'Does not apply here', insufficient: 'Not enough data', not_runnable: 'Could not be run as asked', error: 'Failed', cancelled: 'Stopped',
};

export function periodText(start, end) {
  return start && end ? `${start} to ${end}` : '';
}

// ── downloads ────────────────────────────────────────────────────────────────────────────────────
const csvCell = (v) => {
  let s = v === null || v === undefined ? '' : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;                  // a place name typed by a person must not become a spreadsheet formula
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** One CSV row per number (or one row for a step that has none), with the boundary used and the period so the file stands on its own. */
export function resultsToCsv(results) {
  const head = ['analysis', 'place', 'boundary_used', 'boundary_source', 'area_km2', 'period_start', 'period_end', 'status', 'headline', 'measure', 'value', 'unit'];
  const rows = [head];
  for (const r of results) {
    const base = [r.label, r.place, r.area?.display_name, r.area?.source, r.area?.area_km2, r.start, r.end, r.status, r.headline];
    if (r.numbers?.length) r.numbers.forEach((n) => rows.push([...base, n.label, n.value, n.unit]));
    else rows.push([...base, '', '', '']);
  }
  rows.push([]);
  rows.push(['Satellite-derived estimates; not checked against field data. Boundaries (c) OpenStreetMap contributors (ODbL).']);
  return rows.map((r) => r.map(csvCell).join(',')).join('\r\n') + '\r\n';
}

/** The boundaries that were analysed, as a GeoJSON FeatureCollection (what was actually used, simplified). */
export function areasToGeoJSON(areas) {
  return {
    type: 'FeatureCollection',
    features: Object.entries(areas || {}).filter(([, a]) => a && a.geometry).map(([place, a]) => ({
      type: 'Feature', geometry: a.geometry,
      properties: { place, name: a.name, display_name: a.display_name, osm_ref: a.osm_ref, source: a.source, area_km2: a.area_km2, attribution: a.attribution },
    })),
  };
}

export function safeFilename(base, ext) {
  return `${String(base || 'vayu').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'vayu'}.${ext}`;
}

/** Hand text to the browser as a file download. */
export function downloadText(filename, mime, text) {
  const url = URL.createObjectURL(new Blob([text], { type: mime }));
  const a = document.createElement('a');
  a.href = url; a.download = filename; a.rel = 'noopener';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Geometry bounds as [[south, west], [north, east]] for Leaflet's fitBounds, or null. */
export function geometryBounds(geom) {
  const pts = [];
  const walk = (c) => { if (typeof c[0] === 'number') pts.push(c); else c.forEach(walk); };
  if (geom && geom.coordinates) walk(geom.coordinates);
  if (!pts.length) return null;
  const lons = pts.map((p) => p[0]); const lats = pts.map((p) => p[1]);
  return [[Math.min(...lats), Math.min(...lons)], [Math.max(...lats), Math.max(...lons)]];
}
