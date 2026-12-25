/**
 * SpectraIntelBar.jsx
 * A full-width, collapsible bottom panel for the Remote Sensing tier —
 * the same pattern BusinessIntelBar established for the Business tier
 * (wide horizontal space for genuinely elaborate content instead of
 * squeezing it into the 330px sidebar SpectraPanel already occupies).
 *
 * Three sub-views:
 *   - Time Series: charts a spectral index across monthly/quarterly
 *     sub-periods for the drawn AOI (SpectraPanel's tools each give one
 *     value for a date range; this shows the trend across many).
 *   - Change Detection: a roomier, side-by-side version of the same
 *     tool available in the sidebar — full period labels and a visual
 *     bar comparison instead of a cramped two-line summary.
 *   - Reference: a dataset/method catalog for every tool in Spectra —
 *     citations, resolutions, formulas, all in one place, since a
 *     research-grade tool should make its methodology easy to audit
 *     without having to run a query first.
 */

import { useState, useRef, useCallback, useEffect } from 'react';
import SparkChart from './SparkChart';
import ResizeHandle from './ResizeHandle';
import { usePersistentSize } from '../hooks/usePersistentSize';

const S = {
  mono: "'JetBrains Mono','Courier New',monospace",
  surface: 'var(--vayu-surface)', surface2: 'var(--vayu-surface2)', border: 'var(--vayu-border)', border2: 'var(--vayu-border2)',
  text: 'var(--vayu-text)', text2: 'var(--vayu-text2)', text3: 'var(--vayu-text3)',
  accent: 'var(--vayu-accent)', gold: 'var(--vayu-gold)',
};

const POLL_MS = 2000;

const INDEX_CHOICES = [
  ['ndvi', 'NDVI — Vegetation'], ['ndwi', 'NDWI — Open water'], ['mndwi', 'MNDWI — Water (urban-safe)'],
  ['ndbi', 'NDBI — Built-up'], ['savi', 'SAVI — Soil-adjusted vegetation'], ['evi', 'EVI — Enhanced vegetation'],
  ['ndsi', 'NDSI — Snow/ice'],
  ['ndmi', 'NDMI — Vegetation moisture'], ['ndre', 'NDRE — Red-edge (chlorophyll)'], ['msavi2', 'MSAVI2 — Soil-adjusted (sparse crops)'], ['nbr', 'NBR — Burn ratio / dryness'],
];

