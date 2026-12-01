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
  getTabStoreSnapshot,
  setMaterializedTabLifecycle,
  showApprovalSurface,
  showContentSurface,
} from '../../superbrain/lib/tabStore';
import { __resetSpineFusionForTests } from '../../superbrain/lib/spineFusionBus';
import type { PhysicalBodyProjection } from '../../superbrain/lib/bodyPosture';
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
// Mutation caught: the intake current owning engagement while the real body
// still aims at a retained reader, follows the pointer or automatically orbits.
it.each([false, true])('returns fused body attention from the reader to local input and back; reduced motion=%s', async reduced => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  const reader = showContentSurface({ filepath: 'retained.py', language: 'python', code: 'retained partial' },
    { seatIndex: 3, originLocal: [0, -1.4, 0], targetLocal: [-1, -1, 0.8] });
  setMaterializedTabLifecycle(reader.id, 'live');
  const physical: PhysicalBodyProjection = { phase: 'resting', taskState: 'idle', coherence: 'fresh',
    motion: 'calm', cortex: { posture: 'rest' }, verification: { state: 'none' }, membrane: { state: 'clear' } };
  const canvas = document.createElement('canvas'), root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, getPixelRatio: () => 1, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(), frameloop: 'never',
    size: { width: 1440, height: 900, top: 0, left: 0 } });
  let time = 0;
  const frames = (count: number, pointerX: number) => {
    store.getState().pointer.set(pointerX, 0.8);
    for (let tick = 0; tick < count; tick++) {
      time += 1 / 60; act(() => advance(time, false, store.getState()));
    }
    store.getState().scene.updateMatrixWorld(true);
  };
  const render = async (inputAttentionActive: boolean, projection = physical) => {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={projection}
      {...{ inputAttentionActive }} />); });
  };
  try {
    await render(false); frames(600, -1);
    let cloud!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points) cloud = object; });
    const body = cloud.parent!.parent!, geometry = cloud.geometry;
    if (!reduced) expect(body.rotation.y).toBeLessThan(-0.78); // retained left reader
    await render(true);
    const controls = store.getState().controls as unknown as OrbitControls;
    expect.soft(controls.autoRotate).toBe(false);
    expect.soft(controls.enabled).toBe(false); // scene drag must not compete with text/capture
    frames(600, 1);
    expect.soft(body.rotation.y).toBeCloseTo(-0.78, 5); // central intake, not the left reader/right cursor
    if (reduced) expect.soft(body.rotation.x).toBeCloseTo(0.05, 5);
    else expect.soft(body.rotation.x).toBeLessThan(0.05); // existing bounded downward attention
    const parentPose = body.parent!.matrixWorld.clone(), angle = controls.getAzimuthalAngle();
    frames(240, -1);
    expect.soft(Math.max(...body.parent!.matrixWorld.elements.map((value, index) => Math.abs(value - parentPose.elements[index])))).toBeLessThan(0.0001);
    expect.soft(controls.getAzimuthalAngle()).toBeCloseTo(angle, 8);
    expect(getTabStoreSnapshot().focusId).toBe(reader.id);
    expect(getTabStoreSnapshot().tabs.find(tab => tab.id === reader.id)?.content?.code).toBe('retained partial');
    expect(cloud.geometry).toBe(geometry);
    expect(SCENE_UNIFORMS.uHold.value).toBe(0); // engagement is not permission/model work

    await render(false); frames(240, 1);
    expect(controls.autoRotate).toBe(false); // returning to selected reading is not idle
    expect(controls.enabled).toBe(true);
    expect(controls.getAzimuthalAngle()).toBeCloseTo(angle, 8);
    if (!reduced) expect(body.rotation.y).toBeLessThan(-0.78);
    expect(cloud.geometry).toBe(geometry);
    expect(getTabStoreSnapshot().focusId).toBe(reader.id);

    await render(true, { ...physical, phase: 'stopped', taskState: 'stopped', cortex: { posture: 'stopped' },
      membrane: { state: 'stopped' } });
    frames(600, 1);
    expect(body.rotation.y).toBeCloseTo(-0.78, 5);
    expect(body.rotation.x).toBeCloseTo(0.05, 5); // Stop wins even with local engagement
    expect(cloud.geometry).toBe(geometry);
  } finally { await act(async () => { root.unmount(); }); }
});

