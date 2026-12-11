/**
 * ImageLabPanel.jsx - the right-hand panel of the Spectra tab: look at the imagery the way a remote-sensing analyst does, not just receive a picture.
 *   Source    : date window (median composite) or one scene; cloud / shadow mask on or off.
 *   Layer     : colour composite (any three of the 12 bands, with the standard presets), a single band with a colour ramp, or an index / band-math expression.
 *   Stretch   : the contrast stretch (percentile clip, full range, mean +- 2 sd, fixed, manual) with the real histogram and draggable min / max, plus gamma.
 *   Display   : opacity, brightness, contrast, saturation - instant, display only.
 *   Inspect   : click the map to read all 12 band values and draw the spectral signature; compare up to four points and the area mean.
 *   Export    : GeoTIFF of the raw values, PNG of the picture as displayed.
 * A stretch, gamma, colour ramp or display adjustment changes how values are DRAWN, never the values. Sentinel-2 SR only. No claim is made about what any
 * colour means for a crop, a flood or a fire.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Histogram from './Histogram';
import SpectrumChart from './SpectrumChart';
import { legendNumber } from './MapLegend';
import {
  BAND_COLORS, DEFAULT_STRETCH_MODE, MAX_PINS, PIN_COLORS, STRETCH_MODES, clamp, defaultDates, layerKey, layerPayload, legendFor, postJson, sourcePayload, stretchFromStats,
} from '../lib/imageLab';

const S = {
  mono: "'JetBrains Mono','Courier New',monospace",
  surface: 'var(--vayu-surface)', surface2: 'var(--vayu-surface2)', border: 'var(--vayu-border)', text: 'var(--vayu-text)', text2: 'var(--vayu-text2)', text3: 'var(--vayu-text3)',
  accent: 'var(--vayu-accent)', gold: 'var(--vayu-gold)',
};
const label = { fontSize: 10.5, fontFamily: S.mono, color: S.text3, letterSpacing: 1, textTransform: 'uppercase', marginBottom: 3, display: 'block' };
const field = { width: '100%', boxSizing: 'border-box', background: S.surface2, border: `1px solid ${S.border}`, color: S.text, fontFamily: S.mono, fontSize: 12, padding: '5px 6px', borderRadius: 3 };
const btn = (primary, disabled) => ({
  background: primary ? S.accent : 'none', color: primary ? '#0a0c0f' : S.text2, border: `1px solid ${primary ? S.accent : S.border}`, borderRadius: 3, padding: '6px 10px',
  fontFamily: S.mono, fontSize: 11.5, letterSpacing: 0.8, textTransform: 'uppercase', cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.5 : 1,
});

const DEFAULT_ADJUST = { opacity: 1, brightness: 1, contrast: 1, saturate: 1 };
const DEFAULT_LAYER = { kind: 'rgb', preset: 'natural_color', rgb: ['B4', 'B3', 'B2'], band: 'B8', indexId: 'ndvi', expression: '(B8-B4)/(B8+B4)', palette: 'rdylgn' };

function Section({ id, title, open: openDefault = true, children }) {
  const [open, setOpen] = useState(openDefault);
  return (
    <div data-il-section={id} style={{ borderBottom: `1px solid ${S.border}` }}>
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} style={{ width: '100%', display: 'flex', background: 'none', border: 'none', cursor: 'pointer', padding: '9px 12px', color: S.accent, fontFamily: S.mono, fontSize: 11.5, letterSpacing: 1.5, textTransform: 'uppercase', textAlign: 'left' }}>
        <span>{title}</span><span style={{ marginLeft: 'auto', color: S.text3 }}>{open ? '▾' : '▸'}</span>
      </button>
      {open && <div style={{ padding: '0 12px 12px' }}>{children}</div>}
    </div>
  );
}

function NumberBox({ value, onCommit, testid, ariaLabel }) {
  return (
    <input data-testid={testid} aria-label={ariaLabel} type="number" step="any" key={`${testid}-${Math.round(value * 1e6)}`} defaultValue={Number(value.toFixed(5))}
      style={{ ...field, padding: '3px 5px', fontSize: 11.5 }}
      onBlur={(e) => { const n = parseFloat(e.target.value); if (Number.isFinite(n) && n !== value) onCommit(n); else e.target.value = Number(value.toFixed(5)); }}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
  );
}

export default function ImageLabPanel({ apiUrl, drawnAOI, onShowOverlay, onClearOverlay, onAdjust, pointPickActive, onSetPointPickHandler }) {
  const base = `${apiUrl}/api/v1/image-lab`;
  const [catalog, setCatalog] = useState(null);
  const [catalogError, setCatalogError] = useState(null);
  const [source, setSource] = useState(() => ({ ...defaultDates(60), sceneId: null, cloudMask: true }));
  const [scenes, setScenes] = useState({ loading: false, list: null, error: null, truncated: false });
  const [layer, setLayer] = useState(DEFAULT_LAYER);
  const [stretch, setStretch] = useState({ mode: DEFAULT_STRETCH_MODE, min: null, max: null, gamma: 1 });
  const [logHist, setLogHist] = useState(false);
  const [stats, setStats] = useState(null);
  const [shown, setShown] = useState(null);                       // { key, source, layer } of what is on the map now
  const [phase, setPhase] = useState('idle');                     // idle | loading | shown | nodata | error
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [refining, setRefining] = useState(null);                // null | 'preview' (fixed-range picture shown, refining) | 'stats' (reading statistics)
  const [adjust, setAdjust] = useState(DEFAULT_ADJUST);
  const [exprCheck, setExprCheck] = useState(null);
  const [inspect, setInspect] = useState(false);
  const [pins, setPins] = useState([]);
  const [area, setArea] = useState(null);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [inspectError, setInspectError] = useState(null);
  const [exportState, setExportState] = useState({ busy: false, result: null, error: null, scale: 20 });

  const latest = useRef({}); latest.current = { source, layer, stretch, shown, stats, catalog, drawnAOI };
  const tokenRef = useRef(0);
  const renderTimer = useRef(null);
  const pinCount = useRef(0);

  // ── catalogue (bands, presets, palettes, limits) from the backend
  useEffect(() => {
    let dead = false;
    fetch(`${base}/catalog`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`Could not load the Image Lab catalogue (${r.status}).`))))
      .then((c) => { if (!dead) setCatalog(c); }).catch((e) => { if (!dead) setCatalogError(/^Could not/.test(e.message) ? e.message : `Could not load the Image Lab controls (${e.message}). Check the connection and reload.`); });
    return () => { dead = true; };
  }, [base]);

  const paletteColors = useMemo(() => Object.fromEntries((catalog?.palettes || []).map((p) => [p.id, p.colors])), [catalog]);
  const bandName = (id) => { const b = catalog?.bands.find((x) => x.id === id); return b ? `${b.id} · ${b.name} · ${Math.round(b.wavelength_nm)} nm` : id; };
  const fixedRange = useCallback((lay) => {
    const c = latest.current.catalog; if (!c) return null;
    if (lay.kind !== 'expression') return c.limits.fixed_reflectance_stretch;
    const idx = c.indices.find((i) => i.id === lay.indexId && i.expression === lay.expression);
    return idx ? [idx.default_min, idx.default_max] : null;
  }, []);

  // ── live check of the band-math expression (no Earth Engine call)
  useEffect(() => {
    if (layer.kind !== 'expression') return undefined;
    if (!layer.expression.trim()) { setExprCheck(null); return undefined; }
    const t = setTimeout(() => {
      postJson(`${base}/expression/check`, { expression: layer.expression }).then(setExprCheck).catch((e) => setExprCheck({ ok: false, error: e.message, position: null }));
    }, 350);
    return () => clearTimeout(t);
  }, [layer.kind, layer.expression, base]);

  // ── display-only adjustments go straight to the map
  useEffect(() => { onAdjust?.(adjust); }, [adjust, onAdjust]);

  // ── leaving the panel takes its layer and its map-click mode away with it
  useEffect(() => () => { clearTimeout(renderTimer.current); tokenRef.current += 1; onClearOverlay?.(); onSetPointPickHandler?.(null); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ── render (tiles) for the current stretch: used after a stretch / gamma / ramp change
  const renderNow = useCallback(async (override) => {
    const L = { ...latest.current, ...(override || {}) };
    if (!L.drawnAOI || !L.shown) return;
    const token = ++tokenRef.current;
    try {
      const body = { ...sourcePayload(L.drawnAOI, L.shown.source), layer: layerPayload(L.shown.layer, L.stretch) };
      const res = await postJson(`${base}/render`, body);
      if (token !== tokenRef.current) return;
      const legend = legendFor(L.shown.layer, L.stretch, paletteColors[L.shown.layer.palette], L.shown.layer.kind === 'expression' ? L.shown.layer.expression : L.shown.layer.band);
      onShowOverlay(res.tile_url, { legend });
      setPhase('shown'); setError(null);
    } catch (e) {
      if (token === tokenRef.current) { setPhase('error'); setError(e.message); }
    }
  }, [base, onShowOverlay, paletteColors]);

  const scheduleRender = useCallback((delay) => {
    clearTimeout(renderTimer.current);
    if (!latest.current.shown) return;
    renderTimer.current = setTimeout(() => renderNow(), delay);
  }, [renderNow]);

  // ── show on map: the PICTURE comes first. When a fixed range is known (reflectance 0-0.3, or an index's own range) the tiles are requested at once with
  // it; the statistics (which decide a percentile stretch and draw the histogram) follow, and the picture is redrawn only if the chosen method needs them.
  // A layer with no fixed range (a custom expression) has to read the statistics first.
  const showOnMap = async () => {
    const L = latest.current;
    if (!L.drawnAOI) return;
    clearTimeout(renderTimer.current);
    const token = ++tokenRef.current;
    const alive = () => token === tokenRef.current;
    setPhase('loading'); setError(null); setNotice(null); setRefining(null);
    const src = { ...L.source }, lay = { ...L.layer, rgb: [...L.layer.rgb] };
    const need = lay.kind === 'rgb' ? 3 : 1;
    const fixed = fixedRange(lay);
    const fixedStretch = fixed ? { min: Array(need).fill(fixed[0]), max: Array(need).fill(fixed[1]) } : null;
    const gamma = L.stretch.gamma;
    const key = layerKey(lay, src);
    const title = lay.kind === 'expression' ? lay.expression : lay.band;
    const draw = async (st) => {                                    // st = { mode, min, max, ... }
      const s2 = { mode: st.mode, min: st.min, max: st.max, gamma };
      const res = await postJson(`${base}/render`, { ...sourcePayload(L.drawnAOI, src), layer: layerPayload(lay, s2) });
      if (!alive()) return false;
      onShowOverlay(res.tile_url, { legend: legendFor(lay, s2, paletteColors[lay.palette], title) });
      setStretch(s2); setShown({ key, source: src, layer: lay });
      return true;
    };
    try {
      let { mode, min, max } = L.stretch;
      const manualOk = mode === 'manual' && Array.isArray(min) && min.length === need && Array.isArray(max) && max.length === need;
      const wantMode = manualOk ? 'manual' : (mode === 'manual' ? DEFAULT_STRETCH_MODE : mode);
      // 1) a stretch that needs no statistics, if there is one
      let first = null;
      if (manualOk) first = { mode: 'manual', min, max, final: true };
      else if (wantMode === 'fixed' && fixedStretch) first = { mode: 'fixed', ...fixedStretch, final: true };
      else if (fixedStretch) first = { mode: 'fixed', ...fixedStretch, final: false };       // a preview; refined below
      if (first) {
        if (!(await draw(first))) return;
        setStats(null); setPhase('shown'); setRefining(first.final ? 'stats' : 'preview');
      }
      // 2) statistics: the histogram, and the stretch when it is a percentile / range method
      let st;
      try {
        st = await postJson(`${base}/stats`, { ...sourcePayload(L.drawnAOI, src), layer: layerPayload(lay, null) });
      } catch (e) {
        if (!alive()) return;
        setRefining(null);
        if (first) { setError(`The layer is shown with a fixed range because its statistics could not be read: ${e.message}`); return; }
        throw e;
      }
      if (!alive()) return;
      setStats(st); setRefining(null);
      if (!st.has_data) { setPhase('nodata'); setShown(null); onClearOverlay(); return; }
      if (first && first.final) { setPhase('shown'); return; }                              // manual / fixed: already what was asked for
      let m = wantMode;
      let pick = stretchFromStats(m, st.channels, fixed);
      if (!pick && m === 'fixed') { m = DEFAULT_STRETCH_MODE; pick = stretchFromStats(m, st.channels); setNotice('There is no fixed range for this layer, so a 2-98 % percentile clip is used.'); }
      if (!pick) {
        setPhase(first ? 'shown' : 'error');
        setError('This area has no variation in at least one channel, so no stretch can be chosen. Enter a minimum and maximum by hand and press Update.');
        if (!first) setShown(null);
        return;
      }
      if (!(await draw({ mode: m, ...pick }))) return;
      setPhase('shown');
    } catch (e) {
      if (alive()) { setPhase('error'); setError(e.message); setRefining(null); }
    }
  };

  // ── stretch edits
  const changeStretch = (patch, delay = 500) => {                // delay null = only record the change (mid-drag); the release asks for the picture once
    setStretch((s) => ({ ...s, ...patch }));
    latest.current = { ...latest.current, stretch: { ...latest.current.stretch, ...patch } };
    if (delay === null) clearTimeout(renderTimer.current); else scheduleRender(delay);
  };
  const pickMode = (mode) => {
    if (mode === 'manual') { changeStretch({ mode }, null); return; }
    const pick = stats ? stretchFromStats(mode, stats.channels, fixedRange(shown?.layer || layer)) : null;
    if (!pick) { setStretch((s) => ({ ...s, mode })); setNotice(stats ? 'That stretch cannot be computed for this layer and area.' : null); return; }
    setNotice(null);
    changeStretch({ mode, min: pick.min, max: pick.max }, 0);
  };
  const setChannelRange = (i, a, b, final = true) => {
    const min = [...stretch.min], max = [...stretch.max]; min[i] = a; max[i] = b;
    changeStretch({ mode: 'manual', min, max }, final ? 150 : null);          // while dragging nothing is requested; the release asks once
  };

  // ── layer edits
  const setKind = (kind) => setLayer((l) => ({ ...l, kind }));
  const choosePreset = (id) => {
    const c = catalog?.composites.find((x) => x.id === id);
    setLayer((l) => (c ? { ...l, preset: id, rgb: [...c.bands] } : { ...l, preset: 'custom' }));
  };
  const setRgbBand = (i, b) => setLayer((l) => { const rgb = [...l.rgb]; rgb[i] = b; return { ...l, rgb, preset: 'custom' }; });
  const chooseIndex = (id) => {
    const p = catalog?.indices.find((x) => x.id === id);
    if (!p) { setLayer((l) => ({ ...l, indexId: 'custom' })); return; }
    setLayer((l) => ({ ...l, indexId: id, expression: p.expression, palette: p.default_palette }));
    setStretch((s) => ({ ...s, mode: 'fixed' }));                  // the old range stays until Update, so the histograms do not vanish
  };
  const choosePalette = (p) => {                                     // a new ramp redraws the layer on the map without a new analysis
    setLayer((l) => ({ ...l, palette: p }));
    const sh = latest.current.shown;
    if (sh && sh.layer.kind === latest.current.layer.kind && sh.key === layerKey(latest.current.layer, latest.current.source) && sh.layer.kind !== 'rgb') {
      const next = { ...sh, layer: { ...sh.layer, palette: p } };
      latest.current = { ...latest.current, shown: next };
      setShown(next);
      scheduleRender(150);
    }
  };

  const key = layerKey(layer, source);
  const stale = !!shown && shown.key !== key;
  const exprBad = layer.kind === 'expression' && !(exprCheck && exprCheck.ok);
  const canShow = !!drawnAOI && !exprBad && phase !== 'loading' && !!catalog;
  const channels = stats?.channels || [];
  const showStretch = !!shown && stretch.min && stats;
  const compositeInfo = catalog?.composites.find((c) => c.id === layer.preset);

  // ── scenes
  const loadScenes = async () => {
    setScenes({ loading: true, list: null, error: null, truncated: false });
    try {
      const r = await postJson(`${base}/scenes`, { aoi_geojson: drawnAOI, start_date: source.start, end_date: source.end });
      setScenes({ loading: false, list: r.scenes, error: null, truncated: r.truncated });
    } catch (e) { setScenes({ loading: false, list: null, error: e.message, truncated: false }); }
  };

  // ── inspector: map clicks while armed
  const spectrumSource = () => { const L = latest.current; return L.shown?.source || L.source; };
  const spectrumExpr = () => { const L = latest.current; return L.shown?.layer.kind === 'expression' ? L.shown.layer.expression : undefined; };
  const clickRef = useRef(null);
  clickRef.current = async (lat, lon) => {
    if (!latest.current.drawnAOI) return;
    setInspectBusy(true); setInspectError(null);
    try {
      const expression = spectrumExpr();
      const r = await postJson(`${base}/spectrum`, { ...sourcePayload(latest.current.drawnAOI, spectrumSource()), point: { lat, lon }, ...(expression ? { expression } : {}) });
      pinCount.current += 1;
      const n = pinCount.current;
      setPins((ps) => [...ps, { id: `p${n}`, label: `P${n}`, lat, lon, rows: r.bands, exprValue: r.expression_value, hasData: r.has_data }].slice(-MAX_PINS));
    } catch (e) { setInspectError(e.message); } finally { setInspectBusy(false); }
  };
  const onMapClick = useCallback((lat, lon) => clickRef.current?.(lat, lon), []);
  useEffect(() => {
    if (!inspect || !onSetPointPickHandler) return undefined;
    onSetPointPickHandler(() => onMapClick);
    return () => onSetPointPickHandler(null);
  }, [inspect, onSetPointPickHandler, onMapClick]);
  const wasActive = useRef(false);
  useEffect(() => { if (inspect && wasActive.current && !pointPickActive) setInspect(false); wasActive.current = !!pointPickActive; }, [pointPickActive, inspect]);

  const areaMean = async () => {
    setInspectBusy(true); setInspectError(null);
    try {
      const expression = spectrumExpr();
      const r = await postJson(`${base}/spectrum`, { ...sourcePayload(drawnAOI, spectrumSource()), ...(expression ? { expression } : {}) });
      setArea({ id: 'area', label: 'Area mean', rows: r.bands, exprValue: r.expression_value, hasData: r.has_data, note: r.sampling_note });
    } catch (e) { setInspectError(e.message); } finally { setInspectBusy(false); }
  };

  const series = [...pins.map((p, i) => ({ id: p.id, label: p.label, color: PIN_COLORS[i % PIN_COLORS.length], rows: p.rows })), ...(area ? [{ id: 'area', label: 'Area mean', color: '#cbd5e1', rows: area.rows }] : [])];
  const lastPin = pins[pins.length - 1] || null;

  // ── export
  const doExport = async () => {
    const L = latest.current;
    setExportState((s) => ({ ...s, busy: true, error: null, result: null }));
    try {
      const r = await postJson(`${base}/export`, { ...sourcePayload(L.drawnAOI, L.shown.source), layer: layerPayload(L.shown.layer, L.stretch), scale: exportState.scale });
      setExportState((s) => ({ ...s, busy: false, result: r }));
    } catch (e) { setExportState((s) => ({ ...s, busy: false, error: e.message })); }
  };

  const reset = () => { setAdjust(DEFAULT_ADJUST); };
  const statusLine = refining === 'preview' ? 'Preview with a fixed range shown; refining the stretch from the image statistics…' : refining === 'stats' ? 'Shown on the map. Reading statistics for the histogram…' : phase === 'loading' ? 'Working…' : phase === 'nodata' ? 'No valid pixels over this area and window.' : phase === 'shown' ? (stale ? 'Settings changed: press Update to apply.' : 'Shown on the map.') : phase === 'error' ? '' : drawnAOI ? 'Choose a layer and press Show on map.' : 'Draw an area on the map first.';

  return (
    <div data-testid="image-lab" style={{ display: 'flex', flexDirection: 'column', height: '100%', background: S.surface, color: S.text, overflowY: 'auto', fontFamily: S.mono }}>
      <div style={{ padding: '10px 12px', borderBottom: `1px solid ${S.border}` }}>
        <div style={{ fontSize: 12, letterSpacing: 2, color: S.accent, textTransform: 'uppercase' }}>Image Lab</div>
        <div style={{ fontSize: 10.5, color: S.text3, marginTop: 2 }}>Sentinel-2 surface reflectance, 12 bands. Stretch and colours change how values are drawn, not the values.</div>
        {catalogError && <div role="alert" data-testid="il-catalog-error" style={{ color: '#e5484d', fontSize: 11, marginTop: 4 }}>{catalogError}</div>}
      </div>

      <Section id="source" title="Source">
        <div style={{ display: 'flex', gap: 6 }}>
          <div style={{ flex: 1 }}><span style={label}>From</span><input data-testid="il-start" type="date" value={source.start} disabled={!!source.sceneId} onChange={(e) => setSource((s) => ({ ...s, start: e.target.value }))} style={field} /></div>
          <div style={{ flex: 1 }}><span style={label}>To</span><input data-testid="il-end" type="date" value={source.end} disabled={!!source.sceneId} onChange={(e) => setSource((s) => ({ ...s, end: e.target.value }))} style={field} /></div>
        </div>
        <div style={{ display: 'flex', gap: 4, margin: '6px 0' }}>
          {[30, 60, 90, 365].map((d) => <button key={d} onClick={() => setSource((s) => ({ ...s, ...defaultDates(d), sceneId: null }))} style={{ ...btn(false, false), padding: '3px 7px', fontSize: 10.5 }}>{d === 365 ? '1 y' : `${d} d`}</button>)}
        </div>
        <span style={label}>Image</span>
        <div style={{ display: 'flex', gap: 6 }}>
          <select data-testid="il-scene" value={source.sceneId || ''} onChange={(e) => setSource((s) => ({ ...s, sceneId: e.target.value || null }))} style={field}>
            <option value="">Median of all scenes in the window</option>
            {(scenes.list || []).map((s) => <option key={s.id} value={s.id}>{s.date} · {s.cloud_pct ?? '?'}% cloud</option>)}
            {source.sceneId && !(scenes.list || []).some((s) => s.id === source.sceneId) && <option value={source.sceneId}>{source.sceneId}</option>}
          </select>
          <button data-testid="il-list-scenes" onClick={loadScenes} disabled={!drawnAOI || scenes.loading} style={btn(false, !drawnAOI || scenes.loading)}>{scenes.loading ? '…' : 'List'}</button>
        </div>
        {scenes.error && <div role="alert" style={{ color: '#e5484d', fontSize: 11, marginTop: 4 }}>{scenes.error}</div>}
        {scenes.list && <div data-testid="il-scene-count" style={{ fontSize: 10.5, color: S.text3, marginTop: 3 }}>{scenes.list.length} scene(s){scenes.truncated ? ' (first ones only)' : ''}. Cloud % is the whole granule's figure, not your area's.</div>}
        <label style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 8, fontSize: 11.5, color: S.text2 }}>
          <input data-testid="il-cloudmask" type="checkbox" checked={source.cloudMask} onChange={(e) => setSource((s) => ({ ...s, cloudMask: e.target.checked }))} />Hide clouds, shadows and cirrus (scene classification)
        </label>
      </Section>

      <Section id="layer" title="Layer">
        <div role="tablist" style={{ display: 'flex', gap: 2, marginBottom: 8 }}>
          {[['rgb', 'Colour'], ['single', 'Band'], ['expression', 'Index / math']].map(([k, t]) => (
            <button key={k} role="tab" aria-selected={layer.kind === k} data-testid={`il-kind-${k}`} onClick={() => setKind(k)}
              style={{ ...btn(layer.kind === k, false), flex: 1, padding: '5px 4px', fontSize: 10.5, background: layer.kind === k ? S.accent : 'none' }}>{t}</button>
          ))}
        </div>

        {layer.kind === 'rgb' && catalog && (
          <>
            <span style={label}>Preset</span>
            <select data-testid="il-preset" value={layer.preset} onChange={(e) => choosePreset(e.target.value)} style={field}>
              {catalog.composites.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
              <option value="custom">Custom</option>
            </select>
            {['Red', 'Green', 'Blue'].map((ch, i) => (
              <div key={ch} style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 5 }}>
                <span style={{ width: 8, height: 8, background: BAND_COLORS[i], borderRadius: 2, flexShrink: 0 }} />
                <select data-testid={`il-rgb-${i}`} aria-label={`${ch} channel band`} value={layer.rgb[i]} onChange={(e) => setRgbBand(i, e.target.value)} style={field}>
                  {catalog.bands.map((b) => <option key={b.id} value={b.id}>{bandName(b.id)}</option>)}
                </select>
              </div>
            ))}
            {compositeInfo && <div data-testid="il-reveals" style={{ fontSize: 10.5, color: S.text3, marginTop: 6, lineHeight: 1.45 }}>{compositeInfo.reveals} <em>{compositeInfo.citation}</em></div>}
          </>
        )}

        {layer.kind === 'single' && catalog && (
          <>
            <span style={label}>Band</span>
            <select data-testid="il-band" value={layer.band} onChange={(e) => setLayer((l) => ({ ...l, band: e.target.value, palette: l.palette === 'rdylgn' ? 'gray' : l.palette }))} style={field}>
              {catalog.bands.map((b) => <option key={b.id} value={b.id}>{bandName(b.id)} ({b.resolution_m} m)</option>)}
            </select>
            <PaletteSelect catalog={catalog} value={layer.palette} onChange={choosePalette} />
          </>
        )}

        {layer.kind === 'expression' && catalog && (
          <>
            <span style={label}>Index</span>
            <select data-testid="il-index" value={layer.indexId} onChange={(e) => chooseIndex(e.target.value)} style={field}>
              {catalog.indices.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
              <option value="custom">Custom expression</option>
            </select>
            <span style={{ ...label, marginTop: 8 }}>Band math</span>
            <input data-testid="il-expr" aria-label="Band-math expression" value={layer.expression} spellCheck={false} onChange={(e) => setLayer((l) => ({ ...l, expression: e.target.value, indexId: 'custom' }))} style={field} />
            <div data-testid="il-expr-status" role="status" style={{ fontSize: 10.5, marginTop: 3, color: exprCheck ? (exprCheck.ok ? S.text3 : '#e5484d') : S.text3 }}>
              {!exprCheck ? 'Use B1…B12, B8A, + - * / ^, ( ), sqrt abs log exp min max.' : exprCheck.ok ? `Valid. Reads ${exprCheck.bands.join(', ')}.` : `${exprCheck.error}${typeof exprCheck.position === 'number' ? ` (at character ${exprCheck.position + 1})` : ''}`}
            </div>
            <div style={{ fontSize: 10.5, color: S.text3, marginTop: 3 }}>A pixel where the expression has no value (for example dividing by zero) is left transparent, never drawn as 0.</div>
            <PaletteSelect catalog={catalog} value={layer.palette} onChange={choosePalette} />
          </>
        )}

        <div style={{ display: 'flex', gap: 6, marginTop: 10, alignItems: 'center' }}>
          <button data-testid="il-show" onClick={showOnMap} disabled={!canShow} style={{ ...btn(true, !canShow), flex: 1 }}>{phase === 'loading' ? 'Working…' : stale ? 'Update map' : shown ? 'Refresh' : 'Show on map'}</button>
          {shown && <button data-testid="il-clear" onClick={() => { tokenRef.current += 1; clearTimeout(renderTimer.current); onClearOverlay(); setShown(null); setStats(null); setRefining(null); setPhase('idle'); }} style={btn(false, false)}>Clear</button>}
        </div>
        <div data-testid="il-status" role="status" style={{ fontSize: 11, color: stale ? S.gold : S.text3, marginTop: 5 }}>{statusLine}</div>
        {error && <div data-testid="il-error" role="alert" style={{ color: '#e5484d', fontSize: 11.5, marginTop: 4, lineHeight: 1.4 }}>{error}</div>}
        {notice && <div data-testid="il-notice" style={{ color: S.gold, fontSize: 11, marginTop: 4 }}>{notice}</div>}
      </Section>

      {showStretch && (
        <Section id="stretch" title="Contrast stretch">
          <span style={label}>Method</span>
          <select data-testid="il-stretch-mode" value={stretch.mode} onChange={(e) => pickMode(e.target.value)} style={field}>
            {STRETCH_MODES.map(([k, t]) => <option key={k} value={k}>{t}</option>)}
          </select>
          <div style={{ fontSize: 10.5, color: S.text3, margin: '4px 0 8px', lineHeight: 1.45 }}>Fixed ranges keep colours comparable between dates; percentile clips adapt to each image. Drag the white handles, or type exact limits.</div>
          {channels.map((ch, i) => (
            <div key={i} data-il-channel={i} style={{ marginBottom: 8 }}>
              <div style={{ fontSize: 11, color: S.text2, display: 'flex', gap: 6, alignItems: 'center', marginBottom: 2 }}>
                {shown.layer.kind === 'rgb' ? <span style={{ width: 8, height: 8, background: BAND_COLORS[i], borderRadius: 2 }} /> : null}
                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{ch.label}</span>
                <span style={{ marginLeft: 'auto', color: S.text3 }}>{ch.mean !== null ? `mean ${legendNumber(ch.mean)}` : 'no data'}</span>
              </div>
              <Histogram channel={ch} min={stretch.min[i]} max={stretch.max[i]} color={BAND_COLORS[i] || '#7eb8d4'} log={logHist} onChange={(a, b, final) => setChannelRange(i, a, b, final)} />
              <div style={{ display: 'flex', gap: 6 }}>
                <div style={{ flex: 1 }}><span style={label}>Min</span><NumberBox testid={`il-min-${i}`} ariaLabel={`Display minimum ${i + 1}`} value={stretch.min[i]} onCommit={(n) => setChannelRange(i, Math.min(n, stretch.max[i] - 1e-6), stretch.max[i])} /></div>
                <div style={{ flex: 1 }}><span style={label}>Max</span><NumberBox testid={`il-max-${i}`} ariaLabel={`Display maximum ${i + 1}`} value={stretch.max[i]} onCommit={(n) => setChannelRange(i, stretch.min[i], Math.max(n, stretch.min[i] + 1e-6))} /></div>
              </div>
            </div>
          ))}
          <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 11, color: S.text2, marginBottom: 6 }}>
            <input data-testid="il-loghist" type="checkbox" checked={logHist} onChange={(e) => setLogHist(e.target.checked)} />Logarithmic histogram height
          </label>
          <span style={label}>Gamma {stretch.gamma.toFixed(2)}</span>
          <input data-testid="il-gamma" aria-label="Gamma" type="range" min={catalog?.limits.gamma_min ?? 0.1} max={catalog?.limits.gamma_max ?? 5} step="0.05" value={stretch.gamma}
            onChange={(e) => changeStretch({ gamma: clamp(parseFloat(e.target.value), catalog?.limits.gamma_min ?? 0.1, catalog?.limits.gamma_max ?? 5) }, 450)} style={{ width: '100%' }} />
          <div data-testid="il-gamma-note" style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.45 }}>Above 1 brightens the dark values, below 1 darkens them. {catalog?.limits.gamma_formula}.</div>
          <div data-testid="il-stats-line" style={{ fontSize: 10.5, color: S.text3, marginTop: 6, lineHeight: 1.45 }}>
            {stats.valid_pixel_fraction !== null ? `${Math.round(stats.valid_pixel_fraction * 100)}% of the area has valid pixels. ` : ''}
            {stats.source.mode === 'median_composite' ? `Median of ${stats.source.scene_count} scene(s). ` : 'One scene. '}{stats.sampling_note || ''}
          </div>
        </Section>
      )}

      <Section id="display" title="Display (instant)" open={false}>
        {[['opacity', 'Opacity', 0, 1, 0.05], ['brightness', 'Brightness', 0.4, 2, 0.05], ['contrast', 'Contrast', 0.4, 2.5, 0.05], ['saturate', 'Saturation', 0, 3, 0.05]].map(([k, t, lo, hi, st]) => (
          <div key={k} style={{ marginBottom: 6 }}>
            <span style={label}>{t} {adjust[k].toFixed(2)}</span>
            <input data-testid={`il-adj-${k}`} aria-label={t} type="range" min={lo} max={hi} step={st} value={adjust[k]} onChange={(e) => setAdjust((a) => ({ ...a, [k]: parseFloat(e.target.value) }))} style={{ width: '100%' }} />
          </div>
        ))}
        <button data-testid="il-adj-reset" onClick={reset} style={btn(false, false)}>Reset</button>
        <div style={{ fontSize: 10.5, color: S.text3, marginTop: 6, lineHeight: 1.45 }}>These filters change how the picture looks on your screen only; they do not change the data, the statistics or any export.</div>
      </Section>

      <Section id="inspect" title="Inspect and spectral signature" open={false}>
        <div style={{ display: 'flex', gap: 6 }}>
          <button data-testid="il-inspect" aria-pressed={inspect} onClick={() => setInspect((v) => !v)} disabled={!drawnAOI || !onSetPointPickHandler} style={{ ...btn(inspect, !drawnAOI), flex: 1 }}>{inspect ? 'Click the map…' : 'Pick points on map'}</button>
          <button data-testid="il-area" onClick={areaMean} disabled={!drawnAOI || inspectBusy} style={btn(false, !drawnAOI || inspectBusy)}>Area mean</button>
        </div>
        <div style={{ fontSize: 10.5, color: S.text3, margin: '5px 0' }}>Up to {MAX_PINS} points are kept for comparison. One pixel is noisy: compare several, or use the area mean.</div>
        {inspectBusy && <div style={{ fontSize: 11, color: S.text3 }}>Reading…</div>}
        {inspectError && <div role="alert" data-testid="il-inspect-error" style={{ color: '#e5484d', fontSize: 11 }}>{inspectError}</div>}
        {series.length > 0 && catalog && <SpectrumChart series={series} bands={catalog.bands} />}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, margin: '6px 0' }}>
          {pins.map((p, i) => (
            <span key={p.id} data-il-pin={p.id} style={{ fontSize: 10.5, color: S.text2, border: `1px solid ${PIN_COLORS[i % PIN_COLORS.length]}`, borderRadius: 3, padding: '2px 5px' }}>
              {p.label} {p.lat.toFixed(4)}, {p.lon.toFixed(4)}{!p.hasData ? ' (no valid pixel)' : ''}
              <button aria-label={`Remove ${p.label}`} onClick={() => setPins((ps) => ps.filter((x) => x.id !== p.id))} style={{ background: 'none', border: 'none', color: S.text3, cursor: 'pointer' }}>×</button>
            </span>
          ))}
          {area && <span data-il-pin="area" style={{ fontSize: 10.5, color: S.text2, border: '1px solid #cbd5e1', borderRadius: 3, padding: '2px 5px' }}>Area mean<button aria-label="Remove area mean" onClick={() => setArea(null)} style={{ background: 'none', border: 'none', color: S.text3, cursor: 'pointer' }}>×</button></span>}
        </div>
        {(lastPin || area) && (() => {
          const cur = lastPin || area;
          return (
            <table data-testid="il-values" style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
              <thead><tr style={{ color: S.text3, textAlign: 'left' }}><th>Band</th><th>nm</th><th style={{ textAlign: 'right' }}>Reflectance</th></tr></thead>
              <tbody>
                {cur.rows.map((r) => (
                  <tr key={r.band} data-il-row={r.band}><td>{r.band}</td><td>{Math.round(r.wavelength_nm)}</td>
                    <td style={{ textAlign: 'right' }}>{r.reflectance === null ? <span title="masked or outside the image">no value</span> : r.reflectance.toFixed(4)}{typeof r.std === 'number' ? ` ±${r.std.toFixed(4)}` : ''}</td></tr>
                ))}
                {cur.exprValue !== null && cur.exprValue !== undefined && <tr data-il-row="expr"><td colSpan={2}>Expression</td><td style={{ textAlign: 'right' }}>{cur.exprValue}</td></tr>}
              </tbody>
            </table>
          );
        })()}
        {series.length > 0 && <div style={{ fontSize: 10.5, color: S.text3, marginTop: 5 }}>Wavelengths are Sentinel-2A centres (Sentinel-2B differs by up to about 17 nm). B1 and B9 are atmospheric bands. A gap in a line means no valid pixel in that band.</div>}
      </Section>

      <Section id="export" title="Export" open={false}>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          <select data-testid="il-export-scale" aria-label="Export pixel size" value={exportState.scale} onChange={(e) => setExportState((s) => ({ ...s, scale: Number(e.target.value) }))} style={{ ...field, width: 'auto' }}>
            {[10, 20, 30, 60, 100].map((v) => <option key={v} value={v}>{v} m</option>)}
          </select>
          <button data-testid="il-export" onClick={doExport} disabled={!shown || exportState.busy} style={{ ...btn(false, !shown || exportState.busy), flex: 1 }}>{exportState.busy ? 'Preparing…' : 'Prepare downloads'}</button>
        </div>
        {!shown && <div style={{ fontSize: 10.5, color: S.text3, marginTop: 4 }}>Show a layer on the map first.</div>}
        {exportState.error && <div role="alert" style={{ color: '#e5484d', fontSize: 11, marginTop: 4 }}>{exportState.error}</div>}
        {exportState.result && (
          <div data-testid="il-export-result" style={{ marginTop: 6, fontSize: 11.5 }}>
            {exportState.result.geotiff_url ? <a data-il-link="geotiff" href={exportState.result.geotiff_url} target="_blank" rel="noopener noreferrer" style={{ color: S.accent, display: 'block' }}>GeoTIFF (raw values)</a> : <span style={{ color: S.text3, display: 'block' }}>GeoTIFF unavailable</span>}
            {exportState.result.png_url ? <a data-il-link="png" href={exportState.result.png_url} target="_blank" rel="noopener noreferrer" style={{ color: S.accent, display: 'block', marginTop: 3 }}>PNG (as displayed)</a> : <span style={{ color: S.text3, display: 'block', marginTop: 3 }}>PNG unavailable</span>}
            {exportState.result.notes.map((n, i) => <div key={i} style={{ fontSize: 10.5, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>{n}</div>)}
          </div>
        )}
      </Section>
    </div>
  );
}

function PaletteSelect({ catalog, value, onChange }) {
  const p = catalog.palettes.find((x) => x.id === value);
  return (
    <>
      <span style={{ ...label, marginTop: 8 }}>Colour ramp</span>
      <select data-testid="il-palette" value={value} onChange={(e) => onChange(e.target.value)} style={field}>
        {catalog.palettes.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
      </select>
      {p && <div data-il-ramp style={{ height: 8, marginTop: 4, borderRadius: 2, background: `linear-gradient(to right, ${p.colors.join(',')})` }} />}
    </>
  );
}
