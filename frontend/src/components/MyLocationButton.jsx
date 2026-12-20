import { useEffect, useRef, useState } from 'react';
import {
  readFix, isBetterFix, viewBounds, isWeak, coordLabel, accuracyLabel, fixMessage, geoErrorMessage,
  UNSUPPORTED_MESSAGE, INSECURE_MESSAGE, GOOD_ACCURACY_M, REFINE_MS, MAX_FIT_ZOOM,
} from '../lib/myLocation.js';

// GPS button beside the place search. One tap: ask the device for its position, mark it on the map (a dot plus a
// circle for the reported accuracy) and zoom to it. It listens for a few seconds so a rough first fix can improve.
// It only marks the spot: it does NOT create an analysis area (a GPS point is not a field boundary), so nothing
// is sent to the backend and the drawn area is left alone.
//
// `leaflet`, `geo`, `secure` and `refineMs` can be injected for tests; in the app they default to the real ones.
const TONES = {
  busy: { c: '#8fb4e8', bg: 'rgba(42,106,189,0.12)', bd: 'rgba(42,106,189,0.45)' },
  ok: { c: '#6fbf8a', bg: 'rgba(74,124,89,0.14)', bd: 'rgba(74,124,89,0.5)' },
  warn: { c: '#c9933a', bg: 'rgba(201,147,58,0.1)', bd: 'rgba(201,147,58,0.4)' },
  error: { c: '#d9776b', bg: 'rgba(200,80,65,0.1)', bd: 'rgba(200,80,65,0.45)' },
};
const MARK = '#1f9d8b';

