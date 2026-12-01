import { act } from 'react';
import { _roots, advance, createRoot, extend, type RootState } from '@react-three/fiber';
import { GLTFLoader, type OrbitControls } from 'three-stdlib';
import * as THREE from 'three';
import { afterEach, beforeAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';
import CortexEngine from '../../superbrain/core/CortexEngine';
import { SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import {
  __resetTabStoreForTests,
  focusWorkspace,
  getTabStoreSnapshot,
  openWorkspacePanel,
  setMaterializedTabLifecycle,
  showApprovalSurface,
  showContentSurface,
} from '../../superbrain/lib/tabStore';
import { __resetSpineFusionForTests } from '../../superbrain/lib/spineFusionBus';
import type { PhysicalBodyProjection } from '../../superbrain/lib/bodyPosture';
const fixture = vi.hoisted(() => ({ source: null as THREE.Group | null, withBackdrop: false, withWorkspaces: false }));
// Keep an immutable real projection operation: a timed-out asynchronous case
// must never capture a previous case's observer as its forwarding target.
const nativeVectorProject = THREE.Vector3.prototype.project;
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
const crowdingScenarios = [false, true].flatMap(reduced => [3, 12].flatMap(workCount => [false, true].flatMap(phone =>
  ['baseline', 'zoom', 'switch'].map(scenario => ({ reduced, workCount, phone, scenario })))));

// New pane travel is presentation only: actual parent Stop/hold must govern it.
it.each(['held', 'stopped'] as const)('settles current and new pane travel immediately through the real parent physical %s', async kind => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }));
  localStorage.removeItem('gagos-pause-motion-v1');
  const host = document.createElement('div'); host.className = 'lm-app'; host.dataset.working = 'false';
  const pane = document.createElement('div'); pane.className = 'lm-scene'; const canvas = document.createElement('canvas');
  host.append(pane, canvas); document.body.append(host);
  let working = false, now = 0;
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  vi.spyOn(pane, 'getBoundingClientRect').mockImplementation(() => working ? new DOMRect(0, 144, 409.6, 576) : new DOMRect(448, 144, 832, 576));
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 1280, 720));
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, getPixelRatio: () => 1, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, camera: new THREE.PerspectiveCamera(), scene: new THREE.Scene(), frameloop: 'never', size: { width: 1280, height: 720, top: 0, left: 0 } });
  const rest: PhysicalBodyProjection = { phase: 'resting', taskState: 'idle', coherence: 'fresh', motion: 'calm',
    cortex: { posture: 'rest' }, verification: { state: 'none' }, membrane: { state: 'clear' } };
  const render = async (physical: PhysicalBodyProjection) => { await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={physical} />); }); };
  try {
    await render(rest);
    const camera = store.getState().camera as THREE.PerspectiveCamera;
    await act(async () => { working = true; host.dataset.working = 'true'; });
    now = 90; act(() => advance(.09, false, store.getState()));
    expect(camera.view!.fullWidth).toBeGreaterThan(409.6);
    const paused: PhysicalBodyProjection = kind === 'held'
      ? { ...rest, phase: 'awaiting-human', taskState: 'needs-permission', motion: 'hold', cortex: { posture: 'attention' }, membrane: { state: 'held' } }
      : { ...rest, phase: 'stopped', taskState: 'stopped', motion: 'hold', cortex: { posture: 'stopped' } };
    await render(paused);
    expect(store.getState().camera).toBe(camera);
    expect(camera.view).toMatchObject({ fullWidth: 409.6, offsetX: 0 });
    // A necessary fit remains available, but the lens/aim cannot keep easing
    // after the actual parent has admitted Stop or a permission hold.
    act(() => advance(.09, false, store.getState())); // zero-delta paused paint
    expect(camera.fov).toBe(41.293);
    const controls = store.getState().controls as unknown as OrbitControls;
    expect(controls.target.y).toBe(-0.75);
    await act(async () => { working = false; host.dataset.working = 'false'; });
    expect(camera.view).toMatchObject({ fullWidth: 832, offsetX: -448 });
    act(() => advance(.09, false, store.getState())); expect(camera.fov).toBe(24);
  } finally { await act(async () => { root.unmount(); }); host.remove(); }
});

