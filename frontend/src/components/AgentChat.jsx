/**
 * AgentChat.jsx - the Vayu agent: a full-screen, Claude-style chat. The person asks in plain words; the agent shows what it understood (places, boundaries, period, time estimate),
 * runs the analyses one after another on the server, streams each result into the chat, and offers downloads and a map-only view. Nothing is chosen by hand and no area is drawn.
 * Honesty: every number comes from the server's tool results; each result carries what it can NOT tell you; unknown stays unknown. See docs/AGENT.md.
 */
import React, { useEffect, useRef, useState } from 'react';
import AgentMapView from './AgentMapView';
import { newRun, applyEvent, readEventStream, orderedResults, resultsToCsv, areasToGeoJSON, downloadText, safeFilename, STATUS_WORDS, periodText } from '../lib/agent';

const mono = "'JetBrains Mono','Courier New',monospace";
const FALLBACK_EXAMPLES = ['deforestation in Chennai since 2018', 'built-up change in Madurai from 2019 to 2024', 'land surface temperature in Jaipur over the last 5 years'];
const STATE_WORDS = { waiting: 'waiting', running: 'running now', done: 'done', error: 'failed', cancelled: 'stopped' };
const col = { bg: 'var(--vayu-bg, #0d1117)', surface: 'var(--vayu-surface, #12151a)', border: 'var(--vayu-border, #262b33)', text: 'var(--vayu-text, #e4e7eb)', text2: 'var(--vayu-text2, #a8b0bb)', text3: 'var(--vayu-text3, #7d8794)', gold: 'var(--vayu-gold, #c9933a)', accent: 'var(--vayu-accent, #4a7c59)' };

let nextId = 1;
const mid = () => `m${nextId++}`;

async function postJson(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  return res;
}
const detailOf = async (res) => { try { const j = await res.json(); return typeof j?.detail === 'string' ? j.detail : null; } catch { return null; } };
const httpMessage = async (res) => (res.status === 429 ? 'Too many requests just now. Wait a minute and try again.' : (await detailOf(res)) || `The server returned an error (HTTP ${res.status}).`);

// ── small pieces ─────────────────────────────────────────────────────────────────────────────────
function Chip({ children, onClick, title }) {
  return <button type="button" onClick={onClick} title={title} style={{ background: 'transparent', border: `1px solid ${col.border}`, borderRadius: 14, color: col.text2, fontFamily: mono, fontSize: 12, padding: '5px 11px', cursor: 'pointer', textAlign: 'left' }}>{children}</button>;
}

