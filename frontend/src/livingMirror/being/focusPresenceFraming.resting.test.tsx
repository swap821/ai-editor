import { act } from 'react';
import { _roots, advance, createRoot, extend, type RootState } from '@react-three/fiber';
import { GLTFLoader, type OrbitControls } from 'three-stdlib';
import * as THREE from 'three';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import CortexEngine from '../../superbrain/core/CortexEngine';
import PresenceViewport from '../../superbrain/components/canvas/PresenceViewport';
import { SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import {
  __resetTabStoreForTests,
  focusWorkspace,
  getTabStoreSnapshot,
  setMaterializedTabLifecycle,
  showContentSurface,
} from '../../superbrain/lib/tabStore';
import { __resetSpineFusionForTests } from '../../superbrain/lib/spineFusionBus';
const fixture = vi.hoisted(() => ({ source: null as THREE.Group | null, withBackdrop: false, withWorkspaces: false }));
vi.mock('../../superbrain/lib/brainScene', () => ({ preloadBrainScene() {}, useBrainScene: () => fixture.source }));
// Real protected GLB, point sampling/fused spine, body transforms, Drei camera /
// OrbitControls and projection run. Only unrelated scene content and WebGL are
// replaced. This is CPU silhouette/layout proof, not shader or hardware proof.
vi.mock('../../superbrain/components/canvas/NodeLattice', () => ({ default: () => null }));
vi.mock('../../superbrain/components/canvas/MemoryHalo', () => ({ default: () => null }));
vi.mock('../../superbrain/components/canvas/MaterializationLayer', async () => {
  const actual = await vi.importActual<typeof import('../../superbrain/components/canvas/MaterializationLayer')>(
    '../../superbrain/components/canvas/MaterializationLayer');
  return { default: (props: Parameters<typeof actual.default>[0]) => fixture.withWorkspaces ? <actual.default {...props} /> : null };
});
vi.mock('@react-three/drei', async original => ({
  ...await original<typeof import('@react-three/drei')>(),
  Text: ({ children }: { children: string }) => <group name={`text:${children}`} />,
}));
vi.mock('../../superbrain/components/canvas/CosmicBackground', async () => {
  const actual = await vi.importActual<typeof import('../../superbrain/components/canvas/CosmicBackground')>(
    '../../superbrain/components/canvas/CosmicBackground');
  return { default: (props: Parameters<typeof actual.default>[0]) => fixture.withBackdrop ? <actual.default {...props} /> : null };
});
vi.mock('../../superbrain/components/canvas/BodySpeech', () => ({ default: () => null }));
vi.mock('../../superbrain/components/canvas/PostFX', () => ({ default: () => null }));
extend({ Group: THREE.Group, Points: THREE.Points, Mesh: THREE.Mesh, Color: THREE.Color,
  PerspectiveCamera: THREE.PerspectiveCamera, BufferGeometry: THREE.BufferGeometry,
  SphereGeometry: THREE.SphereGeometry, TorusGeometry: THREE.TorusGeometry,
  MeshBasicMaterial: THREE.MeshBasicMaterial, MeshStandardMaterial: THREE.MeshStandardMaterial, PointsMaterial: THREE.PointsMaterial,
  AmbientLight: THREE.AmbientLight, DirectionalLight: THREE.DirectionalLight, PointLight: THREE.PointLight,
  LineSegments: THREE.LineSegments, PlaneGeometry: THREE.PlaneGeometry, BoxGeometry: THREE.BoxGeometry,
  TubeGeometry: THREE.TubeGeometry, CylinderGeometry: THREE.CylinderGeometry, ShapeGeometry: THREE.ShapeGeometry,
  LineBasicMaterial: THREE.LineBasicMaterial, ShaderMaterial: THREE.ShaderMaterial });
beforeAll(async () => {
  const { readFile } = await vi.importActual<{ readFile: (path: string) => Promise<Uint8Array> }>('node:fs/promises');
  const bytes = await readFile('public/models/brain.glb');
  const loader = new GLTFLoader();
  loader.register(() => ({ name: 'KHR_materials_pbrSpecularGlossiness', beforeRoot: () => Promise.resolve() }));
  // Copy Node's Buffer into the test realm's ArrayBuffer for GLTFLoader's
  // instanceof check; the protected binary itself is read-only.
  const binary = new Uint8Array(bytes.length); binary.set(bytes);
  fixture.source = (await loader.parseAsync(binary.buffer, '')).scene;
});
beforeEach(() => {
  fixture.withBackdrop = false;
  fixture.withWorkspaces = false;
  __resetTabStoreForTests(); __resetSpineFusionForTests();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    clearRect() {}, fillText() {},
  } as unknown as CanvasRenderingContext2D);
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: true }));
  SCENE_UNIFORMS.uTime.value = 0; SCENE_UNIFORMS.uBreath.value = 0.5;
  SCENE_UNIFORMS.uArrival.value = 0; SCENE_UNIFORMS.uAwaken.value = 0;
  SCENE_UNIFORMS.uHold.value = 0; // isolate the shared leaf after actual hold/Stop scenarios
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); __resetTabStoreForTests(); __resetSpineFusionForTests(); });
// The onscreen-only fit passes while a real waiting card still covers the
// cortex. Exercise the actual protected GLB/body/layer/current camera together;
// only font shaping and WebGL are substituted, not placement or anatomy.
// Native1280x900 Conversation: waiting slabs overlap one another and the
// fused roots because a head-only, per-card correction shares no row budget.
// Exercise the same engine/layer and every painted vertex, not solver bounds.
it.each([false, true].flatMap(reduced => [false, true].flatMap(expert =>
  [false, true].flatMap(focus => [0, 1, 3, 12].map(workCount => ({ reduced, expert, focus, workCount })))))) (
  'keeps desktop resting work separate from full anatomy and other work; reduced=$reduced expert=$expert Focus=$focus work=$workCount', async ({ reduced, expert, focus, workCount }) => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  fixture.withWorkspaces = workCount > 0;
  const tabs = Array.from({ length: workCount }, (_, seat) => {
    const tab = showContentSurface({ filepath: `desktop-rest-${seat}.txt`, language: 'text', code: `saved desktop work ${seat}` }, { seatIndex: seat });
    setMaterializedTabLifecycle(tab.id, 'live'); return tab;
  });
  focusWorkspace(null);
  const host = document.createElement('div'); host.className = 'lm-app';
  host.dataset.working = 'false'; host.dataset.beingFocus = String(focus);
  host.dataset.experienceMode = expert ? 'expert' : 'beginner';
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const header = document.createElement('header'); header.className = 'lm-header';
  const mode = document.createElement('div'); mode.className = 'gagos-experience-mode';
  const chat = document.createElement('div'); chat.className = 'gagos-chat';
  const canvas = document.createElement('canvas'); host.append(pane, header, mode, chat, canvas); document.body.append(host);
  // Native1280x900 Focus is full-width. Expert retains its144px header
  // band; Guided's marker still covers the stage and its live control rows.
  // Retained results must not shrink the same being in either mode.
  const stage = new DOMRect(0, 61, 1280, 839), anatomyPane = focus
    ? (expert ? new DOMRect(0, 205, 1280, 695) : stage) : new DOMRect(448, 61, 832, 839);
  const clearTop = focus ? (expert ? 217 : 211) : 137;
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(stage);
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(anatomyPane);
  vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(new DOMRect(28, 81, 1224, focus && expert ? 60.796875 : 44));
  vi.spyOn(mode, 'getBoundingClientRect').mockReturnValue(focus && expert
    ? new DOMRect(411.78125, 79, 378.15625, 62) : new DOMRect(28, 137, 369.578125, 62));
  vi.spyOn(chat, 'getBoundingClientRect').mockReturnValue(focus
    ? new DOMRect(832, 719.859375, 420, 162.140625) : new DOMRect(28, 217, 390, 453));
  // These are independently observed painted controls, not fit-owner bounds.
  // Guided's wrapped status is taller; waiting work must clear both versions
  // and the draft composer without being hidden or shrinking the anatomy.
  const paintedControls: THREE.Box2[] = [];
  if (focus) {
    const status = document.createElement('div'); status.className = 'gagos-status';
    const notice = document.createElement('div'); notice.className = 'lm-connection';
    host.append(status, notice);
    vi.spyOn(status, 'getBoundingClientRect').mockReturnValue(expert
      ? new DOMRect(28, 678, 273.484375, 44) : new DOMRect(28, 640.40625, 369.59375, 81.59375));
    vi.spyOn(notice, 'getBoundingClientRect').mockReturnValue(expert
      ? new DOMRect(28, 173, 360, 75.328125) : new DOMRect(28, 173, 360, 54.734375));
    for (const element of [chat, status, notice]) {
      const rect = element.getBoundingClientRect();
      paintedControls.push(new THREE.Box2(new THREE.Vector2(rect.left, rect.top), new THREE.Vector2(rect.right, rect.bottom)));
    }
  }
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width: stage.width, height: stage.height, top: 0, left: 0 } });
  try {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={{
      phase: 'resting', taskState: 'idle', coherence: 'fresh', motion: 'calm',
      cortex: { posture: 'rest' }, verification: { state: 'none' }, membrane: { state: 'clear' },
    }} />); });
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    const controls = store.getState().controls as unknown as OrbitControls;
    const scene = store.getState().scene;
    let body!: THREE.Points;
    scene.traverse(object => { if (object instanceof THREE.Points && object.geometry.getAttribute('aBand')) body = object; });
    const geometry = body.geometry, positions = geometry.getAttribute('position');
    const point = new THREE.Vector3(), pixel = new THREE.Vector2();
    const projectionView = new THREE.Matrix4(), projectionWorld = new THREE.Matrix4();
    let time = 0;
    const frames = (count: number) => {
      for (let tick = 0; tick < count; tick++) { time += 1 / 60; act(() => advance(time, false, store.getState())); }
    };
    const checkClearance = () => {
      scene.updateMatrixWorld(true); camera.updateMatrixWorld();
      projectionView.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
      const slabs: THREE.Box2[] = [];
      scene.traverse(object => {
        if (!(object instanceof THREE.Mesh) || object.geometry.type !== 'ExtrudeGeometry') return;
        for (let owner: THREE.Object3D | null = object; owner; owner = owner.parent) if (!owner.visible) return;
        const slab = new THREE.Box2(), vertices = object.geometry.getAttribute('position');
        projectionWorld.multiplyMatrices(projectionView, object.matrixWorld);
        let slabFinite = true, slabDepth = 0;
        for (let vertex = 0; vertex < vertices.count; vertex++) {
          point.fromBufferAttribute(vertices, vertex).applyMatrix4(projectionWorld);
          slabFinite &&= Number.isFinite(point.x + point.y + point.z);
          slabDepth = Math.max(slabDepth, Math.abs(point.z));
          slab.expandByPoint(pixel.set((point.x + 1) * stage.width / 2, stage.top + (1 - point.y) * stage.height / 2));
        }
        expect(slabFinite, 'every painted slab vertex is finite').toBe(true);
        expect(slabDepth, 'every painted slab vertex stays inside clip depth').toBeLessThan(1);
        const size = slab.getSize(new THREE.Vector2());
        expect(size.x).toBeGreaterThan(0); expect(size.y).toBeGreaterThan(0);
        slabs.push(slab);
      });
      expect(slabs).toHaveLength(workCount);
      projectionWorld.multiplyMatrices(projectionView, body.matrixWorld);
      let covered = 0, controlCovered = 0;
      const anatomy = new THREE.Box2();
      let finite = true, depth = 0;
      for (let vertex = 0; vertex < positions.count; vertex++) {
        point.fromBufferAttribute(positions, vertex).applyMatrix4(projectionWorld);
        pixel.set((point.x + 1) * stage.width / 2, stage.top + (1 - point.y) * stage.height / 2);
        finite &&= Number.isFinite(point.x + point.y + point.z); depth = Math.max(depth, Math.abs(point.z));
        anatomy.expandByPoint(pixel);
        if (slabs.some(slab => slab.containsPoint(pixel))) covered++;
        if (paintedControls.some(control => control.containsPoint(pixel))) controlCovered++;
      }
      expect.soft(covered, JSON.stringify({ time, azimuth: controls.getAzimuthalAngle(), anatomy, slabs })).toBe(0);
      expect.soft(controlCovered, 'painted controls must not cover any anatomy vertex').toBe(0);
      expect(finite).toBe(true); expect(depth).toBeLessThan(1);
      expect.soft(anatomy.min.x).toBeGreaterThanOrEqual(anatomyPane.left + 12);
      expect.soft(anatomy.max.x).toBeLessThanOrEqual(anatomyPane.right - 12);
      expect.soft(anatomy.min.y).toBeGreaterThanOrEqual(clearTop);
      expect.soft(anatomy.max.y).toBeLessThanOrEqual(888);
      for (let index = 0; index < slabs.length; index++) {
        const slab = slabs[index];
        expect.soft(slab.min.x).toBeGreaterThanOrEqual(anatomyPane.left + 12);
        expect.soft(slab.max.x).toBeLessThanOrEqual(anatomyPane.right - 12);
        expect.soft(slab.min.y).toBeGreaterThanOrEqual(clearTop);
        expect.soft(slab.max.y).toBeLessThanOrEqual(anatomyPane.bottom - 12);
        for (const control of paintedControls) expect.soft(slab.intersectsBox(control), 'waiting work must clear painted controls').toBe(false);
        for (const other of slabs.slice(index + 1)) expect.soft(slab.intersectsBox(other)).toBe(false);
      }
    };
    frames(360); checkClearance();
    expect(body.parent!.scale.x).toBeCloseTo(1, 5);
    const autoRotate = controls.autoRotate; controls.autoRotate = false;
    for (const azimuth of [0, 0.7, 2.2, 4.5]) {
      controls.setAzimuthalAngle(azimuth);
      let angularError = Infinity;
      for (let tick = 0; tick < 256 && angularError > 1e-7; tick++) {
        controls.update(); const difference = controls.getAzimuthalAngle() - azimuth;
        angularError = Math.abs(Math.atan2(Math.sin(difference), Math.cos(difference)));
      }
      expect(angularError).toBeLessThan(1e-7); frames(1); checkClearance();
    }
    controls.autoRotate = autoRotate;
    expect(positions.count).toBe(51000); expect(body.geometry).toBe(geometry);
    expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
    expect(getTabStoreSnapshot().focusId).toBeNull();
    expect(getTabStoreSnapshot().tabs.map(tab => [tab.id, tab.content?.code])).toEqual(tabs.map(tab => [tab.id, tab.content?.code]));
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});

