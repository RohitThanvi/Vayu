/**
 * SpectraPanel.jsx
 * The Spectra tab — direct-access remote sensing toolkit (replaces the
 * old static "Guide" tab). Separate from the Analyze tab's natural-
 * language 9-metric flow: this is for picking a tool + AOI + dates
 * directly, the way an actual remote sensing researcher would rather
 * than typing a question in English. See backend
 * services/gee_remote_sensing.py for the full methodology on each tool
 * — every result here surfaces its "method" field prominently, on
 * purpose, so the numbers are never presented without the dataset/
 * technique that produced them.
 */

import { useState, useEffect, useRef, useCallback } from 'react';
import SparkChart from './SparkChart';

const S = {
  mono: "'JetBrains Mono','Courier New',monospace",
  surface: 'var(--vayu-surface)', surface2: 'var(--vayu-surface2)', border: 'var(--vayu-border)', border2: 'var(--vayu-border2)',
  text: 'var(--vayu-text)', text2: 'var(--vayu-text2)', text3: 'var(--vayu-text3)',
  accent: 'var(--vayu-accent)', gold: 'var(--vayu-gold)',
};

const POLL_MS = 2000;

// Flattens a (possibly nested) result object into flat key/value rows
// for CSV export — the AOI-summary numbers (means, std_devs, areas,
// etc.), not per-pixel data (that's what the GeoTIFF download is for).
// Skips map_layer/download_url since those are URLs, not data.
function _flattenForCsv(obj, prefix = '', rows = []) {
  for (const [k, v] of Object.entries(obj || {})) {
    if (k === 'map_layer' || k === 'download_url') continue;
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      _flattenForCsv(v, key, rows);
    } else if (Array.isArray(v)) {
      v.forEach((item, i) => {
        if (item && typeof item === 'object') _flattenForCsv(item, `${key}[${i}]`, rows);
        else rows.push([`${key}[${i}]`, item]);
      });
    } else {
      rows.push([key, v]);
    }
  }
  return rows;
}

