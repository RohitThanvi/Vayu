/**
 * MapLegend.jsx - the colour bar drawn on the map for a Spectra raster overlay (for now: Ocean Productivity), so the colours can be read as numbers.
 * The legend comes from the backend alongside the tile layer ({ title, unit, min, max, palette, note }) and is built from the very numbers the tiles are drawn
 * with, so the two cannot disagree. The scale is linear between min and max; values outside are drawn in the end colours (the note says so).
 * It never intercepts the pointer, so the map underneath stays fully usable.
 */
import React from 'react';

/** Number of decimals follows the magnitude, so 0.2, 0.55, 0.9 and 28.2, 28.8, 29.4 and 120 all read sensibly. */
export function legendNumber(v) {
  const a = Math.abs(v);
  if (a === 0) return '0';
  if (a >= 100) return v.toFixed(0);
  if (a >= 10) return v.toFixed(1);
  if (a >= 1) return v.toFixed(2);
  if (a >= 0.1) return v.toFixed(3);
  return v.toFixed(4);
}

const usable = (l) => l && typeof l.min === 'number' && typeof l.max === 'number' && l.max > l.min && Array.isArray(l.palette) && l.palette.length >= 2;

export default function MapLegend({ legend, isMobile = false }) {
  if (!usable(legend)) return null;
  const mid = (legend.min + legend.max) / 2;
  const unit = legend.unit ? ` ${legend.unit}` : '';
  const tick = { fontFamily: "'Courier New',monospace", fontSize: 10.5, color: '#d8dee6' };
  return (
    <div
      data-map-legend role="group" aria-label={`${legend.title} map legend, ${legendNumber(legend.min)} to ${legendNumber(legend.max)}${unit}`}
      style={{
        position: 'absolute', left: 16, bottom: isMobile ? 72 : 16, zIndex: 1000, pointerEvents: 'none', width: isMobile ? 190 : 230,
        padding: '8px 10px 7px', background: 'rgba(13,17,23,0.9)', border: '1px solid #3a4250', borderRadius: 4,
      }}
    >
      <div style={{ ...tick, color: '#fff', fontSize: 11.5, marginBottom: 6 }}>
        <span data-legend-title>{legend.title}</span>{legend.unit && <span data-legend-unit style={{ color: '#9aa6b2' }}> ({legend.unit})</span>}
      </div>
      <div data-legend-bar style={{ height: 10, borderRadius: 2, border: '1px solid rgba(255,255,255,0.25)', background: `linear-gradient(to right, ${legend.palette.join(', ')})` }} />
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 3 }}>
        <span data-legend-tick="min" style={tick}>{legendNumber(legend.min)}</span>
        <span data-legend-tick="mid" style={tick}>{legendNumber(mid)}</span>
        <span data-legend-tick="max" style={tick}>{legendNumber(legend.max)}</span>
      </div>
      {legend.note && <div data-legend-note style={{ ...tick, fontSize: 9, color: '#8b96a3', marginTop: 5, lineHeight: 1.35 }}>{legend.note}</div>}
    </div>
  );
}
