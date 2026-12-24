import { test, mount, flush, click, route, text, q, qa, buttonWith, eq, ok, has, lacks } from './harness.jsx';
import SpectraPanel from '../src/components/SpectraPanel.jsx';
import fs from 'node:fs';
import path from 'node:path';
import FX from './fixtures/spectra.json';

const AOI = { type: 'Polygon', coordinates: [[[75, 26], [75.1, 26], [75.1, 26.1], [75, 26.1], [75, 26]]] };
const POLL_WAIT = 2400;   // the panel polls the job every 2 s

const spy = () => {
  const prev = globalThis.fetch, calls = [];
  globalThis.fetch = (u, init) => { calls.push({ u: String(u), method: init?.method, body: init?.body ? JSON.parse(init.body) : null }); return prev(u, init); };
  return { calls, posts: () => calls.filter((c) => c.method === 'POST' && c.u.includes('/remote-sensing/analyze')), restore: () => { globalThis.fetch = prev; } };
};
const answer = (result) => route('/remote-sensing/analyze', { request_id: 'job1', status: 'done', result });   // POST gets the id; the poll gets 'done' + result
const panel = () => <SpectraPanel apiUrl="" drawnAOI={AOI} onShowOverlay={() => {}} onClearOverlay={() => {}} onSetPointPickHandler={() => {}} />;
const panelWith = (cb) => <SpectraPanel apiUrl="" drawnAOI={AOI} onShowOverlay={cb} onClearOverlay={() => {}} onSetPointPickHandler={() => {}} />;
const recorder = () => { const calls = []; return { calls, cb: (...a) => calls.push(a) }; };
const run = async (m) => { await click(buttonWith(m.container, 'Run')); await flush(POLL_WAIT); };
const box = (m, label) => qa(m.container, 'label').find((l) => text(l).trim() === label);

