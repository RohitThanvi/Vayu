import { test, mount, flush, click, route, text, q, qa, buttonWith, eq, ok, has, lacks } from './harness.jsx';
import { FieldCheckTab } from '../src/components/AgriIntelBar.jsx';
import FX from './fixtures/field_check.json';

const AOI = { type: 'Polygon', coordinates: [[[75, 26], [75.001, 26], [75.001, 26.001], [75, 26]]] };
const spy = () => { const prev = globalThis.fetch, bodies = []; globalThis.fetch = (u, init) => { if (init?.body) bodies.push(JSON.parse(init.body)); return prev(u, init); }; return { bodies, restore: () => { globalThis.fetch = prev; } }; };
const check = async (fixture) => {
  route('/agri/field-check', fixture); const s = spy();
  const m = await mount(<FieldCheckTab apiUrl="" drawnAOI={AOI} />);
  await click(buttonWith(m.container, 'CHECK THIS FIELD')); await flush(20);
  return { m, s, r: q(m.container, '[data-testid="field-check-result"]') };
};

export function register() {
  test('Field check: needs a drawn field, sends just the polygon, and says up front that it cannot diagnose', async () => {
    const m0 = await mount(<FieldCheckTab apiUrl="" drawnAOI={null} />);
    try { ok(buttonWith(m0.container, 'CHECK THIS FIELD').disabled, 'disabled with no field'); has(text(m0.container), 'Draw one field'); has(text(m0.container), 'never diagnoses pests or disease'); lacks(text(m0.container), 'field-check-result'); } finally { await m0.unmount(); }
    const { m, s } = await check(FX.fc_none);
    try { eq(JSON.stringify(s.bodies.at(-1)), JSON.stringify({ aoi_geojson: AOI })); } finally { await m.unmount(); s.restore(); }
  });

  test('Field check: a field that stands out is shown in amber with the numbers, the signs found, what to do, and the causes it cannot tell apart', async () => {
    const { m, s, r } = await check(FX.fc_stands_out);
    try {
      const st = q(r, '[data-field-check-status]'); eq(st.getAttribute('data-field-check-status'), 'field_stands_out'); has(text(st), 'Stands out from its neighbours'); has(text(st), 'as of 2026-12-07'); has(text(st), '2 ha'); has(text(st), 'cannot say why');
      eq(qa(r, '[data-fc-index]').length, 2); const ndre = q(r, '[data-fc-index="ndre"]');
      has(text(ndre), 'Field (median)'); has(text(ndre), '0.200'); has(text(ndre), '0.400'); has(text(ndre), 'in the lowest 5% of its neighbours'); has(text(ndre), '-0.200 / -0.020'); has(text(ndre), '50%');
      const flags = text(q(ndre, '[data-fc-flags]')); has(flags, 'in the lowest tenth'); has(flags, 'patchy: 50%'); has(flags, 'falling faster than its neighbours (-0.180)');
      has(text(q(r, '[data-fc-scout]')), 'Walk the field'); has(text(q(r, '[data-fc-scout]')), 'cannot tell apart'); has(text(q(r, '[data-fc-scout]')), 'pests or disease');
      has(text(r), 'A SATELLITE CANNOT DIAGNOSE'); has(text(r), 'not been validated');
      for (const st2 of ['field_stands_out', 'weak_signal', 'no_field_specific_signal', 'regional_decline_only', 'insufficient_evidence']) {
        const probe = await mount(<FieldCheckTab apiUrl="" drawnAOI={AOI} />); route('/agri/field-check', { ...FX.fc_none, status: st2 }); await click(buttonWith(probe.container, 'CHECK THIS FIELD')); await flush(20);
        const css = [q(probe.container, '[data-field-check-status]'), ...qa(probe.container, '[data-field-check-status] *')].map((e) => e.getAttribute('style') || '').join(' ');
        const cols = [...css.matchAll(/rgb\((\d+),\s*(\d+),\s*(\d+)\)/g)].map((m2) => m2.slice(1).map(Number)); const hexes = [...css.matchAll(/#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/gi)].map((m2) => m2.slice(1).map((h) => parseInt(h, 16)));
        ok(cols.length + hexes.length > 0, `colours found for ${st2}`); ok([...cols, ...hexes].every(([r0, g0, b0]) => !(g0 > r0 + 20 && g0 > b0 + 20)), `no verdict is drawn in green: ${st2}`);
        await probe.unmount();
      }
    } finally { await m.unmount(); s.restore(); }
  });

  test('Field check: "not enough evidence" is its own grey state, says it is not fine, shows why, and offers no scouting advice or reassurance', async () => {
    const { m, s, r } = await check(FX.fc_insufficient);
    try {
      const st = q(r, '[data-field-check-status]'); eq(st.getAttribute('data-field-check-status'), 'insufficient_evidence'); has(text(st), 'Not enough evidence'); has(text(st), 'NOT a sign that the field is fine');
      has(text(q(r, '[data-fc-note]')), 'No Sentinel-2 scene over the field'); has(text(r), 'Evidence: insufficient');
      ok(!q(r, '[data-fc-scout]'), 'no advice block'); for (const w of ['healthy', 'all clear', 'no problem', 'detected']) lacks(text(r).toLowerCase(), w);
      has(text(r), 'no data');                                                                      // missing numbers read "no data"...
      const card = text(q(r, '[data-fc-index="ndre"]'));
      lacks(card, 'NaN'); lacks(card, 'null'); lacks(card, 'undefined'); lacks(card, '0.000'); lacks(card, '0%');   // all unknown: no zero anywhere
      ok((card.match(/no data/g) || []).length >= 5, 'every unknown value reads "no data"');
    } finally { await m.unmount(); s.restore(); }
  });

  test('Field check: no signal is not a clean bill of health, and a regional decline is called regional', async () => {
    const a = await check(FX.fc_none);
    try {
      has(text(q(a.r, '[data-field-check-status]')), 'No field-specific signal'); has(text(a.r), 'does not rule out pests, disease'); ok(!q(a.r, '[data-fc-scout]'), 'no advice when nothing stands out'); ok(!q(a.r, '[data-fc-flags]'), 'no flags');
      for (const w of ['healthy', 'all clear', 'no problem']) lacks(text(a.r).toLowerCase(), w);
    } finally { await a.m.unmount(); a.s.restore(); }
    const b = await check(FX.fc_regional);
    try { has(text(q(b.r, '[data-field-check-status]')), 'Regional change, not specific to this field'); has(text(q(b.r, '[data-fc-index="ndre"] [data-fc-flags]')), 'neighbours are declining too'); ok(!q(b.r, '[data-fc-scout]')); } finally { await b.m.unmount(); b.s.restore(); }
  });

  test('Field check: a weak signal is labelled unconfirmed; limited evidence is called out and the missing change reads "no data", never 0', async () => {
    const w = await check(FX.fc_weak);
    try { has(text(q(w.r, '[data-field-check-status]')), 'Weak, unconfirmed signal'); has(text(q(w.r, '[data-field-check-status]')), 'unconfirmed'); ok(q(w.r, '[data-fc-scout]'), 'a weak signal still says what to do'); } finally { await w.m.unmount(); w.s.restore(); }
    const l = await check(FX.fc_limited);
    try {
      has(text(l.r), 'Evidence: limited'); has(text(q(l.r, '[data-fc-note]')), 'previous window'); has(text(q(l.r, '[data-fc-index="ndre"]')), 'no data / no data');
      lacks(text(q(l.r, '[data-fc-index="ndre"]')), '0.000 / 0.000'); lacks(text(q(l.r, '[data-fc-index="ndre"]')), 'NaN');
    } finally { await l.m.unmount(); l.s.restore(); }
  });

  test('Field check: a server error (for example "draw a single field") is shown, and no stale result stays on screen', async () => {
    route('/agri/field-check', FX.fc_none); const s = spy();
    const m = await mount(<FieldCheckTab apiUrl="" drawnAOI={AOI} />);
    try {
      await click(buttonWith(m.container, 'CHECK THIS FIELD')); await flush(20); ok(q(m.container, '[data-testid="field-check-result"]'));
      route('/agri/field-check', { detail: 'The area is 400 ha; the field check compares ONE field.', __status: 422 });
      await click(buttonWith(m.container, 'CHECK THIS FIELD')); await flush(20);
      has(text(m.container), 'compares ONE field'); ok(!q(m.container, '[data-testid="field-check-result"]'), 'the earlier result is cleared');
    } finally { await m.unmount(); s.restore(); }
  });
}