it.each([false, true])('remeasures desktop resting Focus controls without replacing owners; Expert=%s', async expert => {
  const tab = showContentSurface({ filepath: 'retained-focus.txt', language: 'text', code: 'keep the complete result' }, { seatIndex: 1 });
  setMaterializedTabLifecycle(tab.id, 'live'); focusWorkspace(null);
  const host = document.createElement('div'); host.className = 'lm-app';
  host.dataset.working = 'false'; host.dataset.beingFocus = 'true';
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const status = document.createElement('div'); status.className = 'gagos-status';
  const notice = document.createElement('div'); notice.className = 'lm-connection';
  const chat = document.createElement('div'); chat.className = 'gagos-chat';
  const canvas = document.createElement('canvas'); host.append(pane, status, notice, chat, canvas); document.body.append(host);
  const stage = new DOMRect(0, 61, 1280, 839);
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(stage);
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(expert ? new DOMRect(0, 205, 1280, 695) : stage);
  let statusTop = expert ? 678 : 640.40625, noticeHeight = expert ? 75.328125 : 54.734375;
  const statusRead = vi.spyOn(status, 'getBoundingClientRect').mockImplementation(() => new DOMRect(28, statusTop, 369.59375, 722 - statusTop));
  vi.spyOn(notice, 'getBoundingClientRect').mockImplementation(() => new DOMRect(28, 173, 360, noticeHeight));
  vi.spyOn(chat, 'getBoundingClientRect').mockReturnValue(new DOMRect(832, 719.859375, 420, 162.140625));
  const observers = new Map<ResizeObserverCallback, Set<Element>>();
  vi.stubGlobal('ResizeObserver', class {
    private targets = new Set<Element>();
    constructor(callback: ResizeObserverCallback) { observers.set(callback, this.targets); }
    observe(target: Element) { this.targets.add(target); }
    unobserve(target: Element) { this.targets.delete(target); }
    disconnect() { for (const [callback, targets] of observers) if (targets === this.targets) observers.delete(callback); }
  });
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const camera = new THREE.PerspectiveCamera(), fitRef = { current: false }, workPaneRef = { current: false };
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera, frameloop: 'never', size: { width: 1280, height: 839, top: 0, left: 0 } });
  const notify = (element: Element) => {
    let notified = 0;
    for (const [callback, targets] of observers) if (targets.has(element)) {
      callback([{ target: element, contentRect: element.getBoundingClientRect(), borderBoxSize: [], contentBoxSize: [], devicePixelContentBoxSize: [] }], {} as ResizeObserver); notified++;
    }
    expect(notified).toBeGreaterThan(0);
  };
  try {
    await act(async () => { root.render(<PresenceViewport phoneFocusRef={fitRef} workPaneRef={workPaneRef} />); });
    const assertClear = () => {
      const view = camera.view!;
      expect(view.enabled).toBe(true);
      const top = stage.top - view.offsetY, bottom = top + view.fullHeight;
      expect(top).toBeGreaterThanOrEqual(notice.getBoundingClientRect().bottom + 12);
      expect(bottom).toBeLessThanOrEqual(status.getBoundingClientRect().top - 12);
      expect(bottom).toBeLessThanOrEqual(chat.getBoundingClientRect().top - 12);
      expect(view.fullWidth).toBe(1280); expect(fitRef.current).toBe(true); expect(workPaneRef.current).toBe(true);
    };
    assertClear();
    const reads = statusRead.mock.calls.length;
    for (let tick = 1; tick <= 60; tick++) act(() => advance(tick / 60, false, store.getState()));
    expect(statusRead.mock.calls).toHaveLength(reads); // no per-frame DOM reads
    statusTop = 590;
    act(() => notify(status)); assertClear();
    noticeHeight = 132;
    act(() => notify(notice)); assertClear();
    const usable = { ...camera.view };
    // No drawable band: preserve the last valid camera while controls win.
    statusTop = 300;
    act(() => notify(status)); expect(camera.view).toEqual(usable);
    statusTop = 590;
    act(() => notify(status)); assertClear();
    expect(store.getState().camera).toBe(camera); expect(store.getState().internal.priority).toBe(0);
    expect(getTabStoreSnapshot().focusId).toBeNull();
    expect(getTabStoreSnapshot().tabs.map(result => [result.id, result.content?.code])).toEqual([[tab.id, 'keep the complete result']]);
    await act(async () => { root.render(null); });
    expect(observers.size).toBe(0); expect(camera.view?.enabled).toBe(false);
    expect(fitRef.current).toBe(false); expect(workPaneRef.current).toBe(false);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});