// Installed controls deliberately block gestures during input, but their
// framing target still changes when work appears or the viewport rotates.
it.each([false, true])('keeps phone framing synchronized during input and smooth on release; reduced motion=%s', async reduced => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  const host = document.createElement('div'); host.className = 'lm-app';
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const canvas = document.createElement('canvas'); host.append(pane, canvas); document.body.append(host);
  let width = 390, height = 844, paneBounds = new DOMRect(0, 0, width, height);
  vi.spyOn(pane, 'getBoundingClientRect').mockImplementation(() => paneBounds);
  vi.spyOn(canvas, 'getBoundingClientRect').mockImplementation(() => new DOMRect(0, 0, width, height));
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, getPixelRatio: () => 1, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width, height, top: 0, left: 0 } });
  let time = 0;
  const frames = (count: number) => {
    let maxAimError = 0;
    for (let tick = 0; tick < count; tick++) {
      time += 1 / 60; act(() => advance(time, false, store.getState()));
      const { camera, controls: activeControls } = store.getState();
      const target = (activeControls as unknown as OrbitControls).target;
      maxAimError = Math.max(maxAimError, camera.getWorldDirection(new THREE.Vector3())
        .angleTo(target.clone().sub(camera.position).normalize()));
    }
    return maxAimError;
  };
  const render = async (inputAttentionActive: boolean) => {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" inputAttentionActive={inputAttentionActive} />); });
  };
  try {
    await render(false); frames(600);
    const camera = store.getState().camera, controls = store.getState().controls as unknown as OrbitControls;
    await render(true);
    let reader!: ReturnType<typeof showContentSurface>;
    await act(async () => {
      reader = showContentSurface({ filepath: 'retained.py', language: 'python', code: 'same partial' }, { seatIndex: 3 });
      setMaterializedTabLifecycle(reader.id, 'live');
    });
    host.dataset.working = 'true'; paneBounds = new DOMRect(0, 118, width, 220);
    window.dispatchEvent(new Event('resize'));
    expect.soft(frames(240)).toBeLessThan(1e-7); // actual forward axis agrees with changing target
    expect(controls.target.y).toBeCloseTo(-0.75, 4);
    expect(controls.enabled).toBe(false); expect(controls.autoRotate).toBe(false);
    const position = camera.position.clone(), orientation = camera.quaternion.clone();
    canvas.dispatchEvent(new WheelEvent('wheel', { deltaY: -100, bubbles: true, cancelable: true }));
    canvas.dispatchEvent(Object.assign(new Event('pointerdown'), { pointerId: 1, pointerType: 'mouse', button: 0, clientX: 40, clientY: 40 }));
    canvas.dispatchEvent(Object.assign(new Event('pointermove'), { pointerId: 1, pointerType: 'mouse', clientX: 140, clientY: 120 }));
    frames(240);
    expect(camera.position.distanceTo(position)).toBeLessThan(1e-8);
    expect(camera.quaternion.angleTo(orientation)).toBeLessThan(1e-6); // no gesture-owned zoom/rotation

    width = 844; height = 390; paneBounds = new DOMRect(0, 0, width * 0.32, height);
    // Installed R3F configure reapplies omitted defaults. A size-only call
    // switches to 'always', so advance() reads wall-clock deltas instead of
    // these 1/60 timestamps and can leave the release target unsettled.
    await act(async () => { await root.configure({ frameloop: 'never', size: { width, height, top: 0, left: 0 } }); });
    expect(store.getState().frameloop).toBe('never'); // manual advances must keep their deterministic clock across resize
    window.dispatchEvent(new Event('resize'));
    expect.soft(frames(600)).toBeLessThan(1e-7);
    expect(store.getState().camera).toBe(camera); expect(store.getState().controls).toBe(controls);
    expect(controls.enabled).toBe(false);
    const beforeRelease = camera.quaternion.clone();
    await render(false); frames(1);
    expect.soft(camera.quaternion.angleTo(beforeRelease)).toBeLessThan(0.001); // no deferred layout correction
    expect(controls.enabled).toBe(true); expect(controls.autoRotate).toBe(false);
    expect(getTabStoreSnapshot().focusId).toBe(reader.id);
    expect(getTabStoreSnapshot().tabs.find(tab => tab.id === reader.id)?.content?.code).toBe('same partial');
    expect(store.getState().internal.priority).toBe(0);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});

