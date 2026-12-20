/**
 * AgentMapView.jsx - "only a map": full-screen map of ONE agent result (the place outline plus the result layer), with no tier panels. Back returns to the chat.
 * The tile URL is fetched fresh when the person opens the map (Earth Engine tile URLs expire), and is never stored in the chat history.
 */
import React, { useEffect, useRef, useState } from 'react';
import { ESRI_HIGH_RES_URL, ESRI_ATTRIBUTION, attachEsriZoomGuard } from '../lib/esriZoomGuard';
import { geometryBounds, periodText } from '../lib/agent';
import { Icon } from './AgentUi';

export default function AgentMapView({ layer, place, onBack }) {
  const divRef = useRef(null);
  const tileRef = useRef(null);
  const [opacity, setOpacity] = useState(0.85);
  const [problem, setProblem] = useState(null);
  const [legendOpen, setLegendOpen] = useState(true);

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

  const items = layer.legend?.items || [];
  return (
    <div data-agent-map role="dialog" aria-label={`Map: ${layer.title} in ${place}`} className="vg-map" style={{ position: 'fixed', inset: 0, zIndex: 3200, background: '#0b0b0d' }}>
      <div ref={divRef} data-agent-map-canvas style={{ position: 'absolute', inset: 0 }} />
      <button type="button" onClick={onBack} aria-label="Back to chat" className="vg-mapbtn" style={{ top: 12, left: 12 }}><Icon name="left" size={16} />Back to chat</button>
      <div className="vg-maptitle">
        <div data-agent-map-title className="vg-t vg-serif">{layer.title} - {place}</div>
        <div className="vg-p">{periodText(layer.start, layer.end)}</div>
      </div>
      {legendOpen ? (
        <div data-agent-map-legend className="vg-legend">
          <div className="vg-legend-top"><span>Legend</span><button type="button" data-legend-close className="vg-legend-x" aria-label="Hide legend" onClick={() => setLegendOpen(false)}><Icon name="x" size={14} stroke={2} /></button></div>
          {items.map((it, i) => (
            <div key={i} className="vg-legend-row"><span className="vg-legend-sw" style={{ background: it.color }} /><span>{it.label}</span></div>
          ))}
          <div className="vg-legend-op">
            <label htmlFor="agent-map-opacity">Opacity</label>
            <input id="agent-map-opacity" type="range" min="0.1" max="1" step="0.05" value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} aria-label="Layer opacity" />
          </div>
          <div className="vg-legend-note">White outline: the boundary analysed. Satellite-derived; not field-checked.</div>
        </div>
      ) : (
        <button type="button" data-legend-open className="vg-mapbtn" style={{ left: 12, bottom: 28 }} onClick={() => setLegendOpen(true)}>Legend</button>
      )}
      {problem && <div role="alert" className="vg-legend" style={{ top: '45%', left: '50%', bottom: 'auto', transform: 'translateX(-50%)' }}>{problem}</div>}
    </div>
  );
}