const REFERENCE_DATA = [
  { tool: 'Spectral Indices', dataset: 'Sentinel-2 SR Harmonized', resolution: '10-20m', note: 'NDVI, NDWI, MNDWI, NDBI, SAVI, EVI, NDSI, NDMI, NDRE, MSAVI2, NBR — cloud-masked median composite. Citations: Rouse 1974, McFeeters 1996, Xu 2006, Zha et al. 2003, Huete 1988/2002, Hall et al. 1995, Gao 1996, Gitelson & Merzlyak 1994, Qi et al. 1994, Key & Benson 2006. NDRE tracks chlorophyll, not nitrogen directly; NDMI is not the open-water NDWI. Includes scene-level provenance (exact scene IDs/dates/cloud%).' },
  { tool: 'Time Series', dataset: 'Sentinel-2 SR Harmonized', resolution: '10-20m', note: 'Any index across monthly/quarterly sub-periods, plus a Mann-Kendall trend test + Sen\'s slope (Mann 1945; Kendall 1975; Sen 1968) — tells you whether an apparent trend is statistically significant, not just what the chart looks like.' },
  { tool: 'Terrain Analysis', dataset: 'Copernicus DEM GLO-30', resolution: '30m', note: 'TanDEM-X-derived DSM (includes buildings/vegetation, not bare-earth). EGM2008 vertical datum. Aspect averaged circularly.' },
  { tool: 'Land Cover', dataset: 'ESA WorldCover v200', resolution: '10m, 2021', note: '11-class classification, 76.7% overall validated accuracy. Zanaga et al. 2022.' },
  { tool: 'Snow Cover', dataset: 'Sentinel-2 SR (NDSI)', resolution: '20m', note: 'NDSI > 0.4 threshold (Hall et al. 1995), same threshold as MODIS\'s operational snow product, at far finer resolution.' },
  { tool: 'SAR Backscatter', dataset: 'Sentinel-1 GRD (IW, dual-pol)', resolution: '20m', note: 'All-weather, day/night. RVI computed on linear backscatter power, not raw dB values.' },
  { tool: 'Change Detection', dataset: 'Sentinel-2 SR', resolution: '20m', note: 'Any of the 11 indices, diffed between two independently-composited periods. Both periods include scene-level provenance (exact scene IDs/dates/cloud%).' },
  { tool: 'Burn Severity', dataset: 'Sentinel-2 SR (dNBR + RBR)', resolution: '20m', note: 'USGS FIREMON dNBR (Key & Benson 2006) plus RBR (Parks, Dillon & Miller 2014) side by side — RBR corrects for pre-fire vegetation density bias in dNBR.' },
  { tool: 'Atmospheric Composition', dataset: 'Sentinel-5P / TROPOMI OFFL L3', resolution: '~1.1km', note: 'NO2, SO2, CO column density + aerosol index. Column densities, not ground-level concentrations.' },
  { tool: 'ML Classify', dataset: 'Sentinel-2 SR + user training points', resolution: '10m', note: 'Random Forest (ee.Classifier.smileRandomForest, Breiman 2001), trained per-request on points you supply. Reports held-out test accuracy separately from optimistic training accuracy.' },
  { tool: 'Dynamic World', dataset: 'GOOGLE/DYNAMICWORLD/V1', resolution: '10m, near-real-time', note: 'Pretrained deep-learning land cover, 9 fixed classes, one shared model for every request — no training points. Brown et al. 2022, Sci Data 9, 251.' },
  { tool: 'Accuracy Assessment', dataset: 'Your own reference points', resolution: 'n/a', note: 'Confusion matrix, overall/producer\'s/user\'s accuracy, Cohen\'s kappa (Congalton 1991; Cohen 1960) for Land Cover, Dynamic World, or Burn Severity, against reference points independent of any training data.' },
  { tool: 'Flood Mapping', dataset: 'Sentinel-1 GRD (SAR)', resolution: '10m', note: 'Before/after change detection, UN-SPIDER\'s Recommended Practice — post/pre backscatter ratio thresholded at 1.25, permanent water masked out (JRC GSW). All-weather, day/night.' },
  { tool: 'Soil Moisture', dataset: 'NASA SMAP L4 (SPL4SMGP.008)', resolution: '~9km, 3-hourly', note: 'Surface soil moisture (sm_surface, 0-5cm depth), single-period snapshot. Coarse resolution — suited to regional/district-scale monitoring, not field-level decisions. Entekhabi et al., NASA JPL/GSFC.' },
  { tool: 'Spectral Composites', dataset: 'Sentinel-2 SR Harmonized + Sentinel-1 GRD', resolution: '10-20m', note: 'X-ray band-combination views of the same imagery: natural colour, colour infrared, SWIR (B12-B8A-B4, burn scars/haze), atmospheric penetration, agriculture, geology, plus a SAR VV/VH/VV-VH composite that sees through cloud. Published recipes (Sentinel Hub custom-scripts, Sentinel education band list); colours are a fixed display stretch, not a measurement — per-channel stats and raw-band GeoTIFFs are provided for quantitative work.' },
  { tool: 'Drought Index (VHI)', dataset: 'MODIS MOD13Q1 NDVI + MOD11A2 LST (061)', resolution: '1km analysis (NDVI 250m)', note: 'Kogan\'s VCI, TCI and VHI (0-100): this season vs the same season in earlier years (2001 onward), per pixel. Relative to each pixel\'s own history, not an absolute drought measure. Drought-class cut-offs follow Kogan 2002 as reproduced in a secondary source.' },
  { tool: 'Night Lights', dataset: 'NOAA/VIIRS/DNB/MONTHLY_V1/VCMSLCFG', resolution: '~464m, monthly from 2014', note: 'Monthly night-time radiance (nW/sr/cm²) with the cloud-free observation count behind each month, Mann-Kendall + Sen\'s slope. A proxy for lit activity, not GDP; this version is unfiltered (fires, boats, aurora included) and zero-observation months are gaps, not darkness.' },
  { tool: 'Forest Structure (GEDI)', dataset: 'LARSE/GEDI/GEDI02_A_002_MONTHLY + GEDI04_A_002_MONTHLY', resolution: '25m footprints, sampled along tracks', note: 'Canopy height (rh98, m) and aboveground biomass density (AGBD, Mg/ha, with model SE) from GEDI lidar footprints, quality-masked per the Earth Engine catalog. Footprint statistics with counts only — no area totals or carbon stock: GEDI samples tracks, not the whole AOI. 51.6N-51.6S, 2019 onward.' },
  { tool: 'Timelapse', dataset: 'Landsat 5/7/8/9 Collection 2 Level-2 SR', resolution: '30m, annual frames', note: 'One cloud-masked median natural-colour frame per calendar year (up to 30), with scene count, valid-pixel fraction and AOI-mean NDVI per frame. Surface reflectance = DN x 0.0000275 - 0.2; QA_PIXEL cloud/shadow masking. Sensors are not harmonised and seasons are not controlled — see caveats.' },
  { tool: 'Mineral Indicators', dataset: 'Sentinel-2 SR Harmonized + ASTER Global Emissivity Dataset v3 (NASA/ASTER_GED/AG100_003) + ESA WorldCover v200 mask', resolution: '20m (thermal layers 100m)', note: 'INDICATORS ONLY. Six layers over bare ground (NDVI < 0.3; built-up, water, wetland, mangrove and snow masked): iron oxide B4/B2, clay B11/B12 and an experimental ferrous ratio (Sentinel-2, date window), and Ninomiya silica, carbonate and mafic-ultramafic indices (ASTER thermal emissivity, fixed 2000-2008 mean). Each is flagged where more than 2 AOI standard deviations above the AOI mean (an ESTIMATE threshold), and five views group them with the commodities each rock or alteration type is generally associated with (general geology, not tested here). Does not detect metals or ore; lithium, rare earths, uranium and coal have no proxy here.' },
  { tool: 'Water Quality (indicative)', dataset: 'Sentinel-2 SR Harmonized + JRC GSW v1.4 water mask', resolution: '20m', note: 'INDICATIVE ONLY. NDTI turbidity proxy (Lacaux 2007) and NDCI chlorophyll proxy (Mishra & Mishra 2012) over permanent water (JRC occurrence >= 90%). Uncalibrated relative indices for within-waterbody comparison; no NTU or chlorophyll-a concentrations are reported.' },
];