// Mutation caught: a held body following the cursor/ambient orbit instead of
// the admitted approval, or choosing the reader merely because it has focus.
it.each([false, true])('holds the fused body and camera toward permission without stealing the reader; reduced motion=%s', async reduced => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
  const reader = showContentSurface({ filepath: 'retained.py', language: 'python', code: 'retained partial' },
    { seatIndex: 3, originLocal: [0, -1.4, 0], targetLocal: [-1, -1, 0.8] });
  setMaterializedTabLifecycle(reader.id, 'live');
  const decision = showApprovalSurface({ requestRef: 'held-fixture', summary: 'Proposed write', explanation: '',
    diff: '+ proposed', command: '', kindLabel: 'Write', filepath: 'proposed.py', content: 'proposed' },
    { seatIndex: 6, originLocal: [0, -2, 0], targetLocal: [1, -1.8, 0.8] });
  setMaterializedTabLifecycle(decision.id, 'live');
  const held: PhysicalBodyProjection = { phase: 'awaiting-human', taskState: 'needs-permission', coherence: 'fresh',
    motion: 'hold', cortex: { posture: 'attention' }, verification: { state: 'none' }, membrane: { state: 'held' } };
  const canvas = document.createElement('canvas'), root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, getPixelRatio: () => 1, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(), frameloop: 'never',
    size: { width: 1440, height: 900, top: 0, left: 0 } });
  let time = 0;
  const frames = (count: number, pointerX: number) => {
    store.getState().pointer.set(pointerX, 0.8);
    for (let tick = 0; tick < count; tick++) {
      time += 1 / 60; act(() => advance(time, false, store.getState()));
    }
    store.getState().scene.updateMatrixWorld(true);
  };
  const render = async (physical: PhysicalBodyProjection, inputAttentionActive = false) => {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={physical}
      {...{ inputAttentionActive }} />); });
  };
  const released: PhysicalBodyProjection = { ...held, phase: 'resting', taskState: 'idle', motion: 'calm',
    cortex: { posture: 'rest' }, membrane: { state: 'clear' } };
  try {
    await render(released);
    frames(120, -1); // enter a hold from the same mounted, attentive body
    await render(held, true);
    const controls = store.getState().controls as unknown as OrbitControls;
    expect.soft(controls.autoRotate).toBe(false);
    frames(600, -1);
    let cloud!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points) cloud = object; });
    const body = cloud.parent!.parent!;
    const geometry = cloud.geometry, material = cloud.material as THREE.ShaderMaterial;
    // Literal base yaw is -0.78. The admitted right-hand decision must win over
    // both the left reader and a left pointer; reduced motion adds no travel.
    if (reduced) expect.soft(body.rotation.y).toBeCloseTo(-0.78, 8);
    else expect.soft(body.rotation.y).toBeGreaterThan(-0.78);
    const pose = body.matrixWorld.clone(), angle = controls.getAzimuthalAngle();
    const heat = material.uniforms.uAwaken.value;
    expect.soft(heat).toBeLessThan(0.0001); // no unrelated pointer-heat floor
    frames(240, 1);
    expect.soft(Math.max(...body.matrixWorld.elements.map((value, index) => Math.abs(value - pose.elements[index])))).toBeLessThan(0.0001);
    expect.soft(controls.getAzimuthalAngle()).toBeCloseTo(angle, 8);
    expect.soft(material.uniforms.uAwaken.value).toBeCloseTo(heat, 4);
    expect(getTabStoreSnapshot().focusId).toBe(reader.id);
    expect(getTabStoreSnapshot().tabs.find(tab => tab.id === reader.id)?.content?.code).toBe('retained partial');
    expect(cloud.geometry).toBe(geometry);
    expect(store.getState().internal.priority).toBe(0);

    // Semantic release outranks a retained approval geometry record; it is not
    // another hold authority. Return to the same reader, not idle auto-orbit,
    // without remounting work; deliberate camera inspection stays available.
    await render(released);
    expect(controls.autoRotate).toBe(false);
    expect(controls.enabled).toBe(true);
    frames(240, 0);
    expect(controls.getAzimuthalAngle()).toBeCloseTo(angle, 8);
    if (!reduced) expect(body.rotation.y).toBeLessThan(-0.78); // left reader, not the retained right approval
    expect(cloud.geometry).toBe(geometry);
    expect(getTabStoreSnapshot().focusId).toBe(reader.id);

    await render({ ...released, phase: 'stopped', taskState: 'stopped', cortex: { posture: 'stopped' },
      membrane: { state: 'stopped' } }, true);
    expect(controls.autoRotate).toBe(false);
    frames(600, -1);
    const stoppedPose = body.matrixWorld.clone(), stoppedAngle = controls.getAzimuthalAngle();
    frames(240, 1);
    expect(Math.max(...body.matrixWorld.elements.map((value, index) => Math.abs(value - stoppedPose.elements[index])))).toBeLessThan(0.0001);
    expect(controls.getAzimuthalAngle()).toBeCloseTo(stoppedAngle, 8);
    expect(cloud.geometry).toBe(geometry);
  } finally { await act(async () => { root.unmount(); }); }
});