// The CSS breakpoint is viewport-wide, while its renderer may lose10px to a
// native fixture scrollbar. The phone-Focus branch must not replace this
// existing right-side presence pane or leave a stale whole-stage projection.
it.each([false, true])('keeps short resting Focus anatomy in its CSS-owned pane at a758px canvas; reduced=%s', async reduced => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  const host = document.createElement('div'); host.className = 'lm-app';
  host.dataset.working = 'false'; host.dataset.beingFocus = 'true';
  host.style.setProperty('--lm-short-rest-presence', '1');
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const header = document.createElement('header'); header.className = 'lm-header';
  const chat = document.createElement('div'); chat.className = 'gagos-chat';
  const notice = document.createElement('div'); notice.className = 'lm-connection';
  const canvas = document.createElement('canvas'); host.append(pane, header, chat, notice, canvas); document.body.append(host);
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(new DOMRect(394.15625, 64, 351.84375, 284));
  vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(new DOMRect(28, 8, 702, 44));
  vi.spyOn(chat, 'getBoundingClientRect').mockReturnValue(new DOMRect(28, 168, 350.15625, 56));
  vi.spyOn(notice, 'getBoundingClientRect').mockReturnValue(new DOMRect(28, 298, 350.15625, 54));
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 758, 360));
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width: 758, height: 360, top: 0, left: 0 } });
  try {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={{
      phase: 'resting', taskState: 'idle', coherence: 'fresh', motion: 'calm',
      cortex: { posture: 'rest' }, verification: { state: 'none' }, membrane: { state: 'clear' },
    }} />); });
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    const controls = store.getState().controls;
    let body!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points) body = object; });
    const geometry = body.geometry, positions = geometry.getAttribute('position');
    const point = new THREE.Vector3(), box = new THREE.Box2(), pixel = new THREE.Vector2();
    for (let tick = 1; tick <= 360; tick++) {
      act(() => advance(tick / 60, false, store.getState()));
      if (tick < 180 || tick % 90 !== 0) continue;
      store.getState().scene.updateMatrixWorld(true); camera.updateMatrixWorld(); box.makeEmpty();
      let finite = true, depth = 0;
      for (let vertex = 0; vertex < positions.count; vertex++) {
        point.fromBufferAttribute(positions, vertex).applyMatrix4(body.matrixWorld).project(camera);
        finite &&= Number.isFinite(point.x + point.y + point.z); depth = Math.max(depth, Math.abs(point.z));
        box.expandByPoint(pixel.set((point.x + 1) * 379, (1 - point.y) * 180));
      }
      expect(finite).toBe(true); expect(depth).toBeLessThan(1);
      expect.soft(box.min.x).toBeGreaterThanOrEqual(394.15625); expect.soft(box.max.x).toBeLessThanOrEqual(746);
      expect.soft(box.min.y).toBeGreaterThanOrEqual(64); expect.soft(box.max.y).toBeLessThanOrEqual(348);
    }
    expect(positions.count).toBe(51000); expect(body.geometry).toBe(geometry);
    expect(camera.view).toMatchObject({ fullWidth: 351.84375, fullHeight: 284, offsetX: -394.15625, offsetY: -64 });
    expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
    host.dataset.beingFocus = 'false'; window.dispatchEvent(new Event('resize'));
    act(() => advance(7, false, store.getState()));
    expect(camera.view).toMatchObject({ fullWidth: 351.84375, fullHeight: 284, offsetX: -394.15625, offsetY: -64 });
    expect(getTabStoreSnapshot().tabs).toHaveLength(0);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});