function useJobPoll(apiUrl) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const pollRef = useRef(null);
  useEffect(() => () => clearInterval(pollRef.current), []);

  const submit = useCallback(async (body) => {
    setLoading(true); setError(null); setResult(null);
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
          if (d.status === 'done') { clearInterval(pollRef.current); setResult(d.result); setLoading(false); }
        } catch (e) {
          clearInterval(pollRef.current); setError(`Polling error: ${e.message}`); setLoading(false);
        }
      }, POLL_MS);
    } catch (e) {
      setError(`Failed to submit: ${e.message}`); setLoading(false);
    }
  }, [apiUrl]);

  return { submit, loading, error, result };
}

function todayMinus(days) {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

function TimeSeriesTab({ apiUrl, drawnAOI }) {
  const [index, setIndex] = useState('ndvi');
  const [interval, setIntervalVal] = useState('month');
  const [startDate, setStartDate] = useState(todayMinus(365));
  const [endDate, setEndDate] = useState(todayMinus(0));
  const { submit, loading, error, result } = useJobPoll(apiUrl);

  const run = () => {
    if (!drawnAOI) return;
    submit({ tool: 'index_time_series', aoi_geojson: drawnAOI, index, start_date: startDate, end_date: endDate, interval });
  };

  const points = (result?.points || []).map(p => ({ date: p.date, value: p.value }));

  return (
    <div style={{ display: 'flex', gap: 16, height: '100%' }}>
      <div style={{ width: 220, flexShrink: 0 }}>
        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>Index</div>
        <select value={index} onChange={e => setIndex(e.target.value)}
          style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3, marginBottom: 10 }}>
          {INDEX_CHOICES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>Interval</div>
        <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>
          {[['month', 'Monthly'], ['quarter', 'Quarterly']].map(([id, label]) => (
            <button key={id} onClick={() => setIntervalVal(id)} style={{
              flex: 1, background: interval === id ? 'rgba(126,184,212,0.12)' : S.surface2,
              border: `1px solid ${interval === id ? S.accent : S.border}`, color: interval === id ? S.accent : S.text3,
              fontFamily: S.mono, fontSize: 10.5, padding: '5px 6px', borderRadius: 3, cursor: 'pointer',
            }}>{label}</button>
          ))}
        </div>
        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>Range</div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 10 }}>
          <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)}
            style={{ background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
          <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)}
            style={{ background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
        </div>
        <button onClick={run} disabled={loading || !drawnAOI} style={{
          width: '100%', background: 'rgba(126,184,212,0.12)', border: `1px solid ${S.accent}`, color: S.accent,
          fontFamily: S.mono, fontSize: 11.5, letterSpacing: 1, textTransform: 'uppercase', padding: '8px 12px', borderRadius: 4, cursor: 'pointer',
        }}>
          {loading ? 'Computing...' : 'Plot'}
        </button>
        {!drawnAOI && <div style={{ fontSize: 10, color: '#e0c23c', marginTop: 8 }}>Draw an AOI on the map first.</div>}
        {error && <div style={{ fontSize: 10.5, color: '#ff8080', marginTop: 8 }}>{error}</div>}
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        {!result && !loading && <div style={{ fontSize: 11.5, color: S.text3, fontStyle: 'italic', marginTop: 20 }}>Pick an index and range, then Plot.</div>}
        {result && (
          <>
            <SparkChart
              points={points} height={200}
              formatX={(d) => new Date(d).toLocaleDateString(undefined, { month: 'short', year: '2-digit' })}
              formatY={(v) => v.toFixed(3)}
              emptyLabel="No cloud-free scenes across this range — try widening it."
            />
            {result.trend_analysis?.status === 'ok' && (
              <div style={{ marginTop: 10, padding: '8px 12px', background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 4 }}>
                <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, marginBottom: 4 }}>
                  <span style={{
                    fontSize: 13, fontFamily: S.mono, fontWeight: 700, textTransform: 'uppercase',
                    color: !result.trend_analysis.significant ? S.text3 : result.trend_analysis.trend === 'increasing' ? '#2ecc71' : '#ff7a45',
                  }}>
                    {result.trend_analysis.trend}
                  </span>
                  <span style={{ fontSize: 10.5, color: S.text3 }}>
                    Mann-Kendall p={result.trend_analysis.p_value} {result.trend_analysis.significant ? `(significant at α=${result.trend_analysis.alpha})` : '(not significant)'}
                  </span>
                </div>
                {result.trend_analysis.sens_slope_per_year != null && (
                  <div style={{ fontSize: 10.5, color: S.text2, fontFamily: S.mono }}>
                    Sen's slope: {result.trend_analysis.sens_slope_per_year > 0 ? '+' : ''}{result.trend_analysis.sens_slope_per_year}/year
                  </div>
                )}
              </div>
            )}
            {result.trend_analysis?.status === 'insufficient_data' && (
              <div style={{ fontSize: 10.5, color: S.text3, marginTop: 8 }}>{result.trend_analysis.note}</div>
            )}
            <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.5, marginTop: 8 }}>{result.method}</div>
          </>
        )}
      </div>
    </div>
  );
}