it.each([
  { width: 768, height: 521, fitted: true },
  { width: 900, height: 720, fitted: true },
  { width: 1199, height: 720, fitted: true },
  { width: 900, height: 520, fitted: true },
  { width: 1280, height: 520, fitted: true },
  { width: 844, height: 390, fitted: true },
  { width: 1280, height: 720, fitted: true },
  { width: 390, height: 844, fitted: true },
])('keeps active fit and retained-work policy across Focus transitions at $width × $height', async ({ width, height, fitted }) => {
  const host = document.createElement('div'); host.className = 'lm-app';
  host.dataset.beingFocus = 'true'; host.dataset.working = 'true';
  const marker = document.createElement('div'); marker.className = 'lm-scene';
  const canvas = document.createElement('canvas');
  host.append(marker, canvas); document.body.append(host);
  vi.spyOn(marker, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, width, height));
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, width, height));
  const root = createRoot(canvas);
  const fitRef = { current: false };
  const workPaneRef = { current: false };
  const camera = new THREE.PerspectiveCamera();
  const renderer = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl: renderer, scene: new THREE.Scene(), camera,
    frameloop: 'never', size: { width, height, left: 0, top: 0 } });
  try {
    await act(async () => { root.render(<PresenceViewport phoneFocusRef={fitRef} workPaneRef={workPaneRef} />); });
    expect(fitRef.current).toBe(fitted);
    expect(workPaneRef.current).toBe(true);
    expect(camera.view).toMatchObject({ fullWidth: width, fullHeight: height, offsetX: 0, offsetY: 0 });
    await act(async () => { host.dataset.working = 'false'; window.dispatchEvent(new Event('resize')); });
    // Desktop resting Focus keeps the count-neutral anatomy fit; phone
    // resting Focus retains its existing measured-controls policy instead.
    expect(workPaneRef.current).toBe(width >= 768);
    expect(fitRef.current).toBe(true);
    expect(camera.view).toMatchObject(width >= 768
      ? { fullWidth: width, fullHeight: height - 12, offsetX: 0, offsetY: 0 }
      : { fullWidth: width - 24, fullHeight: height - 24, offsetX: -12, offsetY: -12 });
    await act(async () => { host.dataset.working = 'true'; window.dispatchEvent(new Event('resize')); });
    expect(workPaneRef.current).toBe(true);
    await act(async () => { root.render(null); });
    expect(fitRef.current).toBe(false); expect(workPaneRef.current).toBe(false); expect(camera.view?.enabled).toBe(false);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});
