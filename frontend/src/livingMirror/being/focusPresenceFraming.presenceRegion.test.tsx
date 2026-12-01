import { act } from 'react';
import { _roots, advance, createRoot, extend, type RootState } from '@react-three/fiber';
import { GLTFLoader, type OrbitControls } from 'three-stdlib';
import * as THREE from 'three';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import CortexEngine from '../../superbrain/core/CortexEngine';
import { SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import {
  __resetTabStoreForTests,
  focusWorkspace,
  getTabStoreSnapshot,
  setMaterializedTabLifecycle,
  showContentSurface,
} from '../../superbrain/lib/tabStore';
import { __resetSpineFusionForTests, getCortexAnchor } from '../../superbrain/lib/spineFusionBus';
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
it.each([
  { width: 390, height: 844, chatTop: 710 },
  { width: 320, height: 568, chatTop: 434 },
  { width: 390, height: 844, chatTop: 644, noticeHeight: 112 },
  // Independently recorded native active-Focus rectangles, expanded work.
  { width: 390, height: 844, chatTop: 628, activePane: [0, 164, 390, 168] },
  { width: 320, height: 568, chatTop: 364, activePane: [0, 164, 320, 86] },
  { width: 1280, height: 720, chatTop: 524, activePane: [0, 144, 409.609375, 576] },
  { width: 768, height: 521, chatTop: 323, activePane: [0, 144, 245.765625, 377] },
  { width: 900, height: 720, chatTop: 488, activePane: [0, 144, 288, 576] },
  { width: 1199, height: 720, chatTop: 488, activePane: [0, 144, 383.6875, 576] },
  // The native fixture has a shorter containing app, not a full-height phone.
  // Two independent admitted content records exercise real orchestration;
  // the native result plus History panel is not two materialized content tabs.
  { width: 398, height: 700, chatTop: 474, activePane: [0, 164, 398, 104.6], workspaceCount: 2, beingFocus: false },
  { width: 390, height: 844, chatTop: 628, activePane: [0, 164, 390, 168], workspaceCount: 2, beingFocus: true },
  // Recorded repaired Guided pane, with and without the actual Focus policy.
  { width: 398, height: 700, chatTop: 474, activePane: [0, 118, 398, 150.6], workspaceCount: 2, beingFocus: false },
  { width: 398, height: 700, chatTop: 474, activePane: [0, 118, 398, 150.6], workspaceCount: 2, beingFocus: true },
])('keeps the real fused body in the control-free presence region at $width × $height', async ({ width, height, chatTop, noticeHeight = 74.75, activePane, workspaceCount = 0, beingFocus = true }) => {
  // In one recorded Guided two-content case, mount the real backdrop too:
  // its projected focus must land on the actual protected cortical points.
  fixture.withBackdrop = activePane?.[1] === 118 && !beingFocus;
  for (let index = 0; index < workspaceCount; index++) {
    const tab = showContentSurface({ filepath: index ? 'gagos://history' : 'fixture/hello.py', language: 'text', code: 'retained work' }, { seatIndex: index + 2 });
    setMaterializedTabLifecycle(tab.id, 'live');
  }
  const host = document.createElement('div'); host.className = 'lm-app'; host.dataset.beingFocus = String(beingFocus);
  const marker = document.createElement('div'); marker.className = 'lm-scene';
  const header = document.createElement('header'); header.className = 'lm-header';
  const mode = document.createElement('div'); mode.className = 'gagos-experience-mode';
  const notice = document.createElement('div'); notice.className = 'lm-connection';
  const chat = document.createElement('div'); chat.className = 'gagos-chat';
  const canvas = document.createElement('canvas');
  if (activePane) host.dataset.working = 'true';
  const resizeCallbacks = new Map<ResizeObserverCallback, Set<Element>>();
  vi.stubGlobal('ResizeObserver', class {
    private targets = new Set<Element>();
    constructor(private callback: ResizeObserverCallback) { resizeCallbacks.set(callback, this.targets); }
    observe(target: Element) { this.targets.add(target); }
    unobserve(target: Element) { this.targets.delete(target); }
    disconnect() { resizeCallbacks.delete(this.callback); }
  });
  host.append(marker, header, mode, notice, chat, canvas); document.body.append(host);
  let paneBounds = activePane ? new DOMRect(...activePane) : new DOMRect(0, 0, width, height);
  const paneRect = vi.spyOn(marker, 'getBoundingClientRect').mockImplementation(() => paneBounds);
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, width, height));
  vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(new DOMRect(16, 64, width - 32, 42));
  vi.spyOn(mode, 'getBoundingClientRect').mockReturnValue(new DOMRect(70, 12, 240, 54));
  let noticeBounds = new DOMRect(12, activePane ? height - 82 : 124, width - 24, noticeHeight);
  let chatBounds = new DOMRect(12, chatTop, width - 24, 122);
  const noticeRect = vi.spyOn(notice, 'getBoundingClientRect').mockImplementation(() => noticeBounds);
  vi.spyOn(chat, 'getBoundingClientRect').mockImplementation(() => chatBounds);
  const root = createRoot(canvas); const store = _roots.get(canvas)!.store;
  const renderer = { domElement: canvas, getPixelRatio: () => 1, render() {}, setSize() {}, setPixelRatio() {},
    getCurrentViewport: (target: THREE.Vector4) => target.set(0, 0, width, height) } as unknown as RootState['gl'];
  await root.configure({ gl: renderer, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width, height, left: 0, top: 0 } });
  try {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" />); });
    const measuredReads = noticeRect.mock.calls.length;
    const paneReads = paneRect.mock.calls.length;
    for (let tick = 1; tick <= 180; tick++) act(() => advance(tick / 60, false, store.getState()));
    expect(noticeRect.mock.calls).toHaveLength(measuredReads); // never measure in useFrame
    expect(paneRect.mock.calls).toHaveLength(paneReads);
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    const controls = store.getState().controls as unknown as OrbitControls;
    let body!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points) body = object; });
    let backdrop: THREE.Points | undefined;
    store.getState().scene.traverse(object => {
      if (object instanceof THREE.Points && object.material instanceof THREE.PointsMaterial) backdrop = object;
    });
    const backdropShader = { uniforms: THREE.UniformsUtils.clone(THREE.ShaderLib.points.uniforms),
      vertexShader: THREE.ShaderLib.points.vertexShader, fragmentShader: THREE.ShaderLib.points.fragmentShader,
    } as THREE.WebGLProgramParametersWithUniforms;
    if (fixture.withBackdrop) {
      expect(backdrop).toBeDefined();
      (backdrop!.material as THREE.PointsMaterial).onBeforeCompile(backdropShader, renderer);
    }
    const positions = body.geometry.getAttribute('position');
    const p = new THREE.Vector3();
    const pixel = new THREE.Vector2();
    const assertBodyFits = (left: number, right: number, top: number, bottom: number) => {
      store.getState().scene.updateMatrixWorld(true); camera.updateMatrixWorld();
      const extents = new THREE.Box2();
      let allFinite = true, maxDepth = 0;
      for (let vertex = 0; vertex < positions.count; vertex++) {
        p.fromBufferAttribute(positions, vertex).applyMatrix4(body.matrixWorld).project(camera);
        allFinite &&= Number.isFinite(p.x + p.y + p.z);
        maxDepth = Math.max(maxDepth, Math.abs(p.z));
        extents.expandByPoint(pixel.set((p.x + 1) * width / 2, (1 - p.y) * height / 2));
      }
      // Keep every point in the check, but batch assertions rather than pay
      // ~400k assertion/temporary-object allocations per coverage case.
      expect(allFinite).toBe(true); expect(maxDepth).toBeLessThan(1);
      expect.soft(extents.min.x).toBeGreaterThanOrEqual(left);
      expect.soft(extents.max.x).toBeLessThanOrEqual(right);
      expect.soft(extents.min.y).toBeGreaterThanOrEqual(top);
      expect.soft(extents.max.y).toBeLessThanOrEqual(bottom);
      // Catch a zoomed-out thumbnail even when every protected point fits.
      // The actual crown/spine/roots must occupy the measured phone pane,
      // including side/rear orbit poses, without taking space from its reader.
      if (activePane?.[1] === 118) {
        expect.soft(extents.max.y - extents.min.y).toBeGreaterThanOrEqual((bottom - top) * 0.8);
      }
      if (backdrop) {
        backdrop.onBeforeRender(renderer, store.getState().scene, camera, backdrop.geometry,
          backdrop.material as THREE.PointsMaterial, null as unknown as Parameters<THREE.Points['onBeforeRender']>[5]);
        const quiet = backdropShader.uniforms.uCortexQuiet.value as THREE.Vector4;
        const actualHead = new THREE.Vector3(...getCortexAnchor()).applyMatrix4(body.matrixWorld).project(camera);
        expect(quiet.z).toBeGreaterThan(0); expect(quiet.w).toBeGreaterThan(0);
        expect(quiet.x).toBeCloseTo(actualHead.x * 0.5 + 0.5, 7);
        expect(quiet.y).toBeCloseTo(actualHead.y * 0.5 + 0.5, 7);
        expect(backdrop.geometry.getAttribute('position').count).toBe(900);
      }
    };
    for (const azimuth of [0, 0.7, 2.2, 4.5]) {
      controls.setAzimuthalAngle(azimuth);
      let angularError = Infinity;
      // Keep production damping enabled; settle the installed controls and
      // verify the actual pose instead of mistaking the requested angle for it.
      for (let tick = 0; tick < 256 && angularError > 1e-7; tick++) {
        controls.update();
        const difference = controls.getAzimuthalAngle() - azimuth;
        angularError = Math.abs(Math.atan2(Math.sin(difference), Math.cos(difference)));
      }
      expect(angularError).toBeLessThan(1e-7);
      if (activePane) assertBodyFits(paneBounds.left, paneBounds.right, paneBounds.top, paneBounds.bottom);
      else assertBodyFits(12, width - 12, 124 + noticeHeight + 12, chatTop - 12);
    }
    // A taller receipt and dock can change without changing canvas dimensions.
    noticeBounds = new DOMRect(24, 124, width - 48, noticeHeight + 20);
    chatBounds = new DOMRect(24, chatTop - 24, width - 48, 146);
    // Retained work owns the space below this independent pane rectangle.
    // A layout change must reframe the same body/camera, not the whole stage.
    if (activePane) paneBounds = new DOMRect(paneBounds.left + 12, paneBounds.top + 12, paneBounds.width - 24, paneBounds.height - 24);
    let notified = 0;
    for (const [callback, targets] of resizeCallbacks) {
      if (!targets.has(notice) || !targets.has(chat)) continue;
      const entries: ResizeObserverEntry[] = [marker, notice, chat].map(target => ({
        target, contentRect: target === marker ? paneBounds : target === notice ? noticeBounds : chatBounds,
        borderBoxSize: [], contentBoxSize: [], devicePixelContentBoxSize: [],
      }));
      callback(entries, {} as ResizeObserver);
      notified++;
    }
    expect(notified).toBeGreaterThan(0);
    act(() => advance(3.5, false, store.getState()));
    if (activePane) {
      expect(camera.view).toMatchObject({ fullWidth: paneBounds.width, fullHeight: paneBounds.height,
        offsetX: -paneBounds.left, offsetY: -paneBounds.top });
      // Settle the production lens after changing the actual pane aspect.
      for (let tick = 1; tick <= 180; tick++) act(() => advance(3.5 + tick / 60, false, store.getState()));
      assertBodyFits(paneBounds.left, paneBounds.right, paneBounds.top, paneBounds.bottom);
    } else {
      expect(camera.view).toMatchObject({ fullWidth: width - 48,
        fullHeight: chatTop - 24 - (124 + noticeHeight + 20) - 24, offsetX: -24,
        offsetY: -(124 + noticeHeight + 32) });
      assertBodyFits(24, width - 24, 124 + noticeHeight + 32, chatTop - 36);
    }
    expect(store.getState().internal.priority).toBe(0); // not a second render owner
    // Viewport adaptation must not install another camera or controls owner.
    host.dataset.beingFocus = 'false'; window.dispatchEvent(new Event('resize'));
    act(() => advance(7, false, store.getState()));
    expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
    expect(body.parent).not.toBeNull();
    const restingView = camera.view;
    expect(restingView).toMatchObject(activePane ? { fullWidth: paneBounds.width, fullHeight: paneBounds.height,
      offsetX: -paneBounds.left, offsetY: -paneBounds.top } : { fullWidth: width, fullHeight: height, offsetX: 0, offsetY: 0 });
    await act(async () => { root.render(null); });
    expect(camera.view?.enabled).toBe(false);
    expect(resizeCallbacks.size).toBe(0);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});