// Original baseline cases retain the runner's5s default. The new min-zoom and
// switching journeys run the same810 real frames plus installed-control
// updates/focus transitions and every-vertex/pair geometry checks. Their15s
// functional-test budget is not a device/frame-rate or product-latency claim;
// simulated timing, geometry thresholds and coverage floors are unchanged.
for (const crowdingScenario of ['baseline', 'zoom', 'switch']) {
it.each(crowdingScenarios.filter(({ scenario }) => scenario === crowdingScenario))(
  'keeps waiting work clear through active input, ambient movement and camera transitions; reduced=$reduced work=$workCount phone=$phone scenario=$scenario', async ({ reduced, workCount, phone, scenario }) => {
    let finished = false;
    let projectionObserver: THREE.Vector3['project'] | undefined;
    const releaseProjectionObserver = () => {
      if (THREE.Vector3.prototype.project === projectionObserver) THREE.Vector3.prototype.project = nativeVectorProject;
    };
    onTestFinished(() => { finished = true; releaseProjectionObserver(); });
    fixture.withWorkspaces = true;
    vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
    localStorage.removeItem('gagos-pause-motion-v1');
    const tabs = Array.from({ length: workCount }, (_, seat) => {
      const tab = showContentSurface({ filepath: `retained-${seat}.txt`, language: 'text', code: `retained content ${seat}` }, { seatIndex: seat });
      setMaterializedTabLifecycle(tab.id, 'live'); return tab;
    });
    focusWorkspace(tabs[0].id);
    const host = document.createElement('div'); host.className = 'lm-app'; host.dataset.working = 'true';
    const pane = document.createElement('div'); pane.className = 'lm-scene';
    const header = document.createElement('header'); header.className = 'lm-header';
    const mode = document.createElement('div'); mode.className = 'gagos-experience-mode';
    const reader = document.createElement('section'); reader.className = 'lm-surface'; reader.dataset.workspaceId = tabs[0].id;
    reader.textContent = tabs[0].content!.code;
    const canvas = document.createElement('canvas'); host.append(pane, header, mode, reader, canvas); document.body.append(host);
    // Match the measured inset fixture, including its mode row and stage.
    // A whole-window surrogate had no overlap and was only characterization.
    const stage = phone ? new DOMRect(0, 0, 320, 568) : new DOMRect(0, 61, 1440, 839);
    const anatomyPane = phone ? new DOMRect(0, 118, 320, 60) : new DOMRect(0, 61, 460.8125, 839);
    vi.spyOn(host, 'getBoundingClientRect').mockReturnValue(stage);
    vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(anatomyPane);
    vi.spyOn(header, 'getBoundingClientRect').mockReturnValue(phone ? new DOMRect(28, 20, 264, 44) : new DOMRect(28, 81, 1384, 44));
    vi.spyOn(mode, 'getBoundingClientRect').mockReturnValue(phone ? new DOMRect(28, 76, 264, 30) : new DOMRect(28, 137, 369.578125, 62));
    vi.spyOn(reader, 'getBoundingClientRect').mockReturnValue(phone ? new DOMRect(12, 178, 296, 44) : new DOMRect(476.796875, 279, 935.203125, 407));
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(stage);
    const root = createRoot(canvas), store = _roots.get(canvas)!.store;
    const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
    await root.configure({ gl, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
      frameloop: 'never', size: { width: stage.width, height: stage.height, top: 0, left: 0 } });
    try {
      if (finished) return;
      const physical: PhysicalBodyProjection = {
        phase: 'resting', taskState: 'done-unverified', coherence: 'coherent', motion: 'breathe',
        cortex: { posture: 'unverified' }, verification: { state: 'unverified' }, membrane: { state: 'clear' },
      };
      const render = async (inputAttentionActive: boolean) => {
        await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low"
          inputAttentionActive={inputAttentionActive} physical={physical} />); });
      };
      await render(true);
      if (finished) return;
      const scene = store.getState().scene, camera = store.getState().camera;
      const controls = store.getState().controls as unknown as OrbitControls;
      let body!: THREE.Points;
      scene.traverse(node => { if (node instanceof THREE.Points && node.geometry.getAttribute('aBand')) body = node; });
      expect(body.geometry.getAttribute('position').count).toBe(51000);
      const point = new THREE.Vector3(), pixel = new THREE.Vector2();
      const projectionView = new THREE.Matrix4(), projectionWorld = new THREE.Matrix4();
      const checkClearance = () => {
      scene.updateMatrixWorld(true); camera.updateMatrixWorld();
      projectionView.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
      projectionWorld.multiplyMatrices(projectionView, body.matrixWorld);
      const cortex = new THREE.Box2(), positions = body.geometry.getAttribute('position');
      // The low tier samples40000 protected brain vertices before its11000
      // fused cord vertices. Expected bounds come from the painted anatomy,
      // not the placement solver or its publication.
      // Keep independent outline measurement outside the live .project probe.
      // These are Three's exact projection operations; all vertices remain
      // checked, but the observer must measure consumers, not its own oracle.
      for (let vertex = 0; vertex < 40000; vertex++) {
        point.fromBufferAttribute(positions, vertex).applyMatrix4(projectionWorld);
        cortex.expandByPoint(pixel.set((point.x + 1) * stage.width / 2, stage.top + (1 - point.y) * stage.height / 2));
      }
      let waiting = 0;
      const centers: THREE.Vector2[] = [];
      const slabs: THREE.Box2[] = [];
      const envelope = new THREE.Box2();
      let cortexOverlap = false;
      scene.traverse(node => {
        if (!(node instanceof THREE.Mesh) || node.geometry.type !== 'ExtrudeGeometry') return;
        for (let owner: THREE.Object3D | null = node; owner; owner = owner.parent) if (!owner.visible) return;
        waiting++;
        const slab = new THREE.Box2(), vertices = node.geometry.getAttribute('position');
        projectionWorld.multiplyMatrices(projectionView, node.matrixWorld);
        for (let vertex = 0; vertex < vertices.count; vertex++) {
          point.fromBufferAttribute(vertices, vertex).applyMatrix4(projectionWorld);
          slab.expandByPoint(pixel.set((point.x + 1) * stage.width / 2, stage.top + (1 - point.y) * stage.height / 2));
        }
        cortexOverlap = slab.intersectsBox(cortex) || cortexOverlap;
        centers.push(slab.getCenter(new THREE.Vector2()));
        slabs.push(slab);
        envelope.union(slab);
      });
      expect(waiting).toBe(workCount - 1); // no silent disappearance to pass overlap
      expect.soft(cortexOverlap).toBe(false);
      expect.soft(envelope.min.x).toBeGreaterThanOrEqual(12); expect.soft(envelope.max.x).toBeLessThanOrEqual(anatomyPane.right - 12);
      expect.soft(envelope.min.y).toBeGreaterThanOrEqual(phone ? 130 : 223); expect.soft(envelope.max.y).toBeLessThanOrEqual(anatomyPane.bottom - 12);
      let minimumSeparation = Infinity;
      for (let index = 0; index < centers.length; index++) {
        for (const other of centers.slice(index + 1)) minimumSeparation = Math.min(minimumSeparation, centers[index].distanceTo(other));
      }
      expect.soft(minimumSeparation).toBeGreaterThan(1);
      // Distinct centers still let the actual waiting slabs hide one another.
      // Use independently projected mesh bounds, not the placement budget.
      let overlap: { slab: THREE.Box2; other: THREE.Box2 } | null = null;
      for (let index = 0; index < slabs.length; index++) {
        for (const other of slabs.slice(index + 1)) if (slabs[index].intersectsBox(other)) overlap = { slab: slabs[index], other };
      }
      expect.soft(overlap, overlap ? JSON.stringify(overlap) : undefined).toBeNull();
      };
      for (let tick = 1; tick <= 630; tick++) {
        act(() => advance(tick / 60, false, store.getState()));
        if (tick < 360 || tick % 90 !== 0) continue;
        controls.autoRotate = false;
        const angle = [0, 0.7, 2.2, 4.5][(tick - 360) / 90];
        controls.setAzimuthalAngle(angle);
        for (let settle = 0; settle < 256; settle++) controls.update();
        const difference = controls.getAzimuthalAngle() - angle;
        expect(Math.abs(Math.atan2(Math.sin(difference), Math.cos(difference)))).toBeLessThan(1e-7);
        // Install the current HUD positions after the achieved camera orbit.
        act(() => advance(tick / 60, false, store.getState()));
        if (scenario === 'baseline') checkClearance();
      }

      // Retain the original active-input reproduction, then release input so
      // the real AmbientFloat/voyage ancestors and Drei orbit update actually
      // move. No repeated settling updates before these intermediate frames.
      await render(false);
      if (finished) return;
      const expectedInverse = new THREE.Matrix4();
      const currentWorld = new THREE.Matrix4();
      let projectedSamples = 0, staleProjectionError = 0;
      // Observe every real projection without retaining Vitest mock-call
      // records for every frame/point. The oracle and all samples are unchanged.
      projectionObserver = function (this: THREE.Vector3, viewCamera: THREE.Camera) {
        if (viewCamera === camera) {
          currentWorld.compose(camera.position, camera.quaternion, camera.scale);
          if (camera.parent) currentWorld.premultiply(camera.parent.matrixWorld);
          expectedInverse.copy(currentWorld).invert();
          for (let component = 0; component < 16; component++) {
            staleProjectionError = Math.max(staleProjectionError,
              Math.abs(expectedInverse.elements[component] - camera.matrixWorldInverse.elements[component]));
          }
          projectedSamples++;
        }
        return nativeVectorProject.call(this, viewCamera);
      };
      THREE.Vector3.prototype.project = projectionObserver;
      let ambientStart: THREE.Matrix4 | null = null, actualBodyMovement = 0;
      for (let tick = 631; tick <= 810; tick++) {
        act(() => advance(tick / 60, false, store.getState()));
        scene.updateMatrixWorld(true);
        if (tick === 660) ambientStart = body.matrixWorld.clone();
        if (ambientStart) {
          for (let component = 0; component < 16; component++) {
            actualBodyMovement = Math.max(actualBodyMovement,
              Math.abs(body.matrixWorld.elements[component] - ambientStart.elements[component]));
          }
        }
        if (tick >= 660 && tick % 15 === 0) {
          const consumerSamples = projectedSamples;
          if (scenario === 'baseline') checkClearance();
          expect(projectedSamples).toBe(consumerSamples); // oracle cannot supply the live-projection evidence
        }
      }
      releaseProjectionObserver();
      expect(projectedSamples).toBeGreaterThan(0);
      expect(staleProjectionError).toBeLessThan(1e-9);
      if (!reduced) expect(actualBodyMovement).toBeGreaterThan(1e-5);
      expect(getTabStoreSnapshot().focusId).toBe(tabs[0].id);
      expect(reader.textContent).toBe('retained content 0');
      expect(getTabStoreSnapshot().tabs.filter(tab => tab.kind === 'content')).toHaveLength(workCount);
      // The reader owns the work-side allocation on desktop just as on phone.
      // Retained results must not take a second allowance from the organism's
      // private pane through the old fullscreen card-count docking policy.
      expect.soft(body.parent!.scale.x).toBeCloseTo(1, 5);
      const fullBody = new THREE.Box2(), fullPositions = body.geometry.getAttribute('position');
      for (let vertex = 0; vertex < fullPositions.count; vertex++) {
        point.fromBufferAttribute(fullPositions, vertex).applyMatrix4(body.matrixWorld)
          .applyMatrix4(camera.matrixWorldInverse).applyMatrix4(camera.projectionMatrix);
        fullBody.expandByPoint(pixel.set((point.x + 1) * stage.width / 2, stage.top + (1 - point.y) * stage.height / 2));
      }
      expect.soft(fullBody.min.x).toBeGreaterThanOrEqual(anatomyPane.left);
      expect.soft(fullBody.max.x).toBeLessThanOrEqual(anatomyPane.right);
      expect.soft(fullBody.min.y).toBeGreaterThanOrEqual(phone ? 118 : 211);
      expect.soft(fullBody.max.y).toBeLessThanOrEqual(anatomyPane.bottom);
      if (scenario === 'baseline') return;
      // Zoom is an ordinary installed-control interaction, not an oversized
      // synthetic head. Exercise its actual admitted closest distance as well
      // as the default-distance orbit samples above.
      controls.autoRotate = false;
      for (const angle of [0, 0.7, 2.2, 4.5]) {
        controls.setAzimuthalAngle(angle);
        for (let settle = 0; settle < 256; settle++) controls.update();
        camera.position.sub(controls.target).setLength(controls.minDistance).add(controls.target);
        controls.update();
        expect(controls.getDistance()).toBeCloseTo(6, 7);
        act(() => advance(14, false, store.getState()));
        if (scenario === 'zoom') checkClearance();
      }
      if (scenario === 'zoom') return;
      // Select through the real attention store while body/controls continue
      // moving. Reader delegation changes identity without replacing anatomy,
      // clearing results, or waiting for a settled focus pose.
      const geometry = body.geometry;
      for (const [selection, tab] of tabs.entries()) {
        await act(async () => {
          reader.dataset.workspaceId = tab.id; reader.textContent = tab.content!.code;
          focusWorkspace(tab.id);
        });
        if (finished) return;
        for (let tick = 1; tick <= 12; tick++) {
          act(() => advance(14 + selection * 0.2 + tick / 60, false, store.getState()));
          if (tick === 1 || tick === 6 || tick === 12) checkClearance();
        }
        expect(getTabStoreSnapshot().focusId).toBe(tab.id);
        expect(getTabStoreSnapshot().tabs.map(record => record.id)).toEqual(tabs.map(record => record.id));
        expect(reader.textContent).toBe(tab.content!.code);
        expect(body.geometry).toBe(geometry);
        expect(body.parent!.scale.x).toBeCloseTo(1, 5);
      }
    } finally { releaseProjectionObserver(); await act(async () => { root.unmount(); }); host.remove(); }
  },
  crowdingScenario === 'baseline' ? undefined : 15000,
);
}