function downloadResultCsv(tool, result) {
  const rows = _flattenForCsv(result);
  const csv = ['field,value', ...rows.map(([k, v]) => {
    const val = String(v ?? '').replace(/"/g, '""');
    return `"${k}","${val}"`;
  })].join('\n');
  const blob = new Blob([csv], { type: 'text/csv' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `vayu_spectra_${tool}_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

const TIMELAPSE_LAYER_OPTIONS = [
  ['natural_color', 'Natural colour (Landsat, 1984 on)'],
  ['ndvi', 'NDVI (Landsat, 1984 on)'],
  ['night_lights', 'Night lights (VIIRS, 2014 on)'],
  ['no2', 'Tropospheric NO₂ (Sentinel-5P, mid-2018 on)'],
  ['sar_vv', 'SAR backscatter VV (Sentinel-1, 2014 on)'],
  ['soil_moisture', 'Soil moisture (SMAP, Apr 2015 on)'],
];
// Tools whose result can be replayed over time: result tool -> [timelapse layer, label]
const TIMELAPSE_SHORTCUTS = {
  night_lights: ['night_lights', 'night-lights'],
  spectral_indices: ['ndvi', 'NDVI'],
  spectral_composites: ['natural_color', 'natural-colour'],
  atmospheric_composition: ['no2', 'NO₂'],
  sar_backscatter: ['sar_vv', 'SAR VV'],
  soil_moisture: ['soil_moisture', 'soil-moisture'],
};

const TOOL_META = {
  spectral_indices: { label: 'Spectral Indices', needsDates: true, icon: '≈' },
  terrain: { label: 'Terrain Analysis', needsDates: false, icon: '△' },
  lulc: { label: 'Land Cover', needsDates: false, icon: '▦' },
  dynamic_world: { label: 'Dynamic World (ML)', needsDates: true, icon: '⬡' },
  snow_cover: { label: 'Snow Cover', needsDates: true, icon: '❄' },
  sar_backscatter: { label: 'SAR Backscatter', needsDates: true, icon: '∿' },
  change_detection: { label: 'Change Detection', needsDates: false, needsTwoPeriods: true, icon: '⇄' },
  burn_severity: { label: 'Burn Severity', needsDates: false, needsPrePost: true, icon: '▲' },
  flood_mapping: { label: 'Flood Mapping (SAR)', needsDates: false, needsPrePost: true, needsPolarization: true, icon: '≈' },
  atmospheric_composition: { label: 'Atmosphere', needsDates: true, icon: '☁' },
  land_surface_temperature: { label: 'Surface Temp', needsDates: true, icon: '◉' },
  surface_water_dynamics: { label: 'Surface Water', needsDates: false, icon: '≋' },
  supervised_classification: { label: 'ML Classify', needsDates: true, needsTrainingPoints: true, icon: '⊛' },
  accuracy_assessment: { label: 'Accuracy Assessment', needsDates: false, needsReferencePoints: true, icon: '✓' },
  soil_moisture: { label: 'Soil Moisture (SMAP)', needsDates: true, icon: '◍' },
  spectral_composites: { label: 'Spectral Composites', needsDates: true, icon: '◐' },
  vegetation_drought_index: { label: 'Drought Index (VHI)', needsDates: true, icon: '☼' },
  night_lights: { label: 'Night Lights (VIIRS)', needsDates: true, icon: '✦' },
  gedi_forest_structure: { label: 'Forest Structure (GEDI)', needsDates: true, icon: '♣' },
  timelapse: { label: 'Timelapse', needsDates: true, needsFrequency: true, icon: '▶' },
  water_quality: { label: 'Water Quality (indicative)', needsDates: true, icon: '≈' },
  alteration_indicators: { label: 'Mineral Indicators', needsDates: true, icon: '◈' },
  ocean_productivity: { label: 'Ocean Productivity (indicative)', needsDates: true, icon: '◔' },
};

// Client-side mirror of gee_remote_sensing.py's WORLDCOVER_CLASSES /
// DYNAMIC_WORLD_CLASSES / DNBR_SEVERITY_CLASSES labels — used to offer a
// dropdown of valid true_class values per assessable tool instead of a
// free-text field, so a typo can't silently drop a reference point (the
// backend already reports dropped/unrecognized points, but avoiding the
// typo in the first place is better than explaining it after the fact).
const ACCURACY_CLASS_OPTIONS = {
  lulc: ['Tree cover', 'Shrubland', 'Grassland', 'Cropland', 'Built-up', 'Bare / sparse vegetation',
         'Snow and ice', 'Permanent water bodies', 'Herbaceous wetland', 'Mangroves', 'Moss and lichen'],
  dynamic_world: ['Water', 'Trees', 'Grass', 'Flooded vegetation', 'Crops', 'Shrub & scrub', 'Built area', 'Bare ground', 'Snow & ice'],
  burn_severity: ['High post-fire regrowth', 'Low post-fire regrowth', 'Unburned', 'Low severity',
                  'Moderate-low severity', 'Moderate-high severity', 'High severity'],
};
const ACCURACY_TOOL_LABELS = { lulc: 'Land Cover (WorldCover)', dynamic_world: 'Dynamic World', burn_severity: 'Burn Severity (dNBR bins)' };
const MIN_REFERENCE_POINTS = 4;

// Matches backend gee_remote_sensing.py's MIN_SAMPLES_PER_CLASS/MIN_CLASSES —
// surfaced here too so the Run button and an inline hint can catch an
// under-specified training set before spending a request on it, rather
// than only finding out from the backend's error message.
const MIN_SAMPLES_PER_CLASS = 4;
const MIN_CLASSES = 2;

const INDEX_CHOICES = [
  ['ndvi', 'NDVI'], ['ndwi', 'NDWI'], ['mndwi', 'MNDWI'], ['ndbi', 'NDBI'],
  ['savi', 'SAVI'], ['evi', 'EVI'], ['ndsi', 'NDSI'],
  ['ndmi', 'NDMI'], ['ndre', 'NDRE'], ['msavi2', 'MSAVI2'], ['nbr', 'NBR'],
];

// A statistic that is missing is null (never 0): show it as "no data" instead of a blank or "null".
const stat = (v, fallback = 'no data') => (v == null ? fallback : v);

function todayMinus(days) {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

function Field({ label, children }) {
  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ fontSize: 10.5, fontFamily: S.mono, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{label}</div>
      {children}
    </div>
  );
}

function MethodNote({ text }) {
  if (!text) return null;
  return (
    <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.5, background: 'rgba(126,184,212,0.06)', border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginTop: 10 }}>
      <span style={{ color: S.accent, textTransform: 'uppercase', letterSpacing: 0.5, marginRight: 6 }}>Method</span>{text}
    </div>
  );
}

function StatRow({ label, value }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '3px 0', borderBottom: `1px solid ${S.border}` }}>
      <span style={{ color: S.text3 }}>{label}</span>
      <span style={{ fontFamily: S.mono, color: S.text2 }}>{value}</span>
    </div>
  );
}

// Collapsible list of the actual scene IDs/dates/cloud% that fed a
// composite — reproducibility metadata (exactly which acquisitions,
// not just a count) a remote sensing scientist expects to be able to
// check, not just take on faith.
function SceneProvenance({ scenes, label = 'Scenes used' }) {
  const [open, setOpen] = useState(false);
  if (!scenes || scenes.length === 0) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <button onClick={() => setOpen(o => !o)} style={{
        background: 'none', border: 'none', color: S.accent, fontSize: 10.5, fontFamily: S.mono,
        cursor: 'pointer', padding: 0, textDecoration: 'underline', textUnderlineOffset: 2,
      }}>
        {open ? '▾' : '▸'} {label} ({scenes.length}) — scene-level provenance
      </button>
      {open && (
        <div style={{ maxHeight: 140, overflowY: 'auto', marginTop: 6, background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '6px 8px' }}>
          {scenes.map((s, i) => (
            <div key={s.id || i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9.5, fontFamily: S.mono, color: S.text3, padding: '2px 0' }}>
              <span title={s.id} style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '55%' }}>{s.date}</span>
              <span>{s.cloud_pct != null ? `${Number(s.cloud_pct).toFixed(1)}% cloud` : ''}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// `legend` (optional, { title, unit, min, max, palette, note }) goes to the map with the overlay so the colours can be read as numbers; tools without one call onShowOverlay(url) exactly as before.
function RasterControls({ mapLayer, downloadUrl, label, onShowOverlay, active, onActivate, legend }) {
  const hasMap = mapLayer?.tile_url && onShowOverlay;
  const hasDownload = !!downloadUrl;
  if (!hasMap && !hasDownload) return null;
  return (
    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
      {hasMap && (
        <button
          onClick={() => { if (legend) onShowOverlay(mapLayer.tile_url, { legend }); else onShowOverlay(mapLayer.tile_url); onActivate?.(); }}
          style={{
            display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, fontFamily: S.mono,
            background: active ? 'rgba(201,168,106,0.14)' : 'rgba(126,184,212,0.08)',
            border: `1px solid ${active ? S.gold : S.accent}`, color: active ? S.gold : S.accent,
            padding: '3px 8px', borderRadius: 3, cursor: 'pointer',
          }}
        >
          ▦ {active ? 'Shown on map' : `Show ${label || 'map'} on map`}
        </button>
      )}
      {hasDownload && (
        <a
          href={downloadUrl} target="_blank" rel="noopener noreferrer"
          style={{
            display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, fontFamily: S.mono,
            background: 'rgba(126,184,212,0.08)', border: `1px solid ${S.border2}`, color: S.text2,
            padding: '3px 8px', borderRadius: 3, textDecoration: 'none',
          }}
          title="Downloads the raw raster as a GeoTIFF — open in QGIS, SNAP, or any GIS/remote-sensing tool to verify independently."
        >
          ⬇ GeoTIFF
        </a>
      )}
    </div>
  );
}

function TimelapsePlayer({ frames, valueLabel, units, jobId, apiUrl }) {
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [fps, setFps] = useState(4);
  const [failed, setFailed] = useState({});
  useEffect(() => {
    // Warm the browser cache so playback does not stutter on the first loop.
    frames.forEach(f => { if (f.thumb_url) { const im = new Image(); im.src = f.thumb_url; } });
  }, [frames]);
  useEffect(() => {
    if (!playing) return undefined;
    const t = setInterval(() => setIdx(i => (i + 1) % frames.length), Math.round(1000 / fps));
    return () => clearInterval(t);
  }, [playing, frames.length, fps]);
  const f = frames[idx];
  const videoHref = (fmt) => `${apiUrl}/api/v1/remote-sensing/analyze/${jobId}/video?format=${fmt}&fps=${fps}`;
  const btn = { background: 'none', border: `1px solid ${S.border}`, color: S.gold, borderRadius: 4, padding: '2px 10px', cursor: 'pointer', fontSize: 11, textDecoration: 'none' };
  return (
    <div style={{ marginBottom: 8 }}>
      <div style={{ position: 'relative', background: '#000', borderRadius: 4, overflow: 'hidden', minHeight: 120 }}>
        {f.thumb_url && !failed[idx]
          ? <img src={f.thumb_url} alt={`Frame ${f.label}`} style={{ width: '100%', display: 'block' }} onError={() => setFailed(s => ({ ...s, [idx]: true }))} />
          : <div style={{ padding: 24, fontSize: 11, color: S.text3, textAlign: 'center' }}>Frame {f.label} unavailable — re-run the timelapse.</div>}
        <div style={{ position: 'absolute', top: 6, left: 8, fontFamily: S.mono, fontSize: 14, fontWeight: 700, color: '#fff', textShadow: '0 1px 3px #000' }}>{f.label}</div>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
        <button onClick={() => setPlaying(p => !p)} style={btn}>{playing ? 'Pause' : 'Play'}</button>
        <input type="range" min={0} max={frames.length - 1} value={idx} onChange={e => { setPlaying(false); setIdx(Number(e.target.value)); }} style={{ flex: 1 }} />
        <select value={fps} onChange={e => setFps(Number(e.target.value))} title="Playback and video speed (frames per second)"
          style={{ background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 10.5, fontFamily: S.mono, padding: '2px 4px', borderRadius: 3 }}>
          <option value={2}>2 fps</option><option value={4}>4 fps</option><option value={8}>8 fps</option>
        </select>
      </div>
      <div style={{ fontSize: 10, color: S.text3, fontFamily: S.mono, marginTop: 4 }}>
        {f.scene_count} image(s) · valid {Math.round(f.valid_pixel_fraction * 100)}% · {valueLabel} {f.mean_value ?? '—'} {units}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 10.5, color: S.text3 }}>Download video:</span>
        {jobId ? (
          <>
            <a href={videoHref('mp4')} style={btn} download>MP4</a>
            <a href={videoHref('gif')} style={btn} download>GIF</a>
          </>
        ) : <span style={{ fontSize: 10.5, color: S.text3 }}>(available right after a run)</span>}
      </div>
      <div style={{ fontSize: 9.5, color: S.text3, marginTop: 3, lineHeight: 1.4 }}>
        Built on the server from these frames with the period label burned in; it can take a few seconds. If it fails, the frame links have expired — re-run the timelapse.
      </div>
    </div>
  );
}

function ResultView({ tool, result, onShowOverlay, activeLayerId, setActiveLayerId, jobId, apiUrl }) {
  if (tool === 'spectral_indices') {
    return (
      <div>
        {Object.entries(result.indices).map(([id, d]) => (
          <div key={id} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
              <span style={{ fontSize: 12, color: S.gold }}>{d.label}</span>
              <span style={{ fontFamily: S.mono, fontSize: d.mean == null ? 12 : 15, color: d.mean == null ? S.text3 : S.text, fontWeight: 700 }}>{stat(d.mean)}</span>
            </div>
            <div style={{ fontSize: 10, color: S.text3, marginBottom: 3 }}>{d.formula} &middot; {d.citation}</div>
            <div style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 4 }}>{d.interpretation}</div>
            <div style={{ display: 'flex', gap: 12, fontSize: 10, color: S.text3, fontFamily: S.mono }}>
              <span>min {stat(d.min, '—')}</span><span>max {stat(d.max, '—')}</span><span>σ {stat(d.std_dev, '—')}</span>
            </div>
            <RasterControls mapLayer={d.map_layer} downloadUrl={d.download_url} label={id.toUpperCase()} onShowOverlay={onShowOverlay}
              active={activeLayerId === id} onActivate={() => setActiveLayerId?.(id)} />
          </div>
        ))}
        {result.sampling_note && <div data-testid="sampling-note" style={{ fontSize: 10.5, color: S.text2, marginBottom: 6, lineHeight: 1.4 }}>{result.sampling_note}</div>}
        {result.valid_pixel_fraction != null && (
          <div style={{ fontSize: 10, color: S.text3, marginBottom: 6 }}>
            Valid (cloud-free) pixel coverage: {Math.round(result.valid_pixel_fraction * 100)}% of AOI
          </div>
        )}
        <SceneProvenance scenes={result.scene_provenance} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'terrain') {
    return (
      <div>
        <StatRow label="Elevation (mean)" value={`${result.elevation_m.mean} m`} />
        <StatRow label="Elevation (min / max)" value={`${result.elevation_m.min} / ${result.elevation_m.max} m`} />
        <StatRow label="Elevation (σ)" value={`${result.elevation_m.std_dev} m`} />
        <StatRow label="Slope (mean)" value={`${result.slope_degrees.mean}°`} />
        <StatRow label="Slope (min / max)" value={`${result.slope_degrees.min}° / ${result.slope_degrees.max}°`} />
        <StatRow label="Dominant aspect" value={`${result.dominant_aspect.compass} (${result.dominant_aspect.degrees}°)`} />
        <div style={{ fontSize: 10, color: S.text3, marginTop: 8 }}>{result.vertical_datum}</div>
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'lulc') {
    return (
      <div>
        {result.classes.map(c => (
          <div key={c.code} style={{ marginBottom: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 2 }}>
              <span style={{ color: S.text2 }}>{c.label}</span>
              <span style={{ fontFamily: S.mono, color: S.gold }}>{c.pct_of_aoi}%</span>
            </div>
            <div style={{ height: 4, background: S.surface2, borderRadius: 2, overflow: 'hidden' }}>
              <div style={{ height: '100%', width: `${c.pct_of_aoi}%`, background: S.accent }} />
            </div>
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 1 }}>{c.area_km2} km²</div>
          </div>
        ))}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="classification" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'lulc'} onActivate={() => setActiveLayerId?.('lulc')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'dynamic_world') {
    const DW_COLORS = { 0: '#419bdf', 1: '#397d49', 2: '#88b053', 3: '#7a87c6', 4: '#e49635', 5: '#dfc35a', 6: '#c4281b', 7: '#a59b8f', 8: '#b39fe1' };
    return (
      <div>
        <div style={{ fontSize: 10.5, color: S.text3, marginBottom: 10, lineHeight: 1.4 }}>
          Pretrained, shared model (Google/WRI Dynamic World) — no training points needed, same result for everyone. {result.scenes_used} scene(s) in range.
        </div>
        {result.classes.map(c => (
          <div key={c.code} style={{ marginBottom: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 2 }}>
              <span style={{ color: S.text2 }}><span style={{ display: 'inline-block', width: 9, height: 9, borderRadius: 2, background: DW_COLORS[c.code], marginRight: 6, verticalAlign: 'middle' }} />{c.label}</span>
              <span style={{ fontFamily: S.mono, color: S.gold }}>{c.pct_of_aoi}%</span>
            </div>
            <div style={{ height: 4, background: S.surface2, borderRadius: 2, overflow: 'hidden' }}>
              <div style={{ height: '100%', width: `${c.pct_of_aoi}%`, background: DW_COLORS[c.code] }} />
            </div>
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 1 }}>{c.area_km2} km²</div>
          </div>
        ))}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="land cover" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'dynamic_world'} onActivate={() => setActiveLayerId?.('dynamic_world')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'snow_cover') {
    return (
      <div>
        <StatRow label="Snow-covered area" value={`${result.snow_covered_km2} km²`} />
        <StatRow label="% of AOI" value={`${result.snow_cover_pct}%`} />
        <StatRow label="NDSI (mean / max / σ)" value={`${result.ndsi_mean} / ${result.ndsi_max} / ${result.ndsi_std_dev}`} />
        <StatRow label="Classification threshold" value={`NDSI > ${result.threshold_used}`} />
        <StatRow label="Scenes used" value={result.scene_count} />
        {result.valid_pixel_fraction != null && (
          <StatRow label="Valid pixel coverage" value={`${Math.round(result.valid_pixel_fraction * 100)}%`} />
        )}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="snow mask" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'snow_cover'} onActivate={() => setActiveLayerId?.('snow_cover')} />
        <SceneProvenance scenes={result.scene_provenance} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'sar_backscatter') {
    return (
      <div>
        <StatRow label="VV backscatter (mean)" value={`${result.vv_db.mean} dB (σ ${result.vv_db.std_dev})`} />
        <StatRow label="VH backscatter (mean)" value={`${result.vh_db.mean} dB (σ ${result.vh_db.std_dev})`} />
        <StatRow label="Radar Vegetation Index" value={result.radar_vegetation_index} />
        <StatRow label="Scenes used" value={result.scene_count} />
        {result.valid_pixel_fraction != null && (
          <StatRow label="Valid pixel coverage" value={`${Math.round(result.valid_pixel_fraction * 100)}%`} />
        )}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="RVI" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'sar_backscatter'} onActivate={() => setActiveLayerId?.('sar_backscatter')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'change_detection') {
    const upColor = result.delta > 0 ? '#2ecc71' : result.delta < 0 ? '#ff7a45' : S.text3;
    return (
      <div>
        <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
          <div style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px' }}>
            <div style={{ fontSize: 9.5, color: S.text3, marginBottom: 3 }}>Period 1 ({result.period1.start} → {result.period1.end})</div>
            <div style={{ fontFamily: S.mono, fontSize: 16, color: S.text }}>{result.period1.mean}</div>
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 2 }}>σ {result.period1.std_dev} &middot; {result.period1.scene_count} scene(s)</div>
          </div>
          <div style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px' }}>
            <div style={{ fontSize: 9.5, color: S.text3, marginBottom: 3 }}>Period 2 ({result.period2.start} → {result.period2.end})</div>
            <div style={{ fontFamily: S.mono, fontSize: 16, color: S.text }}>{result.period2.mean}</div>
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 2 }}>σ {result.period2.std_dev} &middot; {result.period2.scene_count} scene(s)</div>
          </div>
        </div>
        <StatRow label="Delta (P2 - P1)" value={<span style={{ color: upColor }}>{result.delta > 0 ? '+' : ''}{result.delta}</span>} />
        {result.pct_change != null && <StatRow label="% change" value={`${result.pct_change > 0 ? '+' : ''}${result.pct_change}%`} />}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="delta" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'change_detection'} onActivate={() => setActiveLayerId?.('change_detection')} />
        <SceneProvenance scenes={result.period1.scene_provenance} label="Period 1 scenes" />
        <SceneProvenance scenes={result.period2.scene_provenance} label="Period 2 scenes" />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'burn_severity') {
    return (
      <div>
        <StatRow label="dNBR (mean)" value={result.dnbr_mean} />
        <StatRow label="dNBR (min / max)" value={`${result.dnbr_min} / ${result.dnbr_max}`} />
        <StatRow label="dNBR (σ)" value={result.dnbr_std_dev} />
        <StatRow label="dNBR classification" value={result.overall_classification} />
        {result.rbr_mean != null && (
          <>
            <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginTop: 10, marginBottom: 4 }}>
              RBR (Relativized Burn Ratio, Parks et al. 2014)
            </div>
            <StatRow label="RBR (mean)" value={result.rbr_mean} />
            <StatRow label="RBR (min / max)" value={`${result.rbr_min} / ${result.rbr_max}`} />
            <StatRow label="RBR classification" value={result.rbr_classification} />
            <div style={{
              fontSize: 10.5, marginTop: 4, color: result.dnbr_rbr_agree ? '#2ecc71' : '#e0c23c',
            }}>
              {result.dnbr_rbr_agree
                ? '✓ dNBR and RBR agree on overall classification'
                : '⚠ dNBR and RBR disagree — likely means pre-fire vegetation density varied enough across this AOI to bias dNBR (RBR corrects for this); worth trusting RBR here.'}
            </div>
          </>
        )}
        <StatRow label="Pre / post fire scenes" value={`${result.pre_fire_scenes} / ${result.post_fire_scenes}`} />
        {Object.keys(result.area_by_severity_km2).length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Area by severity class (dNBR)</div>
            {Object.entries(result.area_by_severity_km2).map(([label, km2]) => (
              <StatRow key={label} label={label} value={`${km2} km²`} />
            ))}
          </div>
        )}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="dNBR severity" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'burn_severity'} onActivate={() => setActiveLayerId?.('burn_severity')} />
        {result.rbr_map_layer && (
          <RasterControls mapLayer={result.rbr_map_layer} downloadUrl={result.rbr_download_url} label="RBR severity" onShowOverlay={onShowOverlay}
            active={activeLayerId === 'burn_severity_rbr'} onActivate={() => setActiveLayerId?.('burn_severity_rbr')} />
        )}
        <SceneProvenance scenes={result.pre_fire_scene_provenance} label="Pre-fire scenes" />
        <SceneProvenance scenes={result.post_fire_scene_provenance} label="Post-fire scenes" />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'flood_mapping') {
    return (
      <div>
        <div style={{ marginBottom: 12 }}>
          <div style={{ fontSize: 24, fontFamily: S.mono, fontWeight: 700, color: '#2166ac' }}>{result.flood_extent_km2} km²</div>
          <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase' }}>Flood extent ({result.pct_of_aoi_flooded}% of AOI)</div>
        </div>
        <StatRow label="AOI area" value={`${result.aoi_area_km2} km²`} />
        <StatRow label="Permanent water (excluded)" value={`${result.permanent_water_km2} km²`} />
        <StatRow label="Polarization" value={result.polarization} />
        <StatRow label="Orbit pass used" value={result.orbit_pass_used} />
        <StatRow label="Pre-flood / post-flood scenes" value={`${result.pre_flood_scenes} / ${result.post_flood_scenes}`} />
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="flood extent" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'flood_mapping'} onActivate={() => setActiveLayerId?.('flood_mapping')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'land_surface_temperature') {
    const lst = result.lst_celsius;
    if (!lst || lst.mean == null) {
      return (
        <div>
          <div style={{ fontSize: 12, color: S.text3, padding: '10px 0' }}>
            No cloud-free Landsat 8/9 scene found for this AOI/date range — Landsat's 16-day revisit means a short window can easily miss every pass. Try widening the dates.
          </div>
          <MethodNote text={result.method} />
        </div>
      );
    }
    return (
      <div>
        <StatRow label="Surface temperature (mean)" value={`${lst.mean}°C`} />
        <StatRow label="Min / Max" value={`${lst.min}°C / ${lst.max}°C`} />
        <StatRow label="σ (spatial spread)" value={`${lst.std_dev}°C`} />
        <StatRow label="Source" value={result.source} />
        <StatRow label="Scenes used" value={result.scene_count} />
        {result.valid_pixel_fraction != null && (
          <StatRow label="Valid pixel coverage" value={`${Math.round(result.valid_pixel_fraction * 100)}%`} />
        )}
        <div style={{ fontSize: 10.5, color: S.text3, marginTop: 6, lineHeight: 1.4 }}>
          This is surface (skin/canopy-top) temperature, not 2m air temperature — don't compare directly to a weather station reading.
        </div>
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="surface temperature" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'land_surface_temperature'} onActivate={() => setActiveLayerId?.('land_surface_temperature')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'spectral_composites') {
    return (
      <div>
        <div style={{ fontSize: 10.5, color: S.text3, marginBottom: 10, lineHeight: 1.4 }}>
          Same imagery, different bands. Colours are a fixed display stretch, not a measurement — use the per-channel stats and the raw-band GeoTIFFs for anything quantitative.
        </div>
        {Object.entries(result.composites).map(([id, c]) => {
          const short = c.label.split(' — ')[0].split(' (')[0];
          return (
            <div key={id} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
              <div style={{ fontSize: 12, color: S.gold, marginBottom: 4 }}>{c.label}</div>
              <div style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 6 }}>{c.reveals}</div>
              {c.channels.map(ch => (
                <div key={ch.channel} style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 10, fontFamily: S.mono, color: S.text3, padding: '1px 0' }}>
                  <span>{ch.channel} = {ch.band} · {ch.name}</span>
                  <span>{ch.mean} (σ {ch.std_dev}){ch.pct_clipped_by_display != null ? ` · ${ch.pct_clipped_by_display}% clipped` : ''}</span>
                </div>
              ))}
              <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4 }}>Display stretch: {c.display_stretch}</div>
              {c.orbit_pass && (
                <div style={{ fontSize: 9.5, color: S.text3, marginTop: 2 }}>
                  {c.scene_count} scene(s), {c.orbit_pass} pass only · valid pixel coverage {Math.round((c.valid_pixel_fraction || 0) * 100)}%
                </div>
              )}
              <RasterControls mapLayer={c.map_layer} downloadUrl={c.download_url} label={short} onShowOverlay={onShowOverlay}
                active={activeLayerId === id} onActivate={() => setActiveLayerId?.(id)} />
              {c.notes && <div style={{ fontSize: 9.5, color: S.text3, marginTop: 6, lineHeight: 1.4 }}>Note: {c.notes}</div>}
              <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>Source: {c.citation}</div>
              {c.scene_provenance && <SceneProvenance scenes={c.scene_provenance} label="Sentinel-1 scenes" />}
            </div>
          );
        })}
        {Object.entries(result.unavailable || {}).map(([id, why]) => (
          <div key={id} style={{ fontSize: 10.5, color: '#e0c23c', background: 'rgba(224,194,60,0.08)', border: '1px solid rgba(224,194,60,0.3)', borderRadius: 4, padding: '6px 8px', marginBottom: 6 }}>
            {id.replace(/_/g, ' ')}: not built — {why}
          </div>
        ))}
        {result.valid_pixel_fraction != null && (
          <div style={{ fontSize: 10, color: S.text3, marginBottom: 6 }}>
            Optical composites — valid (cloud-free) pixel coverage: {Math.round(result.valid_pixel_fraction * 100)}% of AOI · {result.scene_count} Sentinel-2 scene(s)
          </div>
        )}
        <SceneProvenance scenes={result.scene_provenance} label="Sentinel-2 scenes" />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'vegetation_drought_index') {
    const CLASS_COLORS = ['#7f0000', '#d7301f', '#fc8d59', '#fdd49e', '#1a9850'];
    return (
      <div>
        {Object.entries(result.indices).map(([id, d]) => (
          <div key={id} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
              <span style={{ fontSize: 12, color: S.gold }}>{d.label}</span>
              <span style={{ fontFamily: S.mono, fontSize: d.mean == null ? 12 : 15, color: d.mean == null ? S.text3 : S.text, fontWeight: 700 }}>{stat(d.mean)}</span>
            </div>
            <div style={{ fontSize: 10, color: S.text3, marginBottom: 3 }}>{d.formula} &middot; {d.citation}</div>
            <div style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 4 }}>{d.interpretation}</div>
            <div style={{ display: 'flex', gap: 12, fontSize: 10, color: S.text3, fontFamily: S.mono }}>
              <span>min {stat(d.min, '—')}</span><span>max {stat(d.max, '—')}</span><span>σ {stat(d.std_dev, '—')}</span>
            </div>
            <RasterControls mapLayer={d.map_layer} downloadUrl={null} label={id.toUpperCase()} onShowOverlay={onShowOverlay}
              active={activeLayerId === `vdi_${id}`} onActivate={() => setActiveLayerId?.(`vdi_${id}`)} />
          </div>
        ))}
        {result.drought_classes.map(c => (
          <div key={c.code} style={{ marginBottom: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 2 }}>
              <span style={{ color: S.text2 }}><span style={{ display: 'inline-block', width: 9, height: 9, borderRadius: 2, background: CLASS_COLORS[c.code], marginRight: 6, verticalAlign: 'middle' }} />{c.label} <span style={{ color: S.text3, fontSize: 10 }}>({c.vhi_range})</span></span>
              <span style={{ fontFamily: S.mono, color: c.pct_of_valid_pixels == null ? S.text3 : S.gold }}>{c.pct_of_valid_pixels == null ? 'no data' : `${c.pct_of_valid_pixels}%`}</span>
            </div>
            <div style={{ height: 4, background: S.surface2, borderRadius: 2, overflow: 'hidden' }}>
              <div style={{ height: '100%', width: `${c.pct_of_valid_pixels ?? 0}%`, background: CLASS_COLORS[c.code] }} />
            </div>
          </div>
        ))}
        {result.sampling_note && <div data-testid="sampling-note" style={{ fontSize: 10.5, color: S.text2, marginBottom: 6, lineHeight: 1.4 }}>{result.sampling_note}</div>}
        <div style={{ fontSize: 10, color: S.text3, marginBottom: 6 }}>{result.class_note}</div>
        <StatRow label="Baseline years (NDVI / LST with data)" value={`${result.baseline.years_requested} (${result.baseline.ndvi_years_with_data} / ${result.baseline.lst_years_with_data})`} />
        <StatRow label="Composites used (NDVI / LST)" value={`${result.ndvi_composites_used} / ${result.lst_composites_used}`} />
        {result.valid_pixel_fraction != null && (
          <StatRow label="Valid pixel coverage" value={`${Math.round(result.valid_pixel_fraction * 100)}%`} />
        )}
        <RasterControls mapLayer={null} downloadUrl={result.download_url} label="VCI/TCI/VHI" onShowOverlay={onShowOverlay} />
        <div style={{ fontSize: 10, color: S.text3, marginTop: 6, lineHeight: 1.4 }}>{result.baseline.caveat}</div>
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'night_lights') {
    const ta = result.trend_analysis;
    return (
      <div>
        <SparkChart
          points={result.points.map(p => ({ date: p.date, value: p.value }))} height={170}
          formatX={(d) => new Date(d).toLocaleDateString(undefined, { month: 'short', year: '2-digit' })}
          formatY={(v) => v.toFixed(2)}
          emptyLabel="No usable VIIRS months in this range."
        />
        <div style={{ fontSize: 10, color: S.text3, margin: '4px 0 8px' }}>Mean radiance, nW/sr/cm² per month</div>
        <StatRow label="Months in window / usable" value={`${result.months_in_window} / ${result.usable_months}`} />
        <StatRow label="Mean radiance (usable months)" value={result.mean_radiance_overall ?? '—'} />
        {ta?.status === 'ok' && (
          <>
            <StatRow label="Trend (Mann-Kendall)" value={`${ta.trend} · p=${ta.p_value} ${ta.significant ? '(significant)' : '(not significant)'}`} />
            {ta.sens_slope_per_year != null && <StatRow label="Sen's slope" value={`${ta.sens_slope_per_year > 0 ? '+' : ''}${ta.sens_slope_per_year} / year`} />}
          </>
        )}
        {ta?.status === 'insufficient_data' && <div style={{ fontSize: 10.5, color: S.text3, marginTop: 6 }}>{ta.note}</div>}
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="mean radiance" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'night_lights'} onActivate={() => setActiveLayerId?.('night_lights')} />
        <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4 }}>Map stretch: {result.display_stretch}</div>
        {result.caveats.map((c, i) => <div key={i} style={{ fontSize: 10, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>• {c}</div>)}
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'gedi_forest_structure') {
    const cards = [
      { id: 'gedi_height', d: result.canopy_height, title: 'Canopy height (rh98)', stats: ['mean', 'std_dev', 'p10', 'p50', 'p90'] },
      { id: 'gedi_agbd', d: result.biomass, title: 'Aboveground biomass (AGBD)', stats: ['mean', 'std_dev', 'p10', 'p50', 'p90'] },
    ].filter(c => c.d);
    return (
      <div>
        {cards.map(({ id, d, title, stats }) => (
          <div key={id} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
              <span style={{ fontSize: 12, color: S.gold }}>{title}</span>
              <span style={{ fontFamily: S.mono, fontSize: 15, color: S.text, fontWeight: 700 }}>{d.mean} <span style={{ fontSize: 10, color: S.text3 }}>{d.units}</span></span>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 10, color: S.text3, fontFamily: S.mono, marginBottom: 4 }}>
              {stats.filter(k => k !== 'mean').map(k => <span key={k}>{k === 'std_dev' ? 'σ' : k} {d[k]}</span>)}
            </div>
            <div style={{ fontSize: 10.5, color: S.text2, marginBottom: 3 }}>
              {d.footprints} footprints · {d.footprints_per_km2}/km² · {d.monthly_rasters_used} monthly raster(s)
            </div>
            {d.mean_prediction_se != null && (
              <div style={{ fontSize: 10.5, color: S.text2, marginBottom: 3 }}>Model standard error (mean per footprint): ±{d.mean_prediction_se} Mg/ha · naive SE of mean ±{d.naive_standard_error_of_mean}</div>
            )}
            <RasterControls mapLayer={d.map_layer} downloadUrl={null} label={title} onShowOverlay={onShowOverlay}
              active={activeLayerId === id} onActivate={() => setActiveLayerId?.(id)} />
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>Stretch: {d.display_stretch}</div>
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 2, lineHeight: 1.4 }}>Source: {d.citation}</div>
          </div>
        ))}
        <RasterControls mapLayer={null} downloadUrl={result.download_url} label="GEDI footprints" onShowOverlay={onShowOverlay} />
        <div style={{ fontSize: 10, color: S.text3, marginTop: 6 }}>{result.quality_filter}</div>
        {result.caveats.map((c, i) => <div key={i} style={{ fontSize: 10, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>• {c}</div>)}
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'timelapse') {
    const ta = result.value_trend;
    const per = result.frequency === 'yearly' ? 'year' : result.frequency === 'quarterly' ? 'quarter' : 'month';
    return (
      <div>
        <div style={{ fontSize: 11, color: S.gold, marginBottom: 2 }}>{result.layer_label}</div>
        <div style={{ fontSize: 10, color: S.text3, marginBottom: 6 }}>{result.sensor}</div>
        <TimelapsePlayer frames={result.frames} valueLabel={result.value_label} units={result.units} jobId={jobId} apiUrl={apiUrl} />
        <SparkChart
          points={result.frames.filter(f => f.mean_value != null).map(f => ({ date: f.period_start, value: f.mean_value }))} height={130}
          formatX={(d) => (result.frequency === 'yearly' ? String(new Date(d).getFullYear()) : new Date(d).toLocaleDateString(undefined, { month: 'short', year: '2-digit' }))}
          formatY={(v) => Number(v.toPrecision(3)).toString()} emptyLabel="No values."
        />
        <div style={{ fontSize: 10, color: S.text3, margin: '4px 0 8px' }}>{result.value_label} per {per} ({result.units})</div>
        {ta?.status === 'ok' && <StatRow label="Trend (Mann-Kendall)" value={`${ta.trend} · p=${ta.p_value} ${ta.significant ? '(significant)' : '(not significant)'}`} />}
        {ta?.status === 'ok' && ta.sens_slope_per_year != null && <StatRow label="Sen's slope" value={`${ta.sens_slope_per_year > 0 ? '+' : ''}${ta.sens_slope_per_year} ${result.units} / year`} />}
        {(ta?.status === 'insufficient_data' || ta?.status === 'not_computed') && <div style={{ fontSize: 10.5, color: S.text3 }}>{ta.note}</div>}
        {result.skipped_periods?.length > 0 && <div style={{ fontSize: 10.5, color: '#e0c23c', marginTop: 4 }}>Skipped (no usable data): {result.skipped_periods.join(', ')}</div>}
        {['first', 'last'].map(k => (
          <RasterControls key={k} mapLayer={result.map_layers[k].map_layer} downloadUrl={k === 'last' ? result.download_url : null}
            label={`${result.map_layers[k].year} frame`} onShowOverlay={onShowOverlay}
            active={activeLayerId === `timelapse_${k}`} onActivate={() => setActiveLayerId?.(`timelapse_${k}`)} />
        ))}
        <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4 }}>Stretch: {result.display_stretch}</div>
        {result.caveats.map((c, i) => <div key={i} style={{ fontSize: 10, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>• {c}</div>)}
        <MethodNote text={result.method} />
      </div>
    );
  }

  if (tool === 'water_quality') {
    return (
      <div>
        <div style={{ fontSize: 10.5, color: '#e0c23c', background: 'rgba(224,194,60,0.08)', border: '1px solid rgba(224,194,60,0.3)', borderRadius: 4, padding: '6px 8px', marginBottom: 8, lineHeight: 1.4 }}>
          <b>INDICATIVE ONLY.</b> Uncalibrated relative proxies — not turbidity (NTU) or chlorophyll-a concentrations.
        </div>
        {Object.entries(result.indices).map(([id, d]) => (
          <div key={id} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
              <span style={{ fontSize: 12, color: S.gold }}>{d.label}</span>
              <span style={{ fontFamily: S.mono, fontSize: 15, color: S.text, fontWeight: 700 }}>{d.mean}</span>
            </div>
            <div style={{ fontSize: 10, color: S.text3, marginBottom: 3 }}>{d.formula} &middot; {d.citation}</div>
            <div style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 4 }}>{d.interpretation}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 10, color: S.text3, fontFamily: S.mono }}>
              <span>σ {d.std_dev}</span><span>p10 {d.p10}</span><span>p50 {d.p50}</span><span>p90 {d.p90}</span>
            </div>
            <RasterControls mapLayer={d.map_layer} downloadUrl={null} label={id.toUpperCase()} onShowOverlay={onShowOverlay}
              active={activeLayerId === `wq_${id}`} onActivate={() => setActiveLayerId?.(`wq_${id}`)} />
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4 }}>Stretch: {d.display_stretch}</div>
          </div>
        ))}
        <StatRow label="Valid water area" value={`${result.valid_water_area_km2} km² (${result.valid_water_pixels} px)`} />
        <StatRow label="Permanent water share of AOI" value={`${Math.round(result.permanent_water_fraction_of_aoi * 100)}%`} />
        <StatRow label="Sentinel-2 scenes" value={result.scene_count} />
        <RasterControls mapLayer={null} downloadUrl={result.download_url} label="NDTI + NDCI" onShowOverlay={onShowOverlay} />
        <SceneProvenance scenes={result.scene_provenance} label="Sentinel-2 scenes" />
        {result.caveats.map((c, i) => <div key={i} style={{ fontSize: 10, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>• {c}</div>)}
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'alteration_indicators') {
    // Indicators only. The banner is part of the result. A number that could not be computed is shown as "not computed", never as 0.
    const ALT_PALETTE = ['#2c7bb6', '#abd9e9', '#ffffbf', '#fdae61', '#d7191c'];
    const num = (v, nd = 3) => (v == null ? 'not computed' : Number(v).toFixed(nd));
    const km2 = (v) => (v == null ? 'not computed' : `${v} km²`);
    const pct = (v) => (v == null ? 'not computed' : `${(v * 100).toFixed(1)}%`);
    const card = { background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 };
    const head = { fontSize: 10, color: S.text3, letterSpacing: '0.08em', margin: '10px 0 6px', textTransform: 'uppercase' };
    return (
      <div data-testid="alteration-result">
        <div data-alteration-banner style={{ fontSize: 10.5, color: '#e0c23c', background: 'rgba(224,194,60,0.08)', border: '1px solid rgba(224,194,60,0.3)', borderRadius: 4, padding: '6px 8px', marginBottom: 8, lineHeight: 1.4 }}>
          <b>INDICATORS ONLY.</b> Each layer flags surface that is spectrally unusual compared with the rest of this area. None of them detects metals or ore, and none is calibrated on known deposits.
        </div>
        <div data-alteration-headline style={{ fontSize: 12, color: S.text, lineHeight: 1.5, marginBottom: 4 }}>{result.headline}</div>

        <div style={head}>Views: what is flagged, and what that rock or alteration is generally associated with</div>
        {Object.entries(result.lenses).map(([id, v]) => (
          <div key={id} data-alteration-view={id} style={card}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4, gap: 8 }}>
              <span style={{ fontSize: 12, color: S.gold }}>{v.label}</span>
              <span style={{ fontFamily: S.mono, fontSize: 15, color: S.text, fontWeight: 700, whiteSpace: 'nowrap' }}>{km2(v.area_km2)}</span>
            </div>
            <div style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 3 }}>{pct(v.share_of_valid)} of its valid ground. Flagged where {v.definition}.</div>
            <div data-alteration-commodities style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 3 }}><b>Generally associated with:</b> {v.commodities}. <i>General geology, not tested here.</i></div>
            <div style={{ fontSize: 10, color: S.text3, lineHeight: 1.4, marginBottom: 3 }}><b>False alarms:</b> {v.false_alarms}</div>
            <RasterControls mapLayer={v.map_layer} downloadUrl={null} label="flagged area" onShowOverlay={onShowOverlay}
              legend={{ title: v.label, unit: '', min: 0, max: 1, palette: ['#e31a1c'], note: `More than ${result.anomaly_sigma} AOI standard deviations above the AOI mean: ${v.requires_labels.join(' and ')}. An ESTIMATE threshold; indicator only.` }}
              active={activeLayerId === `altv_${id}`} onActivate={() => setActiveLayerId?.(`altv_${id}`)} />
          </div>
        ))}

        <div style={head}>Layers</div>
        {Object.entries(result.indicators).map(([id, d]) => (
          <div key={id} data-alteration-card={id} style={card}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4, gap: 8 }}>
              <span style={{ fontSize: 12, color: S.gold }}>{d.label}</span>
              <span style={{ fontFamily: S.mono, fontSize: 15, color: S.text, fontWeight: 700 }}>{num(d.mean)}</span>
            </div>
            <div style={{ fontSize: 10, color: S.text3, marginBottom: 3 }}>{d.formula}{d.role === 'experimental' ? ' · not used in any view' : ''} · {d.group}</div>
            <div data-alteration-source style={{ fontSize: 10, color: S.text3, marginBottom: 3 }}>{d.source} · {d.resolution_m} m · {d.temporal_basis}</div>
            <div style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 4 }}>{d.interpretation}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 10, color: S.text3, fontFamily: S.mono }}>
              <span>σ {num(d.std)}</span><span>p10 {num(d.p10)}</span><span>p50 {num(d.p50)}</span><span>p90 {num(d.p90)}</span>
              <span data-alteration-anomalous>flagged {km2(d.anomalous_area_km2)}</span>
            </div>
            <RasterControls mapLayer={d.map_layer} downloadUrl={null} label={d.label.replace(' (experimental)', '')} onShowOverlay={onShowOverlay}
              legend={d.p10 != null && d.p90 != null ? { title: d.label, unit: 'ratio', min: d.p10, max: d.p90, palette: ALT_PALETTE, note: 'Display stretch only (AOI 10th to 90th percentile), not a threshold.' } : undefined}
              active={activeLayerId === `alt_${id}`} onActivate={() => setActiveLayerId?.(`alt_${id}`)} />
          </div>
        ))}
        <StatRow label="Bare ground analysed" value={`${km2(result.ground_area_km2)}${result.ground_fraction_of_aoi != null ? ` (${pct(result.ground_fraction_of_aoi)} of the AOI)` : ''}`} />
        <StatRow label="Sentinel-2 scenes" value={result.scene_count ?? 'not reported'} />
        <RasterControls mapLayer={null} downloadUrl={result.download_url} label="all layers + views" onShowOverlay={onShowOverlay} />
        <SceneProvenance scenes={result.scene_provenance} label="Sentinel-2 scenes" />
        {result.caveats.map((c, i) => <div key={i} data-alteration-caveat style={{ fontSize: 10, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>• {c}</div>)}
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'ocean_productivity') {
    // Indicators only: the banner and the advisory link are part of the result, not decoration. A missing value is shown as "no data", never as 0.
    const adv = result.official_advisory;
    const fmt = (v, unit) => (v == null ? 'no data' : `${v}${unit ? ' ' + unit : ''}`);
    const signed = (v) => (v > 0 ? `+${v}` : `${v}`);
    const words = (st) => String(st || '').replace(/_/g, ' ');
    const anomaly = (kind, a) => {
      if (!a) return null;
      if (a.status === 'insufficient_data') return `Same-season comparison not computed: ${a.reason}.`;
      return kind === 'chl'
        ? `${signed(a.pct_vs_normal)}% vs the same season in ${a.years_used} earlier years (normal ${a.normal_median_mg_m3} mg/m³, z ${a.z_score}, ${words(a.status)}; log scale)`
        : `${signed(a.anomaly_c)} °C vs the same season in ${a.years_used} earlier years (normal ${a.normal_c} °C, z ${a.z_score}, ${words(a.status)})`;
    };
    const card = (id, title, d, kind, unitLabel) => (
      <div key={id} data-ocean-card={id} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
          <span style={{ fontSize: 12, color: S.gold }}>{title}</span>
          <span style={{ fontFamily: S.mono, fontSize: 15, color: S.text, fontWeight: 700 }}>{fmt(d.median, d.median == null ? '' : unitLabel)}</span>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 10, color: S.text3, fontFamily: S.mono, marginBottom: 4 }}>
          <span>p10 {fmt(d.p10)}</span><span>p90 {fmt(d.p90)}</span><span>{d.valid_pixels} valid px</span>
        </div>
        <div data-ocean-anomaly={id} style={{ fontSize: 10.5, color: S.text2, lineHeight: 1.4, marginBottom: 4 }}>{anomaly(kind, d.anomaly)}</div>
        <RasterControls mapLayer={d.map_layer} legend={d.map_legend} downloadUrl={null} label={title} onShowOverlay={onShowOverlay}
          active={activeLayerId === `ocean_${id}`} onActivate={() => setActiveLayerId?.(`ocean_${id}`)} />
        <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4 }}>Stretch: {d.display_stretch}</div>
      </div>
    );
    const tc = result.thermal_contrast;
    return (
      <div data-testid="ocean-result">
        <div data-ocean-banner style={{ fontSize: 10.5, color: '#e0c23c', background: 'rgba(224,194,60,0.08)', border: '1px solid rgba(224,194,60,0.3)', borderRadius: 4, padding: '6px 8px', marginBottom: 8, lineHeight: 1.4 }}>
          <b>INDICATORS ONLY — NOT A FISH LOCATOR.</b> Surface chlorophyll and temperature from a 4.6 km satellite product; not validated against catch data.
          {adv?.url && <> For validated fishing-zone advisories use <a data-ocean-advisory href={adv.url} target="_blank" rel="noopener noreferrer" style={{ color: S.gold }}>{adv.name}</a>.</>}
        </div>
        {card('chl', 'Chlorophyll-a', result.chlorophyll, 'chl', 'mg/m³')}
        {card('sst', 'Sea-surface temperature', result.sst, 'sst', '°C')}
        <div data-ocean-card="contrast" style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '8px 10px', marginBottom: 8 }}>
          <div style={{ fontSize: 12, color: S.gold, marginBottom: 4 }}>Local temperature contrast</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, fontSize: 10, color: S.text3, fontFamily: S.mono, marginBottom: 4 }}>
            <span>median {fmt(tc.p50, '°C')}</span><span>90th pct {fmt(tc.p90, '°C')}</span>
          </div>
          <div style={{ fontSize: 10, color: S.text3, lineHeight: 1.4, marginBottom: 4 }}>Warmest minus coolest pixel within about 14 km. Stronger contrast is where a temperature front may lie; it is not proof of one.</div>
          <RasterControls mapLayer={tc.map_layer} legend={tc.map_legend} downloadUrl={null} label="contrast" onShowOverlay={onShowOverlay}
            active={activeLayerId === 'ocean_contrast'} onActivate={() => setActiveLayerId?.('ocean_contrast')} />
          <RasterControls mapLayer={tc.strongest_layer} downloadUrl={null} label="strongest contrast" onShowOverlay={onShowOverlay}
            active={activeLayerId === 'ocean_strongest'} onActivate={() => setActiveLayerId?.('ocean_strongest')} />
          <div style={{ fontSize: 9.5, color: S.text3, marginTop: 4 }}>{tc.strongest_note}</div>
        </div>
        <StatRow label="Window" value={`${result.window.start} to ${result.window.end_used} (${result.window.days} days)`} />
        <StatRow label="Daily images" value={result.coverage.images_in_window} />
        <StatRow label="Clear-sky days per pixel (median)" value={result.coverage.median_valid_days_per_pixel == null ? 'no data' : result.coverage.median_valid_days_per_pixel} />
        <StatRow label="Coverage" value={result.coverage.level} />
        {result.coverage.notes?.map((n, i) => <div key={i} style={{ fontSize: 10.5, color: '#e0c23c', marginTop: 4, lineHeight: 1.4 }}>{n}</div>)}
        <RasterControls mapLayer={null} downloadUrl={result.download_url} label="chlorophyll + SST + contrast" onShowOverlay={onShowOverlay} />
        {result.caveats.map((c, i) => <div key={i} style={{ fontSize: 10, color: S.text3, marginTop: 4, lineHeight: 1.4 }}>• {c}</div>)}
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'soil_moisture') {
    const sm = result.sm_surface;
    if (!sm || sm.mean == null) {
      return (
        <div>
          <div style={{ fontSize: 12, color: S.text3, padding: '10px 0' }}>
            {result.scene_count > 0
              ? 'SMAP scenes exist for this period, but none returned a value for this area. This is a missing reading, not zero moisture.'
              : 'No SMAP coverage found for this AOI/date range — try widening the dates.'}
          </div>
          <MethodNote text={result.method} />
        </div>
      );
    }
    return (
      <div>
        <StatRow label="Surface soil moisture (mean)" value={`${sm.mean} m³/m³`} />
        <StatRow label="Min / Max" value={`${sm.min} / ${sm.max} m³/m³`} />
        <StatRow label="σ (spatial spread)" value={sm.std_dev} />
        <StatRow label="Scenes used" value={result.scene_count} />
        {result.valid_pixel_fraction != null && (
          <StatRow label="Valid pixel coverage" value={`${Math.round(result.valid_pixel_fraction * 100)}%`} />
        )}
        {result.sampling_note && <div data-testid="sampling-note" style={{ fontSize: 10.5, color: S.text2, marginTop: 6, lineHeight: 1.4 }}>{result.sampling_note}</div>}
        <div style={{ fontSize: 10.5, color: S.text3, marginTop: 6, lineHeight: 1.4 }}>
          SMAP's ~9km resolution is suited to regional/district-scale monitoring, not field-level irrigation decisions.
        </div>
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="soil moisture" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'soil_moisture'} onActivate={() => setActiveLayerId?.('soil_moisture')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'surface_water_dynamics') {
    return (
      <div>
        <StatRow label="Permanent water" value={`${result.permanent_water_km2} km²`} />
        <StatRow label="Seasonal water" value={`${result.seasonal_water_km2} km²`} />
        <StatRow label="Max water ever observed (1984–2021)" value={`${result.max_ever_water_km2} km²`} />
        <StatRow label="Occurrence (mean / σ, ever-wet area)" value={`${result.occurrence_pct.mean}% / ${result.occurrence_pct.std_dev}%`} />
        <StatRow label="Avg. months/year water present" value={result.avg_months_per_year_water_present} />
        <StatRow label="Permanent threshold" value={result.permanent_threshold_used} />
        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="water occurrence" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'surface_water_dynamics'} onActivate={() => setActiveLayerId?.('surface_water_dynamics')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'supervised_classification') {
    const acc = result.accuracy;
    return (
      <div>
        {result.classes.map(c => (
          <div key={c.class_id} style={{ marginBottom: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 2 }}>
              <span style={{ color: S.text2 }}>{c.label}</span>
              <span style={{ fontFamily: S.mono, color: S.gold }}>{c.pct_of_aoi}%</span>
            </div>
            <div style={{ height: 4, background: S.surface2, borderRadius: 2, overflow: 'hidden' }}>
              <div style={{ height: '100%', width: `${c.pct_of_aoi}%`, background: S.accent }} />
            </div>
            <div style={{ fontSize: 9.5, color: S.text3, marginTop: 1 }}>{c.area_km2} km²</div>
          </div>
        ))}

        <div style={{ marginTop: 12 }}>
          <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Accuracy</div>
          <StatRow label="Test accuracy (held-out points)" value={acc.test_accuracy != null ? `${Math.round(acc.test_accuracy * 100)}% (κ ${acc.test_kappa})` : 'n/a — no points held out'} />
          <StatRow label="Training (resubstitution) accuracy" value={`${Math.round(acc.training_resubstitution_accuracy * 100)}% (κ ${acc.training_resubstitution_kappa})`} />
          <StatRow label="Training / test points used" value={`${result.training.train_points} / ${result.training.test_points}`} />
          {result.training.points_dropped_cloud_masked > 0 && (
            <StatRow label="Points dropped (cloud-masked pixel)" value={result.training.points_dropped_cloud_masked} />
          )}
        </div>
        <div style={{ fontSize: 10.5, color: S.text3, marginTop: 6, lineHeight: 1.4 }}>
          Test accuracy is the honest number — scored on points the model never trained on. Training accuracy is always optimistic; it's shown for transparency, not as the headline figure.
        </div>

        <RasterControls mapLayer={result.map_layer} downloadUrl={result.download_url} label="classification" onShowOverlay={onShowOverlay}
          active={activeLayerId === 'supervised_classification'} onActivate={() => setActiveLayerId?.('supervised_classification')} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'accuracy_assessment') {
    if (result.status === 'insufficient_data') {
      return <div style={{ fontSize: 12, color: S.text3 }}>{result.note}</div>;
    }
    const classes = result.classes || [];
    const matrix = result.confusion_matrix || {};
    return (
      <div>
        <div style={{ display: 'flex', gap: 16, marginBottom: 12 }}>
          <div>
            <div style={{ fontSize: 20, fontFamily: S.mono, fontWeight: 700, color: S.accent }}>{Math.round(result.overall_accuracy * 100)}%</div>
            <div style={{ fontSize: 9.5, color: S.text3, textTransform: 'uppercase' }}>Overall accuracy</div>
          </div>
          <div>
            <div style={{ fontSize: 20, fontFamily: S.mono, fontWeight: 700, color: S.gold }}>{result.kappa}</div>
            <div style={{ fontSize: 9.5, color: S.text3, textTransform: 'uppercase' }}>Kappa (κ)</div>
          </div>
        </div>

        <div style={{ fontSize: 10, color: S.text3, marginBottom: 10 }}>
          {result.points_used} reference points used
          {result.points_dropped_no_data > 0 && `, ${result.points_dropped_no_data} dropped (no-data pixel)`}
          {result.points_dropped_unrecognized_class > 0 && `, ${result.points_dropped_unrecognized_class} dropped (unrecognized class)`}
        </div>

        <div style={{ overflowX: 'auto', marginBottom: 12 }}>
          <table style={{ borderCollapse: 'collapse', fontSize: 9.5, fontFamily: S.mono }}>
            <thead>
              <tr>
                <th style={{ padding: '4px 6px', textAlign: 'left', color: S.text3, borderBottom: `1px solid ${S.border}` }}>True \ Pred</th>
                {classes.map(c => <th key={c} style={{ padding: '4px 6px', color: S.text3, borderBottom: `1px solid ${S.border}`, whiteSpace: 'nowrap' }}>{c}</th>)}
              </tr>
            </thead>
            <tbody>
              {classes.map(trueClass => (
                <tr key={trueClass}>
                  <td style={{ padding: '4px 6px', color: S.text2, borderBottom: `1px solid ${S.border}`, whiteSpace: 'nowrap' }}>{trueClass}</td>
                  {classes.map(predClass => (
                    <td key={predClass} style={{
                      padding: '4px 6px', textAlign: 'center', borderBottom: `1px solid ${S.border}`,
                      color: trueClass === predClass ? S.accent : S.text3,
                      fontWeight: trueClass === predClass ? 700 : 400,
                    }}>
                      {matrix[trueClass]?.[predClass] ?? 0}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Per-class accuracy</div>
        {classes.map(c => (
          <StatRow key={c} label={c} value={`producer's ${result.producers_accuracy[c] != null ? Math.round(result.producers_accuracy[c] * 100) + '%' : 'n/a'} / user's ${result.users_accuracy[c] != null ? Math.round(result.users_accuracy[c] * 100) + '%' : 'n/a'}`} />
        ))}
        <div style={{ fontSize: 10, color: S.text3, marginTop: 6, lineHeight: 1.4 }}>
          Producer's accuracy: of everything actually that class, what fraction the classifier caught (omission error = 1 - this). User's accuracy: of everything predicted that class, what fraction was actually right (commission error = 1 - this). The two are not interchangeable.
        </div>
        <MethodNote text={result.method} />
      </div>
    );
  }
  if (tool === 'atmospheric_composition') {
    return (
      <div>
        <StatRow label="Tropospheric NO2" value={result.no2.mean != null ? `${result.no2.mean} ${result.no2.unit} (σ ${result.no2.std_dev})` : 'No data'} />
        <StatRow label="SO2" value={result.so2.mean != null ? `${result.so2.mean} ${result.so2.unit} (σ ${result.so2.std_dev})` : 'No data'} />
        <StatRow label="CO" value={result.co.mean != null ? `${result.co.mean} ${result.co.unit} (σ ${result.co.std_dev})` : 'No data'} />
        <StatRow label="Aerosol Index" value={result.aerosol_index.mean != null ? `${result.aerosol_index.mean} (σ ${result.aerosol_index.std_dev})` : 'No data'} />
        <MethodNote text={result.method} />
      </div>
    );
  }
  return null;
}

export default function SpectraPanel({ apiUrl, drawnAOI, onShowOverlay, onClearOverlay, onSetPointPickHandler }) {
  const [tool, setTool] = useState('spectral_indices');
  const [startDate, setStartDate] = useState(todayMinus(90));
  const [endDate, setEndDate] = useState(todayMinus(0));
  const [selectedIndices, setSelectedIndices] = useState(INDEX_CHOICES.map(([id]) => id));
  const [changeIndex, setChangeIndex] = useState('ndvi');
  const [period1Start, setPeriod1Start] = useState(todayMinus(395));
  const [period1End, setPeriod1End] = useState(todayMinus(365));
  const [period2Start, setPeriod2Start] = useState(todayMinus(30));
  const [period2End, setPeriod2End] = useState(todayMinus(0));
  const [preStart, setPreStart] = useState(todayMinus(120));
  const [preEnd, setPreEnd] = useState(todayMinus(90));
  const [postStart, setPostStart] = useState(todayMinus(30));
  const [postEnd, setPostEnd] = useState(todayMinus(0));
  const [trainingSamples, setTrainingSamples] = useState([]); // supervised_classification: [{lat, lon, class_id, class_label}]
  const [ptLat, setPtLat] = useState('');
  const [ptLon, setPtLon] = useState('');
  const [ptLabel, setPtLabel] = useState('');
  const [numTrees, setNumTrees] = useState(50);
  const [assessTool, setAssessTool] = useState('lulc'); // accuracy_assessment: which classification to validate
  const [referencePoints, setReferencePoints] = useState([]); // [{lat, lon, true_class}]
  const [refPtLat, setRefPtLat] = useState('');
  const [refPtLon, setRefPtLon] = useState('');
  const [refPtClass, setRefPtClass] = useState('');
  const [polarization, setPolarization] = useState('VH'); // flood_mapping
  const [frequency, setFrequency] = useState('yearly'); // timelapse
  const [timelapseLayer, setTimelapseLayer] = useState('natural_color'); // timelapse
  const [jobId, setJobId] = useState(null); // id of the job whose result is shown (needed for the video download)
  const [autoRun, setAutoRun] = useState(false); // set by the 'view as timelapse' shortcut
  const [loading, setLoading] = useState(false);
  const dateInputStyle = { flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 };
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [activeLayerId, setActiveLayerId] = useState(null);
  const [lastParams, setLastParams] = useState(null);
  const [reportLoading, setReportLoading] = useState(false);
  const pollRef = useRef(null);

  // Clear any map overlay left over from a previous result when the whole
  // panel unmounts (i.e. the user leaves the Spectra tab) — otherwise a
  // classified raster would keep sitting on the map after switching to
  // Analyze/Business/Agri, which has nothing to do with what's showing there.
  useEffect(() => () => { clearInterval(pollRef.current); onClearOverlay?.(); }, []);

  const toggleIndex = (id) => {
    setSelectedIndices(prev => prev.includes(id) ? prev.filter(i => i !== id) : [...prev, id]);
  };

  // Class ids are assigned automatically from the typed label — the same
  // label (trimmed, case-insensitive) reuses its existing class_id rather
  // than making the user track numeric ids themselves.
  const addTrainingPoint = () => {
    const lat = parseFloat(ptLat), lon = parseFloat(ptLon);
    const label = ptLabel.trim();
    if (Number.isNaN(lat) || Number.isNaN(lon) || !label) return;
    setTrainingSamples(prev => {
      const existing = prev.find(p => p.class_label.toLowerCase() === label.toLowerCase());
      const class_id = existing ? existing.class_id : (prev.reduce((max, p) => Math.max(max, p.class_id), 0) + 1);
      return [...prev, { lat, lon, class_id, class_label: existing ? existing.class_label : label }];
    });
    setPtLat(''); setPtLon(''); setPtLabel('');
  };

  // Click-on-map alternative to typing lat/lon: the class label field
  // stays as-is (still typed once), but each map click adds a point at
  // the clicked coordinates under whatever label is currently typed —
  // type a class name, click several points for it, change the name,
  // click more. addPointFromMapClick is recreated whenever ptLabel
  // changes so the registered handler (below) is never reading a stale
  // label, without needing a ref.
  const addPointFromMapClick = useCallback((lat, lon) => {
    const label = ptLabel.trim();
    if (!label) return; // no class typed yet — nothing to label the point with
    setTrainingSamples(prev => {
      const existing = prev.find(p => p.class_label.toLowerCase() === label.toLowerCase());
      const class_id = existing ? existing.class_id : (prev.reduce((max, p) => Math.max(max, p.class_id), 0) + 1);
      return [...prev, { lat, lon, class_id, class_label: existing ? existing.class_label : label }];
    });
  }, [ptLabel]);

  const [pickingPoints, setPickingPoints] = useState(false);
  // Registers/re-registers addPointFromMapClick with App.jsx's shared
  // point-pick slot whenever picking is on (so a ptLabel change is
  // reflected immediately), and always clears it on toggle-off or
  // unmount (switching tools/tabs) — an orphaned handler would keep
  // adding points to a tool the user has since left.
  useEffect(() => {
    if (!pickingPoints || !onSetPointPickHandler) return;
    onSetPointPickHandler(() => addPointFromMapClick);
    return () => onSetPointPickHandler(null);
  }, [pickingPoints, addPointFromMapClick, onSetPointPickHandler]);
  // Also stop picking if the user switches away from the ML tool — no
  // reason to keep the map in crosshair mode for an unrelated tool.
  useEffect(() => {
    if (tool !== 'supervised_classification' && pickingPoints) setPickingPoints(false);
  }, [tool, pickingPoints]);

  const removeTrainingPoint = (idx) => {
    setTrainingSamples(prev => prev.filter((_, i) => i !== idx));
  };

  const trainingByClass = trainingSamples.reduce((acc, p, idx) => {
    (acc[p.class_id] ||= { label: p.class_label, points: [] }).points.push({ ...p, idx });
    return acc;
  }, {});
  const trainingClassCount = Object.keys(trainingByClass).length;
  const trainingReady = trainingClassCount >= MIN_CLASSES && Object.values(trainingByClass).every(c => c.points.length >= MIN_SAMPLES_PER_CLASS);

  const addReferencePoint = () => {
    const lat = parseFloat(refPtLat), lon = parseFloat(refPtLon);
    if (Number.isNaN(lat) || Number.isNaN(lon) || !refPtClass) return;
    setReferencePoints(prev => [...prev, { lat, lon, true_class: refPtClass }]);
    setRefPtLat(''); setRefPtLon('');
  };

  // Same click-on-map pattern as training points: a dropdown (not free
  // text, since the valid classes are a fixed, known list per
  // assess_tool) picks the true class once, then each map click adds a
  // reference point under that class.
  const addRefPointFromMapClick = useCallback((lat, lon) => {
    if (!refPtClass) return;
    setReferencePoints(prev => [...prev, { lat, lon, true_class: refPtClass }]);
  }, [refPtClass]);

  const [pickingRefPoints, setPickingRefPoints] = useState(false);
  useEffect(() => {
    if (!pickingRefPoints || !onSetPointPickHandler) return;
    onSetPointPickHandler(() => addRefPointFromMapClick);
    return () => onSetPointPickHandler(null);
  }, [pickingRefPoints, addRefPointFromMapClick, onSetPointPickHandler]);
  useEffect(() => {
    if (tool !== 'accuracy_assessment' && pickingRefPoints) setPickingRefPoints(false);
  }, [tool, pickingRefPoints]);
  // Switching WHICH tool is being assessed mid-way invalidates any
  // already-added points (their true_class values were drawn from the
  // PREVIOUS tool's class list, and may not even be valid options for
  // the new one) — clear rather than silently carry over points into
  // an assessment they were never meant for.
  useEffect(() => { setReferencePoints([]); }, [assessTool]);

  const removeReferencePoint = (idx) => setReferencePoints(prev => prev.filter((_, i) => i !== idx));
  const refPointsByClass = referencePoints.reduce((acc, p, idx) => {
    (acc[p.true_class] ||= []).push({ ...p, idx });
    return acc;
  }, {});
  const refPointsReady = referencePoints.length >= MIN_REFERENCE_POINTS;

  const generateReport = useCallback(async () => {
    if (!result || !lastParams) return;
    setReportLoading(true); setError(null);
    try {
      const res = await fetch(`${apiUrl}/api/v1/report/remote-sensing`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...lastParams, result }),
      });
      if (!res.ok) { const e = await res.json().catch(() => ({})); throw new Error(e.detail || `HTTP ${res.status}`); }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `vayu_spectra_${tool}_report.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(`Report generation failed: ${e.message}`);
    } finally {
      setReportLoading(false);
    }
  }, [apiUrl, tool, result, lastParams]);

  const run = useCallback(async () => {
    if (!drawnAOI) { setError('Draw an Area of Interest on the map first (top-right draw tools).'); return; }
    setLoading(true); setError(null); setResult(null); setJobId(null);
    const meta = TOOL_META[tool];
    const body = { tool, aoi_geojson: drawnAOI };
    if (meta.needsDates) { body.start_date = startDate; body.end_date = endDate; }
    if (tool === 'spectral_indices') body.indices = selectedIndices;
    if (meta.needsTwoPeriods) {
      body.index = changeIndex;
      body.period1_start = period1Start; body.period1_end = period1End;
      body.period2_start = period2Start; body.period2_end = period2End;
    }
    if (meta.needsPrePost) {
      body.pre_start = preStart; body.pre_end = preEnd;
      body.post_start = postStart; body.post_end = postEnd;
    }
    if (meta.needsFrequency) {
      body.frequency = frequency;
      body.layer = timelapseLayer;
    }
    if (meta.needsPolarization) {
      body.polarization = polarization;
    }
    if (meta.needsTrainingPoints) {
      body.training_samples = trainingSamples;
      body.num_trees = numTrees;
    }
    if (meta.needsReferencePoints) {
      body.assess_tool = assessTool;
      body.reference_points = referencePoints;
      // Accuracy assessment needs the SAME date window(s) the tool being
      // validated itself used — reuses this panel's own start/end (for
      // dynamic_world) or pre/post (for burn_severity) date fields rather
      // than adding a second, separate set of date inputs.
      if (assessTool === 'dynamic_world') { body.start_date = startDate; body.end_date = endDate; }
      if (assessTool === 'burn_severity') {
        body.pre_start = preStart; body.pre_end = preEnd;
        body.post_start = postStart; body.post_end = postEnd;
      }
    }
    setLastParams(body);

    try {
      const res = await fetch(`${apiUrl}/api/v1/remote-sensing/analyze`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      if (!res.ok) { const e = await res.json().catch(() => ({})); throw new Error(e.detail || `HTTP ${res.status}`); }
      const data = await res.json();
      clearInterval(pollRef.current);
      pollRef.current = setInterval(async () => {
        try {
          const r = await fetch(`${apiUrl}/api/v1/remote-sensing/analyze/${data.request_id}`);
          if (r.status === 422) {
            clearInterval(pollRef.current);
            const e = await r.json().catch(() => ({}));
            setError(e.detail || 'Computation failed.'); setLoading(false);
            return;
          }
          const d = await r.json();
          if (d.status === 'done') {
            clearInterval(pollRef.current);
            setResult(d.result); setJobId(data.request_id); setLoading(false); setActiveLayerId(null);
            // Ocean Productivity: the chlorophyll-a concentration is the headline, so it goes onto the map (with its colour bar) as soon as the result arrives.
            const chl = tool === 'ocean_productivity' ? d.result?.chlorophyll : null;
            if (chl?.map_layer?.tile_url && onShowOverlay) {
              if (chl.map_legend) onShowOverlay(chl.map_layer.tile_url, { legend: chl.map_legend }); else onShowOverlay(chl.map_layer.tile_url);
              setActiveLayerId('ocean_chl');
            }
          }
        } catch (e) {
          clearInterval(pollRef.current); setError(`Polling error: ${e.message}`); setLoading(false);
        }
      }, POLL_MS);
    } catch (e) {
      setError(`Failed to submit: ${e.message}`); setLoading(false);
    }
  }, [apiUrl, drawnAOI, tool, startDate, endDate, selectedIndices, changeIndex, period1Start, period1End, period2Start, period2End, preStart, preEnd, postStart, postEnd, trainingSamples, numTrees, assessTool, referencePoints, polarization, frequency, timelapseLayer, onShowOverlay]);

  // Fired by the 'View as ... timelapse' shortcut: state is set first, then run() (rebuilt with it) is called once.
  useEffect(() => { if (autoRun) { setAutoRun(false); run(); } }, [autoRun, run]);

  const meta = TOOL_META[tool];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      <div style={{ fontSize: 13, fontFamily: S.mono, color: S.accent, letterSpacing: 1.5, marginBottom: 4, textTransform: 'uppercase' }}>
        Spectra — Remote Sensing
      </div>
      <div style={{ fontSize: 11, color: S.text3, lineHeight: 1.5, marginBottom: 10 }}>
        Direct access to spectral indices, terrain, land cover, snow cover, SAR, change detection, burn severity, and atmospheric composition — each result states its dataset, resolution, and formula.
      </div>

      <Field label="Tool">
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {Object.entries(TOOL_META).map(([id, m]) => (
            <button key={id} onClick={() => { setTool(id); setResult(null); setError(null); setJobId(null); setActiveLayerId(null); onClearOverlay?.(); if (id === 'timelapse' && (new Date(endDate) - new Date(startDate)) / 864e5 < 700) setStartDate(todayMinus(1825)); }} style={{
              background: tool === id ? 'rgba(126,184,212,0.12)' : S.surface2,
              border: `1px solid ${tool === id ? S.accent : S.border}`,
              color: tool === id ? S.accent : S.text2, fontFamily: S.mono, fontSize: 11,
              padding: '6px 10px', borderRadius: 4, cursor: 'pointer',
            }}>
              {m.icon} {m.label}
            </button>
          ))}
        </div>
      </Field>

      {!drawnAOI && (
        <div style={{ fontSize: 11, color: '#e0c23c', background: 'rgba(224,194,60,0.08)', border: '1px solid rgba(224,194,60,0.3)', borderRadius: 4, padding: '8px 10px', marginBottom: 10 }}>
          Draw an Area of Interest on the map (top-right draw tools) before running a tool.
        </div>
      )}

      {tool === 'spectral_indices' && (
        <Field label="Indices to compute">
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
            {INDEX_CHOICES.map(([id, label]) => (
              <label key={id} style={{
                display: 'flex', alignItems: 'center', gap: 4, fontSize: 11, fontFamily: S.mono, cursor: 'pointer',
                background: selectedIndices.includes(id) ? 'rgba(201,168,106,0.1)' : S.surface2,
                border: `1px solid ${selectedIndices.includes(id) ? S.gold : S.border}`, borderRadius: 3, padding: '4px 8px',
                color: selectedIndices.includes(id) ? S.gold : S.text3,
              }}>
                <input type="checkbox" checked={selectedIndices.includes(id)} onChange={() => toggleIndex(id)} style={{ accentColor: S.gold, margin: 0 }} />
                {label}
              </label>
            ))}
          </div>
        </Field>
      )}

      {meta.needsDates && (
        <Field label="Date range">
          <div style={{ display: 'flex', gap: 8 }}>
            <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)}
              style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
            <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)}
              style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
          </div>
        </Field>
      )}

      {meta.needsTwoPeriods && (
        <>
          <Field label="Index to compare">
            <select value={changeIndex} onChange={e => setChangeIndex(e.target.value)}
              style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }}>
              {INDEX_CHOICES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </Field>
          <Field label="Period 1 (baseline)">
            <div style={{ display: 'flex', gap: 8 }}>
              <input type="date" value={period1Start} onChange={e => setPeriod1Start(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
              <input type="date" value={period1End} onChange={e => setPeriod1End(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
            </div>
          </Field>
          <Field label="Period 2 (comparison)">
            <div style={{ display: 'flex', gap: 8 }}>
              <input type="date" value={period2Start} onChange={e => setPeriod2Start(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
              <input type="date" value={period2End} onChange={e => setPeriod2End(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
            </div>
          </Field>
        </>
      )}

      {meta.needsPrePost && (
        <>
          <Field label={tool === 'flood_mapping' ? 'Pre-flood period' : 'Pre-fire period'}>
            <div style={{ display: 'flex', gap: 8 }}>
              <input type="date" value={preStart} onChange={e => setPreStart(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
              <input type="date" value={preEnd} onChange={e => setPreEnd(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
            </div>
          </Field>
          <Field label={tool === 'flood_mapping' ? 'Post-flood period' : 'Post-fire period'}>
            <div style={{ display: 'flex', gap: 8 }}>
              <input type="date" value={postStart} onChange={e => setPostStart(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
              <input type="date" value={postEnd} onChange={e => setPostEnd(e.target.value)}
                style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
            </div>
          </Field>
        </>
      )}

      {meta.needsFrequency && (
        <Field label="Timelapse layer">
          <select value={timelapseLayer} onChange={e => setTimelapseLayer(e.target.value)}
            style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }}>
            {TIMELAPSE_LAYER_OPTIONS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </Field>
      )}
      {meta.needsFrequency && (
        <Field label="Frame frequency">
          <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.4, marginBottom: 6 }}>
            Yearly gives a trend test; quarterly and monthly keep the season constant between years but can have gaps where cloud leaves no clear scenes. Up to 60 frames.
          </div>
          <select value={frequency} onChange={e => setFrequency(e.target.value)}
            style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }}>
            <option value="yearly">Yearly (one frame per year)</option>
            <option value="quarterly">Quarterly (Jan-Mar, Apr-Jun, ...)</option>
            <option value="monthly">Monthly</option>
          </select>
        </Field>
      )}

      {meta.needsPolarization && (
        <Field label="Polarization">
          <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.4, marginBottom: 6 }}>
            VH is generally more sensitive to land-surface change; VV is more useful for delineating open water specifically (shoreline detection, a large post-flood water body) — UN-SPIDER's own guidance on the choice.
          </div>
          <select value={polarization} onChange={e => setPolarization(e.target.value)}
            style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }}>
            <option value="VH">VH (default — land-surface change)</option>
            <option value="VV">VV (open-water delineation)</option>
          </select>
        </Field>
      )}

      {meta.needsTrainingPoints && (
        <>
          <Field label="Training points">
            <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.4, marginBottom: 8 }}>
              Type a class name below, then click points on the map for it — or type lat/lon directly. Needs at least {MIN_CLASSES} classes with {MIN_SAMPLES_PER_CLASS}+ points each — a share of each class's points is held out to score real accuracy, not just resubstitution.
            </div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 8, alignItems: 'center' }}>
              <input type="text" placeholder="Class label (e.g. water)" value={ptLabel} onChange={e => setPtLabel(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && addTrainingPoint()}
                style={{ flex: 1, minWidth: 0, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
              <button onClick={() => setPickingPoints(p => !p)} disabled={!ptLabel.trim() && !pickingPoints} style={{
                background: pickingPoints ? 'rgba(126,184,212,0.25)' : 'rgba(126,184,212,0.12)',
                border: `1px solid ${S.accent}`, color: S.accent, fontSize: 10.5, fontFamily: S.mono,
                padding: '6px 10px', borderRadius: 3, cursor: 'pointer', flexShrink: 0, whiteSpace: 'nowrap',
              }}>
                {pickingPoints ? '● click map…' : '⊕ click map to add'}
              </button>
            </div>
            {pickingPoints && (
              <div style={{ fontSize: 10.5, color: S.accent, marginBottom: 8 }}>
                Click anywhere on the map to add a point labeled "{ptLabel.trim() || '…'}". Change the class name above to switch classes, or click the button again to stop.
                <div style={{ marginTop: 4, fontFamily: S.mono, color: S.text2 }}>Points added so far: {trainingSamples.length}</div>
              </div>
            )}
            <div style={{ fontSize: 10, color: S.text3, marginBottom: 4 }}>...or type coordinates directly:</div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
              <input type="number" step="any" placeholder="Lat" value={ptLat} onChange={e => setPtLat(e.target.value)}
                style={{ width: 70, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 6px', borderRadius: 3 }} />
              <input type="number" step="any" placeholder="Lon" value={ptLon} onChange={e => setPtLon(e.target.value)}
                style={{ width: 70, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 6px', borderRadius: 3 }} />
              <button onClick={addTrainingPoint} disabled={!ptLat || !ptLon || !ptLabel.trim()} style={{
                background: 'rgba(126,184,212,0.12)', border: `1px solid ${S.accent}`, color: S.accent, fontSize: 10.5,
                fontFamily: S.mono, padding: '6px 10px', borderRadius: 3, cursor: 'pointer', flexShrink: 0,
              }}>
                + Add
              </button>
            </div>

            {trainingClassCount > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {Object.entries(trainingByClass).map(([cid, c]) => (
                  <div key={cid} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '6px 8px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
                      <span style={{ color: c.points.length >= MIN_SAMPLES_PER_CLASS ? S.gold : '#e0c23c' }}>{c.label}</span>
                      <span style={{ color: S.text3, fontFamily: S.mono }}>{c.points.length} pt{c.points.length !== 1 ? 's' : ''} {c.points.length < MIN_SAMPLES_PER_CLASS ? `(need ${MIN_SAMPLES_PER_CLASS}+)` : ''}</span>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {c.points.map(p => (
                        <span key={p.idx} onClick={() => removeTrainingPoint(p.idx)} title="Click to remove" style={{
                          fontSize: 9.5, fontFamily: S.mono, color: S.text3, background: S.surface, border: `1px solid ${S.border}`,
                          borderRadius: 3, padding: '2px 5px', cursor: 'pointer',
                        }}>
                          {p.lat.toFixed(3)},{p.lon.toFixed(3)} ✕
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {trainingClassCount > 0 && trainingClassCount < MIN_CLASSES && (
              <div style={{ fontSize: 10.5, color: '#e0c23c', marginTop: 6 }}>Add at least {MIN_CLASSES} distinct classes.</div>
            )}
          </Field>
          <Field label="Random Forest trees">
            <input type="number" min="10" max="500" value={numTrees} onChange={e => setNumTrees(Number(e.target.value) || 50)}
              style={{ width: 100, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
          </Field>
        </>
      )}

      {meta.needsReferencePoints && (
        <>
          <Field label="Validate which tool?">
            <select value={assessTool} onChange={e => setAssessTool(e.target.value)}
              style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }}>
              {Object.entries(ACCURACY_TOOL_LABELS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </Field>
          {assessTool === 'dynamic_world' && (
            <Field label="Date range (matches Dynamic World's own window)">
              <div style={{ display: 'flex', gap: 8 }}>
                <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)} style={dateInputStyle} />
                <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)} style={dateInputStyle} />
              </div>
            </Field>
          )}
          {assessTool === 'burn_severity' && (
            <Field label="Pre / post fire windows (matches Burn Severity's own)">
              <div style={{ display: 'flex', gap: 8, marginBottom: 6 }}>
                <input type="date" value={preStart} onChange={e => setPreStart(e.target.value)} style={dateInputStyle} />
                <input type="date" value={preEnd} onChange={e => setPreEnd(e.target.value)} style={dateInputStyle} />
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <input type="date" value={postStart} onChange={e => setPostStart(e.target.value)} style={dateInputStyle} />
                <input type="date" value={postEnd} onChange={e => setPostEnd(e.target.value)} style={dateInputStyle} />
              </div>
            </Field>
          )}
          <Field label="Reference points">
            <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.4, marginBottom: 8 }}>
              Points where you know the actual ground truth — pick a class, then click the map (or type coordinates), for at least {MIN_REFERENCE_POINTS} points total. These should be independent of any training data used elsewhere — the whole point is checking against something the classifier never saw.
            </div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 8, alignItems: 'center' }}>
              <select value={refPtClass} onChange={e => setRefPtClass(e.target.value)}
                style={{ flex: 1, minWidth: 0, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }}>
                <option value="">— true class —</option>
                {(ACCURACY_CLASS_OPTIONS[assessTool] || []).map(c => <option key={c} value={c}>{c}</option>)}
              </select>
              <button onClick={() => setPickingRefPoints(p => !p)} disabled={!refPtClass && !pickingRefPoints} style={{
                background: pickingRefPoints ? 'rgba(126,184,212,0.25)' : 'rgba(126,184,212,0.12)',
                border: `1px solid ${S.accent}`, color: S.accent, fontSize: 10.5, fontFamily: S.mono,
                padding: '6px 10px', borderRadius: 3, cursor: 'pointer', flexShrink: 0, whiteSpace: 'nowrap',
              }}>
                {pickingRefPoints ? '● click map…' : '⊕ click map to add'}
              </button>
            </div>
            {pickingRefPoints && (
              <div style={{ fontSize: 10.5, color: S.accent, marginBottom: 8 }}>
                Click anywhere on the map to add a point labeled "{refPtClass || '…'}".
                <div style={{ marginTop: 4, fontFamily: S.mono, color: S.text2 }}>Points added so far: {referencePoints.length}</div>
              </div>
            )}
            <div style={{ fontSize: 10, color: S.text3, marginBottom: 4 }}>...or type coordinates directly:</div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
              <input type="number" step="any" placeholder="Lat" value={refPtLat} onChange={e => setRefPtLat(e.target.value)}
                style={{ width: 70, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px', borderRadius: 3 }} />
              <input type="number" step="any" placeholder="Lon" value={refPtLon} onChange={e => setRefPtLon(e.target.value)}
                style={{ width: 70, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px', borderRadius: 3 }} />
              <button onClick={addReferencePoint} disabled={!refPtLat || !refPtLon || !refPtClass} style={{
                background: 'rgba(126,184,212,0.12)', border: `1px solid ${S.accent}`, color: S.accent, fontSize: 10.5,
                fontFamily: S.mono, padding: '6px 10px', borderRadius: 3, cursor: 'pointer', flexShrink: 0,
              }}>
                + Add
              </button>
            </div>
            {Object.keys(refPointsByClass).length > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {Object.entries(refPointsByClass).map(([cls, pts]) => (
                  <div key={cls} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4, padding: '6px 8px' }}>
                    <div style={{ fontSize: 11, color: S.gold, marginBottom: 4 }}>{cls} <span style={{ color: S.text3 }}>({pts.length})</span></div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {pts.map(p => (
                        <span key={p.idx} onClick={() => removeReferencePoint(p.idx)} title="Click to remove" style={{
                          fontSize: 9.5, fontFamily: S.mono, color: S.text3, background: S.surface, border: `1px solid ${S.border}`,
                          borderRadius: 3, padding: '2px 5px', cursor: 'pointer',
                        }}>
                          {p.lat.toFixed(3)},{p.lon.toFixed(3)} ✕
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {referencePoints.length > 0 && referencePoints.length < MIN_REFERENCE_POINTS && (
              <div style={{ fontSize: 10.5, color: '#e0c23c', marginTop: 6 }}>Add at least {MIN_REFERENCE_POINTS} reference points total.</div>
            )}
          </Field>
        </>
      )}

      <button onClick={run} disabled={loading || (tool === 'spectral_indices' && selectedIndices.length === 0) || (meta.needsTrainingPoints && !trainingReady) || (meta.needsReferencePoints && !refPointsReady)} style={{
        background: 'rgba(126,184,212,0.12)', border: `1px solid ${S.accent}`, color: S.accent, fontFamily: S.mono,
        fontSize: 12, letterSpacing: 1, textTransform: 'uppercase', padding: '9px 16px', borderRadius: 4, cursor: 'pointer', marginTop: 4,
      }}>
        {loading ? 'Computing...' : 'Run'}
      </button>

      {error && (
        <div style={{ fontSize: 11.5, color: '#ff8080', background: 'rgba(255,59,59,0.08)', border: '1px solid rgba(255,59,59,0.3)', borderRadius: 4, padding: '8px 10px', marginTop: 10 }}>
          {error}
        </div>
      )}

      {result && (
        <div style={{ marginTop: 14, borderTop: `1px solid ${S.border}`, paddingTop: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6, marginBottom: 8 }}>
            <button
              onClick={generateReport}
              disabled={reportLoading}
              title="Generates a full scientific PDF report: cover page, study area, imagery, results table, methodology, glossary, and limitations."
              style={{
                display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, fontFamily: S.mono,
                background: reportLoading ? 'rgba(201,168,106,0.08)' : 'rgba(201,168,106,0.14)',
                border: `1px solid ${S.gold}`, color: S.gold,
                padding: '3px 8px', borderRadius: 3, cursor: reportLoading ? 'default' : 'pointer',
                opacity: reportLoading ? 0.6 : 1,
              }}
            >
              {reportLoading ? '⟳ Generating…' : '▤ Generate Report'}
            </button>
            <button
              onClick={() => downloadResultCsv(tool, result)}
              title="Downloads the AOI-summary numbers (means, std devs, areas, etc.) as CSV — for per-pixel raw data, use the GeoTIFF download on the map layer below."
              style={{
                display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, fontFamily: S.mono,
                background: 'rgba(126,184,212,0.08)', border: `1px solid ${S.border2}`, color: S.text2,
                padding: '3px 8px', borderRadius: 3, cursor: 'pointer',
              }}
            >
              ⬇ Download CSV
            </button>
          </div>
          <ResultView tool={tool} result={result} onShowOverlay={onShowOverlay} activeLayerId={activeLayerId} setActiveLayerId={setActiveLayerId} jobId={jobId} apiUrl={apiUrl} />
          {TIMELAPSE_SHORTCUTS[tool] && (
            <button
              onClick={() => {
                const [layer] = TIMELAPSE_SHORTCUTS[tool];
                const months = (new Date(endDate) - new Date(startDate)) / (864e5 * 30.4);
                setTimelapseLayer(layer); setFrequency(months < 24 ? 'monthly' : 'yearly');
                setTool('timelapse'); setResult(null); setError(null); setJobId(null); setActiveLayerId(null); onClearOverlay?.();
                setAutoRun(true);
              }}
              title="Replays this layer over the same area and dates as a frame-by-frame timelapse you can play and download as a video"
              style={{ marginTop: 10, width: '100%', fontSize: 11, fontFamily: S.mono, background: 'rgba(126,184,212,0.08)', border: `1px solid ${S.border2}`, color: S.gold, padding: '6px 8px', borderRadius: 3, cursor: 'pointer' }}
            >
              ▶ View as {TIMELAPSE_SHORTCUTS[tool][1]} timelapse
            </button>
          )}
        </div>
      )}
    </div>
  );
}
