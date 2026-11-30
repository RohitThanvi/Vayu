// Applies the walk logic (walk.js) to a Cesium viewer: reads keys / drag-look / on-screen touch pad, moves the player each frame with building collision, and keeps the camera at eye height above the terrain.
// Cesium is passed in (it is loaded from a CDN at runtime, not imported), which also lets tests drive this with a stand-in.
import { EYE_HEIGHT_M, lookStep, moveWithCollision, smoothHeight, stepVector } from './walk.js';

const KEYS = { KeyW: 'forward', ArrowUp: 'forward', KeyS: 'back', ArrowDown: 'back', KeyA: 'left', ArrowLeft: 'left', KeyD: 'right', ArrowRight: 'right', ShiftLeft: 'run', ShiftRight: 'run' };
const isTyping = (t) => !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable);

/** collision: CollisionIndex | null. heightAt(lon, lat) -> metres or null (the loaded elevation data), used when the globe has no mesh under the player yet.
 *  onMove({ lon, lat }) fires as the player moves (the component uses it to load buildings around the player). Returns { start, stop, active, setAxis, pose }. */
export function createWalkController({ Cesium, viewer, collision = null, heightAt = () => null, onMove = () => {}, now = () => performance.now(), win = window }) {
  const scene = viewer.scene, canvas = viewer.canvas; let st = null;

  const groundHeight = (lon, lat) => {
    let h = null;
    try { const g = scene.globe.getHeight(Cesium.Cartographic.fromDegrees(lon, lat)); if (typeof g === 'number' && Number.isFinite(g)) h = g; } catch { /* globe not ready */ }
    if (h == null) { const e = heightAt(lon, lat); if (typeof e === 'number' && Number.isFinite(e)) h = e; }
    return h;
  };
  const place = () => viewer.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(st.pos.lon, st.pos.lat, st.eye), orientation: { heading: st.heading, pitch: st.pitch, roll: 0 } });

  function frame() {
    if (!st) return;
    const t = now(), dt = Math.min((t - st.last) / 1000, 0.25); st.last = t;
    const v = stepVector(st.heading, st.input, dt);
    if (v.dEast || v.dNorth) { st.pos = moveWithCollision(collision, st.pos, v.dEast, v.dNorth); onMove({ ...st.pos }); }
    const g = groundHeight(st.pos.lon, st.pos.lat); if (g != null) st.ground = g;
    if (st.ground != null) st.eye = smoothHeight(st.eye, st.ground + EYE_HEIGHT_M, dt);
    place();
  }
  const keyEvt = (down) => (e) => {
    const a = KEYS[e.code]; if (!a || isTyping(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
    st.keys[a] = down; st.input[a] = down || !!st.touch[a]; e.preventDefault();
  };
  const onKeyDown = (e) => st && keyEvt(true)(e), onKeyUp = (e) => st && keyEvt(false)(e);
  const onDown = (e) => { if (!st) return; st.drag = { id: e.pointerId, x: e.clientX, y: e.clientY }; try { canvas.setPointerCapture?.(e.pointerId); } catch { /* not capturable */ } };
  const onPointerMove = (e) => {
    if (!st || !st.drag || st.drag.id !== e.pointerId) return;
    const l = lookStep({ heading: st.heading, pitch: st.pitch }, e.clientX - st.drag.x, e.clientY - st.drag.y); st.heading = l.heading; st.pitch = l.pitch; st.drag.x = e.clientX; st.drag.y = e.clientY;
  };
  const onUp = (e) => { if (st && st.drag && st.drag.id === e.pointerId) st.drag = null; };
  const onBlur = () => { if (st) { st.keys = {}; st.input = { ...st.touch }; } };          // releasing focus mid-step must not leave you walking

  function start({ lon, lat, heading = 0 }) {
    if (st) return; const cam = viewer.camera;
    st = { pos: { lon, lat }, heading, pitch: (-5 * Math.PI) / 180, eye: null, ground: null, last: now(), keys: {}, touch: {}, input: {}, drag: null,
      saved: { inputs: scene.screenSpaceCameraController.enableInputs, mode: scene.requestRenderMode } };
    const g = groundHeight(lon, lat); st.ground = g; st.eye = g != null ? g + EYE_HEIGHT_M : (cam.positionCartographic?.height ?? 100);
    scene.screenSpaceCameraController.enableInputs = false;       // the normal orbit/zoom controls would fight the walking camera
    scene.requestRenderMode = false;                              // render every frame while walking
    win.addEventListener('keydown', onKeyDown); win.addEventListener('keyup', onKeyUp); win.addEventListener('blur', onBlur);
    canvas.addEventListener('pointerdown', onDown); canvas.addEventListener('pointermove', onPointerMove); canvas.addEventListener('pointerup', onUp); canvas.addEventListener('pointercancel', onUp);
    st.remove = scene.preRender.addEventListener(frame); place(); onMove({ ...st.pos });
  }
  /** Leaves walk mode. The camera rises to a hovering view above where you stood, so the normal controls make sense again. */
  function stop() {
    if (!st) return; const s = st; st = null;
    win.removeEventListener('keydown', onKeyDown); win.removeEventListener('keyup', onKeyUp); win.removeEventListener('blur', onBlur);
    canvas.removeEventListener('pointerdown', onDown); canvas.removeEventListener('pointermove', onPointerMove); canvas.removeEventListener('pointerup', onUp); canvas.removeEventListener('pointercancel', onUp);
    try { s.remove && s.remove(); } catch { /* already removed */ }
    scene.screenSpaceCameraController.enableInputs = s.saved.inputs; scene.requestRenderMode = s.saved.mode;
    try { viewer.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(s.pos.lon, s.pos.lat, (s.ground ?? 0) + 120), orientation: { heading: s.heading, pitch: (-35 * Math.PI) / 180, roll: 0 } }); } catch { /* viewer gone */ }
    scene.requestRender?.();
  }
  /** On-screen touch pad: value 0..1 (1 = pressed), same axes as the keys. */
  function setAxis(name, value) { if (!st) return; st.touch[name] = value; st.input[name] = value || !!st.keys[name]; }
  return { start, stop, setAxis, get active() { return !!st; }, pose: () => (st ? { ...st.pos, heading: st.heading, pitch: st.pitch, eye: st.eye } : null) };
}
