/**
 * AgentChat.jsx - the Vayu agent: a full-screen, Claude-style chat. The person asks in plain words; the agent shows what it understood (places, boundaries, period, time estimate),
 * runs the analyses one after another on the server, streams each result into the chat, and offers downloads and a map-only view. Nothing is chosen by hand and no area is drawn.
 * Honesty: every number comes from the server's tool results; each result carries what it can NOT tell you; unknown stays unknown. See docs/AGENT.md.
 */
import React, { useEffect, useRef, useState } from 'react';
import AgentMapView from './AgentMapView';
import { newRun, applyEvent, readEventStream, orderedResults, resultsToCsv, areasToGeoJSON, downloadText, safeFilename, STATUS_WORDS, periodText } from '../lib/agent';
import { AgentStyles, Icon, iconFor, StepDot, Hero } from './AgentUi';

const FALLBACK_EXAMPLES = ['deforestation in Chennai since 2018', 'night lights in Jaipur between 2024 and 2025', 'built-up change in Madurai from 2019 to 2024', 'how much snow is there in Manali'];
const STATE_WORDS = { waiting: 'waiting', running: 'running now', done: 'done', error: 'failed', cancelled: 'stopped' };
// the colour a result is marked with: green when it applies, red when it failed or could not run, gold for "does not apply / not enough data"
const toneOf = (status) => (status === 'ok' ? 'ok' : status === 'error' || status === 'not_runnable' ? 'bad' : 'warn');

let nextId = 1;
const mid = () => `m${nextId++}`;

async function postJson(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  return res;
}
const detailOf = async (res) => { try { const j = await res.json(); return typeof j?.detail === 'string' ? j.detail : null; } catch { return null; } };
const httpMessage = async (res) => (res.status === 429 ? 'Too many requests just now. Wait a minute and try again.' : (await detailOf(res)) || `The server returned an error (HTTP ${res.status}).`);

// ── small pieces ───────────────────────────────────────────────────────────────────────────────
function Suggest({ children, onClick, title, small }) {
  return (
    <button type="button" className={`vg-suggest${small ? ' small' : ''}`} onClick={onClick} title={title}>
      <span className="vg-ico"><Icon name={iconFor(children)} size={small ? 15 : 18} /></span>
      <span>{children}</span>
    </button>
  );
}

function UserBubble({ children }) {
  return <div className="vg-user vg-msg"><div data-bubble="user">{children}</div></div>;
}

function AgentBubble({ children }) {
  return (
    <div className="vg-agent vg-msg">
      <div className="vg-av"><img src="/logo.png" alt="" width="15" height="15" /></div>
      <div data-bubble="agent">{children}</div>
    </div>
  );
}

// the time sentence; when one of the server's own reasons already gives the time, only the caveat is added (so the time is not said twice)
function timeLine(p) {
  const n = p.estimate?.seconds_estimate;
  if (n == null) return 'How long this will take is not known.';
  if ((p.confirmation_reasons || []).some((r) => String(r).includes(`about ${n} seconds`))) return 'That time is a guess, not a measurement.';
  return `This may take about ${n} seconds (a guess, not a measurement).`;
}

