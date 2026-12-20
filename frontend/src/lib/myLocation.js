// "My location" (GPS) helpers. Pure functions, no DOM and no Leaflet, so they can be tested directly.
//
// What the browser gives us: a point (lat, lon) and `accuracy`, a radius in metres. Per the Geolocation spec
// (MDN: GeolocationCoordinates.accuracy) it is a 95 % confidence level, and the API only exists in secure
// contexts (https or localhost). A GPS fix is a POINT: it says where the device is, not where a field ends.

// ESTIMATE constants (nothing here was measured on a device; change them if field use says so).
export const GOOD_ACCURACY_M = 10;     // stop refining once the device reports this radius or better
export const WEAK_ACCURACY_M = 100;    // above this radius the marker may be well off a small plot: say so
export const MIN_VIEW_RADIUS_M = 25;   // never frame tighter than this, so a 3 m fix does not zoom into nothing
export const MAX_FIT_ZOOM = 18;        // cap for fitBounds; the basemap tiles are still sharp here
export const REFINE_MS = 15000;        // how long to keep listening for a better fix after the first one

const M_PER_DEG_LAT = 111320;          // metres per degree of latitude (spherical approximation, good enough to frame a view)

// A fix is usable only with a real latitude and longitude. Accuracy may be missing: then it is kept as null
// (unknown), never turned into 0 and never drawn as a circle.
export function readFix(position) {
  const c = position && position.coords;
  if (!c) return null;
  const lat = Number(c.latitude), lon = Number(c.longitude);
  if (c.latitude == null || c.longitude == null || !Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  const a = c.accuracy == null ? NaN : Number(c.accuracy);
  return { lat, lon, accuracy: Number.isFinite(a) && a > 0 ? a : null };
}

// Is `next` a better fix than `prev`? A fix with a known radius beats one with an unknown radius; smaller wins.
export function isBetterFix(prev, next) {
  if (!prev) return true;
  if (next.accuracy == null) return false;
  if (prev.accuracy == null) return true;
  return next.accuracy < prev.accuracy;
}

// [[south, west], [north, east]] around the fix, covering its accuracy radius (never smaller than MIN_VIEW_RADIUS_M).
export function viewBounds(fix) {
  const r = Math.max(fix.accuracy ?? 0, MIN_VIEW_RADIUS_M);
  const dLat = r / M_PER_DEG_LAT;
  const dLon = r / (M_PER_DEG_LAT * Math.max(Math.cos((fix.lat * Math.PI) / 180), 0.01));
  return [[fix.lat - dLat, fix.lon - dLon], [fix.lat + dLat, fix.lon + dLon]];
}

export function accuracyLabel(m) {
  if (m == null) return 'accuracy not reported';
  return m >= 1000 ? `±${(m / 1000).toFixed(1)} km` : `±${Math.round(m)} m`;
}

export function isWeak(fix) { return fix.accuracy == null || fix.accuracy > WEAK_ACCURACY_M; }

export function coordLabel(fix) { return `${fix.lat.toFixed(6)}, ${fix.lon.toFixed(6)}`; }

// PositionError codes: 1 PERMISSION_DENIED, 2 POSITION_UNAVAILABLE, 3 TIMEOUT.
export function geoErrorMessage(code) {
  if (code === 1) return 'Location permission was denied. Allow location for this site in the browser settings, then tap again.';
  if (code === 2) return 'Your device could not work out a position. Try again.';
  if (code === 3) return 'Timed out waiting for a position. Try again.';
  return 'Could not get your location.';
}
export const UNSUPPORTED_MESSAGE = 'This browser does not offer location.';
export const INSECURE_MESSAGE = 'Location only works on a secure (https) page.';

// One-line status for the fix on screen. `refining` = still listening for a better one.
export function fixMessage(fix, refining) {
  const base = `Location marked, ${accuracyLabel(fix.accuracy)}${fix.accuracy == null ? '' : ' (95% confidence)'}.`;
  if (isWeak(fix)) return `${base} This is only a rough position, so the marker may be well away from your plot.${refining ? ' Still trying for a better one…' : ''}`;
  return refining ? `${base} Still improving…` : base;
}