function ChangeDetectionTab({ apiUrl, drawnAOI }) {
  const [index, setIndex] = useState('ndvi');
  const [p1s, setP1s] = useState(todayMinus(395));
  const [p1e, setP1e] = useState(todayMinus(365));
  const [p2s, setP2s] = useState(todayMinus(30));
  const [p2e, setP2e] = useState(todayMinus(0));
  const { submit, loading, error, result } = useJobPoll(apiUrl);

  const run = () => {
    if (!drawnAOI) return;
    submit({ tool: 'change_detection', aoi_geojson: drawnAOI, index, period1_start: p1s, period1_end: p1e, period2_start: p2s, period2_end: p2e });
  };

  const dateInput = (val, setVal) => (
    <input type="date" value={val} onChange={e => setVal(e.target.value)}
      style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3 }} />
  );

  return (
    <div style={{ display: 'flex', gap: 16 }}>
      <div style={{ width: 260, flexShrink: 0 }}>
        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>Index</div>
        <select value={index} onChange={e => setIndex(e.target.value)}
          style={{ width: '100%', background: S.surface2, border: `1px solid ${S.border}`, color: S.text2, fontSize: 11, fontFamily: S.mono, padding: '6px 8px', borderRadius: 3, marginBottom: 10 }}>
          {INDEX_CHOICES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>Period 1 (baseline)</div>
        <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>{dateInput(p1s, setP1s)}{dateInput(p1e, setP1e)}</div>
        <div style={{ fontSize: 10.5, color: S.text3, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>Period 2 (comparison)</div>
        <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>{dateInput(p2s, setP2s)}{dateInput(p2e, setP2e)}</div>
        <button onClick={run} disabled={loading || !drawnAOI} style={{
          width: '100%', background: 'rgba(126,184,212,0.12)', border: `1px solid ${S.accent}`, color: S.accent,
          fontFamily: S.mono, fontSize: 11.5, letterSpacing: 1, textTransform: 'uppercase', padding: '8px 12px', borderRadius: 4, cursor: 'pointer',
        }}>
          {loading ? 'Computing...' : 'Compare'}
        </button>
        {!drawnAOI && <div style={{ fontSize: 10, color: '#e0c23c', marginTop: 8 }}>Draw an AOI on the map first.</div>}
        {error && <div style={{ fontSize: 10.5, color: '#ff8080', marginTop: 8 }}>{error}</div>}
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        {!result && !loading && <div style={{ fontSize: 11.5, color: S.text3, fontStyle: 'italic', marginTop: 20 }}>Pick two periods and Compare.</div>}
        {result && (
          <div>
            <div style={{ display: 'flex', gap: 12, marginBottom: 12 }}>
              {[result.period1, result.period2].map((p, i) => (
                <div key={i} style={{ flex: 1, background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 6, padding: '12px 14px' }}>
                  <div style={{ fontSize: 10, color: S.text3, marginBottom: 4 }}>{i === 0 ? 'Period 1' : 'Period 2'}: {p.start} to {p.end}</div>
                  <div style={{ fontFamily: S.mono, fontSize: 24, color: S.text, fontWeight: 700 }}>{p.mean}</div>
                  <div style={{ fontSize: 10, color: S.text3, marginTop: 2 }}>{p.scene_count} scene(s)</div>
                </div>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 20, marginBottom: 10 }}>
              <div>
                <span style={{ fontSize: 10.5, color: S.text3 }}>Delta: </span>
                <span style={{ fontFamily: S.mono, fontSize: 14, color: result.delta > 0 ? '#2ecc71' : result.delta < 0 ? '#ff7a45' : S.text3 }}>
                  {result.delta > 0 ? '+' : ''}{result.delta}
                </span>
              </div>
              {result.pct_change != null && (
                <div>
                  <span style={{ fontSize: 10.5, color: S.text3 }}>% change: </span>
                  <span style={{ fontFamily: S.mono, fontSize: 14, color: S.gold }}>{result.pct_change > 0 ? '+' : ''}{result.pct_change}%</span>
                </div>
              )}
            </div>
            <div style={{ fontSize: 10.5, color: S.text3, lineHeight: 1.5 }}>{result.method}</div>
          </div>
        )}
      </div>
    </div>
  );
}

function ReferenceTab({ isMobile }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(2, 1fr)', gap: 10 }}>
      {REFERENCE_DATA.map(r => (
        <div key={r.tool} style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 6, padding: '10px 12px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 3 }}>
            <span style={{ fontSize: 12, color: S.gold }}>{r.tool}</span>
            <span style={{ fontSize: 10, fontFamily: S.mono, color: S.accent }}>{r.resolution}</span>
          </div>
          <div style={{ fontSize: 10.5, color: S.text2, marginBottom: 4 }}>{r.dataset}</div>
          <div style={{ fontSize: 10, color: S.text3, lineHeight: 1.4 }}>{r.note}</div>
        </div>
      ))}
    </div>
  );
}

export default function SpectraIntelBar({ apiUrl, drawnAOI, isMobile }) {
  const [open, setOpen] = useState(true);
  const [view, setView] = useState('timeseries'); // 'timeseries' | 'change' | 'reference'
  // The content height can be dragged (desktop): up to 70% of the window, remembered between visits.
  const maxH = Math.max(200, Math.round((typeof window !== 'undefined' ? window.innerHeight : 800) * 0.7));
  const [contentH, setContentH, resetContentH] = usePersistentSize('vayu.panel.spectraBar', 300, 140, maxH);

  return (
    <div style={{ flexShrink: 0, background: S.surface, borderTop: `1px solid ${S.border}`, display: 'flex', flexDirection: 'column', position: 'relative' }}>
      {!isMobile && open && <ResizeHandle axis="y" grow="negative" value={contentH} min={140} max={maxH} onChange={setContentH} onReset={resetContentH} label="Resize analysis panel" />}
      <button onClick={() => setOpen(o => !o)} style={{
        display: 'flex', alignItems: 'center', gap: 10, padding: '7px 16px', background: 'none', border: 'none',
        borderBottom: open ? `1px solid ${S.border}` : 'none', cursor: 'pointer', width: '100%', textAlign: 'left',
      }}>
        <span style={{ fontSize: 11, fontFamily: S.mono, color: S.accent, letterSpacing: 1.5, textTransform: 'uppercase' }}>
          Spectra Analysis
        </span>
        <span style={{ marginLeft: 'auto', fontSize: 11, color: S.text3, fontFamily: S.mono }}>{open ? '▾ collapse' : '▸ expand'}</span>
      </button>

      {open && (
        <div style={{ display: 'flex', gap: 2, padding: '6px 16px 0', borderBottom: `1px solid ${S.border}`, overflowX: 'auto', WebkitOverflowScrolling: 'touch' }}>
          {[['timeseries', 'Time Series'], ['change', 'Change Detection'], ['reference', 'Reference']].map(([id, label]) => (
            <button key={id} onClick={() => setView(id)} style={{
              background: 'none', border: 'none', borderBottom: view === id ? `2px solid ${S.accent}` : '2px solid transparent',
              color: view === id ? S.accent : S.text3, fontFamily: S.mono, fontSize: 11.5, letterSpacing: 1, textTransform: 'uppercase',
              padding: '6px 12px', cursor: 'pointer', marginBottom: -1, flexShrink: 0, whiteSpace: 'nowrap',
            }}>
              {label}
            </button>
          ))}
        </div>
      )}

      {open && (
        <div data-spectra-bar-content style={{ height: isMobile ? 300 : contentH, overflowY: 'auto', padding: '14px 16px' }}>
          {view === 'timeseries' && <TimeSeriesTab apiUrl={apiUrl} drawnAOI={drawnAOI} />}
          {view === 'change' && <ChangeDetectionTab apiUrl={apiUrl} drawnAOI={drawnAOI} />}
          {view === 'reference' && <ReferenceTab isMobile={isMobile} />}
        </div>
      )}
    </div>
  );
}