function PlanCard({ msg, onRun, onDismiss, onChoose }) {
  const p = msg.preview;
  const steps = p.plan?.steps || [];
  return (
    <div data-plan-card className="vg-plan vg-msg">
      <div className="vg-h vg-serif">What I understood</div>
      <div className="vg-tl">
        {steps.map((s, i) => (
          <div key={i} data-plan-step className="vg-tl-step">
            <div className="vg-lbl"><span>{s.label}</span><span className="vg-where">{s.place}</span></div>
            {periodText(s.start, s.end) && <div className="vg-meta">{periodText(s.start, s.end)}</div>}
            {(s.notes || []).map((n, j) => <div key={j} className="vg-meta">{n}</div>)}
          </div>
        ))}
      </div>
      {Object.entries(p.areas || {}).map(([place, a]) => (
        <div key={place} data-plan-area className="vg-area">
          <Icon name="pin" size={17} />
          <div>
            <div><b>{a.name}</b>: {a.source === 'osm_boundary' ? 'OpenStreetMap boundary' : 'a 2 km circle around the point (no boundary exists in OpenStreetMap)'} - {a.display_name} - about {Math.round(a.area_km2).toLocaleString()} km2</div>
            {(a.notes || []).map((n, j) => <div key={j} className="vg-fine" style={{ marginTop: 4 }}>{n}</div>)}
            {a.ambiguous && a.alternatives.length > 0 && (
              <div style={{ marginTop: 10 }}>
                <div className="vg-warn" style={{ fontSize: 13 }}>More than one place has this name. I chose the first. Use another?</div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 7, marginTop: 8, alignItems: 'flex-start' }}>
                  {a.alternatives.map((alt) => <Suggest small key={alt.osm_ref} onClick={() => onChoose(place, alt.osm_ref)} title={alt.display_name}>{alt.display_name}</Suggest>)}
                </div>
              </div>
            )}
          </div>
        </div>
      ))}
      {Object.entries(p.area_errors || {}).map(([place, why]) => <div key={place} data-plan-error className="vg-warn" style={{ fontSize: 13.5, marginTop: 12 }}>{place}: {why}</div>)}
      {(p.confirmation_reasons || []).length > 0 && <ul data-plan-reasons className="vg-reasons">{p.confirmation_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>}
      <div className="vg-fine">{timeLine(p)} {p.attribution}</div>
      {msg.awaiting && (
        <div className="vg-btnrow">
          <button type="button" data-run className="vg-btn pill" onClick={() => onRun(msg)}><Icon name="play" size={15} stroke={0} style={{ fill: 'currentColor' }} />Run</button>
          <button type="button" data-dismiss className="vg-btn ghost" onClick={() => onDismiss(msg)}>Cancel</button>
        </div>
      )}
    </div>
  );
}