it.each([false, true].flatMap(reduced => [false, true].map(focus => ({ reduced, focus }))))(
  'fits the same moving anatomy in the short-landscape work-side pane; reduced=$reduced Focus=$focus',
  async ({ reduced, focus }) => {
    vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
    localStorage.removeItem('gagos-pause-motion-v1');
    const tab = showContentSurface({ filepath: 'fixture/hello.py', language: 'python', code: 'print("hello")' }, { seatIndex: 2 });
    setMaterializedTabLifecycle(tab.id, 'live');
    const host = document.createElement('div'); host.className = 'lm-app';
    host.dataset.working = 'true'; host.dataset.beingFocus = String(focus);
    const pane = document.createElement('div'); pane.className = 'lm-scene';
    const header = document.createElement('header'); header.className = 'lm-header';
    const canvas = document.createElement('canvas'); host.append(pane, header, canvas); document.body.append(host);
    // Independent short-layout fixture dimensions:32% width, Stop below8..52,
    // presence64..378. Never derive expected pixels from the fitting helper.
    vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 64, 270.08, 314));
    vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(new DOMRect(28, 8, 788, 44));
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 844, 390));
    const root = createRoot(canvas), store = _roots.get(canvas)!.store;
    const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
    await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
      frameloop: 'never', size: { width: 844, height: 390, top: 0, left: 0 } });
    try {
      await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={{
        phase: 'resting', taskState: 'done-unverified', coherence: 'coherent', motion: 'breathe',
        cortex: { posture: 'unverified' }, verification: { state: 'unverified' }, membrane: { state: 'clear' },
      }} />); });
      const camera = store.getState().camera as THREE.PerspectiveCamera;
      const controls = store.getState().controls;
      let body!: THREE.Points;
      store.getState().scene.traverse(object => { if (object instanceof THREE.Points) body = object; });
      const geometry = body.geometry, positions = geometry.getAttribute('position');
      const p = new THREE.Vector3(), box = new THREE.Box2(), pixel = new THREE.Vector2();
      for (let tick = 1; tick <= 360; tick++) {
        act(() => advance(tick / 60, false, store.getState()));
        if (tick < 180 || tick % 90 !== 0) continue;
        store.getState().scene.updateMatrixWorld(true); camera.updateMatrixWorld(); box.makeEmpty();
        let finite = true, depth = 0;
        for (let vertex = 0; vertex < positions.count; vertex++) {
          p.fromBufferAttribute(positions, vertex).applyMatrix4(body.matrixWorld).project(camera);
          finite &&= Number.isFinite(p.x + p.y + p.z); depth = Math.max(depth, Math.abs(p.z));
          box.expandByPoint(pixel.set((p.x + 1) * 422, (1 - p.y) * 195));
        }
        expect(finite).toBe(true); expect(depth).toBeLessThan(1);
        expect.soft(box.min.x).toBeGreaterThanOrEqual(0); expect.soft(box.max.x).toBeLessThanOrEqual(270.08);
        expect.soft(box.min.y).toBeGreaterThanOrEqual(64); expect.soft(box.max.y).toBeLessThanOrEqual(378);
      }
      expect(positions.count).toBe(51000); expect(body.geometry).toBe(geometry);
      expect(camera.view).toMatchObject({ fullWidth: 270.08, fullHeight: 314, offsetX: 0, offsetY: -64 });
      expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
      expect(getTabStoreSnapshot().focusId).toBe(tab.id);
      expect(getTabStoreSnapshot().tabs.find(candidate => candidate.id === tab.id)?.content?.code).toBe('print("hello")');
    } finally { await act(async () => { root.unmount(); }); host.remove(); }
  },
);

