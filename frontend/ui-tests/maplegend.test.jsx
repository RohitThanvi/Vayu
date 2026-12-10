import fs from 'node:fs';
import path from 'node:path';
import { test, mount, text, q, qa, eq, ok, has, lacks } from './harness.jsx';
import MapLegend, { legendNumber } from '../src/components/MapLegend.jsx';

const read = (p) => fs.readFileSync(path.join(process.cwd(), p), 'utf8');
const CHL = { title: 'Chlorophyll-a', unit: 'mg/m³', min: 0.2, max: 0.9, palette: ['#440154', '#3b528b', '#21908d', '#5dc863', '#fde725'], note: 'Linear colour scale between the area\'s 10th and 90th percentile; values outside are drawn in the end colours. Display only.' };

export function register() {
  test('Map legend: numbers read sensibly at every magnitude', async () => {
    const f = legendNumber;
    eq([f(0), f(0.2), f(0.55), f(0.0123), f(2.5), f(28.2), f(120.4), f(-1.5)], ['0', '0.200', '0.550', '0.0123', '2.50', '28.2', '120', '-1.50']);
  });

  test('Map legend: shows the title, unit, minimum / middle / maximum and the note, with a bar made of the layer\'s own palette in order', async () => {
    const { container } = await mount(<MapLegend legend={CHL} />);
    const root = q(container, '[data-map-legend]'); ok(root, 'rendered');
    has(text(q(root, '[data-legend-title]')), 'Chlorophyll-a'); has(text(q(root, '[data-legend-unit]')), 'mg/m³');
    eq(['min', 'mid', 'max'].map((k) => text(q(root, `[data-legend-tick="${k}"]`))), ['0.200', '0.550', '0.900']);
    has(text(q(root, '[data-legend-note]')), 'values outside are drawn in the end colours');
    const bar = q(root, '[data-legend-bar]').getAttribute('style');
    const rgb = (h) => `rgb(${parseInt(h.slice(1, 3), 16)}, ${parseInt(h.slice(3, 5), 16)}, ${parseInt(h.slice(5, 7), 16)})`;   // the DOM stores colours as rgb()
    const at = (c) => bar.indexOf(rgb(c));
    ok(CHL.palette.every((c) => at(c) > 0), 'every palette colour is in the bar'); ok(CHL.palette.map(at).every((v, i, a) => i === 0 || v > a[i - 1]), 'in the palette order'); has(bar, 'linear-gradient(to right');
    has(root.getAttribute('aria-label'), 'Chlorophyll-a map legend, 0.200 to 0.900 mg/m³'); eq(root.getAttribute('role'), 'group');
    has(root.getAttribute('style'), 'pointer-events: none');                                         // never blocks the map underneath
  });

  test('Map legend: a legend that cannot be drawn honestly draws nothing, and phones get the higher position', async () => {
    for (const bad of [null, undefined, {}, { ...CHL, min: 0.9, max: 0.2 }, { ...CHL, min: 0.5, max: 0.5 }, { ...CHL, palette: ['#fff'] }, { ...CHL, palette: undefined }, { ...CHL, min: '0.2' }, { ...CHL, max: null }]) {
      const { container } = await mount(<MapLegend legend={bad} />); ok(!q(container, '[data-map-legend]'), `nothing for ${JSON.stringify(bad)}`);
    }
    const noNote = await mount(<MapLegend legend={{ ...CHL, note: undefined, unit: undefined }} />);
    ok(!q(noNote.container, '[data-legend-note]') && !q(noNote.container, '[data-legend-unit]'), 'optional parts are omitted, not printed as "undefined"'); lacks(text(noNote.container), 'undefined');
    const desk = await mount(<MapLegend legend={CHL} />), mob = await mount(<MapLegend legend={CHL} isMobile />);
    has(q(desk.container, '[data-map-legend]').getAttribute('style'), 'bottom: 16px'); has(q(mob.container, '[data-map-legend]').getAttribute('style'), 'bottom: 72px');
  });

  test('Map legend wiring: it is set with the overlay, cleared with it, replaced by an overlay without one, and drawn over the map', async () => {
    const app = read('src/App.jsx');
    const show = app.slice(app.indexOf('const showSpectraOverlay = useCallback'), app.indexOf('const clearSpectraOverlay = useCallback'));
    ok(show.includes('setSpectraLegend(opts.legend || null)') && show.indexOf('addTo(mapRef.current)') < show.indexOf('setSpectraLegend'), 'set after the overlay is added; an overlay without a legend clears the old one');
    const clear = app.slice(app.indexOf('const clearSpectraOverlay = useCallback'), app.indexOf('const handleEventClick'));
    ok(clear.includes('setSpectraLegend(null)'), 'cleared with the overlay');
    ok(app.includes("import MapLegend from './components/MapLegend'") && app.includes('<MapLegend legend={labLegend || spectraLegend} isMobile={isMobile} />'), 'imported and rendered over the map');
    ok(app.indexOf('<MapOverlay') < app.indexOf('<MapLegend'), 'rendered inside the same map container as the other overlays');
  });
}
