import { act } from 'react';
import { _roots, advance, createRoot, extend, type RootState } from '@react-three/fiber';
import { GLTFLoader } from 'three-stdlib';
import * as THREE from 'three';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import CortexEngine from '../../superbrain/core/CortexEngine';
import { derivePhysicalSnapshot } from './physicalSnapshot';
import { deriveBeingPresentation } from './semanticKernel';
import { SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import { __resetTabStoreForTests, openWorkspacePanel } from '../../superbrain/lib/tabStore';
import { __resetSpineFusionForTests } from '../../superbrain/lib/spineFusionBus';
const fixture = vi.hoisted(() => ({ source: null as THREE.Group | null }));
vi.mock('../../superbrain/lib/brainScene', () => ({ preloadBrainScene() {}, useBrainScene: () => fixture.source }));
// Real protected GLB, point sampling/fused spine, body transforms, Drei camera /
// OrbitControls and projection run. Only unrelated scene content and WebGL are
// replaced. This is CPU silhouette/layout proof, not shader or hardware proof.
vi.mock('../../superbrain/components/canvas/NodeLattice', () => ({ default: () => null }));
vi.mock('../../superbrain/components/canvas/MemoryHalo', () => ({ default: () => null }));
vi.mock('../../superbrain/components/canvas/MaterializationLayer', () => ({ default: () => null }));
vi.mock('@react-three/drei', async original => ({
  ...await original<typeof import('@react-three/drei')>(),
  Text: ({ children }: { children: string }) => <group name={`text:${children}`} />,
}));
vi.mock('../../superbrain/components/canvas/CosmicBackground', () => ({ default: () => null }));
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
  __resetTabStoreForTests(); __resetSpineFusionForTests();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    clearRect() {}, fillText() {},
  } as unknown as CanvasRenderingContext2D);
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }));
  SCENE_UNIFORMS.uTime.value = 0; SCENE_UNIFORMS.uBreath.value = 0.5;
  SCENE_UNIFORMS.uArrival.value = 0; SCENE_UNIFORMS.uAwaken.value = 0;
  SCENE_UNIFORMS.uHold.value = 0; // isolate the shared leaf after actual hold/Stop scenarios
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); __resetTabStoreForTests(); __resetSpineFusionForTests(); });

// Work beside the conversation (28 December 2026): the being stands between the words and
// the work. With the lens of the other work panes it filled less than half of that place.
const WIDTH = 1536, HEIGHT = 730;
const REST = new DOMRect(450, 0, 1086, 730), BESIDE = new DOMRect(548, 0, 388, 730);
/** GAGOS with nothing to do, as the page tells its body. */
const quiet = derivePhysicalSnapshot(deriveBeingPresentation({ transport: 'connected', projection: 'fresh', mirrorStatus: 'online',
  hasSnapshot: true, taskActivity: 'idle', verification: 'unknown', stop: 'clear' }));

it('stands large between the words and the work, touches neither, and holds still while you read', async () => {
  const host = document.createElement('div'); host.className = 'lm-app'; host.dataset.working = 'false';
  const pane = document.createElement('div'); pane.className = 'lm-scene';
  const canvas = document.createElement('canvas');
  host.append(pane, canvas); document.body.append(host);
  let bounds = REST;
  vi.spyOn(pane, 'getBoundingClientRect').mockImplementation(() => bounds);
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, WIDTH, HEIGHT));
  let changed: MutationCallback = () => {};
  vi.stubGlobal('MutationObserver', class {
    constructor(callback: MutationCallback) { this.callback = callback; }
    private callback: MutationCallback;
    observe(target: Node) { if (target === host) changed = this.callback; }
    disconnect() {}
  });
  const root = createRoot(canvas); const store = _roots.get(canvas)!.store;
  const renderer = { domElement: canvas, getPixelRatio: () => 1, render() {}, setSize() {}, setPixelRatio() {},
    getCurrentViewport: (target: THREE.Vector4) => target.set(0, 0, WIDTH, HEIGHT) } as unknown as RootState['gl'];
  await root.configure({ gl: renderer, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width: WIDTH, height: HEIGHT, left: 0, top: 0 } });
  let clock = 0;
  vi.spyOn(performance, 'now').mockImplementation(() => clock * 1000);
  const watch = (seconds: number) => {
    for (const end = clock + seconds; clock < end;) { clock += 1 / 30; act(() => advance(clock, false, store.getState())); }
  };
  try {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={quiet} />); });
    let body!: THREE.Points;
    store.getState().scene.traverse((object) => { if (object instanceof THREE.Points) body = object; });
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    const place = () => {
      store.getState().scene.updateMatrixWorld(true); camera.updateMatrixWorld();
      const points = body.geometry.getAttribute('position'), box = new THREE.Box2(), p = new THREE.Vector3(), at = new THREE.Vector2();
      for (let i = 0; i < points.count; i++) {
        p.fromBufferAttribute(points, i).applyMatrix4(body.matrixWorld).project(camera);
        box.expandByPoint(at.set((p.x + 1) * WIDTH / 2, (1 - p.y) * HEIGHT / 2));
      }
      return box;
    };
    watch(4);
    // Work can open at any moment of its slow turn. From here its roots would reach
    // 83 px into the work if it stayed as it stands.
    const controls = store.getState().controls as unknown as { setAzimuthalAngle(angle: number): void; update(): void };
    controls.setAzimuthalAngle(THREE.MathUtils.degToRad(140));
    for (let tick = 0; tick < 300; tick++) controls.update();
    const middle = () => place().getCenter(new THREE.Vector2()).x;
    const before = middle();
    expect(before).toBeGreaterThan(900);

    bounds = BESIDE; host.dataset.work = 'beside';
    act(() => { openWorkspacePanel('missions', 'Tasks', 'missions'); });
    act(() => changed([], {} as MutationObserver));
    watch(1 / 30);
    expect(Math.abs(middle() - before)).toBeLessThan((before - 742) / 2); // no jump: it moves over
    watch(5);
    const there = place();
    expect(there.min.x).toBeGreaterThanOrEqual(BESIDE.left + 12);
    expect(there.max.x).toBeLessThanOrEqual(BESIDE.right - 12);
    expect(there.min.y).toBeGreaterThanOrEqual(0);
    expect(there.max.y).toBeLessThanOrEqual(HEIGHT);
    expect(there.max.x - there.min.x).toBeGreaterThan(BESIDE.width * 0.6);
    // Your decision of 28 December: calm at work, at most two pixels.
    for (let look = 0; look < 5; look++) {
      watch(2);
      const now = place();
      for (const edge of ['min', 'max'] as const) expect(now[edge].distanceTo(there[edge])).toBeLessThan(2);
    }
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});