// Native ordinary447px rest: the authored scene marker ends behind the
// conversation. The same fused body must fit the real control-free space,
// without requiring Focus or changing the body/camera/control owners.
it.each([false, true].flatMap(reduced => [false, true].flatMap(expert =>
  [0, 1, 3, 12].map(workCount => ({ reduced, expert, workCount }))))) (
  'keeps full narrow resting anatomy above conversation despite retained work; reduced=$reduced expert=$expert work=$workCount', async ({ reduced, expert, workCount }) => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  fixture.withWorkspaces = workCount > 0;
  for (let seat = 0; seat < workCount; seat++) {
    const tab = showContentSurface({ filepath: `rest-retained-${seat}.txt`, language: 'text', code: `saved work ${seat}` }, { seatIndex: seat });
    setMaterializedTabLifecycle(tab.id, 'live');
  }
  focusWorkspace(null); // the operator returned to the intake; results stay open
  const width = 447, height = 605.40625;
  const host = document.createElement('div'); host.className = 'lm-app';
  host.dataset.working = 'false'; host.dataset.beingFocus = 'false';
  host.style.setProperty('--lm-narrow-rest-presence', '1');
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const header = document.createElement('header'); header.className = 'lm-header';
  const mode = document.createElement('div'); mode.className = 'gagos-experience-mode';
  const navigation = document.createElement('nav'); navigation.className = 'lm-navigation';
  const chat = document.createElement('div'); chat.className = 'gagos-chat';
  const notice = document.createElement('div'); notice.className = 'lm-connection';
  const canvas = document.createElement('canvas'); host.append(pane, header, mode, navigation, chat, notice, canvas); document.body.append(host);
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 110, width, 222.984375));
  vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(new DOMRect(16, 62, 415, 44));
  vi.spyOn(mode, 'getBoundingClientRect').mockReturnValue(new DOMRect(108.515625, 10, 165.96875, 62));
  vi.spyOn(navigation, 'getBoundingClientRect').mockReturnValue(expert ? new DOMRect(16, 122, 415, 44) : new DOMRect());
  const bodyTop = expert ? 178 : 122;
  let chatBounds = expert ? new DOMRect(16, 275.40625, 415, 240) : new DOMRect(16, 278.40625, 415, 195);
  const chatRead = vi.spyOn(chat, 'getBoundingClientRect').mockImplementation(() => chatBounds);
  vi.spyOn(notice, 'getBoundingClientRect').mockReturnValue(new DOMRect(16, 522.65625, 415, 74.75));
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, width, height));
  const observers = new Map<ResizeObserverCallback, Set<Element>>();
  vi.stubGlobal('ResizeObserver', class {
    private targets = new Set<Element>();
    constructor(private callback: ResizeObserverCallback) { observers.set(callback, this.targets); }
    observe(target: Element) { this.targets.add(target); }
    unobserve(target: Element) { this.targets.delete(target); }
    disconnect() { observers.delete(this.callback); }
  });
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width, height, top: 0, left: 0 } });
  try {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={{
      phase: 'resting', taskState: 'idle', coherence: 'fresh', motion: 'calm',
      cortex: { posture: 'rest' }, verification: { state: 'none' }, membrane: { state: 'clear' },
    }} />); });
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    const controls = store.getState().controls as unknown as OrbitControls;
    let body!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points && object.geometry.getAttribute('aBand')) body = object; });
    const geometry = body.geometry, positions = geometry.getAttribute('position');
    const point = new THREE.Vector3(), pixel = new THREE.Vector2(), box = new THREE.Box2();
    const projectionView = new THREE.Matrix4(), projectionWorld = new THREE.Matrix4();
    let time = 0;
    const frames = (count: number) => {
      for (let tick = 0; tick < count; tick++) { time += 1 / 60; act(() => advance(time, false, store.getState())); }
    };
    const assertBodyFits = () => {
      store.getState().scene.updateMatrixWorld(true); camera.updateMatrixWorld(); box.makeEmpty();
      projectionView.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
      const slabs: THREE.Box2[] = [];
      store.getState().scene.traverse(object => {
        if (!(object instanceof THREE.Mesh) || object.geometry.type !== 'ExtrudeGeometry') return;
        for (let owner: THREE.Object3D | null = object; owner; owner = owner.parent) if (!owner.visible) return;
        const slab = new THREE.Box2(), vertices = object.geometry.getAttribute('position');
        projectionWorld.multiplyMatrices(projectionView, object.matrixWorld);
        for (let vertex = 0; vertex < vertices.count; vertex++) {
          point.fromBufferAttribute(vertices, vertex).applyMatrix4(projectionWorld);
          slab.expandByPoint(pixel.set((point.x + 1) * width / 2, (1 - point.y) * height / 2));
        }
        slabs.push(slab);
      });
      expect(slabs).toHaveLength(workCount);
      // The same exact Three projection, composed once rather than three
      // matrix applications per vertex. Keep every painted vertex and bound.
      projectionWorld.multiplyMatrices(projectionView, body.matrixWorld);
      let coveredAnatomy = 0;
      let finite = true, depth = 0;
      for (let vertex = 0; vertex < positions.count; vertex++) {
        point.fromBufferAttribute(positions, vertex).applyMatrix4(projectionWorld);
        finite &&= Number.isFinite(point.x + point.y + point.z); depth = Math.max(depth, Math.abs(point.z));
        box.expandByPoint(pixel.set((point.x + 1) * width / 2, (1 - point.y) * height / 2));
        for (const slab of slabs) {
          if (!slab.containsPoint(pixel)) continue;
          coveredAnatomy++; break;
        }
      }
      expect.soft(coveredAnatomy).toBe(0); // full protected brain AND fused cord/roots, not only cortex
      for (let index = 0; index < slabs.length; index++) {
        const slab = slabs[index];
        expect.soft(slab.min.x).toBeGreaterThanOrEqual(16); expect.soft(slab.max.x).toBeLessThanOrEqual(431);
        expect.soft(slab.min.y).toBeGreaterThanOrEqual(bodyTop); expect.soft(slab.max.y).toBeLessThanOrEqual(chatBounds.top - 12);
        for (const other of slabs.slice(index + 1)) expect.soft(slab.intersectsBox(other)).toBe(false);
      }
      expect(finite).toBe(true); expect(depth).toBeLessThan(1);
      expect.soft(box.min.x).toBeGreaterThanOrEqual(16); expect.soft(box.max.x).toBeLessThanOrEqual(431);
      expect.soft(box.min.y).toBeGreaterThanOrEqual(bodyTop); expect.soft(box.max.y).toBeLessThanOrEqual(chatBounds.top - 12);
    };
    frames(360); assertBodyFits();
    // This is already an anatomy-only camera window. Retained cards must not
    // apply the standalone canvas's second shrink/crown lift inside it.
    expect.soft(body.parent!.scale.x).toBeCloseTo(1, 5);
    expect.soft(camera.fov).toBeCloseTo(24, 1);
    const measuredReads = chatRead.mock.calls.length;
    // Resting voyage is tested above/below; pause only auto-rotation while
    // reaching explicit side/rear angles, keeping installed damping enabled.
    const autoRotate = controls.autoRotate; controls.autoRotate = false;
    for (const azimuth of [0, 0.7, 2.2, 4.5]) {
      controls.setAzimuthalAngle(azimuth);
      let angularError = Infinity;
      for (let tick = 0; tick < 256 && angularError > 1e-7; tick++) {
        controls.update(); const difference = controls.getAzimuthalAngle() - azimuth;
        angularError = Math.abs(Math.atan2(Math.sin(difference), Math.cos(difference)));
      }
      expect(angularError).toBeLessThan(1e-7);
      // HUD positions are installed by the real frame loop after orbit moves.
      frames(1); assertBodyFits();
    }
    controls.autoRotate = autoRotate;
    expect(chatRead.mock.calls).toHaveLength(measuredReads); // no layout reads in animation frames
    expect(camera.view).toMatchObject({ fullWidth: 415, fullHeight: chatBounds.top - bodyTop - 16, offsetX: -16, offsetY: -bodyTop });
    chatBounds = new DOMRect(16, 254.40625, 415, 219);
    let notified = 0;
    for (const [callback, targets] of observers) {
      if (!targets.has(chat)) continue;
      callback([{ target: chat, contentRect: chatBounds, borderBoxSize: [], contentBoxSize: [], devicePixelContentBoxSize: [] }], {} as ResizeObserver);
      notified++;
    }
    expect(notified).toBeGreaterThan(0); frames(360); assertBodyFits();
    expect(camera.view).toMatchObject({ fullWidth: 415, fullHeight: chatBounds.top - bodyTop - 16, offsetX: -16, offsetY: -bodyTop });
    expect([...observers.values()].some(targets => targets.has(navigation))).toBe(true);
    // A real renderer resize re-renders the adapter. An exhausted control-free
    // region must not run cleanup and throw away its last valid projection.
    const lastView = { ...camera.view! }, lastChatBounds = chatBounds;
    chatBounds = new DOMRect(16, bodyTop - 12, 415, 300);
    await act(async () => { await root.configure({ frameloop: 'never',
      size: { width, height: height - 48, top: 0, left: 0 } }); });
    expect(store.getState().frameloop).toBe('never');
    for (const [callback, targets] of observers) {
      if (!targets.has(chat)) continue;
      callback([{ target: chat, contentRect: chatBounds, borderBoxSize: [], contentBoxSize: [], devicePixelContentBoxSize: [] }], {} as ResizeObserver);
    }
    frames(12); expect(camera.view).toMatchObject(lastView);
    chatBounds = lastChatBounds;
    await act(async () => { await root.configure({ frameloop: 'never', size: { width, height, top: 0, left: 0 } }); });
    for (const [callback, targets] of observers) {
      if (!targets.has(chat)) continue;
      callback([{ target: chat, contentRect: chatBounds, borderBoxSize: [], contentBoxSize: [], devicePixelContentBoxSize: [] }], {} as ResizeObserver);
    }
    frames(360); assertBodyFits();
    expect(positions.count).toBe(51000); expect(body.geometry).toBe(geometry);
    expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
    expect(store.getState().internal.priority).toBe(0); expect(getTabStoreSnapshot().tabs).toHaveLength(workCount);
    let waiting = 0;
    store.getState().scene.traverse(object => {
      if (object instanceof THREE.Mesh && object.geometry.type === 'ExtrudeGeometry') {
        let visible = true;
        for (let owner: THREE.Object3D | null = object; owner; owner = owner.parent) visible &&= owner.visible;
        if (visible) waiting++;
      }
    });
    expect(waiting).toBe(workCount); // do not gain presence by discarding work
    await act(async () => { root.render(null); });
    expect(camera.view?.enabled).toBe(false);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
  expect(observers.size).toBe(0);
});