it.each([false, true])('keeps ordinary active desktop anatomy below measured controls; reduced motion=%s', async reduced => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  const tab = showContentSurface({ filepath: 'fixture/hello.py', language: 'python', code: 'print("hello")' }, { seatIndex: 2 });
  setMaterializedTabLifecycle(tab.id, 'live');
  // Native1440x900 fixture: app starts60.8px down; these rectangles are
  // relative to its839.2px full-stage canvas, not a guessed viewport cap.
  const host = document.createElement('div'); host.className = 'lm-app';
  host.dataset.working = 'true'; host.dataset.beingFocus = 'false';
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const header = document.createElement('header'); header.className = 'lm-header';
  const mode = document.createElement('div'); mode.className = 'gagos-experience-mode';
  const canvas = document.createElement('canvas');
  host.append(pane, header, mode, canvas); document.body.append(host);
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 460.8, 839.2));
  vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(new DOMRect(28, 20, 1384, 44));
  let modeHeight = 61.2;
  const modeRead = vi.spyOn(mode, 'getBoundingClientRect').mockImplementation(() => new DOMRect(28, 76, 368.7625, modeHeight));
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 1440, 839.2));
  const observers = new Map<ResizeObserverCallback, Set<Element>>();
  vi.stubGlobal('ResizeObserver', class {
    private targets = new Set<Element>();
    constructor(callback: ResizeObserverCallback) { observers.set(callback, this.targets); }
    observe(target: Element) { this.targets.add(target); }
    unobserve(target: Element) { this.targets.delete(target); }
    disconnect() { for (const [callback, targets] of observers) if (targets === this.targets) observers.delete(callback); }
  });
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width: 1440, height: 839.2, top: 0, left: 0 } });
  try {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={{
      phase: 'resting', taskState: 'done-unverified', coherence: 'coherent', motion: 'breathe',
      cortex: { posture: 'unverified' }, verification: { state: 'unverified' }, membrane: { state: 'clear' },
    }} />); });
    for (let tick = 1; tick <= 180; tick++) act(() => advance(tick / 60, false, store.getState()));
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    const controls = store.getState().controls as unknown as OrbitControls;
    let body!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points) body = object; });
    const geometry = body.geometry, positions = geometry.getAttribute('position');
    const firstAngle = controls.getAzimuthalAngle();
    const point = new THREE.Vector3();
    const bounds = new THREE.Box2(), pixel = new THREE.Vector2();
    const assertFits = (top: number) => {
      store.getState().scene.updateMatrixWorld(true); camera.updateMatrixWorld(); bounds.makeEmpty();
      let finite = true, depth = 0;
      for (let vertex = 0; vertex < positions.count; vertex++) {
        point.fromBufferAttribute(positions, vertex).applyMatrix4(body.matrixWorld).project(camera);
        finite &&= Number.isFinite(point.x + point.y + point.z); depth = Math.max(depth, Math.abs(point.z));
        bounds.expandByPoint(pixel.set((point.x + 1) * 720, (1 - point.y) * 419.6));
      }
      expect(finite).toBe(true); expect(depth).toBeLessThan(1);
      expect.soft(bounds.min.x).toBeGreaterThanOrEqual(0);
      expect.soft(bounds.max.x).toBeLessThanOrEqual(460.8);
      expect.soft(bounds.min.y).toBeGreaterThanOrEqual(top);
      expect.soft(bounds.max.y).toBeLessThanOrEqual(839.2);
    };
    expect.soft(camera.view).toMatchObject({ fullWidth: 460.8, fullHeight: 690, offsetX: 0, offsetY: -149.2 });
    const layoutReads = modeRead.mock.calls.length;
    for (let tick = 181; tick <= 540; tick++) {
      act(() => advance(tick / 60, false, store.getState()));
      if (tick % 120 === 0) assertFits(149.2);
    }
    expect(modeRead.mock.calls).toHaveLength(layoutReads); // observer-owned, not per-frame layout reads
    expect(controls.getAzimuthalAngle()).toBeCloseTo(firstAngle, 10);
    expect(controls.autoRotate).toBe(false);
    expect(controls.enabled).toBe(true);
    // Wrapped/enlarged controls retarget this same camera without moving work.
    modeHeight = 131.2;
    let notified = 0;
    for (const [callback, targets] of observers) if (targets.has(mode)) {
      callback([{ target: mode, contentRect: new DOMRect(28, 76, 368.7625, modeHeight),
        borderBoxSize: [], contentBoxSize: [], devicePixelContentBoxSize: [] }], {} as ResizeObserver); notified++;
    }
    expect(notified).toBeGreaterThan(0);
    for (let tick = 541; tick <= 720; tick++) act(() => advance(tick / 60, false, store.getState()));
    expect.soft(camera.view).toMatchObject({ fullWidth: 460.8, fullHeight: 620, offsetX: 0, offsetY: -219.2 });
    assertFits(219.2);
    // Selected reading steadies idle motion, not explicit scene inspection.
    // Preserve the ordinary desktop's actual protected-anatomy fit through
    // achieved side/rear views, rather than depending on a small idle arc.
    for (const azimuth of [0, 0.7, 2.2, 4.5]) {
      controls.setAzimuthalAngle(azimuth);
      let angularError = Infinity;
      for (let tick = 0; tick < 256 && angularError > 1e-7; tick++) {
        controls.update();
        const difference = controls.getAzimuthalAngle() - azimuth;
        angularError = Math.abs(Math.atan2(Math.sin(difference), Math.cos(difference)));
      }
      expect(angularError).toBeLessThan(1e-7);
      act(() => advance(12 + (azimuth + 1) / 10, false, store.getState()));
      assertFits(219.2);
    }
    expect(modeRead.mock.calls).toHaveLength(layoutReads + 1); // only the explicit resize measurement
    expect(body.geometry).toBe(geometry); expect(positions.count).toBe(51000);
    expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
    expect(store.getState().internal.priority).toBe(0);
    host.dataset.working = 'false'; window.dispatchEvent(new Event('resize'));
    act(() => advance(13, false, store.getState()));
    // Returning to ordinary rest keeps the measured header/mode clearance;
    // it no longer restores the old full-height projection behind controls.
    expect(camera.view).toMatchObject({ fullWidth: 460.8, fullHeight: 620, offsetX: 0, offsetY: -219.2 });
    await act(async () => { root.render(null); });
    expect(camera.view?.enabled).toBe(false); expect(observers.size).toBe(0);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});