// No result exists to suppress pointer attention via conductor fallback.
// This directly protects the panel guard and held/Stop precedence with History.
it.each([false, true])('yields pointer attention to panel-only History and preserves sovereign priority; reduced motion=%s', async reduced => {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  localStorage.removeItem('gagos-pause-motion-v1');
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
  const render = async (projection = physical, inputAttentionActive = false) => {
    await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={projection}
      inputAttentionActive={inputAttentionActive} />); });
  };
  try {
    await render(); frames(600, -1);
    let cloud!: THREE.Points;
    store.getState().scene.traverse(object => { if (object instanceof THREE.Points) cloud = object; });
    const body = cloud.parent!.parent!, geometry = cloud.geometry;
    if (!reduced) expect(body.rotation.y).toBeLessThan(-0.8); // real pointer response before panel admission
    await act(async () => { openWorkspacePanel('history', 'Recent activity'); });
    expect(getTabStoreSnapshot().tabs).toHaveLength(0);
    frames(600, 1);
    expect.soft(body.rotation.y).toBeCloseTo(-0.78, 5);
    const material = cloud.material as THREE.ShaderMaterial;
    expect.soft(material.uniforms.uAwaken.value).toBeLessThan(0.0001);
    frames(240, -1);
    expect.soft(body.rotation.y).toBeCloseTo(-0.78, 5);
    expect.soft(material.uniforms.uAwaken.value).toBeLessThan(0.0001);
    await act(async () => {
      const decision = showApprovalSurface({ requestRef: 'history-priority-fixture', summary: 'Proposed write',
        explanation: '', diff: '+ proposed', command: '', kindLabel: 'Write', filepath: 'proposed.py', content: 'proposed' },
        { seatIndex: 6, originLocal: [0, -2, 0], targetLocal: [1, -1.8, 0.8] });
      setMaterializedTabLifecycle(decision.id, 'live');
    });
    await render({ ...physical, phase: 'awaiting-human', taskState: 'needs-permission', motion: 'hold',
      cortex: { posture: 'attention' }, membrane: { state: 'held' } }, true); frames(600, -1);
    if (reduced) expect(body.rotation.y).toBeCloseTo(-0.78, 5);
    else expect(body.rotation.y).toBeGreaterThan(-0.78); // actual decision wins over input and History
    expect(getTabStoreSnapshot().focusId).toBe('history');
    await render({ ...physical, phase: 'stopped', taskState: 'stopped',
      cortex: { posture: 'stopped' }, membrane: { state: 'stopped' } }, true); frames(600, 1);
    expect(body.rotation.y).toBeCloseTo(-0.78, 5);
    expect(body.rotation.x).toBeCloseTo(0.05, 5);
    expect(getTabStoreSnapshot().focusId).toBe('history');
    expect(cloud.geometry).toBe(geometry);
  } finally { await act(async () => { root.unmount(); }); }
});

