import { act, Suspense } from 'react';
import { _roots, createRoot, extend, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import BrainPointField from '../../superbrain/components/canvas/BrainPointField';
import { BrainModel, SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import { samplePointField } from '../../superbrain/lib/pointFieldSampler';

/**
 * 2026-12-28: at each opening the page stood still for 0.8 seconds. The being's
 * 256,000 points were computed three times, 0.2 seconds each: a text in the scene
 * waited for its font, React began the whole scene anew each time, and threw the
 * finished points away. Real being, real cloud, real React; only the asset's
 * shape, the texts and WebGL are stood in for.
 */
const wait = vi.hoisted(() => ({ halo: null as Promise<void> | null, tabs: null as Promise<void> | null }));
vi.mock('../../superbrain/lib/brainScene', async () => {
  const { Group, Mesh, BoxGeometry, MeshBasicMaterial } = await import('three');
  const scene = new Group();
  scene.add(new Mesh(new BoxGeometry(), new MeshBasicMaterial({ color: '#7bf5fb' })));
  return { preloadBrainScene() {}, useBrainScene: () => scene };
});
vi.mock('../../superbrain/components/canvas/MemoryHalo', () => ({ default() {
  if (wait.halo) throw wait.halo;
  return null;
} }));
vi.mock('../../superbrain/components/canvas/MaterializationLayer', () => ({ default() {
  if (wait.tabs) throw wait.tabs;
  return null;
} }));
vi.mock('../../superbrain/lib/pointFieldSampler', { spy: true });
extend({ Points: THREE.Points, Group: THREE.Group, Mesh: THREE.Mesh, SphereGeometry: THREE.SphereGeometry,
  TorusGeometry: THREE.TorusGeometry, MeshBasicMaterial: THREE.MeshBasicMaterial, MeshStandardMaterial: THREE.MeshStandardMaterial });

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 404 }));
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }));
  vi.mocked(samplePointField).mockClear();
});
afterEach(() => { wait.halo = null; wait.tabs = null; vi.unstubAllGlobals(); });

async function scene() {
  const canvas = document.createElement('canvas'), root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, getPixelRatio: () => 1, setSize() {}, setPixelRatio() {}, render() {} } as unknown as RootState['gl'];
  await root.configure({ gl, camera: new THREE.PerspectiveCamera(26, 1, 0.1, 100), scene: new THREE.Scene(),
    frameloop: 'never', size: { width: 720, height: 720, left: 0, top: 0 } });
  return { root, clouds: () => {
    const seen: THREE.Points[] = [];
    store.getState().scene.traverseVisible((object) => { if (object instanceof THREE.Points) seen.push(object); });
    return seen;
  } };
}

it('however often the scene starts over, the points of the being are made once', async () => {
  const { root, clouds } = await scene();
  const fonts: (() => void)[] = [];
  let loaded = 0;
  function Text({ needs }: { needs: number }) {
    if (loaded < needs) throw new Promise<void>((resolve) => { fonts.push(() => { loaded = needs; resolve(); }); });
    return null;
  }
  const source = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial());
  try {
    await act(async () => { root.render(<Suspense fallback={null}>
      <BrainPointField source={source} uniforms={{ ...SCENE_UNIFORMS }} count={600} spineCount={200} />
      <Text needs={1} /><Text needs={2} />
    </Suspense>); });
    expect(clouds()).toHaveLength(0);
    while (fonts.length && loaded < 2) await act(async () => { fonts.splice(0).forEach((arrive) => arrive()); });
    expect(clouds()).toHaveLength(1);
    expect(clouds()[0].geometry.getAttribute('position').count).toBe(800);
    expect(samplePointField).toHaveBeenCalledTimes(1);
  } finally { await act(async () => { root.unmount(); }); }
});

it.each(['halo', 'tabs'] as const)('a text that waits for its font never takes the being away (%s)', async (which) => {
  const { root, clouds } = await scene();
  let arrive!: () => void;
  wait[which] = new Promise<void>((resolve) => { arrive = () => { wait[which] = null; resolve(); }; });
  try {
    await act(async () => { root.render(<Suspense fallback={null}><BrainModel activity={0} mode="observe"
      burst={{ current: { intensity: 0, lastBurst: 0 } }} arrival={{ current: 0 }} tier="low" uniforms={SCENE_UNIFORMS} /></Suspense>); });
    expect(clouds()).toHaveLength(1);
    const cloud = clouds()[0];
    await act(async () => { arrive(); });
    expect(clouds()).toEqual([cloud]);
  } finally { await act(async () => { root.unmount(); }); }
});