export function register() {
  test('Spectra: the index picker offers all 11 indices, all selected, and the run request asks for all 11', async () => {
    answer(FX.indices_ok); const s = spy(); const m = await mount(panel());
    try {
      for (const id of ['NDVI', 'NDWI', 'MNDWI', 'NDBI', 'SAVI', 'EVI', 'NDSI', 'NDMI', 'NDRE', 'MSAVI2', 'NBR']) { const l = box(m, id); ok(l, `${id} checkbox`); ok(l.querySelector('input').checked, `${id} selected by default`); }
      await run(m); const body = s.posts()[0].body; eq(body.tool, 'spectral_indices'); eq(body.indices, FX.indices_ids); eq(body.indices.length, 11);
      for (const l of ['NDMI — Normalized Difference Moisture Index', 'NDRE — Normalized Difference Red Edge Index', 'MSAVI2 — Modified Soil-Adjusted Vegetation Index', 'NBR — Normalized Burn Ratio']) has(text(m.container), l);
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra: unchecking an index removes it from the request; none selected disables Run', async () => {
    answer(FX.indices_ok); const s = spy(); const m = await mount(panel());
    try {
      await click(box(m, 'NDRE').querySelector('input')); await run(m); const sent = s.posts()[0].body.indices; ok(!sent.includes('ndre') && sent.length === 10 && sent.includes('nbr'), 'only NDRE was dropped');
      for (const l of qa(m.container, 'label')) { const i = l.querySelector('input[type="checkbox"]'); if (i && i.checked) await click(i); }
      ok(buttonWith(m.container, 'Run').disabled, 'Run disabled with nothing selected');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra: the new indices carry their honest explanations (NDRE is not nitrogen; NDMI is not open water; NBR is single-date)', async () => {
    answer(FX.indices_ok); const s = spy(); const m = await mount(panel());
    try {
      await run(m); const t = text(m.container);
      has(t, 'not nitrogen directly'); has(t, 'NOT the open-water NDWI'); has(t, 'single-date value'); has(t, 'Gitelson & Merzlyak 1994'); has(t, 'Qi et al. 1994'); has(t, 'Key & Benson 2006'); has(t, 'Gao 1996');
      has(t, '(B8 - B5) / (B8 + B5)'); has(t, '(B8 - B12) / (B8 + B12)'); has(t, '(B8 - B11) / (B8 + B11)');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra: an index with no reading says "no data" (never blank, null or 0)', async () => {
    answer(FX.indices_null); const s = spy(); const m = await mount(panel());
    try {
      await run(m); const t = text(m.container); has(t, 'no data'); lacks(t, 'null'); lacks(t, 'NaN'); lacks(t, 'undefined');
      eq((t.match(/no data/g) || []).length, 11, 'one "no data" per index'); has(t, 'min —'); lacks(t, 'min 0');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra: a very small area tells you the value is the pixel under its centre', async () => {
    answer(FX.indices_small); const s = spy(); const m = await mount(panel());
    try { await run(m); has(text(q(m.container, '[data-testid="sampling-note"]')), 'smaller than one Sentinel-2 pixel'); } finally { await m.unmount(); s.restore(); }
    answer(FX.indices_ok); const s2 = spy(); const m2 = await mount(panel());
    try { await run(m2); ok(!q(m2.container, '[data-testid="sampling-note"]'), 'no note for a normal area'); } finally { await m2.unmount(); s2.restore(); }
  });

  test('Spectra soil moisture: a missing reading is not presented as "no coverage" or as zero; a real one shows its sampling note', async () => {
    const cases = [[FX.moisture_missing, 'missing reading, not zero moisture', 'widening the dates'], [FX.moisture_nocoverage, 'widening the dates', 'missing reading']];
    for (const [fx, want, notWant] of cases) {
      answer(fx); const s = spy(); const m = await mount(panel());
      try { await click(buttonWith(m.container, 'Soil Moisture')); await run(m); const t = text(m.container); has(t, want); lacks(t, notWant); lacks(t, 'm³/m³'); } finally { await m.unmount(); s.restore(); }
    }
    answer(FX.moisture_small); const s = spy(); const m = await mount(panel());
    try { await click(buttonWith(m.container, 'Soil Moisture')); await run(m); has(text(m.container), '0.18 m³/m³'); has(text(q(m.container, '[data-testid="sampling-note"]')), 'smaller than one SMAP pixel'); } finally { await m.unmount(); s.restore(); }
    answer(FX.moisture_ok); const s2 = spy(); const m2 = await mount(panel());
    try { await click(buttonWith(m2.container, 'Soil Moisture')); await run(m2); has(text(m2.container), '0.213 m³/m³'); ok(!q(m2.container, '[data-testid="sampling-note"]')); } finally { await m2.unmount(); s2.restore(); }
  });

  test('Spectra ocean productivity: asks for the window, and the result opens with "not a fish locator" and the INCOIS advisory link; values and same-season comparison are shown with their units', async () => {
    answer(FX.ocean_ok); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Ocean Productivity')); await run(m);
      const body = s.posts()[0].body; eq(body.tool, 'ocean_productivity'); ok(body.start_date && body.end_date, 'the tool sends its window');
      const r = q(m.container, '[data-testid="ocean-result"]'); ok(r, 'result rendered');
      const banner = q(r, '[data-ocean-banner]'); has(text(banner), 'INDICATORS ONLY'); has(text(banner), 'NOT A FISH LOCATOR'); has(text(banner), 'not validated against catch data');
      const link = q(r, 'a[data-ocean-advisory]'); eq(link.getAttribute('href'), 'https://incois.gov.in/MarineFisheries/PfzAdvisory'); eq(link.getAttribute('target'), '_blank'); has(link.getAttribute('rel'), 'noopener');
      const chl = q(r, '[data-ocean-card="chl"]'), sst = q(r, '[data-ocean-card="sst"]');
      has(text(chl), 'Chlorophyll-a'); has(text(chl), '0.4 mg/m³'); has(text(chl), '120 valid px');
      has(text(q(r, '[data-ocean-anomaly="chl"]')), 'vs the same season in 10 earlier years'); has(text(q(r, '[data-ocean-anomaly="chl"]')), 'log scale'); has(text(q(r, '[data-ocean-anomaly="chl"]')), 'well above normal');
      has(text(sst), '28.9 °C'); has(text(q(r, '[data-ocean-anomaly="sst"]')), '°C vs the same season');
      has(text(q(r, '[data-ocean-card="contrast"]')), 'not proof of one'); has(text(q(r, '[data-ocean-card="contrast"]')), 'THIS AOI');
      for (const l of ['Sea-surface temperature', 'contrast', 'strongest contrast']) ok(qa(r, 'button').some((b) => text(b).includes(l)), `map control for ${l}`);
      ok(qa(q(r, '[data-ocean-card="chl"]'), 'button').some((b) => text(b).includes('Shown on map')), 'the chlorophyll layer is already on the map');
      has(text(r), 'Window'); has(text(r), 'Clear-sky days per pixel');
      for (const claim of ['fish are here', 'fish found', 'fish present', 'good fishing', 'catch will', 'best place to fish']) lacks(text(r).toLowerCase(), claim);   // no sentence claims fish presence or catch
      has(text(r), 'Where fish are depends on species');   // the caveat that says why is shown
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra ocean productivity: the chlorophyll concentration goes onto the map by itself, with its colour-bar legend; the other layers switch the map and the legend when asked', async () => {
    answer(FX.ocean_ok); const rec = recorder(); const m = await mount(panelWith(rec.cb));
    try {
      await click(buttonWith(m.container, 'Ocean Productivity')); await run(m);
      eq(rec.calls.length, 1, 'shown once, without a click'); const [url, opts] = rec.calls[0];
      eq(url, 'https://tiles.example/chl/{z}/{x}/{y}'); eq(opts.legend.title, 'Chlorophyll-a'); eq(opts.legend.unit, 'mg/m³'); eq([opts.legend.min, opts.legend.max], [0.2, 0.9]); eq(opts.legend.palette.length, 5);
      const r = q(m.container, '[data-testid="ocean-result"]');
      has(text(q(r, '[data-ocean-card="chl"]')), 'Shown on map'); has(text(q(r, '[data-ocean-card="sst"]')), 'Show Sea-surface temperature on map');
      await click(buttonWith(q(r, '[data-ocean-card="sst"]'), 'Show Sea-surface temperature on map'));
      eq(rec.calls.length, 2); eq(rec.calls[1][0], 'https://tiles.example/sst/{z}/{x}/{y}'); eq(rec.calls[1][1].legend.unit, '°C'); eq(rec.calls[1][1].legend.min, 28.2); eq(rec.calls[1][1].legend.max, 29.4);
      await click(buttonWith(q(r, '[data-ocean-card="contrast"]'), 'Show contrast on map'));
      eq(rec.calls[2][0], 'https://tiles.example/k/{z}/{x}/{y}'); eq(rec.calls[2][1].legend.title, 'Local SST contrast (3 x 3 pixels)'); eq(rec.calls[2][1].legend.min, 0);
      await click(buttonWith(q(r, '[data-ocean-card="contrast"]'), 'Show strongest contrast on map'));
      eq(rec.calls[3][0], 'https://tiles.example/top/{z}/{x}/{y}'); eq(rec.calls[3].length, 1, 'the binary overlay has no colour bar');
      await click(buttonWith(q(r, '[data-ocean-card="chl"]'), 'Show Chlorophyll-a on map'));
      eq(rec.calls[4][0], 'https://tiles.example/chl/{z}/{x}/{y}'); eq(rec.calls[4][1].legend.unit, 'mg/m³', 'back to chlorophyll, with its own legend');
    } finally { await m.unmount(); }
  });

  test('Spectra ocean productivity: no chlorophyll layer means nothing is put on the map; a layer without a legend is shown without one', async () => {
    const noLayer = { ...FX.ocean_ok, chlorophyll: { ...FX.ocean_ok.chlorophyll, map_layer: null, map_legend: null } };
    answer(noLayer); const rec = recorder(); const m = await mount(panelWith(rec.cb));
    try {
      await click(buttonWith(m.container, 'Ocean Productivity')); await run(m);
      eq(rec.calls.length, 0, 'nothing to show, so nothing is shown'); ok(!qa(q(m.container, '[data-ocean-card="chl"]'), 'button').some((b) => text(b).includes('map')), 'and no chlorophyll map control');
    } finally { await m.unmount(); }
    const noLegend = { ...FX.ocean_ok, chlorophyll: { ...FX.ocean_ok.chlorophyll, map_legend: null } };
    answer(noLegend); const rec2 = recorder(); const m2 = await mount(panelWith(rec2.cb));
    try {
      await click(buttonWith(m2.container, 'Ocean Productivity')); await run(m2);
      eq(rec2.calls.length, 1); eq(rec2.calls[0].length, 1, 'layer shown without a legend object'); eq(rec2.calls[0][0], 'https://tiles.example/chl/{z}/{x}/{y}');
    } finally { await m2.unmount(); }
  });

  test('Spectra: other tools are unchanged - nothing is put on the map until it is asked for, and then without a legend', async () => {
    answer({ ...FX.moisture_ok, map_layer: { tile_url: 'https://tiles.example/sm/{z}/{x}/{y}' } }); const rec = recorder(); const m = await mount(panelWith(rec.cb));
    try {
      await click(buttonWith(m.container, 'Soil Moisture')); await run(m); eq(rec.calls.length, 0, 'no automatic overlay for other tools');
      const btn = qa(m.container, 'button').find((b) => /Show soil moisture on map/.test(text(b)));
      ok(btn, 'the soil-moisture map control exists'); await click(btn);
      eq(rec.calls.length, 1); eq(rec.calls[0], ['https://tiles.example/sm/{z}/{x}/{y}'], 'called with the URL only, exactly as before');
    } finally { await m.unmount(); }
  });

  test('Spectra ocean productivity: too little history says so instead of showing a percentage or a z-score', async () => {
    answer(FX.ocean_thin_history); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Ocean Productivity')); await run(m);
      const a = text(q(m.container, '[data-ocean-anomaly="chl"]')); has(a, 'Same-season comparison not computed'); has(a, 'at least'); lacks(a, '% vs'); lacks(a, 'NaN'); lacks(a, 'undefined');
      const b = text(q(m.container, '[data-ocean-anomaly="sst"]')); has(b, 'not computed'); lacks(b, '°C vs');
      has(text(q(m.container, '[data-ocean-banner]')), 'NOT A FISH LOCATOR');   // the limits stay whatever the numbers
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra ocean productivity: a missing temperature reads "no data" (never 0), a layer with no honest stretch gets no map button, and thin coverage is called out', async () => {
    answer(FX.ocean_missing); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Ocean Productivity')); await run(m);
      const sst = text(q(m.container, '[data-ocean-card="sst"]')); has(sst, 'no data'); lacks(sst, '0 °C'); lacks(sst, 'null'); lacks(sst, 'NaN');
      const contrast = text(q(m.container, '[data-ocean-card="contrast"]')); has(contrast, 'median no data'); has(contrast, '90th pct no data'); lacks(contrast, '0 °C');
      const labels = qa(m.container, 'button').map((b) => text(b));
      ok(!labels.some((l) => l.includes('strongest contrast')), 'no strongest-contrast control when there is no overlay');
      has(text(m.container), 'Coverage'); has(text(m.container), 'thin'); has(text(m.container), 'cloud gaps dominate');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra drought index (VHI): no data shows "no data", not "null%" or an empty bar', async () => {
    answer(FX.vhi_null); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Drought Index')); await run(m); const t = text(m.container);
      lacks(t, 'null'); lacks(t, 'NaN'); has(t, 'no data'); eq((t.match(/no data/g) || []).length >= 8, true, 'means for three indices plus the five classes');
      eq(qa(m.container, '[style*="null"]').length, 0, 'no style carries "null"'); ok(qa(m.container, '[style*="width: 0%"]').length >= 5, 'the five class bars are drawn 0 wide');
    } finally { await m.unmount(); s.restore(); }
  });

  // ── Mineral Alteration Indicators: an indicator, not a detector
  test('Spectra alteration indicators: asks for a window, opens with "indicator only" and "does not detect metals or ore", and shows the flagged area with its definition', async () => {
    answer(FX.alteration_ok); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const body = s.posts()[0].body; eq(body.tool, 'alteration_indicators'); ok(body.start_date && body.end_date, 'the tool sends its window');
      const r = q(m.container, '[data-testid="alteration-result"]'); ok(r, 'result rendered');
      const banner = text(q(r, '[data-alteration-banner]')); has(banner, 'INDICATOR ONLY'); has(banner, 'does not detect metals or ore'); has(banner, 'not calibrated on known deposits');
      has(text(q(r, '[data-alteration-headline]')), 'indicator only, not evidence of any metal');
      const co = text(q(r, '[data-alteration-co]')); has(co, 'Flagged in both iron oxide and clay'); has(co, '0.4 km²'); has(co, '2.5% of the bare ground analysed'); has(co, 'more than 2 standard deviations above this AOI');
      for (const claim of ['gold found', 'copper found', 'deposit found', 'ore found', 'contains gold', 'mineralised']) lacks(text(r).toLowerCase(), claim);
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra alteration indicators: three ratio cards with their formulas; the experimental one says it is not in the combined flag; each has map controls', async () => {
    answer(FX.alteration_ok); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const r = q(m.container, '[data-testid="alteration-result"]');
      const iron = text(q(r, '[data-alteration-card="iron_oxide"]')), clay = text(q(r, '[data-alteration-card="clay"]')), fe = text(q(r, '[data-alteration-card="ferrous"]'));
      has(iron, 'B4 / B2'); has(iron, '1.200'); has(iron, 'flagged 0.9 km²'); has(clay, 'B11 / B12'); has(clay, 'flagged 1.2 km²'); has(fe, 'B8A / B11'); has(fe, 'not used in the combined flag'); has(fe, 'sources disagree');
      lacks(iron, 'not used in the combined flag');
      eq(qa(r, '[data-alteration-card]').length, 3);
      for (const c of ['[data-alteration-co]', '[data-alteration-card="iron_oxide"]', '[data-alteration-card="clay"]']) ok(qa(q(r, c), 'button').some((b) => text(b).includes('map')), `a map control in ${c}`);
      ok(qa(r, 'a, button').some((b) => text(b).includes('GeoTIFF') || text(b).includes('ratios + flag')), 'the download');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra alteration indicators: showing a layer on the map sends its legend (ratio stretch, or the flag), and the legend says the stretch is not a threshold', async () => {
    answer(FX.alteration_ok); const s = spy(); const rec = recorder(); const m = await mount(panelWith(rec.cb));
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const r = q(m.container, '[data-testid="alteration-result"]');
      await click(qa(q(r, '[data-alteration-card="clay"]'), 'button').find((b) => text(b).includes('map')));
      const [url, opts] = rec.calls.at(-1); eq(url, 'https://tiles.example/clay/{z}/{x}/{y}'); eq(opts.legend.min, 1.2); eq(opts.legend.max, 1.8); eq(opts.legend.unit, 'ratio'); has(opts.legend.note, 'not a threshold');
      await click(qa(q(r, '[data-alteration-co]'), 'button').find((b) => text(b).includes('map')));
      const [url2, opts2] = rec.calls.at(-1); eq(url2, 'https://tiles.example/co/{z}/{x}/{y}'); eq(opts2.legend.palette.length, 1); has(opts2.legend.note, 'ESTIMATE');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra alteration indicators: a number that could not be computed says "not computed", never 0, and the combined flag has no map button', async () => {
    answer(FX.alteration_nostd); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const r = q(m.container, '[data-testid="alteration-result"]'); const co = text(q(r, '[data-alteration-co]'));
      has(co, 'not computed'); lacks(co, ' 0 km²'); lacks(co, '0.4 km²'); has(text(q(r, '[data-alteration-headline]')), 'could not be computed');
      ok(!qa(q(r, '[data-alteration-co]'), 'button').some((b) => text(b).includes('map')), 'nothing to show on the map');
      has(text(q(r, '[data-alteration-card="clay"]')), 'flagged not computed');
      has(text(r), 'shows no variation');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Spectra alteration indicators: zero flagged area is a real 0 with its own sentence; little bare ground is warned about first', async () => {
    answer(FX.alteration_zero); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const r = q(m.container, '[data-testid="alteration-result"]');
      has(text(q(r, '[data-alteration-headline]')), 'No pixels were flagged in both iron oxide and clay'); has(text(q(r, '[data-alteration-co]')), '0 km²'); lacks(text(q(r, '[data-alteration-co]')), 'not computed');
    } finally { await m.unmount(); s.restore(); }
    answer(FX.alteration_lowground); const s2 = spy(); const m2 = await mount(panel());
    try {
      await click(buttonWith(m2.container, 'Mineral Alteration Indicators')); await run(m2);
      const cav = qa(m2.container, '[data-alteration-caveat]').map(text); has(cav[0], 'Only 4.0% of this AOI is bare enough to analyse'); has(text(m2.container), '(4.0% of the AOI)');
    } finally { await m2.unmount(); s2.restore(); }
  });

  test('Spectra alteration indicators: the standing limits are always listed, and the reference table describes the tool with the same limit', async () => {
    answer(FX.alteration_ok); const s = spy(); const m = await mount(panel());
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const cav = qa(m.container, '[data-alteration-caveat]').map(text).join(' ');
      for (const must of ['INDICATOR ONLY', 'red soils, laterite', 'No flag does not mean nothing is there', 'mine tailings', 'relative to this AOI only', 'ESTIMATE', 'Nothing here is checked against deposits']) has(cav, must);
      has(text(m.container), 'Sentinel-2 method text.');
    } finally { await m.unmount(); s.restore(); }
    const bar = fs.readFileSync(path.join(process.cwd(), 'src/components/SpectraIntelBar.jsx'), 'utf8');
    const row = bar.split('\n').find((l) => l.includes("tool: 'Mineral Alteration Indicators'")); ok(row, 'a reference row');
    has(row, 'INDICATOR ONLY'); has(row, 'B4/B2'); has(row, 'B11/B12'); has(row, 'ESTIMATE'); has(row, 'Does not detect metals or ore');
  });

  test('Spectra alteration indicators: a ratio whose statistics are all missing shows "not computed" for every number (never 0.000), and has no stretch legend', async () => {
    answer(FX.alteration_nullstats); const s = spy(); const rec = recorder(); const m = await mount(panelWith(rec.cb));
    try {
      await click(buttonWith(m.container, 'Mineral Alteration Indicators')); await run(m);
      const clay = q(m.container, '[data-alteration-card="clay"]'), t = text(clay);
      has(t, 'σ not computed'); has(t, 'p10 not computed'); has(t, 'p50 not computed'); has(t, 'p90 not computed'); has(t, 'flagged not computed'); lacks(t, '0.000'); lacks(t, 'flagged 0');
      await click(qa(clay, 'button').find((b) => text(b).includes('map')));
      eq(rec.calls.at(-1)[1], undefined, 'no legend is sent without a 10th and 90th percentile');
    } finally { await m.unmount(); s.restore(); }
  });
}
