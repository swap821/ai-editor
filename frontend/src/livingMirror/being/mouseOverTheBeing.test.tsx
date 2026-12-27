import { act } from 'react';
import { _roots, createRoot, events, extend, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { BrainModel, SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import BrainPointField from '../../superbrain/components/canvas/BrainPointField';
import '../../superbrain/lib/cloudsIgnoreTheMouse';

/**
 * 2026-12-27: one move of the mouse over the being stood the page still for 61
 * seconds. The being listened to the mouse for a click that did nothing any more,
 * and it is up to 256,000 points: every point near the mouse was an answer of its
 * own, and the event system compares each answer with each. Real being, real cloud,
 * real event system; only the asset's shape and WebGL are stood in for.
 */
vi.mock('../../superbrain/lib/brainScene', async () => {
  const { Group, Mesh, BoxGeometry, MeshBasicMaterial } = await import('three');
  const scene = new Group();
  scene.add(new Mesh(new BoxGeometry(), new MeshBasicMaterial({ color: '#7bf5fb' })));
  return { preloadBrainScene() {}, useBrainScene: () => scene };
});
vi.mock('../../superbrain/components/canvas/MemoryHalo', () => ({ default: () => null }));
vi.mock('../../superbrain/components/canvas/MaterializationLayer', () => ({ default: () => null }));
extend({ Points: THREE.Points, Group: THREE.Group, Mesh: THREE.Mesh, SphereGeometry: THREE.SphereGeometry,
  TorusGeometry: THREE.TorusGeometry, MeshBasicMaterial: THREE.MeshBasicMaterial, MeshStandardMaterial: THREE.MeshStandardMaterial });
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', async () => new Response('{}', { status: 404 }));
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }));
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

async function scene() {
  const canvas = document.createElement('canvas'), root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const camera = new THREE.PerspectiveCamera(26, 1, 0.1, 100);
  camera.position.set(0, 0, 15); camera.updateMatrixWorld();
  const gl = { domElement: canvas, getPixelRatio: () => 1, setSize() {}, setPixelRatio() {}, render() {} } as unknown as RootState['gl'];
  await root.configure({ gl, events, camera, scene: new THREE.Scene(), frameloop: 'never', size: { width: 720, height: 720, left: 0, top: 0 } });
  const mouse = (x: number, y: number) => act(() => {
    store.getState().scene.updateMatrixWorld(true);
    store.getState().events.handlers!.onPointerMove(Object.assign(new Event('pointermove'), { offsetX: x, offsetY: y, pointerId: 1 }) as unknown as PointerEvent);
  });
  return { root, mouse, internal: store.getState().internal, points: () => {
    let cloud!: THREE.Points;
    store.getState().scene.traverse((object) => { if (object instanceof THREE.Points) cloud = object; });
    return cloud;
  } };
}

it('nothing in the being listens to the mouse', async () => {
  const { root, mouse, internal, points } = await scene();
  try {
    await act(async () => { root.render(<BrainModel activity={0} mode="observe" burst={{ current: { intensity: 0, lastBurst: 0 } }}
      arrival={{ current: 0 }} tier="low" uniforms={SCENE_UNIFORMS} />); });
    expect(points().geometry.getAttribute('position').count).toBe(51000);
    expect(internal.interaction).toEqual([]);
    mouse(360, 360); mouse(372, 351);
    expect(internal.hovered.size).toBe(0);
  } finally { await act(async () => { root.unmount(); }); }
});

it('a cloud of points is never what lies under the mouse, whatever listens around it', async () => {
  const { root, mouse, internal } = await scene();
  const over = vi.fn();
  const source = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial());
  try {
    await act(async () => { root.render(<group onPointerOver={over}>
      <BrainPointField source={source} uniforms={{ ...SCENE_UNIFORMS }} count={600} spineCount={200} />
    </group>); });
    expect(internal.interaction).toHaveLength(1);
    mouse(360, 360); mouse(372, 351);
    expect(internal.hovered.size).toBe(0);
    expect(over).not.toHaveBeenCalled();
  } finally { await act(async () => { root.unmount(); }); }
});
