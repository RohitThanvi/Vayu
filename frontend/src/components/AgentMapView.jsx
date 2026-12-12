/**
 * AgentMapView.jsx - "only a map": full-screen map of ONE agent result (the place outline plus the result layer), with no tier panels. Back returns to the chat.
 * The tile URL is fetched fresh when the person opens the map (Earth Engine tile URLs expire), and is never stored in the chat history.
 */
import React, { useEffect, useRef, useState } from 'react';
import { ESRI_HIGH_RES_URL, ESRI_ATTRIBUTION, attachEsriZoomGuard } from '../lib/esriZoomGuard';
import { geometryBounds, periodText } from '../lib/agent';

const mono = "'JetBrains Mono','Courier New',monospace";

export default function AgentMapView({ layer, place, onBack }) {
  const divRef = useRef(null);
  const tileRef = useRef(null);
  const [opacity, setOpacity] = useState(0.85);
  const [problem, setProblem] = useState(null);

  useEffect(() => {
    const L = window.L;
    if (!L || !divRef.current) { setProblem('The map library did not load. Check your connection and reopen the map.'); return undefined; }
    const map = L.map(divRef.current, { zoomControl: false, attributionControl: true });
    L.control.zoom({ position: 'bottomright' }).addTo(map);        // not top-left: that corner holds the Back button
    const base = L.tileLayer(ESRI_HIGH_RES_URL, { attribution: ESRI_ATTRIBUTION, maxZoom: 22, maxNativeZoom: 19 }).addTo(map);
    try { attachEsriZoomGuard(map, base); } catch { /* the guard is a nicety */ }
    tileRef.current = L.tileLayer(layer.tile_url, { opacity: 0.85, maxZoom: 22 }).addTo(map);
    L.geoJSON(layer.geometry, { style: { color: '#ffffff', weight: 2, fill: false } }).addTo(map);
    const b = geometryBounds(layer.geometry);
    if (b) map.fitBounds(b, { padding: [30, 30] }); else map.setView([20, 78], 5);
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => map.invalidateSize()) : null;
    if (ro) ro.observe(divRef.current);
    return () => { if (ro) ro.disconnect(); map.remove(); tileRef.current = null; };
  }, [layer]);

  useEffect(() => { if (tileRef.current && tileRef.current.setOpacity) tileRef.current.setOpacity(opacity); }, [opacity]);

  const chip = { background: 'rgba(13,17,23,0.92)', border: '1px solid #3a4250', borderRadius: 4, color: '#e4e7eb', fontFamily: mono, fontSize: 12.5 };
  return (
    <div data-agent-map role="dialog" aria-label={`Map: ${layer.title} in ${place}`} style={{ position: 'fixed', inset: 0, zIndex: 3200, background: '#0d1117' }}>
      <div ref={divRef} data-agent-map-canvas style={{ position: 'absolute', inset: 0 }} />
      <button type="button" onClick={onBack} aria-label="Back to chat" style={{ ...chip, position: 'absolute', top: 12, left: 12, zIndex: 1000, padding: '9px 13px', cursor: 'pointer' }}>{'<- Back to chat'}</button>
      <div style={{ ...chip, position: 'absolute', top: 12, left: '50%', transform: 'translateX(-50%)', zIndex: 1000, padding: '8px 14px', maxWidth: '56vw', textAlign: 'center' }}>
        <div data-agent-map-title style={{ color: '#fff' }}>{layer.title} - {place}</div>
        <div style={{ color: '#9aa6b2', fontSize: 11 }}>{periodText(layer.start, layer.end)}</div>
      </div>
      <div data-agent-map-legend style={{ ...chip, position: 'absolute', left: 12, bottom: 28, zIndex: 1000, padding: '9px 11px', maxWidth: 'min(320px, 80vw)' }}>
        {(layer.legend?.items || []).map((it, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
            <span style={{ width: 14, height: 14, background: it.color, border: '1px solid rgba(255,255,255,0.5)', flexShrink: 0 }} />
            <span style={{ fontSize: 11.5 }}>{it.label}</span>
          </div>
        ))}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
          <label htmlFor="agent-map-opacity" style={{ fontSize: 11, color: '#9aa6b2' }}>Layer</label>
          <input id="agent-map-opacity" type="range" min="0.1" max="1" step="0.05" value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} aria-label="Layer opacity" style={{ flex: 1 }} />
        </div>
        <div style={{ fontSize: 10, color: '#7d8794', marginTop: 5 }}>White outline: the boundary analysed. Satellite-derived; not field-checked.</div>
      </div>
      {problem && <div role="alert" style={{ ...chip, position: 'absolute', top: '45%', left: '50%', transform: 'translateX(-50%)', padding: 14, zIndex: 1000 }}>{problem}</div>}
    </div>
  );
}
