/**
 * ResizeHandle.jsx - a drag bar between two panels. `axis="x"` resizes a WIDTH (the bar is vertical), `axis="y"` a HEIGHT (the bar is horizontal).
 * `grow="negative"` means dragging towards the left/up makes the panel bigger (a panel on the right / bottom edge).
 * Mouse, touch and pen via pointer events; keyboard: arrows (Shift = 4x), Home / End = min / max; double-click or Enter resets. role="separator" so
 * assistive tech announces it. Reports the new size through onChange; the parent clamps and stores it.
 */
import React, { useRef, useState } from 'react';

export default function ResizeHandle({ axis = 'x', value, min, max, onChange, onReset, grow = 'positive', label = 'Resize panel', style }) {
  const drag = useRef(null);
  const [active, setActive] = useState(false);
  const horizontal = axis === 'y';
  const sign = grow === 'negative' ? -1 : 1;
  const clampV = (v) => Math.min(max, Math.max(min, v));

  const onPointerDown = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    drag.current = { start: horizontal ? e.clientY : e.clientX, size: value, id: e.pointerId };
    try { e.currentTarget.setPointerCapture?.(e.pointerId); } catch { /* not supported: window listeners below still work */ }
    setActive(true);
    const move = (ev) => {
      if (!drag.current) return;
      const pos = horizontal ? ev.clientY : ev.clientX;
      onChange(clampV(drag.current.size + sign * (pos - drag.current.start)));
    };
    const up = () => {
      drag.current = null; setActive(false);
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
    };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
    e.preventDefault();
  };

  const onKeyDown = (e) => {
    const step = (e.shiftKey ? 64 : 16);
    // An arrow moves the panel's EDGE in that direction: Right / Down move it forward, Left / Up back; `sign` says whether forward grows the panel.
    const fwd = horizontal ? 'ArrowDown' : 'ArrowRight', back = horizontal ? 'ArrowUp' : 'ArrowLeft';
    let next = null;
    if (e.key === fwd) next = value + sign * step;
    else if (e.key === back) next = value - sign * step;
    else if (e.key === 'Home') next = min;
    else if (e.key === 'End') next = max;
    else if (e.key === 'Enter') { onReset?.(); e.preventDefault(); return; }
    if (next === null) return;
    e.preventDefault();
    onChange(clampV(next));
  };

  return (
    <div
      role="separator" aria-orientation={horizontal ? 'horizontal' : 'vertical'} aria-label={label} aria-valuenow={Math.round(value)} aria-valuemin={min} aria-valuemax={max}
      tabIndex={0} data-resize-handle={axis} data-active={active ? 'true' : 'false'}
      onPointerDown={onPointerDown} onKeyDown={onKeyDown} onDoubleClick={() => onReset?.()}
      title={`${label} (drag, or use the arrow keys; double-click to reset)`}
      style={{
        position: 'absolute', zIndex: 30, touchAction: 'none', cursor: horizontal ? 'row-resize' : 'col-resize',
        ...(horizontal ? { left: 0, right: 0, height: 9, top: -4 } : { top: 0, bottom: 0, width: 9 }),
        background: active ? 'var(--vayu-accent)' : 'transparent', opacity: active ? 0.55 : 1, transition: 'background 120ms',
        ...style,
      }}
      onMouseEnter={(e) => { if (!active) e.currentTarget.style.background = 'rgba(126,184,212,0.35)'; }}
      onMouseLeave={(e) => { if (!active) e.currentTarget.style.background = 'transparent'; }}
    />
  );
}
