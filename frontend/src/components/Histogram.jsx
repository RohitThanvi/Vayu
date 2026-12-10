/**
 * Histogram.jsx - the value histogram behind a contrast stretch, with two draggable handles (display minimum and maximum) like ENVI / QGIS / SNAP.
 * Bars come from the backend's histogram (64 bins over the 1st-99th percentile range plus a margin); a small tick marks the 2nd and 98th percentile.
 * With no histogram (no data, no spread) the handles still work on a plain axis and a note says why there are no bars - nothing is drawn from guesses.
 * onChange(min, max, final): final=false while dragging, true on release / key press. Handles are role="slider" (arrow keys, Shift = 10x).
 */
import React, { useRef } from 'react';
import { legendNumber } from './MapLegend';
import { barHeights, histogramAxis, moveHandle, valueFromPointer, valueToFraction } from '../lib/imageLab';

const W = 300, H = 64, TOP = 8;

export default function Histogram({ channel, min, max, color = '#7eb8d4', onChange, log = false }) {
  const svg = useRef(null);
  const dragging = useRef(null);
  const hist = channel?.histogram || null;
  const [lo, hi] = histogramAxis(hist, min, max);
  const gap = (hi - lo) * 1e-4;
  const fx = (v) => valueToFraction(v, lo, hi) * W;
  const bars = hist ? barHeights(hist.counts, log) : [];
  const bw = hist ? ((hist.hi - hist.lo) / (hi - lo)) * W / hist.bins : 0;
  const x0 = hist ? fx(hist.lo) : 0;

  const startDrag = (which) => (e) => {
    dragging.current = which;
    try { e.currentTarget.setPointerCapture?.(e.pointerId); } catch { /* window listeners cover it */ }
    const move = (ev) => {
      const v = valueFromPointer(ev.clientX, svg.current?.getBoundingClientRect(), lo, hi);
      if (v === null || !dragging.current) return;
      const [a, b] = moveHandle(dragging.current, v, min, max, gap);
      onChange(a, b, false);
    };
    const up = (ev) => {
      const v = valueFromPointer(ev.clientX, svg.current?.getBoundingClientRect(), lo, hi);
      const which2 = dragging.current; dragging.current = null;
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      if (v !== null && which2) { const [a, b] = moveHandle(which2, v, min, max, gap); onChange(a, b, true); } else onChange(min, max, true);
    };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    e.preventDefault(); e.stopPropagation();
  };

  const onTrack = (e) => {                                  // click on the plot: move the nearer handle there
    const v = valueFromPointer(e.clientX, svg.current?.getBoundingClientRect(), lo, hi);
    if (v === null) return;
    const which = Math.abs(v - min) <= Math.abs(v - max) ? 'min' : 'max';
    const [a, b] = moveHandle(which, v, min, max, gap);
    onChange(a, b, true);
  };

  const key = (which) => (e) => {
    const step = (hi - lo) / 200 * (e.shiftKey ? 10 : 1);
    const dir = e.key === 'ArrowRight' || e.key === 'ArrowUp' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowDown' ? -1 : 0;
    if (!dir) return;
    e.preventDefault();
    const [a, b] = moveHandle(which, (which === 'min' ? min : max) + dir * step, min, max, gap);
    onChange(a, b, true);
  };

  const handle = (which, v) => {
    const x = fx(v);
    return (
      <g key={which} data-hist-handle={which} role="slider" tabIndex={0} aria-label={which === 'min' ? 'Display minimum' : 'Display maximum'}
        aria-valuenow={v} aria-valuemin={lo} aria-valuemax={hi} onPointerDown={startDrag(which)} onKeyDown={key(which)} style={{ cursor: 'ew-resize', outline: 'none' }}>
        <rect x={x - 7} y={0} width={14} height={H + TOP} fill="transparent" />
        <line x1={x} x2={x} y1={TOP} y2={H + TOP} stroke="#f5f7fa" strokeWidth={1.5} />
        <path d={`M${x - 5},0 L${x + 5},0 L${x},${TOP} Z`} fill="#f5f7fa" />
      </g>
    );
  };

  const p2 = channel?.p2, p98 = channel?.p98;
  return (
    <div data-histogram style={{ marginBottom: 6 }}>
      <svg ref={svg} viewBox={`0 0 ${W} ${H + TOP + 12}`} width="100%" style={{ display: 'block', touchAction: 'none', background: 'rgba(255,255,255,0.03)', borderRadius: 3 }}
        onPointerDown={onTrack} role="group" aria-label={`Histogram of ${channel?.label || 'values'}`}>
        <g transform={`translate(0,${TOP})`}>
          {bars.map((h, i) => (h > 0 ? <rect key={i} data-hist-bar x={x0 + i * bw} y={H - h * H} width={Math.max(bw - 0.4, 0.4)} height={h * H} fill={color} opacity={0.75} /> : null))}
          <line x1={0} x2={W} y1={H} y2={H} stroke="rgba(255,255,255,0.25)" />
        </g>
        {[p2, p98].map((p, i) => (typeof p === 'number' && p >= lo && p <= hi
          ? <line key={i} data-hist-pct x1={fx(p)} x2={fx(p)} y1={H + TOP} y2={H + TOP + 5} stroke="#9aa6b2"><title>{i ? '98th' : '2nd'} percentile: {legendNumber(p)}</title></line> : null))}
        {handle('min', min)}{handle('max', max)}
        <text x={2} y={H + TOP + 11} fontSize={9} fill="#9aa6b2" fontFamily="monospace">{legendNumber(lo)}</text>
        <text x={W - 2} y={H + TOP + 11} fontSize={9} fill="#9aa6b2" fontFamily="monospace" textAnchor="end">{legendNumber(hi)}</text>
      </svg>
      {!hist && <div data-hist-note style={{ fontSize: 10.5, color: '#9aa6b2', marginTop: 2 }}>{channel?.histogram_note || 'No histogram yet: show the layer to read its values.'}</div>}
    </div>
  );
}