export default function MyLocationButton({ mapRef, leaflet, geo, secure, refineMs = REFINE_MS }) {
  const [status, setStatus] = useState(null);   // { state: 'locating'|'refining'|'done'|'error', tone, message }
  const st = useRef({ watch: null, timer: null, fix: null, group: null, touched: false, el: null, onTouch: null });

  const stopListening = () => {
    const s = st.current, g = geo || (typeof navigator !== 'undefined' ? navigator.geolocation : null);
    if (s.watch != null && g) { try { g.clearWatch(s.watch); } catch (e) { /* ignore */ } }
    if (s.timer) clearTimeout(s.timer);
    if (s.el && s.onTouch) s.el.removeEventListener('pointerdown', s.onTouch);
    s.watch = null; s.timer = null; s.el = null; s.onTouch = null;
  };
  const clearMark = () => { const s = st.current; if (s.group) { try { s.group.clearLayers(); s.group.remove(); } catch (e) { /* ignore */ } s.group = null; } s.fix = null; };
  useEffect(() => () => { stopListening(); clearMark(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const draw = (L, map, fix) => {
    const s = st.current;
    if (!s.group) s.group = L.layerGroup().addTo(map);
    s.group.clearLayers();
    if (fix.accuracy != null) s.group.addLayer(L.circle([fix.lat, fix.lon], { radius: fix.accuracy, color: MARK, weight: 1, fillColor: MARK, fillOpacity: 0.12, interactive: false }));
    const dot = L.circleMarker([fix.lat, fix.lon], { radius: 7, color: '#ffffff', weight: 2, fillColor: MARK, fillOpacity: 1 });
    const pop = document.createElement('div');
    pop.setAttribute('data-gps-popup', '');
    pop.style.cssText = 'font:12px/1.5 "JetBrains Mono",monospace;max-width:230px';
    const line = (t, b) => { const d = document.createElement('div'); if (b) d.style.fontWeight = '700'; d.textContent = t; pop.appendChild(d); };
    line('Your location', true); line(coordLabel(fix)); line(`Accuracy ${accuracyLabel(fix.accuracy)}${fix.accuracy == null ? '' : ' (95% confidence)'}`);
    line('A GPS fix is a point, not your plot\'s boundary. Draw the plot with the polygon or rectangle tool (top right).');
    const rm = document.createElement('button');
    rm.type = 'button'; rm.textContent = 'Remove marker'; rm.setAttribute('data-gps-remove', '');
    rm.style.cssText = 'margin-top:6px;padding:3px 8px;font:inherit;cursor:pointer';
    rm.onclick = () => { stopListening(); clearMark(); setStatus(null); };
    pop.appendChild(rm);
    dot.bindPopup(pop);
    s.group.addLayer(dot);
  };

  const onFix = (position, L, map) => {
    const s = st.current, fix = readFix(position);
    if (!fix || !isBetterFix(s.fix, fix)) return;
    s.fix = fix;
    draw(L, map, fix);
    if (!s.touched) { try { map.fitBounds(viewBounds(fix), { padding: [30, 30], maxZoom: MAX_FIT_ZOOM }); } catch (e) { /* ignore */ } }
    const done = fix.accuracy != null && fix.accuracy <= GOOD_ACCURACY_M;
    if (done) stopListening();
    setStatus({ state: done ? 'done' : 'refining', tone: isWeak(fix) ? 'warn' : 'ok', message: fixMessage(fix, !done), weak: isWeak(fix) });
  };

  const locate = () => {
    const L = leaflet || (typeof window !== 'undefined' ? window.L : null), map = mapRef && mapRef.current;
    const g = geo || (typeof navigator !== 'undefined' ? navigator.geolocation : null);
    const isSecure = secure != null ? secure : (typeof window === 'undefined' || typeof window.isSecureContext !== 'boolean' || window.isSecureContext);
    if (!L || !map) return;
    if (!g) { setStatus({ state: 'error', tone: 'error', message: UNSUPPORTED_MESSAGE }); return; }
    if (!isSecure) { setStatus({ state: 'error', tone: 'error', message: INSECURE_MESSAGE }); return; }
    const s = st.current;
    stopListening(); clearMark();
    s.touched = false;
    s.el = map.getContainer ? map.getContainer() : null;
    s.onTouch = () => { s.touched = true; };            // once the person pans or zooms, stop moving their map
    if (s.el) s.el.addEventListener('pointerdown', s.onTouch);
    setStatus({ state: 'locating', tone: 'busy', message: 'Finding your location…' });
    s.watch = g.watchPosition(
      (p) => onFix(p, L, map),
      (err) => {
        if (s.fix) { stopListening(); setStatus({ state: 'done', tone: isWeak(s.fix) ? 'warn' : 'ok', message: fixMessage(s.fix, false), weak: isWeak(s.fix) }); return; }   // keep the fix we have
        stopListening();
        setStatus({ state: 'error', tone: 'error', message: geoErrorMessage(err && err.code) });
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 },
    );
    s.timer = setTimeout(() => {                         // stop listening after the refine window; keep what we have
      s.timer = null;
      if (!s.fix) return;                                // no fix yet: leave the watch to its own timeout / error
      stopListening();
      setStatus({ state: 'done', tone: isWeak(s.fix) ? 'warn' : 'ok', message: fixMessage(s.fix, false), weak: isWeak(s.fix) });
    }, refineMs);
  };

  const t = status ? TONES[status.tone] : null;
  const busy = status && (status.state === 'locating' || status.state === 'refining');
  return (
    <div style={{ position: 'relative', flex: '0 0 auto' }}>
      <button type="button" data-my-location data-busy={busy ? 'true' : 'false'} aria-label="Show my location" title="Show my location (GPS)" onClick={locate}
        style={{
          width: 38, height: 38, padding: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer',
          background: 'rgba(18,21,26,0.95)', border: `1px solid ${busy ? MARK : '#262b33'}`, borderRadius: 4, boxShadow: '0 2px 10px rgba(0,0,0,0.4)', color: busy ? MARK : '#e4e7eb',
        }}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="12" cy="12" r="3.2" /><circle cx="12" cy="12" r="7.5" /><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3" />
        </svg>
      </button>
      {status && (
        <div data-gps-status={status.state} data-tone={status.tone} role="status" style={{
          position: 'absolute', top: '100%', left: 0, marginTop: 6, width: 250, maxWidth: '78vw', padding: '7px 10px', fontSize: 11.5, lineHeight: 1.5,
          backgroundColor: 'rgba(18,21,26,0.96)', backgroundImage: `linear-gradient(${t.bg}, ${t.bg})`, border: `1px solid ${t.bd}`, borderRadius: 4, color: t.c, fontFamily: "'JetBrains Mono', monospace", textAlign: 'left',
        }}>{status.message}</div>
      )}
    </div>
  );
}