// Mutation caught: selecting a real DOM panel leaves the fused body aiming at
// a background result (or at the pointer) while cortical currents use the panel.
it.each([{ full: false, reduced: false }, { full: true, reduced: false },
  { full: false, reduced: true }, { full: true, reduced: true }])(
  'keeps body attention with selected History; seats full=$full reduced motion=$reduced', async ({ full, reduced }) => {
    vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
    localStorage.removeItem('gagos-pause-motion-v1');
    const reader = showContentSurface({ filepath: 'retained.py', language: 'python', code: 'retained partial' },
      { seatIndex: 3, originLocal: [0, -1.4, 0], targetLocal: [-1, -1, 0.8] });
    setMaterializedTabLifecycle(reader.id, 'live');
    if (full) for (let seat = 0; seat < 12; seat++) {
      if (seat === 3) continue;
      const result = showContentSurface({ filepath: `background-${seat}.py`, language: 'python', code: 'background' },
        { seatIndex: seat, originLocal: [0, -1.4, 0], targetLocal: [-1, -1, 0.8] });
      setMaterializedTabLifecycle(result.id, 'live');
    }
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
    const render = async (inputAttentionActive = false) => {
      await act(async () => { root.render(<CortexEngine mode="observe" activity={0} tier="low" physical={physical}
        inputAttentionActive={inputAttentionActive} />); });
    };
    try {
      await render(); frames(600, -1);
      let cloud!: THREE.Points;
      store.getState().scene.traverse(object => { if (object instanceof THREE.Points) cloud = object; });
      const body = cloud.parent!.parent!, geometry = cloud.geometry;
      if (!reduced) expect(body.rotation.y).toBeLessThan(-0.78);
      await act(async () => { openWorkspacePanel('history', 'Recent activity'); });
      const panel = getTabStoreSnapshot().panels!.find(candidate => candidate.id === 'history')!;
      expect(panel.seatIndex === null).toBe(full);
      frames(600, 1);
      expect.soft(body.rotation.y).toBeCloseTo(-0.78, 5); // panel owns attention, never the left result/right pointer
      if (full || reduced) expect.soft(body.rotation.x).toBeCloseTo(0.05, 5);
      else expect.soft(body.rotation.x).toBeLessThan(0.05); // real admitted panel anchor
      frames(240, -1);
      expect.soft(body.rotation.y).toBeCloseTo(-0.78, 5);
      expect(getTabStoreSnapshot().focusId).toBe('history');
      expect(getTabStoreSnapshot().tabs.find(tab => tab.id === reader.id)?.content?.code).toBe('retained partial');
      expect(cloud.geometry).toBe(geometry);
      expect(SCENE_UNIFORMS.uHold.value).toBe(0);
      await render(true); frames(600, 1);
      if (!reduced) expect(body.rotation.x).toBeLessThan(0.05); // local intake can still take attention
      expect(getTabStoreSnapshot().focusId).toBe('history');
      await render(false);
      await act(async () => { focusWorkspace(reader.id); }); frames(600, 1);
      if (!reduced) expect(body.rotation.y).toBeLessThan(-0.78); // same result returns, without remount
      expect(getTabStoreSnapshot().focusId).toBe(reader.id);
      expect(cloud.geometry).toBe(geometry);
    } finally { await act(async () => { root.unmount(); }); }
  });