function ResultCard({ r, runId, onMap, mapError, mapBusy }) {
  const [open, setOpen] = useState(false);
  const tone = toneOf(r.status);
  return (
    <div data-result={r.status} data-tone={tone} className="vg-sheet vg-msg">
      <div className="vg-sheet-top">
        <div className="vg-tool vg-serif">{r.label}<span className="vg-where" style={{ fontSize: 18 }}>{r.place}</span></div>
        <span className="vg-pill">{STATUS_WORDS[r.status] || r.status}{r.from_cache ? ' (saved result)' : ''}</span>
      </div>
      <div className="vg-place">{periodText(r.start, r.end)} - {r.area?.source === 'osm_boundary' ? 'boundary' : 'circle'}: {r.area?.display_name}, about {Math.round(r.area?.area_km2 || 0).toLocaleString()} km2</div>
      <div data-headline className="vg-headline vg-serif">{r.headline}</div>
      {r.note && <div className="vg-note">{r.note}</div>}
      {r.numbers?.length > 0 && (
        <div className="vg-stats">
          {r.numbers.map((n, i) => (
            <div key={i} className="vg-stat">
              <div className="vg-stat-l">{n.label}</div>
              <div data-number className="vg-stat-v vg-serif">{n.value.toLocaleString()} <small>{n.unit}</small></div>
            </div>
          ))}
        </div>
      )}
      <div className="vg-actions">
        {r.layer?.available && <button type="button" data-open-map className="vg-btn pill" onClick={() => onMap(r)} disabled={mapBusy}><Icon name="map" size={16} />{mapBusy ? 'Building map...' : 'Open map'}</button>}
        {(r.caveats?.length > 0 || r.cannot_claim?.length > 0) && <button type="button" data-toggle-notes className="vg-link" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide' : 'What this does not tell you'}<Icon name="down" size={15} /></button>}
        {mapError && <span role="alert" className="vg-warn" style={{ fontSize: 13 }}>{mapError}</span>}
      </div>
      {open && (
        <div data-notes className="vg-notes">
          {r.measures && <div style={{ marginBottom: 6 }}>Measures: {r.measures}</div>}
          {r.cannot_claim?.length > 0 && <div style={{ marginBottom: 6 }}>Cannot tell you: {r.cannot_claim.join('; ')}.</div>}
          <ul>{(r.caveats || []).map((c, i) => <li key={i}>{c}</li>)}</ul>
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
      {run.status === 'refused' && <div role="alert" className="vg-warn vg-msg" style={{ fontSize: 14.5, margin: '8px 0' }}>{run.message}</div>}
      <div data-run-card className="vg-runcard vg-msg">
        <div className="vg-h vg-serif">What I executed</div>
        <div className="vg-steps">
          {run.steps.map((s, i) => (
            <div key={i} data-step-state={s.state} className="vg-step">
              <span className="vg-dot"><StepDot state={s.state} n={i + 1} /></span>
              <span>
                <span className="vg-sl">{s.label}</span><span className="vg-sr"> - </span>
                <span className="vg-st" style={{ display: 'block' }}>{s.place}: {STATE_WORDS[s.state]}{s.state === 'running' && s.queueDepth > 1 ? ` (${s.queueDepth - 1} ahead in the queue)` : ''}</span>
              </span>
            </div>
          ))}
        </div>
        {(run.status === 'running' || run.status === 'starting') && <div className="vg-btnrow" style={{ marginTop: 10 }}><button type="button" data-stop className="vg-btn pill" onClick={() => onStop(msg)}>Stop after this step</button></div>}
      </div>
      {results.map((r) => <ResultCard key={r.index} r={r} runId={run.runId} onMap={(res) => onMap(msg, res)} mapBusy={mapState.busy === `${run.runId}:${r.index}`} mapError={mapState.errors[`${run.runId}:${r.index}`]} />)}
      {finished && run.summary && (
        <div data-summary className="vg-summary vg-msg">
          <div className="vg-sum vg-serif">{run.summary.text.split('\n')[0]}</div>
          <div className="vg-fine">{run.summary.footer}</div>
          <div className="vg-btnrow" style={{ marginTop: 14 }}>
            <button type="button" data-download-csv className="vg-btn pill" onClick={() => downloadText(safeFilename(`vayu-${results.map((r) => r.place).filter((v, i, a) => a.indexOf(v) === i).join('-')}`, 'csv'), 'text/csv;charset=utf-8', resultsToCsv(results))}><Icon name="download" size={16} />Download numbers (CSV)</button>
            <button type="button" data-download-geojson className="vg-btn pill" onClick={() => downloadText(safeFilename('vayu-boundaries', 'geojson'), 'application/geo+json', JSON.stringify(areasToGeoJSON(msg.areas), null, 1))}><Icon name="download" size={16} />Download boundaries (GeoJSON)</button>
          </div>
        </div>
      )}
    </div>
  );
}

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

  useEffect(() => { if (messages.length) endRef.current?.scrollIntoView?.({ block: 'end', behavior: 'smooth' }); }, [messages]);   // not on the opening screen: it must stay at its top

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
  const cannotSend = busy || !input.trim();

  return (
    <div data-agent-chat role="dialog" aria-label="Vayu agent" className="vg vg-root">
      <AgentStyles />
      <div className="vg-bg" aria-hidden="true"><div className="vg-world" data-agent-world data-empty={empty ? 'true' : 'false'} /><div className="vg-grain" /></div>
      <header className="vg-head">
        <button type="button" onClick={onClose} aria-label="Back to terminal" data-agent-back className="vg-back"><Icon name="left" size={16} />Terminal</button>
        <div className="vg-logo-tile" data-agent-logo><img src="/logo.png" alt="" width="26" height="26" /></div>
        <span className="vg-head-gap" aria-hidden="true" />
      </header>
      <div className="vg-scroll">
        <div className="vg-col">
          {empty && (
            <div data-agent-empty className="vg-hero">
              <div className="vg-name vg-serif"><span data-agent-brand>VAYU</span> <em>Agent</em></div>
              <h1 className="vg-title vg-serif">What would you like to know?</h1>
              <p className="vg-lede">Name a place and what to measure. I choose the tools, run them one after another, and show the results here. No area to draw.</p>
              <Hero />
              <div className="vg-suggest-grid">{examples.map((ex) => <Suggest key={ex} onClick={() => ask(ex)}>{ex}</Suggest>)}</div>
            </div>
          )}
          {messages.map((m) => {
            if (m.role === 'user') return <UserBubble key={m.id}>{m.text}</UserBubble>;
            if (m.type === 'text') return (
              <AgentBubble key={m.id}>{m.text}
                {m.examples?.length > 0 && <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 12, alignItems: 'flex-start' }}>{m.examples.map((ex) => <Suggest small key={ex} onClick={() => ask(ex)}>{ex}</Suggest>)}</div>}
              </AgentBubble>
            );
            if (m.type === 'plan') return <div key={m.id} style={{ margin: '14px 0' }}><PlanCard msg={m} onRun={runPlan} onDismiss={(pm) => patch(pm.id, { awaiting: false, dismissed: true })} onChoose={(place, ref) => { patch(m.id, { awaiting: false, dismissed: true }); ask(m.text, { [place]: ref }); }} />{m.dismissed && <div className="vg-fine" style={{ marginTop: 6 }}>Not run.</div>}</div>;
            return <div key={m.id} style={{ margin: '14px 0' }}><RunBlock msg={m} onStop={stop} onMap={openMap} mapState={mapState} /></div>;
          })}
          {busy && messages.length > 0 && messages[messages.length - 1].type !== 'run' && <div data-thinking className="vg-thinking"><span className="vg-dots"><i /><i /><i /></span>Working out a plan...</div>}
          <div ref={endRef} />
        </div>
      </div>
      <div className="vg-dock">
        <div className="vg-composer">
          <textarea value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} rows={1} maxLength={600} aria-label="Ask Vayu" placeholder="Ask about any place..." />
          <button type="button" data-send className="vg-send" onClick={() => ask(input)} disabled={cannotSend} aria-label="Send"><Icon name="send" size={21} stroke={2} /></button>
        </div>
        <div className="vg-legal">Results are satellite-derived estimates, not field-checked. Boundaries (c) OpenStreetMap contributors.</div>
      </div>
      {mapView && <AgentMapView layer={mapView.layer} place={mapView.place} onBack={() => setMapView(null)} />}
    </div>
  );
}

/** The circular Vayu-logo button that opens the agent (top centre, above the place-search box). */
export function AgentLauncher({ onOpen, isMobile }) {
  return (
    <>
      <AgentStyles />
      <button type="button" onClick={onOpen} aria-label="Open the Vayu agent" title="Ask Vayu" data-agent-launch className="vg vg-launch"
        style={{ position: 'absolute', top: isMobile ? 6 : 8, left: '50%', transform: 'translateX(-50%)', zIndex: 1001, width: 42, height: 42, borderRadius: '50%', padding: 0, cursor: 'pointer',
          background: 'radial-gradient(circle at 35% 30%, rgba(40,32,18,0.98), rgba(10,13,22,0.98))', border: '1px solid rgba(226,181,106,0.65)', boxShadow: '0 4px 18px rgba(0,0,0,0.55), 0 0 16px rgba(226,181,106,0.28)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <img src="/logo.png" alt="" width="26" height="26" style={{ pointerEvents: 'none', filter: 'drop-shadow(0 0 5px rgba(226,181,106,0.55))' }} />
      </button>
    </>
  );
}
