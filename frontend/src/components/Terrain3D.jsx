import { useEffect, useRef, useState, useCallback } from 'react';
import { loadCesium } from '../lib/view3d/loadCesium.js';
import { createElevationSampler, TERRAIN_ATTRIBUTION } from '../lib/view3d/elevation.js';
import { createTerrainProvider, createBaseImageryProvider, createHillshadeProvider, createWorldDrapeProvider, watchImageryErrors } from '../lib/view3d/terrain.js';
import { imageryConfig } from '../lib/view3d/imagery.js';
import { BUILDINGS_ATTRIBUTION, DEFAULT_HEIGHT_NOTE, buildingColorHex, buildingTilesAround, footprintBase, parseBuildings, BUILDING_ZOOM } from '../lib/view3d/buildings.js';
import { createTileCache, fetchTileBytes } from '../lib/view3d/tilecache.js';
import { createVectorTileStore } from '../lib/view3d/vectorTiles.js';
import { CollisionIndex } from '../lib/view3d/walk.js';
import { TREE_PALETTE, placeTrees } from '../lib/view3d/trees.js';
import { prepareWorldTile } from '../lib/view3d/world.js';
import { createWalkController } from '../lib/view3d/walkController.js';
import { QUALITY, detectQuality, utcForSolarHour } from '../lib/view3d/quality.js';
import { initialAltitudeForZoom, tileCorner } from '../lib/view3d/geo.js';
import { createTileStats, errMessage, problemText } from '../lib/view3d/diagnostics.js';

// Optional 3D view: free, commercial-safe data only (no Cesium ion, no Google tiles). Terrain = AWS/Mapzen Terrain Tiles, relief = computed hillshade, buildings = OpenFreeMap (OSM),
// imagery = EOX Sentinel-2 cloudless 2016 by default (falls back to NASA GIBS). It sits on top of the app as an overlay and is off unless VITE_ENABLE_3D_VIEW=1. See README, "Optional 3D view".
const S = { text: '#e8efe9', dim: '#9fb0a5', bg: 'rgba(10,18,14,0.82)', border: 'rgba(255,255,255,0.14)', accent: '#7eb8d4', mono: "'JetBrains Mono','Courier New',monospace" };
const ELEV_ZOOM = 13;       // zoom used for building base heights (the source data is ~30 m, so more detail would not be real)

