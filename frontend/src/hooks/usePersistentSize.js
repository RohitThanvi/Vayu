import { useCallback, useEffect, useRef, useState } from 'react';

const clampTo = (v, min, max) => Math.min(max, Math.max(min, v));

/** Read a saved size; any storage problem (private mode, blocked, junk value) just means "use the default". */
export function readSize(key, def, min, max) {
  try {
    const raw = window.localStorage.getItem(key);
    const n = raw === null || raw.trim() === '' ? NaN : Number(raw);
    return Number.isFinite(n) ? clampTo(n, min, max) : def;
  } catch { return def; }
}

/** A pixel size the user can change, remembered between visits. Returns [size, setSize, reset]. */
export function usePersistentSize(key, def, min, max) {
  const [size, setSizeRaw] = useState(() => readSize(key, def, min, max));
  const first = useRef(true);
  useEffect(() => {                                  // the key (or its limits) can change, e.g. a different tab's panel
    if (first.current) { first.current = false; return; }
    setSizeRaw(readSize(key, def, min, max));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const setSize = useCallback((v) => {
    const n = clampTo(Math.round(v), min, max);
    setSizeRaw(n);
    try { window.localStorage.setItem(key, String(n)); } catch { /* not saved: still resized for this visit */ }
  }, [key, min, max]);
  const reset = useCallback(() => {
    setSizeRaw(def);
    try { window.localStorage.removeItem(key); } catch { /* ignore */ }
  }, [key, def]);
  return [size, setSize, reset];
}