function Bubble({ role, children }) {
  const mine = role === 'user';
  return (
    <div style={{ display: 'flex', justifyContent: mine ? 'flex-end' : 'flex-start', margin: '10px 0' }}>
      <div data-bubble={role} style={{ maxWidth: mine ? '82%' : '100%', width: mine ? 'auto' : '100%', background: mine ? 'rgba(201,147,58,0.12)' : 'transparent', border: mine ? '1px solid rgba(201,147,58,0.35)' : 'none', borderRadius: 8, padding: mine ? '9px 13px' : '2px 0', color: col.text, fontSize: 14.5, lineHeight: 1.55, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{children}</div>
    </div>
  );
}

function PlanCard({ msg, onRun, onDismiss, onChoose }) {
  const p = msg.preview;
  const steps = p.plan?.steps || [];
  return (
    <div data-plan-card style={{ border: `1px solid ${col.border}`, borderRadius: 8, padding: '12px 14px', background: col.surface }}>
      <div style={{ color: col.gold, fontSize: 11.5, letterSpacing: 1, marginBottom: 8 }}>WHAT I UNDERSTOOD</div>
      {steps.map((s, i) => (
        <div key={i} data-plan-step style={{ marginBottom: 8 }}>
          <div style={{ color: col.text }}>{i + 1}. {s.label} - {s.place} <span style={{ color: col.text3 }}>({periodText(s.start, s.end)})</span></div>
          {(s.notes || []).map((n, j) => <div key={j} style={{ color: col.text3, fontSize: 12.5, marginLeft: 16 }}>{n}</div>)}
        </div>
      ))}
      {Object.entries(p.areas || {}).map(([place, a]) => (
        <div key={place} data-plan-area style={{ borderTop: `1px solid ${col.border}`, paddingTop: 8, marginTop: 8, fontSize: 13, color: col.text2 }}>
          <div><b style={{ color: col.text }}>{a.name}</b>: {a.source === 'osm_boundary' ? 'OpenStreetMap boundary' : `${'a 2 km circle around the point (no boundary exists in OpenStreetMap)'}`} - {a.display_name} - about {Math.round(a.area_km2).toLocaleString()} km2</div>
          {(a.notes || []).map((n, j) => <div key={j} style={{ color: col.text3, fontSize: 12 }}>{n}</div>)}
          {a.ambiguous && a.alternatives.length > 0 && (
            <div style={{ marginTop: 6 }}>
              <div style={{ color: col.gold, fontSize: 12 }}>More than one place has this name. I chose the first. Use another?</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 5 }}>
                {a.alternatives.map((alt) => <Chip key={alt.osm_ref} onClick={() => onChoose(place, alt.osm_ref)} title={alt.display_name}>{alt.display_name}</Chip>)}
              </div>
            </div>
          )}
        </div>
      ))}
      {Object.entries(p.area_errors || {}).map(([place, why]) => <div key={place} data-plan-error style={{ color: '#e5a04d', fontSize: 13, marginTop: 8 }}>{place}: {why}</div>)}
      {(p.confirmation_reasons || []).length > 0 && <ul data-plan-reasons style={{ margin: '10px 0 0', paddingLeft: 18, color: col.text2, fontSize: 12.5 }}>{p.confirmation_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>}
      <div style={{ color: col.text3, fontSize: 11.5, marginTop: 8 }}>Estimated {p.estimate?.seconds_estimate ?? '?'} s (a guess, not a measurement). {p.attribution}</div>
      {msg.awaiting && (
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <button type="button" data-run onClick={() => onRun(msg)} style={{ background: col.gold, color: '#111', border: 'none', borderRadius: 5, padding: '8px 16px', fontFamily: mono, fontSize: 13, cursor: 'pointer', fontWeight: 700 }}>Run</button>
          <button type="button" data-dismiss onClick={() => onDismiss(msg)} style={{ background: 'transparent', color: col.text2, border: `1px solid ${col.border}`, borderRadius: 5, padding: '8px 14px', fontFamily: mono, fontSize: 13, cursor: 'pointer' }}>Cancel</button>
        </div>
      )}
    </div>
  );
}

function ResultCard({ r, runId, onMap, mapError, mapBusy }) {
  const [open, setOpen] = useState(false);
  const tone = r.status === 'ok' ? col.accent : r.status === 'error' || r.status === 'not_runnable' ? '#e5484d' : col.gold;
  return (
    <div data-result={r.status} style={{ border: `1px solid ${col.border}`, borderLeft: `3px solid ${tone}`, borderRadius: 6, padding: '11px 13px', margin: '10px 0', background: col.surface }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <b style={{ color: col.text, fontSize: 14 }}>{r.label} - {r.place}</b>
        <span style={{ color: tone, fontSize: 11.5 }}>{STATUS_WORDS[r.status] || r.status}{r.from_cache ? ' (saved result)' : ''}</span>
      </div>
      <div style={{ color: col.text3, fontSize: 12, margin: '2px 0 8px' }}>{periodText(r.start, r.end)} - {r.area?.source === 'osm_boundary' ? 'boundary' : 'circle'}: {r.area?.display_name}, about {Math.round(r.area?.area_km2 || 0).toLocaleString()} km2</div>
      <div data-headline style={{ color: col.text, fontSize: 14.5, lineHeight: 1.5 }}>{r.headline}</div>
      {r.note && <div style={{ color: col.text3, fontSize: 12, marginTop: 4 }}>{r.note}</div>}
      {r.numbers?.length > 0 && (
        <table style={{ marginTop: 8, borderCollapse: 'collapse', fontSize: 13, width: '100%' }}><tbody>
          {r.numbers.map((n, i) => <tr key={i}><td style={{ color: col.text2, padding: '2px 8px 2px 0' }}>{n.label}</td><td data-number style={{ color: col.text, textAlign: 'right', whiteSpace: 'nowrap' }}>{n.value.toLocaleString()} {n.unit}</td></tr>)}
        </tbody></table>
      )}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10, alignItems: 'center' }}>
        {r.layer?.available && <button type="button" data-open-map onClick={() => onMap(r)} disabled={mapBusy} style={{ background: 'transparent', color: col.gold, border: `1px solid ${col.gold}`, borderRadius: 5, padding: '6px 12px', fontFamily: mono, fontSize: 12.5, cursor: 'pointer' }}>{mapBusy ? 'Building map...' : 'Open map'}</button>}
        {(r.caveats?.length > 0 || r.cannot_claim?.length > 0) && <button type="button" data-toggle-notes aria-expanded={open} onClick={() => setOpen(!open)} style={{ background: 'transparent', color: col.text2, border: 'none', fontFamily: mono, fontSize: 12.5, cursor: 'pointer', textDecoration: 'underline' }}>{open ? 'Hide' : 'What this does not tell you'}</button>}
        {mapError && <span role="alert" style={{ color: '#e5a04d', fontSize: 12 }}>{mapError}</span>}
      </div>
      {open && (
        <div data-notes style={{ marginTop: 8, color: col.text2, fontSize: 12.5, lineHeight: 1.5 }}>
          {r.measures && <div style={{ marginBottom: 4 }}>Measures: {r.measures}</div>}
          {r.cannot_claim?.length > 0 && <div style={{ marginBottom: 4 }}>Cannot tell you: {r.cannot_claim.join('; ')}.</div>}
          <ul style={{ margin: 0, paddingLeft: 18 }}>{(r.caveats || []).map((c, i) => <li key={i}>{c}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

function RunBlock({ msg, onStop, onMap, mapState }) {
  const run = msg.run;
  const results = orderedResults(run);
  const finished = run.status === 'done' || run.status === 'cancelled';
  return (
    <div data-run-block>
      {run.status === 'refused' && <div role="alert" style={{ color: '#e5a04d' }}>{run.message}</div>}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2, margin: '4px 0 6px' }}>
        {run.steps.map((s, i) => (
          <div key={i} data-step-state={s.state} style={{ fontSize: 12.5, color: s.state === 'running' ? col.gold : col.text3 }}>
            {s.state === 'done' ? '[x]' : s.state === 'running' ? '[>]' : s.state === 'error' ? '[!]' : s.state === 'cancelled' ? '[-]' : '[ ]'} {s.label} - {s.place}: {STATE_WORDS[s.state]}{s.state === 'running' && s.queueDepth > 1 ? ` (${s.queueDepth - 1} ahead in the queue)` : ''}
          </div>
        ))}
      </div>
      {(run.status === 'running' || run.status === 'starting') && <button type="button" data-stop onClick={() => onStop(msg)} style={{ background: 'transparent', color: col.text2, border: `1px solid ${col.border}`, borderRadius: 5, padding: '6px 12px', fontFamily: mono, fontSize: 12.5, cursor: 'pointer' }}>Stop after this step</button>}
      {results.map((r) => <ResultCard key={r.index} r={r} runId={run.runId} onMap={(res) => onMap(msg, res)} mapBusy={mapState.busy === `${run.runId}:${r.index}`} mapError={mapState.errors[`${run.runId}:${r.index}`]} />)}
      {finished && run.summary && (
        <div data-summary style={{ marginTop: 14, borderTop: `1px solid ${col.border}`, paddingTop: 10 }}>
          <div style={{ color: col.text, fontSize: 14, whiteSpace: 'pre-wrap' }}>{run.summary.text.split('\n')[0]}</div>
          <div style={{ color: col.text3, fontSize: 12, marginTop: 6 }}>{run.summary.footer}</div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
            <button type="button" data-download-csv onClick={() => downloadText(safeFilename(`vayu-${results.map((r) => r.place).filter((v, i, a) => a.indexOf(v) === i).join('-')}`, 'csv'), 'text/csv;charset=utf-8', resultsToCsv(results))} style={dlStyle}>Download numbers (CSV)</button>
            <button type="button" data-download-geojson onClick={() => downloadText(safeFilename('vayu-boundaries', 'geojson'), 'application/geo+json', JSON.stringify(areasToGeoJSON(msg.areas), null, 1))} style={dlStyle}>Download boundaries (GeoJSON)</button>
          </div>
        </div>
      )}
    </div>
  );
}
const dlStyle = { background: 'transparent', color: col.text, border: `1px solid ${col.border}`, borderRadius: 5, padding: '7px 12px', fontFamily: mono, fontSize: 12.5, cursor: 'pointer' };

// ── the chat ─────────────────────────────────────────────────────────────────────────────────────
export default function AgentChat({ apiUrl, onClose }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [examples, setExamples] = useState(FALLBACK_EXAMPLES);
  const [mapView, setMapView] = useState(null);
  const [mapState, setMapState] = useState({ busy: null, errors: {} });
  const endRef = useRef(null);
  const base = `${apiUrl}/api/v1/agent`;

  useEffect(() => {
    let alive = true;
    fetch(`${base}/tools`).then((r) => (r.ok ? r.json() : null)).then((j) => { if (alive && j?.examples?.length) setExamples(j.examples); }).catch(() => {});
    return () => { alive = false; };
  }, [base]);

  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }); }, [messages]);

  const add = (m) => setMessages((ms) => [...ms, { id: mid(), ...m }]);
  const patch = (id, f) => setMessages((ms) => ms.map((m) => (m.id === id ? { ...m, ...(typeof f === 'function' ? f(m) : f) } : m)));

  async function runPlan(planMsg) {
    const id = planMsg.id;
    const preview = planMsg.preview;
    patch(id, { awaiting: false });
    add({ role: 'agent', type: 'run', run: newRun(preview), areas: preview.areas, planId: preview.plan_id });
    setBusy(true);
    try {
      const res = await postJson(`${base}/run`, { plan_id: preview.plan_id });
      if (!res.ok) throw new Error(await httpMessage(res));
      await readEventStream(res, (ev) => patchLastRun((m) => ({ run: applyEvent(m.run, ev) })));
    } catch (e) {
      patchLastRun((m) => (m.run.status === 'done' || m.run.status === 'cancelled' ? {} : { run: { ...m.run, status: 'refused', message: e.message || 'The connection was lost. Nothing was assumed; ask again.' } }));
    } finally {
      setBusy(false);
    }
  }
  // the run block is always the newest message while a run is going
  function patchLastRun(f) {
    setMessages((ms) => {
      const i = ms.map((m) => m.type).lastIndexOf('run');
      if (i < 0) return ms;
      const out = ms.slice();
      out[i] = { ...ms[i], ...f(ms[i]) };
      return out;
    });
  }

  async function ask(text, choices = {}) {
    const t = text.trim();
    if (!t || busy) return;
    if (!Object.keys(choices).length) add({ role: 'user', text: t });
    setInput('');
    setBusy(true);
    try {
      const res = await postJson(`${base}/plan`, { text: t, choices });
      if (!res.ok) { add({ role: 'agent', type: 'text', text: await httpMessage(res) }); return; }
      const data = await res.json();
      if (!data.ok) {
        add({ role: 'agent', type: 'text', text: data.message || 'I could not plan that.', examples: data.examples || [] });
        return;
      }
      const msg = { id: mid(), role: 'agent', type: 'plan', preview: data, awaiting: data.needs_confirmation, text: t };
      setMessages((ms) => [...ms, msg]);
      if (!data.needs_confirmation) { setBusy(false); await runPlan(msg); }
    } catch {
      add({ role: 'agent', type: 'text', text: 'I could not reach the server. Check your connection and try again.' });
    } finally {
      setBusy(false);
    }
  }

  async function stop(runMsg) {
    if (!runMsg.run.runId) return;
    try { await postJson(`${base}/cancel`, { run_id: runMsg.run.runId }); } catch { /* the run simply continues */ }
  }

  async function openMap(runMsg, r) {
    const key = `${runMsg.run.runId}:${r.index}`;
    setMapState((s) => ({ busy: key, errors: { ...s.errors, [key]: null } }));
    try {
      const res = await postJson(`${base}/layer`, { run_id: runMsg.run.runId, index: r.index });
      if (!res.ok) throw new Error(await httpMessage(res));
      setMapView({ layer: await res.json(), place: r.place });
    } catch (e) {
      setMapState((s) => ({ ...s, errors: { ...s.errors, [key]: e.message || 'The map could not be built.' } }));
    } finally {
      setMapState((s) => ({ ...s, busy: null }));
    }
  }

  const onKey = (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input); } };
  const empty = messages.length === 0;

  return (
    <div data-agent-chat role="dialog" aria-label="Vayu agent" style={{ position: 'fixed', inset: 0, zIndex: 3000, background: col.bg, display: 'flex', flexDirection: 'column', fontFamily: mono, color: col.text }}>
      <header style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 14px', borderBottom: `1px solid ${col.border}`, flexShrink: 0 }}>
        <button type="button" onClick={onClose} aria-label="Back to terminal" data-agent-back style={{ background: 'transparent', color: col.text2, border: `1px solid ${col.border}`, borderRadius: 5, padding: '7px 12px', fontFamily: mono, fontSize: 13, cursor: 'pointer' }}>{'<- Terminal'}</button>
        <img src="/logo.png" alt="" width="28" height="28" style={{ filter: 'drop-shadow(0 0 3px rgba(201,147,58,0.35))' }} />
        <div style={{ lineHeight: 1.15 }}><div data-agent-brand style={{ fontSize: 16, letterSpacing: 3, color: col.gold, fontWeight: 700 }}>VAYU</div><div style={{ fontSize: 10.5, color: col.text3, letterSpacing: 1 }}>AGENT</div></div>
      </header>
      <div style={{ flex: 1, overflowY: 'auto', padding: '8px 14px' }}>
        <div style={{ maxWidth: 780, margin: '0 auto' }}>
          {empty && (
            <div data-agent-empty style={{ textAlign: 'center', padding: '8vh 0 20px' }}>
              <img src="/logo.png" alt="" width="64" height="64" style={{ filter: 'drop-shadow(0 0 8px rgba(201,147,58,0.4))' }} />
              <div style={{ fontSize: 20, marginTop: 14 }}>What would you like to know?</div>
              <div style={{ color: col.text3, fontSize: 13, margin: '8px auto 18px', maxWidth: 520 }}>Name a place and what to measure. I choose the tools, run them one after another, and show the results here. No area to draw.</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, alignItems: 'center' }}>{examples.map((ex) => <Chip key={ex} onClick={() => ask(ex)}>{ex}</Chip>)}</div>
            </div>
          )}
          {messages.map((m) => {
            if (m.role === 'user') return <Bubble key={m.id} role="user">{m.text}</Bubble>;
            if (m.type === 'text') return (
              <Bubble key={m.id} role="agent">{m.text}
                {m.examples?.length > 0 && <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 8, alignItems: 'flex-start' }}>{m.examples.map((ex) => <Chip key={ex} onClick={() => ask(ex)}>{ex}</Chip>)}</div>}
              </Bubble>
            );
            if (m.type === 'plan') return <div key={m.id} style={{ margin: '10px 0' }}><PlanCard msg={m} onRun={runPlan} onDismiss={(pm) => patch(pm.id, { awaiting: false, dismissed: true })} onChoose={(place, ref) => { patch(m.id, { awaiting: false, dismissed: true }); ask(m.text, { [place]: ref }); }} />{m.dismissed && <div style={{ color: col.text3, fontSize: 12, marginTop: 4 }}>Not run.</div>}</div>;
            return <div key={m.id} style={{ margin: '10px 0' }}><RunBlock msg={m} onStop={stop} onMap={openMap} mapState={mapState} /></div>;
          })}
          {busy && messages.length > 0 && messages[messages.length - 1].type !== 'run' && <div data-thinking style={{ color: col.text3, fontSize: 13, margin: '8px 0' }}>Working out a plan...</div>}
          <div ref={endRef} />
        </div>
      </div>
      <div style={{ borderTop: `1px solid ${col.border}`, padding: '10px 14px calc(10px + env(safe-area-inset-bottom, 0px))', flexShrink: 0 }}>
        <div style={{ maxWidth: 780, margin: '0 auto', display: 'flex', gap: 8, alignItems: 'flex-end' }}>
          <textarea value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} rows={1} maxLength={600} aria-label="Ask Vayu" placeholder="Ask about a place, e.g. deforestation in Chennai since 2018"
            style={{ flex: 1, resize: 'none', background: col.surface, color: col.text, border: `1px solid ${col.border}`, borderRadius: 8, padding: '11px 13px', fontFamily: mono, fontSize: 14, outline: 'none', maxHeight: 140 }} />
          <button type="button" data-send onClick={() => ask(input)} disabled={busy || !input.trim()} aria-label="Send" style={{ background: busy || !input.trim() ? col.border : col.gold, color: '#111', border: 'none', borderRadius: 8, padding: '11px 16px', fontFamily: mono, fontSize: 14, fontWeight: 700, cursor: busy || !input.trim() ? 'default' : 'pointer' }}>Send</button>
        </div>
        <div style={{ maxWidth: 780, margin: '6px auto 0', color: col.text3, fontSize: 11 }}>Results are satellite-derived estimates, not field-checked. Boundaries (c) OpenStreetMap contributors.</div>
      </div>
      {mapView && <AgentMapView layer={mapView.layer} place={mapView.place} onBack={() => setMapView(null)} />}
    </div>
  );
}

/** The circular Vayu-logo button that opens the agent (top centre, above the place-search box). */
export function AgentLauncher({ onOpen, isMobile }) {
  return (
    <button type="button" onClick={onOpen} aria-label="Open the Vayu agent" title="Ask Vayu" data-agent-launch
      style={{ position: 'absolute', top: isMobile ? 6 : 8, left: '50%', transform: 'translateX(-50%)', zIndex: 1001, width: 42, height: 42, borderRadius: '50%', padding: 0, cursor: 'pointer',
        background: 'rgba(18,21,26,0.96)', border: '1px solid rgba(201,147,58,0.7)', boxShadow: '0 2px 12px rgba(0,0,0,0.5), 0 0 10px rgba(201,147,58,0.25)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <img src="/logo.png" alt="" width="26" height="26" style={{ pointerEvents: 'none' }} />
    </button>
  );
}