export default function Terrain3D({ center, zoom, onClose, watchdogMs = 8000, initialGround = 'stylised' }) {
  const host = useRef(null), api = useRef({}), [status, setStatus] = useState('loading'), [error, setError] = useState(null);
  const [quality, setQuality] = useState(() => detectQuality({ deviceMemory: navigator.deviceMemory, hardwareConcurrency: navigator.hardwareConcurrency, mobile: /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) }));
  const [ground, setGround] = useState(initialGround === 'satellite' ? 'satellite' : 'stylised');
  const [walking, setWalking] = useState(false), walkRef = useRef(false); walkRef.current = walking;
  const [treeCount, setTreeCount] = useState(0);
  const [settings, setSettings] = useState(true);      // while walking the toolbar shrinks to the essentials; Settings brings the rest back
  const groundRef = useRef(ground); groundRef.current = ground;      // the engine loads asynchronously: a click before it is ready must still decide the starting mode
  const [hour, setHour] = useState(15), [count, setCount] = useState(0), [notes, setNotes] = useState([]), [problem, setProblem] = useState(null);
  const [imgInfo, setImgInfo] = useState(() => { const c = imageryConfig(import.meta.env); return { source: c.source, attribution: c.attribution }; });

  useEffect(() => {
    let cancelled = false, viewer = null; const aborters = new Set(); const timers = [];
    (async () => {
      try {
        const Cesium = await loadCesium(); if (cancelled) return;
        const tileStats = createTileStats(), cache = createTileCache(), vstore = createVectorTileStore({ cache }), t0 = Date.now(), note = (m) => setNotes((n) => (n.includes(m) ? n : [...n, m]));
        // Elevation tile download. A failure is REPORTED (the sampler treats a missing tile as flat ground, which would otherwise hide a blocked or offline elevation source) and then re-thrown/returned as before.
        const fetchTile = async (z, x, y) => {
          const ctl = new AbortController(); aborters.add(ctl);
          try {
            const r = await fetchTileBytes({ cache, key: `terrarium/${z}/${x}/${y}`, url: `https://s3.amazonaws.com/elevation-tiles-prod/terrarium/${z}/${x}/${y}.png`, signal: ctl.signal });      // cache-first: reopening the view re-downloads nothing
            if (!r.bytes) { tileStats.terrain({ ok: false, message: `elevation tile HTTP ${r.status}` }); return null; }
            const bmp = await createImageBitmap(new Blob([r.bytes], { type: 'image/png' })), c = document.createElement('canvas'); c.width = c.height = 256;
            const ctx = c.getContext('2d', { willReadFrequently: true }); ctx.drawImage(bmp, 0, 0); return ctx.getImageData(0, 0, 256, 256).data;
          } catch (e) { if (e.name !== 'AbortError') tileStats.terrain({ ok: false, message: `elevation tile: ${errMessage(e)}` }); throw e; } finally { aborters.delete(ctl); }
        };
        const sampler = createElevationSampler({ fetchTile, cacheSize: QUALITY[quality].elevationCache }), img = imageryConfig(import.meta.env);
        setImgInfo({ source: img.source, attribution: img.attribution }); if (img.warning) note(img.warning);
        // Errors Cesium raises itself for terrain tiles (building the mesh, its web workers) never pass through our sampler, so listen for them too.
        const terrainProvider = createTerrainProvider(Cesium, sampler, { credit: TERRAIN_ATTRIBUTION, onResult: tileStats.terrain });
        terrainProvider.errorEvent?.addEventListener?.((e) => tileStats.mesh({ ok: false, message: e && (e.message || (e.error && e.error.message)) }));
        viewer = new Cesium.Viewer(host.current, {
          baseLayer: false, terrainProvider, requestRenderMode: true,
          baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false, navigationHelpButton: false, animation: false, timeline: false, fullscreenButton: false, infoBox: false, selectionIndicator: false,
        });
        const scene = viewer.scene, globe = scene.globe;
        // Where no imagery has loaded, show a neutral ground colour. Cesium's default is solid blue, which looks like a broken blue screen rather than "no imagery".
        globe.baseColor = Cesium.Color.fromCssColorString('#26332b');
        let groundMode = groundRef.current, drape = null;
        let swapped = false;      // results still arriving from a REPLACED imagery provider must not be counted against its successor
        const baseProvider = createBaseImageryProvider(Cesium, img, { onResult: (r) => { if (!swapped) tileStats.imagery(r); } }); let baseLayer = viewer.imageryLayers.addImageryProvider(baseProvider);
        // The sharper imagery's URL could not be tested from the dev sandbox. Two independent ways to notice a dead source: repeated tile errors, or simply no tile loading within watchdogMs. Either swaps once to the coarse
        // NASA GIBS layer (under the hillshade); if that also loads nothing, the view says so and carries on with relief shading and buildings.
        const swapToFallback = (why) => {
          if (swapped || !img.fallback || cancelled || viewer.isDestroyed()) return false; swapped = true;
          console.warn(`[Vayu 3D] imagery source failed (${why}); switching to NASA GIBS.`);
          viewer.imageryLayers.remove(baseLayer, true); tileStats.resetImagery();
          baseLayer = viewer.imageryLayers.addImageryProvider(createBaseImageryProvider(Cesium, img.fallback, { onResult: tileStats.imagery }), 0); baseLayer.show = groundMode !== 'stylised';
          setImgInfo({ source: img.fallback.source, attribution: img.fallback.attribution }); note('The sharper imagery could not be loaded, so coarser NASA GIBS imagery is shown instead.'); scene.requestRender(); return true;
        };
        if (img.fallback) watchImageryErrors(baseProvider, { onFail: () => { if (groundMode === 'satellite') swapToFallback('repeated tile errors'); } });
        const NO_IMAGERY = 'No map imagery could be loaded, so only relief shading and buildings are shown.';
        const watch = (after) => { const id = setTimeout(() => { if (cancelled || viewer.isDestroyed() || tileStats.stats.imagery.ok > 0 || groundMode !== 'satellite') return; after(); }, watchdogMs); timers.push(() => clearTimeout(id)); };
        watch(() => { if (swapToFallback(`no tile loaded within ${Math.round(watchdogMs / 1000)} s`)) watch(() => note(NO_IMAGERY)); else note(NO_IMAGERY); });
        // Roads, water, parks and land use, drawn as vectors from the same OpenFreeMap tiles as the buildings, between the satellite image and the relief shading. 'stylised' paints the ground solid (the satellite layer is then hidden and never requested),
        // 'satellite' lets the satellite image show through with only roads and water on top. Switching rebuilds just this layer.
        const setGroundMode = (mode) => {
          groundMode = mode; if (drape) { viewer.imageryLayers.remove(drape, true); drape = null; }
          const at = typeof viewer.imageryLayers.indexOf === 'function' ? viewer.imageryLayers.indexOf(baseLayer) : NaN;
          drape = viewer.imageryLayers.addImageryProvider(createWorldDrapeProvider(Cesium, vstore, { mode: mode === 'stylised' ? 'stylised' : 'overlay', credit: BUILDINGS_ATTRIBUTION, onResult: tileStats.world }), Number.isFinite(at) ? at + 1 : undefined);
          baseLayer.show = mode !== 'stylised'; scene.requestRender();
        };
        setGroundMode(groundMode);
        viewer.imageryLayers.addImageryProvider(createHillshadeProvider(Cesium, sampler, { credit: TERRAIN_ATTRIBUTION })).alpha = 0.6;
        // With on-demand rendering Cesium normally redraws as tiles arrive; a short heartbeat guarantees progressive drawing during start-up whatever the source of a late tile.
        const beat = setInterval(() => { if (!viewer.isDestroyed()) scene.requestRender(); }, 400); timers.push(() => clearInterval(beat)); const beatEnd = setTimeout(() => clearInterval(beat), 25000); timers.push(() => clearTimeout(beatEnd));
        let lastProblem = null;
        const diag = setInterval(() => { const st = groundMode === 'stylised' ? { ...tileStats.stats, imagery: { ok: 1, fail: 0, first: null } } : tileStats.stats;       // the satellite layer is hidden in stylised mode, so "no imagery" is not a problem there
          const t = problemText(st, Date.now() - t0, Math.max(watchdogMs - 1000, 1000)); setProblem(t); if (t && t !== lastProblem) { lastProblem = t; console.warn(`[Vayu 3D] ${t}`); } }, 1000); timers.push(() => clearInterval(diag));
        globe.depthTestAgainstTerrain = true; globe.enableLighting = true; globe.showGroundAtmosphere = true;
        scene.fog.enabled = true; scene.skyAtmosphere.show = true; scene.screenSpaceCameraController.minimumZoomDistance = 60;
        viewer.clock.shouldAnimate = false;
        api.current = { Cesium, viewer, sampler, applyQuality: null, vstore, cache, setGroundMode };

        // Cesium renders at the browser's recommended (CSS-pixel) resolution by default; only High asks for full device pixels.
        const apply = (qk) => { const q = QUALITY[qk]; viewer.useBrowserRecommendedResolution = qk !== 'high'; viewer.resolutionScale = q.resolutionScale; globe.maximumScreenSpaceError = q.maximumScreenSpaceError; scene.msaaSamples = q.msaaSamples; viewer.shadows = !!q.shadows; if (q.shadows) { viewer.shadowMap.softShadows = true; viewer.shadowMap.size = 2048; viewer.shadowMap.maximumDistance = 6000; } scene.requestRender(); };
        api.current.applyQuality = apply; apply(quality);

        const alt = initialAltitudeForZoom(zoom, center.lat), pitch = -38, back = alt / Math.tan(-pitch * Math.PI / 180) / 111320;
        const home = () => viewer.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(center.lon, center.lat - back, alt), orientation: { heading: 0, pitch: Cesium.Math.toRadians(pitch), roll: 0 } });
        api.current.home = home; home();

        // ---- buildings: tiles near the view centre, nearest first, within the quality's budget ----
        const tiles = new Map(), trees = new Map(), collide = new CollisionIndex(); let gen = 0, walkPos = null;
        const groundPoint = () => {
          if (walkPos) return { lat: walkPos.lat, lon: walkPos.lon };                  // walking: load buildings around the walker, not around where the camera points
          const c = viewer.canvas, p = viewer.camera.pickEllipsoid(new Cesium.Cartesian2(c.clientWidth / 2, c.clientHeight / 2)); if (!p) return null;
          const g = Cesium.Cartographic.fromCartesian(p); return { lat: Cesium.Math.toDegrees(g.latitude), lon: Cesium.Math.toDegrees(g.longitude) };
        };
        const buildTile = async (t, my) => {
          const key = `${t.x}/${t.y}`; if (tiles.has(key)) return 0; tiles.set(key, { primitive: null, n: 0 });
          try {
            const vt = await vstore.get(BUILDING_ZOOM, t.x, t.y); if (!vt) { tiles.delete(key); return 0; }       // null = no data for this tile (open sea, empty land)
            const list = parseBuildings(vt, BUILDING_ZOOM, t.x, t.y); collide.add(key, list); const nw = tileCorner(BUILDING_ZOOM, t.x, t.y), se = tileCorner(BUILDING_ZOOM, t.x + 1, t.y + 1);
            await sampler.prefetch(nw.lon, se.lat, se.lon, nw.lat, ELEV_ZOOM); if (cancelled || my !== gen) { tiles.delete(key); return 0; }
            const instances = [], hAt = (lo, la) => sampler.heightNow(lo, la, ELEV_ZOOM) ?? 0;      // no elevation (blocked/offline): buildings stand on flat ground, matching the flat terrain, instead of vanishing
            for (const b of list) {
              const base = footprintBase(b.rings[0], hAt); if (base == null) continue;
              const flat = (ring) => ring.flatMap(([lo, la]) => [lo, la]);
              const hier = new Cesium.PolygonHierarchy(Cesium.Cartesian3.fromDegreesArray(flat(b.rings[0])), b.rings.slice(1).map((h) => new Cesium.PolygonHierarchy(Cesium.Cartesian3.fromDegreesArray(flat(h)))));
              instances.push(new Cesium.GeometryInstance({
                geometry: new Cesium.PolygonGeometry({ polygonHierarchy: hier, height: b.minHeight > 0 ? base + b.minHeight : base - 3, extrudedHeight: base + b.height, vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT }),
                attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(Cesium.Color.fromCssColorString(buildingColorHex(b))) },
              }));
            }
            // Trees (procedural, see trees.js): placed inside mapped woods/orchards/parks, never on roads, water or buildings. One primitive of low-poly trunks + crowns per tile.
            try {
              const spots = placeTrees(prepareWorldTile(vt), { z: BUILDING_ZOOM, x: t.x, y: t.y, latDeg: nw.lat, maxTrees: QUALITY[api.current.quality || quality].maxTreesPerTile, avoid: (lo, la) => collide.blocked(lo, la, 2.5) });
              if (spots.length && !cancelled && my === gen) {
                const ti = [], ENU = Cesium.Transforms.eastNorthUpToFixedFrame, at = (lo, la, up) => Cesium.Matrix4.multiplyByTranslation(ENU(Cesium.Cartesian3.fromDegrees(lo, la, hAt(lo, la))), new Cesium.Cartesian3(0, 0, up), new Cesium.Matrix4());
                for (const s of spots) {
                  const trunk = s.h * 0.38, colour = Cesium.Color.fromCssColorString(TREE_PALETTE[s.shade]);
                  ti.push(new Cesium.GeometryInstance({ geometry: new Cesium.CylinderGeometry({ length: trunk, topRadius: 0.18, bottomRadius: 0.28, slices: 6, vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT }), modelMatrix: at(s.lon, s.lat, trunk / 2), attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(Cesium.Color.fromCssColorString('#6b4f36')) } }));
                  ti.push(new Cesium.GeometryInstance({ geometry: new Cesium.EllipsoidGeometry({ radii: new Cesium.Cartesian3(s.r, s.r, s.r * 1.15), stackPartitions: 5, slicePartitions: 7, vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT }), modelMatrix: at(s.lon, s.lat, trunk + s.r * 0.7), attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(colour) } }));
                }
                const tp = new Cesium.Primitive({ geometryInstances: ti, appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }), asynchronous: true, shadows: Cesium.ShadowMode.ENABLED });
                scene.primitives.add(tp); trees.set(key, { primitive: tp, n: spots.length });
              }
            } catch (e) { console.warn('[Vayu 3D] trees skipped for a tile:', e); }
            if (!instances.length) return 0;
            const primitive = new Cesium.Primitive({ geometryInstances: instances, appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }), asynchronous: true, shadows: Cesium.ShadowMode.ENABLED });
            scene.primitives.add(primitive); tiles.set(key, { primitive, n: instances.length }); scene.requestRender(); return instances.length;
          } catch (e) { tiles.delete(key); if (e.name !== 'AbortError') { tileStats.buildings({ ok: false, message: errMessage(e) }); console.warn('[Vayu 3D] building tile failed:', e); setNotes((n) => (n.includes('Some building tiles could not be loaded.') ? n : [...n, 'Some building tiles could not be loaded.'])); } return 0; }
        };
        const refresh = async () => {
          if (cancelled) return; const q = QUALITY[api.current.quality || quality], my = ++gen, h = viewer.camera.positionCartographic.height;
          if (h > 9000) return;                                                       // buildings only make sense close in
          const gp = groundPoint(); if (!gp) return;
          const want = buildingTilesAround(gp.lat, gp.lon, q.buildingRadiusM), keep = new Set(want.map((t) => `${t.x}/${t.y}`));
          for (const [k, v] of tiles) if (!keep.has(k) && v.primitive) { scene.primitives.remove(v.primitive); tiles.delete(k); collide.remove(k); }
          for (const [k, v] of trees) if (!keep.has(k)) { scene.primitives.remove(v.primitive); trees.delete(k); }
          let total = [...tiles.values()].reduce((s, v) => s + v.n, 0);
          for (const t of want) { if (cancelled || my !== gen || total >= q.maxBuildings) break; total += await buildTile(t, my); }
          if (!cancelled) { setCount([...tiles.values()].reduce((s, v) => s + v.n, 0)); setTreeCount([...trees.values()].reduce((s, v) => s + v.n, 0)); }
        };
        api.current.refresh = refresh; let deb = null;
        // ---- first-person walking (walk.js / walkController.js): the player is stopped by the building footprints loaded around them ----
        let lastWalkRefresh = 0;
        const walker = createWalkController({ Cesium, viewer, collision: collide, heightAt: (lo, la) => sampler.heightNow(lo, la, ELEV_ZOOM),
          onMove: (p) => { walkPos = p; if (Date.now() - lastWalkRefresh > 1500) { lastWalkRefresh = Date.now(); refresh(); } } });
        api.current.walker = walker;
        api.current.walkStart = () => { const gp = groundPoint() || { lat: center.lat, lon: center.lon }, hd = viewer.camera.heading; walkPos = null; walker.start({ lon: gp.lon, lat: gp.lat, heading: Number.isFinite(hd) ? hd : 0 }); walkPos = { lon: gp.lon, lat: gp.lat }; refresh(); };
        api.current.walkStop = () => { walker.stop(); walkPos = null; };
        viewer.camera.moveEnd.addEventListener(() => { clearTimeout(deb); deb = setTimeout(refresh, 450); }); timers.push(() => clearTimeout(deb));
        setTimeout(refresh, 1200);
        api.current.setHour = (hh) => { viewer.clock.currentTime = Cesium.JulianDate.fromDate(utcForSolarHour(hh, center.lon)); scene.requestRender(); };
        api.current.setHour(15);
        setStatus('ready');
      } catch (e) { if (!cancelled) { setError(e.message || String(e)); setStatus('error'); } }
    })();
    return () => { cancelled = true; aborters.forEach((a) => a.abort()); api.current.walker?.stop(); api.current.vstore?.close(); timers.forEach((t) => t()); try { viewer && !viewer.isDestroyed() && viewer.destroy(); } catch { /* already gone */ } api.current = {}; };
  // The viewer is created once per opening; quality and hour are applied live below.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => { if (api.current.applyQuality) { api.current.quality = quality; api.current.applyQuality(quality); api.current.refresh?.(); } }, [quality]);
  useEffect(() => { api.current.setHour?.(hour); }, [hour]);
  useEffect(() => { api.current.setGroundMode?.(ground); }, [ground]);
  useEffect(() => { setSettings(!walking); if (walking) api.current.walkStart?.(); else api.current.walkStop?.(); }, [walking]);
  useEffect(() => { const k = (e) => { if (e.key === 'Escape') { if (walkRef.current) setWalking(false); else onClose(); } };      /* Esc leaves walk mode first, then closes the view */ window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k); }, [onClose]);
  const btn = (on) => ({ padding: '4px 9px', fontSize: 12, fontFamily: S.mono, background: on ? 'rgba(126,184,212,0.2)' : 'transparent', border: `1px solid ${on ? S.accent : S.border}`, color: on ? S.accent : S.text, cursor: 'pointer' });
  const credit = useCallback(() => [BUILDINGS_ATTRIBUTION, TERRAIN_ATTRIBUTION, ground === 'satellite' ? imgInfo.attribution : null].filter(Boolean).join(' \u00B7 '), [imgInfo, ground]);      // the satellite image is only credited while it is shown

  return (
    <div data-testid="terrain3d" role="dialog" aria-label="3D view" style={{ position: 'fixed', inset: 0, zIndex: 2100, background: '#05080a' }}>
      <div ref={host} data-testid="terrain3d-host" style={{ position: 'absolute', inset: 0 }} />
      <div style={{ position: 'absolute', top: 10, left: 10, right: 10, display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', background: S.bg, border: `1px solid ${S.border}`, padding: '6px 9px', color: S.text, fontSize: 12, fontFamily: S.mono }}>
        <b style={{ letterSpacing: 1.5 }}>3D VIEW</b>
        {settings && <>
        <span style={{ color: S.dim }}>Quality</span>
        {Object.entries(QUALITY).map(([k, v]) => <button key={k} onClick={() => setQuality(k)} aria-pressed={quality === k} style={btn(quality === k)}>{v.label}</button>)}
        <span style={{ color: S.dim }}>Ground</span>
        {[['stylised', 'Stylised'], ['satellite', 'Satellite']].map(([k, l]) => <button key={k} onClick={() => setGround(k)} aria-pressed={ground === k} style={btn(ground === k)}>{l}</button>)}
        <label style={{ color: S.dim, display: 'flex', alignItems: 'center', gap: 6 }}>Sun (local solar hour)
          <input type="range" min="0" max="24" step="0.5" value={hour} onChange={(e) => setHour(Number(e.target.value))} aria-label="Time of day" />{hour}h</label>
        </>}
        <button onClick={() => setWalking((w) => !w)} disabled={status !== 'ready'} aria-pressed={walking} style={{ ...btn(walking), opacity: status === 'ready' ? 1 : 0.5 }}>{walking ? 'Stop walking' : 'Walk'}</button>
        {walking && <button onClick={() => setSettings((v) => !v)} aria-pressed={settings} style={btn(settings)}>Settings</button>}
        <button onClick={() => { api.current.walkStop?.(); setWalking(false); api.current.home?.(); }} style={btn(false)}>Reset view</button>
        <button onClick={onClose} aria-label="Close 3D view" style={{ ...btn(false), marginLeft: 'auto' }}>Close</button>
      </div>
      {walking && <div data-testid="terrain3d-walk-hint" style={{ position: 'absolute', top: settings ? 96 : 54, left: '50%', transform: 'translateX(-50%)', maxWidth: 'calc(100% - 20px)', background: S.bg, border: `1px solid ${S.border}`, padding: '5px 10px', color: S.text, fontSize: 12, fontFamily: S.mono, pointerEvents: 'none', textAlign: 'center' }}>Walking: W A S D / arrows &middot; drag to look &middot; Shift to run &middot; Esc to stop</div>}
      {walking && (
        <div data-testid="terrain3d-walk-pad" style={{ position: 'absolute', right: 14, bottom: 90, display: 'grid', gridTemplateColumns: 'repeat(3, 44px)', gridAutoRows: 44, gap: 4, touchAction: 'none', userSelect: 'none' }}>
          {[[null], ['forward', '\u25B2'], [null], ['left', '\u25C0'], ['run', 'RUN'], ['right', '\u25B6'], [null], ['back', '\u25BC'], [null]].map(([axis, label], i) => axis
            ? <button key={axis} data-axis={axis} aria-label={`Walk ${axis}`} onPointerDown={(e) => { e.currentTarget.setPointerCapture?.(e.pointerId); api.current.walker?.setAxis(axis, 1); }} onPointerUp={() => api.current.walker?.setAxis(axis, 0)} onPointerCancel={() => api.current.walker?.setAxis(axis, 0)} onLostPointerCapture={() => api.current.walker?.setAxis(axis, 0)} style={{ ...btn(false), padding: 0, fontSize: 14, background: 'rgba(5,8,10,0.7)' }}>{label}</button>
            : <span key={i} />)}
        </div>
      )}
      {status === 'loading' && <div data-testid="terrain3d-loading" style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', color: S.text, fontFamily: S.mono, fontSize: 14, pointerEvents: 'none' }}>Loading 3D engine…</div>}
      {status === 'error' && (
        <div data-testid="terrain3d-error" style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
          <div style={{ maxWidth: 420, background: S.bg, border: `1px solid ${S.border}`, padding: 16, color: S.text, fontSize: 14, lineHeight: 1.6 }}>
            The 3D view could not start: {error}<div style={{ color: S.dim, fontSize: 12, marginTop: 6 }}>It needs WebGL and an internet connection. The normal map is unaffected.</div>
            <button onClick={onClose} style={{ ...btn(false), marginTop: 10 }}>Back to the map</button>
          </div>
        </div>
      )}
      <div style={{ position: 'absolute', left: 10, right: 10, bottom: 34, color: '#b9c6cf', fontSize: 11, lineHeight: 1.5, fontFamily: S.mono, pointerEvents: 'none', textShadow: '0 1px 2px #000', background: 'rgba(5,8,10,0.68)', padding: '4px 8px' }}>      {/* backing panel: the attributions must stay readable over bright ground */}
        {count > 0 && !walking && <div data-testid="terrain3d-count">{count} buildings shown. {DEFAULT_HEIGHT_NOTE} Terrain is ~30 m resolution; relief shading is computed.{treeCount > 0 && ` ${treeCount} trees are placed automatically inside mapped woods, orchards and parks; they are not surveyed individual trees.`} Visualisation only.</div>}
        {notes.map((n) => <div key={n}>{n}</div>)}
        {problem && <div data-testid="terrain3d-problem" style={{ color: '#e0b36a' }}>{problem}</div>}
        <div data-testid="terrain3d-credit">{credit()}</div>
      </div>
    </div>
  );
}
