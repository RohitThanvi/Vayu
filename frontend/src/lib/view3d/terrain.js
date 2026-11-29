// Cesium bindings that turn the shared elevation sampler into (a) a terrain mesh and (b) a hillshade imagery layer. Cesium is passed in (it is loaded lazily from a CDN).
// Why the hillshade exists: CustomHeightmapTerrainProvider has no vertex normals (Cesium docs), so lit terrain would look flat; relief is baked into a translucent overlay instead.
import { TERRARIUM_MAX_ZOOM } from './elevation.js';
import { errMessage } from './diagnostics.js';
import { DRAPE_MIN_LEVEL, drawWorldTile, prepareWorldTile, sourceTileFor } from './world.js';
import { tileCorner } from './geo.js';

export const TERRAIN_SAMPLES = 65;
// Cesium's geographic level L has ~2x finer sample spacing than Mercator zoom L-1 needs, so zoom = L oversamples slightly (no aliasing). Beyond the data's finest zoom the same tiles are reused.
export const zoomForLevel = (level) => Math.min(Math.max(level, 0), TERRARIUM_MAX_ZOOM);

/** onResult({ ok, message }) is called once per terrain tile. A tile whose elevation cannot be sampled is returned FLAT (zeros) instead of failing: Cesium draws no globe tile without terrain geometry, so a failed
 *  tile would leave a hole (or, at the root level, a blank globe). The failure is reported, never hidden. */
export function createTerrainProvider(Cesium, sampler, { samples = TERRAIN_SAMPLES, credit, onResult } = {}) {
  const tilingScheme = new Cesium.GeographicTilingScheme(), deg = Cesium.Math.toDegrees;
  return new Cesium.CustomHeightmapTerrainProvider({
    width: samples, height: samples, tilingScheme, credit,
    callback: async (x, y, level) => {
      try {
        const r = tilingScheme.tileXYToRectangle(x, y, level);
        const grid = await sampler.sampleGrid(deg(r.west), deg(r.south), deg(r.east), deg(r.north), samples, samples, zoomForLevel(level));   // row-major, north to south, west to east
        if (!grid || grid.length !== samples * samples) throw new Error('elevation grid has the wrong size');
        onResult?.({ ok: true }); return grid;
      } catch (e) { onResult?.({ ok: false, message: errMessage(e) }); return new Float32Array(samples * samples); }
    },
  });
}

/** onResult({ ok, level, message }) is called for every tile that was actually requested (Cesium's own throttled "try again later" answer is passed through untouched and not counted). */
export function createBaseImageryProvider(Cesium, { url, maxZoom, attribution }, { onResult } = {}) {
  const provider = new Cesium.UrlTemplateImageryProvider({ url, maximumLevel: maxZoom, credit: attribution });          // Web-Mercator, 256 px by default
  if (onResult && typeof provider.requestImage === 'function') {
    const original = provider.requestImage.bind(provider);
    provider.requestImage = (x, y, level, request) => {
      const p = original(x, y, level, request); if (!p || typeof p.then !== 'function') return p;
      return p.then((img) => { onResult({ ok: true, level }); return img; }, (err) => { onResult({ ok: false, level, message: errMessage(err) }); throw err; });
    };
  }
  return provider;
}

/** A normal UrlTemplateImageryProvider (so the tiling scheme, levels and credit are Cesium's own) whose requestImage is replaced by one that draws the hillshade onto a canvas.
 *  IMPORTANT: the layer's minimumLevel must stay at its default (0). Cesium's documentation warns that a high minimumLevel makes it load every tile at that level under each coarse terrain tile: with minimumLevel 7 the
 *  two root tiles (half a planet each) demanded thousands of hillshade tiles, each needing elevation downloads and main-thread work, which starved the whole page and left the globe blank. Instead, levels below `minZoom`
 *  (where relief shading is meaningless anyway) get one shared transparent 1x1 canvas, with no fetching or computing. */
export function createHillshadeProvider(Cesium, sampler, { minZoom = 7, maxZoom = TERRARIUM_MAX_ZOOM, credit, makeCanvas } = {}) {
  const provider = new Cesium.UrlTemplateImageryProvider({ url: 'https://hillshade.invalid/{z}/{x}/{y}.png', maximumLevel: maxZoom, credit });   // the URL is never fetched
  const canvasFactory = makeCanvas || (() => { const c = document.createElement('canvas'); c.width = c.height = 256; return c; });
  let transparent = null;
  const emptyTile = () => transparent || (transparent = makeCanvas ? makeCanvas() : (() => { const c = document.createElement('canvas'); c.width = c.height = 1; return c; })());
  provider.requestImage = async (x, y, level) => {
    if (level < minZoom) return emptyTile();
    const rgba = await sampler.hillshade(level, x, y), canvas = canvasFactory(), ctx = canvas.getContext('2d');
    ctx.putImageData(new ImageData(rgba, 256, 256), 0, 0); return canvas;
  };
  return provider;
}

/** Calls onFail() once when a provider has reported `limit` tile errors (a wrong URL or an outage), so the view can swap to a fallback instead of showing a black globe. Returns an unsubscribe function. */
export function watchImageryErrors(provider, { limit = 6, onFail }) {
  let n = 0, fired = false;
  const handler = () => { n += 1; if (!fired && n >= limit) { fired = true; try { onFail(); } finally { provider.errorEvent?.removeEventListener?.(handler); } } };
  provider.errorEvent?.addEventListener?.(handler);
  return () => provider.errorEvent?.removeEventListener?.(handler);
}

/** Roads, water, parks and land use as a draped imagery layer (see world.js). store = vector tile store ({ get(z, x, y) -> parsed tile | null }). mode 'overlay' lets the satellite image show through, 'stylised' paints the ground solid.
 *  Same rules as the hillshade: minimumLevel stays at its default (a high minimumLevel makes Cesium request every tile at that level under each coarse terrain tile), and levels below DRAPE_MIN_LEVEL share one transparent canvas.
 *  A tile that cannot be loaded is drawn WITHOUT the vector features (so the ground does not turn into a hole or retry in a loop) and the failure is reported through onResult. */
export function createWorldDrapeProvider(Cesium, store, { mode = 'overlay', maxLevel = 18, credit, makeCanvas, onResult } = {}) {
  const provider = new Cesium.UrlTemplateImageryProvider({ url: 'https://world-drape.invalid/{z}/{x}/{y}.png', maximumLevel: maxLevel, credit });      // never fetched
  const canvasFactory = makeCanvas || (() => { const c = document.createElement('canvas'); c.width = c.height = 256; return c; });
  let transparent = null; const emptyTile = () => transparent || (transparent = makeCanvas ? makeCanvas() : (() => { const c = document.createElement('canvas'); c.width = c.height = 1; return c; })());
  provider.requestImage = async (x, y, level) => {
    if (level < DRAPE_MIN_LEVEL) return emptyTile();
    const src = sourceTileFor(level, x, y); let tile = null;
    try { tile = await store.get(src.z, src.x, src.y); onResult?.({ ok: true, level }); } catch (e) { onResult?.({ ok: false, level, message: errMessage(e) }); }
    const canvas = canvasFactory(), ctx = canvas.getContext('2d');
    drawWorldTile(ctx, prepareWorldTile(tile), { level, tx: x, ty: y, size: canvas.width || 256, latDeg: tileCorner(level, x, y + 0.5).lat, mode });
    return canvas;
  };
  return provider;
}
