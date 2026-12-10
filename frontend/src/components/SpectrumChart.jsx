/**
 * SpectrumChart.jsx - reflectance against wavelength for the 12 Sentinel-2 bands, one line per pinned point (or the area mean).
 * A band with no value (masked by cloud, or outside the image) is a GAP in the line, never a point at zero. The 20 m and 60 m bands are drawn on the same
 * axis as the 10 m ones; atmospheric bands B1 and B9 are marked by name only. Wavelengths are Sentinel-2A centres (the catalogue's note says S2B differs slightly).
 */
import React from 'react';
import { niceMax, spectrumRuns } from '../lib/imageLab';

const W = 320, H = 150, L = 34, R = 8, T = 8, B = 22;

export default function SpectrumChart({ series, bands }) {
  const wl = (bands || []).map((b) => b.wavelength_nm);
  if (!wl.length) return null;
  const x0 = Math.min(...wl) - 60, x1 = Math.max(...wl) + 60;
  const vals = (series || []).flatMap((s) => s.rows.map((r) => r.reflectance).filter((v) => typeof v === 'number'));
  const ymax = niceMax(vals.length ? Math.max(...vals) : 0.1);
  const X = (w) => L + ((w - x0) / (x1 - x0)) * (W - L - R);
  const Y = (v) => T + (1 - v / ymax) * (H - T - B);
  const ticks = [0, ymax / 2, ymax];
  return (
    <svg data-spectrum viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Spectral signature: reflectance against wavelength" style={{ display: 'block', background: 'rgba(255,255,255,0.03)', borderRadius: 3 }}>
      {ticks.map((t) => (
        <g key={t}><line x1={L} x2={W - R} y1={Y(t)} y2={Y(t)} stroke="rgba(255,255,255,0.12)" />
          <text x={L - 4} y={Y(t) + 3} fontSize={9} fill="#9aa6b2" fontFamily="monospace" textAnchor="end">{t.toFixed(2)}</text></g>
      ))}
      {bands.map((b) => (
        <g key={b.id}><line x1={X(b.wavelength_nm)} x2={X(b.wavelength_nm)} y1={H - B} y2={H - B + 3} stroke="#9aa6b2" />
          <text x={X(b.wavelength_nm)} y={H - 4} fontSize={7.5} fill="#9aa6b2" fontFamily="monospace" textAnchor="middle"
            transform={b.id.length > 2 ? `rotate(-35 ${X(b.wavelength_nm)} ${H - 4})` : undefined}>{b.id}</text></g>
      ))}
      <text x={5} y={T + 4} fontSize={8} fill="#9aa6b2" fontFamily="monospace" transform={`rotate(-90 8 ${H / 2})`} textAnchor="middle">reflectance</text>
      {(series || []).map((s) => (
        <g key={s.id} data-spectrum-series={s.id}>
          {spectrumRuns(s.rows).map((run, i) => (
            <g key={i}>
              {run.length > 1 && <polyline fill="none" stroke={s.color} strokeWidth={1.6} points={run.map((r) => `${X(r.wavelength_nm)},${Y(r.reflectance)}`).join(' ')} />}
              {run.map((r) => (
                <circle key={r.band} data-spectrum-point={`${s.id}:${r.band}`} cx={X(r.wavelength_nm)} cy={Y(r.reflectance)} r={2.6} fill={s.color}>
                  <title>{s.label} {r.band} ({r.wavelength_nm} nm): {r.reflectance.toFixed(4)}</title></circle>
              ))}
            </g>
          ))}
        </g>
      ))}
    </svg>
  );
}
