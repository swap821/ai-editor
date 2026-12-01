import { act, createRef } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { advance, createRoot, extend, _roots, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import MaterializedTab from '../../superbrain/components/canvas/MaterializedTab';
import MaterializationLayer from '../../superbrain/components/canvas/MaterializationLayer';
import {
  __resetTabStoreForTests,
  closeWorkspace,
  focusWorkspace,
  getTabStoreSnapshot,
  reopenMaterializedTab,
  setMaterializedTabLifecycle,
  finishMaterializedTabRetraction,
  showContentSurface,
  updateMaterializedTab,
} from '../../superbrain/lib/tabStore';
import {
  __resetSpineFusionForTests,
  setBodyGroupWorldMatrix,
  setSpineFusion,
  setBrainDockScale,
  setCortexShape,
} from '../../superbrain/lib/spineFusionBus';
import { getContentSurfacePlacement } from '../../superbrain/lib/materializedSurfaceAnchors';
import { LivingWorkspaceShell } from '../LivingWorkspaceShell';
import { WorkspaceConnectionOverlay } from './WorkspaceConnectionOverlay';
import { WorkspaceConnectionProjection } from './WorkspaceConnectionProjection';
import { setAmbientMotionPaused, useReducedMotion } from '../../superbrain/lib/reducedMotion';
import { POINTS_REABSORPTION_MS, POINTS_SLAB_RETRACT_MS } from '../../superbrain/lib/reabsorptionTiming';
import type { PhysicalBodyProjection } from '../../superbrain/lib/bodyPosture';
// Actual R3F surface, DOM reader, identity/lifecycle stores and connection.
// Only WebGL and remote font shaping are substituted: these assertions prove
// presentation ownership, not GPU output, phone hardware or visual acceptance.
vi.mock('@react-three/drei', async (original) => ({
  ...await original<typeof import('@react-three/drei')>(),
  Text: ({ children }: { children: string }) => <group name={`text:${children}`} />,
}));
extend({ Group: THREE.Group, Mesh: THREE.Mesh, Points: THREE.Points, LineSegments: THREE.LineSegments,
  BufferGeometry: THREE.BufferGeometry, BufferAttribute: THREE.BufferAttribute, SphereGeometry: THREE.SphereGeometry, PlaneGeometry: THREE.PlaneGeometry,
  BoxGeometry: THREE.BoxGeometry, TorusGeometry: THREE.TorusGeometry, TubeGeometry: THREE.TubeGeometry,
  CylinderGeometry: THREE.CylinderGeometry, ShapeGeometry: THREE.ShapeGeometry,
  MeshBasicMaterial: THREE.MeshBasicMaterial, MeshStandardMaterial: THREE.MeshStandardMaterial,
  PointsMaterial: THREE.PointsMaterial, LineBasicMaterial: THREE.LineBasicMaterial, ShaderMaterial: THREE.ShaderMaterial });
beforeEach(() => {
  __resetTabStoreForTests(); __resetSpineFusionForTests();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 503, json: async () => ({}) })));
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const empty = this instanceof HTMLElement && (this.hidden || this.style.display === 'none');
    const value = this.matches('.lm-surface, .approval-panel')
      ? { x: 477, y: 200, width: empty ? 0 : 935, height: empty ? 0 : 450 }
      : { x: 0, y: 0, width: 1440, height: 900 };
    return { ...value, left: value.x, top: value.y, right: value.x + value.width,
      bottom: value.y + value.height, toJSON: () => value };
  });
  setSpineFusion(1, [0, 0, 0]); setBodyGroupWorldMatrix(new THREE.Matrix4());
});
afterEach(() => { cleanup(); __resetTabStoreForTests(); __resetSpineFusionForTests();
  window.localStorage.removeItem('gagos-pause-motion-v1'); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
function MaterializedReaders({ snapshot, fullLayer = false, physical, breathRef }: { snapshot: ReturnType<typeof getTabStoreSnapshot>; fullLayer?: boolean; physical?: PhysicalBodyProjection; breathRef?: {value:number} }) {
  const reducedMotion = useReducedMotion(); // same reactive source as the actual CortexEngine
  if (fullLayer) return <MaterializationLayer reducedMotion={reducedMotion} physical={physical} breathRef={breathRef} />;
  return snapshot.tabs.filter(tab => tab.kind === 'content').map(tab => <MaterializedTab key={tab.id} tab={tab}
    reducedMotion={reducedMotion} focused={snapshot.focusId === tab.id} workspaceCount={snapshot.tabs.length} />);
}
async function mount(reducedMotion: boolean, withReader = true, experienceMode: 'beginner' | 'expert' = 'beginner', reaching = false, fullLayer = false, physical?: PhysicalBodyProjection, breathRef?: {value:number}, decoyCanvas = false) {
  setAmbientMotionPaused(reducedMotion);
  const first = showContentSurface({ filepath: 'first.txt', language: 'text', code: 'first retained content' }, getContentSurfacePlacement(2));
  if (!reaching) setMaterializedTabLifecycle(first.id, 'live');
  const overlayRef = createRef<SVGSVGElement>();
  const dom = render(<div className="lm-app">{decoyCanvas && <canvas data-decoy="true" />}<canvas data-renderer="true" />
    {withReader && <LivingWorkspaceShell experienceMode={experienceMode} />}
    <WorkspaceConnectionOverlay overlayRef={overlayRef} />
  </div>);
  const canvas = dom.container.querySelector<HTMLCanvasElement>('canvas[data-renderer]')!;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
  camera.position.set(0, 0, 10); camera.updateMatrixWorld();
  camera.setViewOffset(460, 900, 0, 0, 1440, 900);
  const root = createRoot(canvas);
  const store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio:()=>1 } as unknown as RootState['gl'];
  await root.configure({ gl, scene, camera, frameloop: 'never', size: { width: 1440, height: 900, left: 0, top: 0 } });
  // Like PresenceViewport, install pane framing after R3F configures stage size.
  camera.setViewOffset(460, 900, 0, 0, 1440, 900);
  const commit = async () => {
    const snapshot = getTabStoreSnapshot();
    await act(async () => { root.render(<>
      <MaterializedReaders snapshot={snapshot} fullLayer={fullLayer} physical={physical} breathRef={breathRef} />
      <WorkspaceConnectionProjection overlayRef={overlayRef} snapshot={snapshot} breathRef={breathRef} />
    </>); });
  };
  const sync = async () => { await commit(); act(() => advance(1, false, store.getState())); };
  await sync();
  return { first, dom, scene, sync, commit, overlayRef, store,
    setPhysical: async (next: PhysicalBodyProjection) => { physical = next; await sync(); },
    close: async () => { await act(async () => root.unmount()); dom.unmount(); } };
}

it.each([false, true])('keeps eleven waiting outlines separate from the mounted cortex when the paired side budget is exhausted (reduced=%s)', async reducedMotion => {
  const view = await mount(reducedMotion, true, 'beginner', false, true);
  // Controlled mounted geometry exercises the real shape publisher and Layer,
  // not a mocked fit helper. Its world envelope is the review's ±.35/±.2 witness.
  // This is numerical surface/consumer proof, not the protected GLB or GPU.
  view.scene.scale.setScalar(3.02);
  const geometry = new THREE.BoxGeometry(0.7 / 3.02, 0.4 / 3.02, 0.02 / 3.02);
  geometry.computeBoundingBox();
  const material = new THREE.MeshBasicMaterial();
  const head = new THREE.Mesh(geometry, material);
  view.scene.add(head); setCortexShape(head, geometry.boundingBox!);
  try {
    act(() => {
      for (const seat of [0, 1, 3, 4, 5, 6, 7, 8, 9, 10, 11]) {
        const tab = showContentSurface({ filepath: `cramped-${seat}.txt`, language: 'text', code: 'retained cramped work' }, getContentSurfacePlacement(seat));
        setMaterializedTabLifecycle(tab.id, 'live');
      }
      focusWorkspace(view.first.id);
    });
    const reader = screen.getByRole('region', { name: 'Selected workspace' });
    const ids = getTabStoreSnapshot().tabs.map(tab => tab.id);
    const camera = view.store.getState().camera as THREE.PerspectiveCamera;
    camera.fov = 24;
    for (const [width, height] of [[20, 56], [56, 20], [460, 720]] as const) {
      camera.setViewOffset(width, height, -12, -250, 1440, 900);
      await view.sync(); view.scene.updateMatrixWorld(true); camera.updateMatrixWorld();
      const projectOutline = (mesh: THREE.Mesh) => {
        const box = new THREE.Box2(), positions = mesh.geometry.getAttribute('position');
        for (let vertex = 0; vertex < positions.count; vertex++) {
          const point = new THREE.Vector3().fromBufferAttribute(positions, vertex).applyMatrix4(mesh.matrixWorld).project(camera);
          box.expandByPoint(new THREE.Vector2((point.x + 1) * 720, (1 - point.y) * 450));
        }
        return box;
      };
      const cortex = projectOutline(head), slabs: THREE.Box2[] = [];
      view.scene.traverse(node => {
        if (!(node instanceof THREE.Mesh) || node.geometry.type !== 'ExtrudeGeometry') return;
        for (let owner: THREE.Object3D | null = node; owner; owner = owner.parent) if (!owner.visible) return;
        slabs.push(projectOutline(node));
      });
      expect(slabs).toHaveLength(11); // No silent removal, zero-scale or count waiver.
      for (const slab of slabs) {
        expect.soft(slab.max.x - slab.min.x).toBeGreaterThan(0);
        expect.soft(slab.max.y - slab.min.y).toBeGreaterThan(0);
        expect.soft(slab.intersectsBox(cortex), JSON.stringify({ width, height, slab, cortex })).toBe(false);
        expect.soft(slab.min.x).toBeGreaterThanOrEqual(12 + Math.min(12, width / 5));
        expect.soft(slab.max.x).toBeLessThanOrEqual(12 + width - Math.min(12, width / 5));
        expect.soft(slab.min.y).toBeGreaterThanOrEqual(250 + Math.min(12, height / 5));
        expect.soft(slab.max.y).toBeLessThanOrEqual(250 + height - Math.min(12, height / 5));
      }
      for (let index = 0; index < slabs.length; index++) for (const other of slabs.slice(index + 1)) {
        expect.soft(slabs[index].intersectsBox(other), JSON.stringify({ width, height, slab: slabs[index], other })).toBe(false);
      }
      expect(getTabStoreSnapshot().tabs.map(tab => tab.id)).toEqual(ids);
      expect(getTabStoreSnapshot().focusId).toBe(view.first.id);
      expect(screen.getByRole('region', { name: 'Selected workspace' })).toBe(reader);
      expect(screen.getByText('first retained content')).toBeVisible();
    }
  } finally { head.removeFromParent(); geometry.dispose(); material.dispose(); await view.close(); }
});

it('keeps eleven simultaneously retiring slabs in distinct painted slots with no focused workspace', async () => {
  // Freeze the actual admission/retirement clock before any async renderer work.
  // Date.now is unrelated: runner contention could otherwise consume the slab
  // lifetime during sync and test only an arbitrary subset of eleven identities.
  let now = 10000; // integer origin keeps exact millisecond boundaries representable
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  const view = await mount(false, false, 'beginner', false, true);
  try {
    act(() => {
      for (const seat of [0, 1, 3, 4, 5, 6, 7, 8, 9, 10]) {
        const tab = showContentSurface({ filepath: `retiring-${seat}.txt`, language: 'text', code: 'retained' }, getContentSurfacePlacement(seat));
        setMaterializedTabLifecycle(tab.id, 'live');
      }
    });
    await view.sync();
    const originalIds = getTabStoreSnapshot().tabs.map(tab => tab.id);
    act(() => { for (const id of originalIds) closeWorkspace(id); });
    await view.sync(); view.scene.updateMatrixWorld(true);
    const boxes: THREE.Box2[] = [];
    view.scene.traverse(node => {
      if (!(node instanceof THREE.Mesh) || node.geometry.type !== 'ExtrudeGeometry') return;
      for (let owner: THREE.Object3D | null = node; owner; owner = owner.parent) if (!owner.visible) return;
      const box = new THREE.Box2(), vertices = node.geometry.getAttribute('position');
      for (let vertex = 0; vertex < vertices.count; vertex++) {
        const point = new THREE.Vector3().fromBufferAttribute(vertices, vertex).applyMatrix4(node.matrixWorld).project(view.store.getState().camera);
        box.expandByPoint(new THREE.Vector2((point.x + 1) * 720, (1 - point.y) * 450));
      }
      boxes.push(box);
    });
    expect(boxes).toHaveLength(11);
    for (let index = 0; index < boxes.length; index++) for (const other of boxes.slice(index + 1)) {
      expect.soft(boxes[index].intersectsBox(other)).toBe(false);
    }
    expect(getTabStoreSnapshot().tabs.map(tab => tab.id)).toEqual(originalIds);
    expect(getTabStoreSnapshot().tabs.every(tab => tab.lifecycle === 'retracting')).toBe(true);
    expect(getTabStoreSnapshot().focusId).toBeNull();

    const paintedCount = () => {
      let count = 0;
      view.scene.traverse(node => {
        if (!(node instanceof THREE.Mesh) || node.geometry.type !== 'ExtrudeGeometry') return;
        for (let owner: THREE.Object3D | null = node; owner; owner = owner.parent) if (!owner.visible) return;
        count++;
      });
      return count;
    };
    // The timeline is controlled, not disabled. The eleven slabs still paint
    // until the existing dissolve boundary; records survive for their return.
    now += POINTS_SLAB_RETRACT_MS - 1;
    await view.sync();
    expect(paintedCount()).toBe(11);
    now++;
    await view.sync();
    expect(paintedCount(), JSON.stringify({ now, phases: getTabStoreSnapshot().tabs.map(tab => ({
      id: tab.id, lifecycle: tab.lifecycle, elapsed: now - tab.phaseStartedAt,
    })) })).toBe(0);
    expect(getTabStoreSnapshot().tabs.map(tab => tab.id)).toEqual(originalIds);
    now += POINTS_REABSORPTION_MS - POINTS_SLAB_RETRACT_MS;
    await view.sync();
    expect(getTabStoreSnapshot().tabs, JSON.stringify({ now, phases: getTabStoreSnapshot().tabs.map(tab => ({
      id: tab.id, lifecycle: tab.lifecycle, elapsed: now - tab.phaseStartedAt,
    })) })).toHaveLength(0);
    expect(getTabStoreSnapshot().recoverableTabs?.map(tab => tab.id)).toEqual(originalIds);
  } finally { await view.close(); }
});

it.each([false, true])('actual orchestration retains each workspace nerve/socket seat across attention, insertion and body docking (reduced=%s)', async reducedMotion => {
  const view = await mount(reducedMotion, true, 'beginner', false, true);
  try {
    const reader = screen.getByText('first retained content');
    const readingBody = reader.closest<HTMLElement>('.lm-surface__body')!;
    readingBody.scrollTop = 70; fireEvent.scroll(readingBody);
    let lowerId = '';
    act(() => {
      const middle = showContentSurface({ filepath: 'middle.txt', language: 'text', code: 'middle result' }, getContentSurfacePlacement(4));
      const lower = showContentSurface({ filepath: 'lower.txt', language: 'text', code: 'lower result' }, getContentSurfacePlacement(8));
      lowerId = lower.id;
      setMaterializedTabLifecycle(middle.id, 'live'); setMaterializedTabLifecycle(lower.id, 'live');
      focusWorkspace(view.first.id);
    });
    await view.sync();
    const lowerRoot = view.scene.children.find(root => root.getObjectByName('text:lower.txt'))!;
    const tube = lowerRoot.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
    const socket = lowerRoot.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 7) as THREE.Mesh;
    // Hand-derived seat8 from the twelve-anchor cord: y=-.92-1.93*(8/11),
    // z=-.42+.04*sin(pi*8/11). Not a curve/projection helper under test.
    const anchor = new THREE.Vector3(0, -0.92 - 1.93 * 8 / 11, -0.42 + 0.04 * Math.sin(Math.PI * 8 / 11));
    let fusionScale = 1;
    const weld = new THREE.Vector3();
    const checkAnchor = (scale: number) => {
      const expected = anchor.clone().multiplyScalar(fusionScale).add(weld).multiplyScalar(scale);
      expect.soft(tube.geometry.parameters.path.getPoint(0).distanceTo(expected)).toBeLessThan(1e-6);
      expect.soft(socket.position.distanceTo(expected)).toBeLessThan(1e-6);
      expect(getTabStoreSnapshot().tabs.find(tab => tab.id === lowerId)?.seatIndex).toBe(8);
      for (const [name, seat] of [['first.txt', 2], ['middle.txt', 4], ['later.txt', 10], ['upper.txt', 1]] as const) {
        const root = view.scene.children.find(node => node.getObjectByName(`text:${name}`));
        if (!root) continue; // later/upper have not yet been inserted
        const retainedTube = root.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
        const retainedSocket = root.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 7) as THREE.Mesh;
        const ownAnchor = new THREE.Vector3(0, -0.92 - 1.93 * seat / 11, -0.42 + 0.04 * Math.sin(Math.PI * seat / 11))
          .multiplyScalar(fusionScale).add(weld).multiplyScalar(scale);
        expect.soft(retainedTube.geometry.parameters.path.getPoint(0).distanceTo(ownAnchor), name).toBeLessThan(1e-6);
        expect.soft(retainedSocket.position.distanceTo(ownAnchor), name).toBeLessThan(1e-6);
      }
    };
    expect(lowerRoot.visible).toBe(true);
    checkAnchor(1);
    // A later insertion preserves both waiting index and endpoint. React still
    // replaces declarative geometry when the work count changes; a valid
    // position cache must not bless a newly installed standalone tube.
    act(() => {
      const later = showContentSurface({ filepath: 'later.txt', language: 'text', code: 'later result' }, getContentSurfacePlacement(10));
      setMaterializedTabLifecycle(later.id, 'live');
    });
    await view.sync(); checkAnchor(1);
    // Inserting an earlier conductor seat changes waitingIndex, not identity.
    act(() => {
      const upper = showContentSurface({ filepath: 'upper.txt', language: 'text', code: 'upper result' }, getContentSurfacePlacement(1));
      setMaterializedTabLifecycle(upper.id, 'live');
    });
    await view.sync(); checkAnchor(1);
    // Endpoints remain still at this frame; a changed body origin alone must
    // refresh the live nerve, not leave it attached to the old unshrunk body.
    act(() => setBrainDockScale(0.73));
    await view.sync(); checkAnchor(0.73);
    fusionScale = 0.86; weld.set(0.12, -0.04, 0.09);
    act(() => setSpineFusion(fusionScale, [weld.x, weld.y, weld.z]));
    await view.sync(); checkAnchor(0.73);
    act(() => focusWorkspace(lowerId)); await view.sync();
    expect(lowerRoot.visible).toBe(false); // same result yields to its real DOM owner
    expect(screen.getByText('lower result')).toBeVisible();
    checkAnchor(0.73);
    const projected = anchor.clone().multiplyScalar(fusionScale).add(weld).multiplyScalar(0.73).project(view.store.getState().camera);
    const sourceX = Math.round((projected.x + 1) * 1440 / 2 * 2) / 2;
    const sourceY = Math.round((1 - projected.y) * 900 / 2 * 2) / 2;
    expect(view.overlayRef.current!.querySelector('path')!.getAttribute('d')).toMatch(new RegExp(`^M ${sourceX} ${sourceY} `));
    act(() => focusWorkspace(view.first.id)); await view.sync();
    expect(lowerRoot.visible).toBe(true); checkAnchor(0.73);
    expect(screen.getByText('first retained content')).toBe(reader);
    expect(readingBody.scrollTop).toBe(70);
  } finally { await view.close(); }
});

it.each([false, true])('reuses the live HUD tube and restores the one-workspace fallback socket with once-only retirement disposal (reduced=%s)', async reducedMotion => {
  const view = await mount(reducedMotion, true, 'beginner', false, true);
  const disposals: ReturnType<typeof vi.spyOn>[] = [];
  let closed = false;
  try {
    let otherId = '';
    act(() => {
      const other = showContentSurface({ filepath: 'other.txt', language: 'text', code: 'other result' }, getContentSurfacePlacement(8));
      otherId = other.id; setMaterializedTabLifecycle(otherId, 'live'); focusWorkspace(otherId);
      setBrainDockScale(0.73);
    });
    await view.sync();
    const firstRoot = view.scene.children.find(root => root.getObjectByName('text:first.txt'))!;
    const tube = firstRoot.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
    const socket = firstRoot.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 7) as THREE.Mesh;
    const initialHud = tube.geometry;
    const disposeInitial = vi.spyOn(initialHud, 'dispose'); disposals.push(disposeInitial);
    // Exact same stationary endpoint/root: no frame-loop allocation/disposal.
    for (let frame = 0; frame < 30; frame++) act(() => advance(1, false, view.store.getState()));
    expect(tube.geometry).toBe(initialHud); expect(disposeInitial).not.toHaveBeenCalled();
    let laterId = '';
    act(() => {
      const later = showContentSurface({ filepath: 'later.txt', language: 'text', code: 'later result' }, getContentSurfacePlacement(10));
      laterId = later.id; setMaterializedTabLifecycle(laterId, 'live');
    });
    await view.sync();
    expect(tube.geometry).toBe(initialHud);
    expect(disposeInitial).not.toHaveBeenCalled();
    act(() => {
      for (const id of [otherId, laterId]) {
        closeWorkspace(id);
        const retiring = getTabStoreSnapshot().tabs.find(tab => tab.id === id)!;
        finishMaterializedTabRetraction(id, retiring.retractionToken);
      }
    });
    await view.sync();
    // Closing other results releases attention, rather than implicitly
    // selecting this one. Explicitly select it to test its reader-loss fallback.
    act(() => focusWorkspace(view.first.id)); await view.sync();
    expect(getTabStoreSnapshot().focusId).toBe(view.first.id);
    expect(firstRoot.visible).toBe(false);
    // The real selected reader owns the last result until it becomes missing.
    await act(async () => { view.dom.container.querySelector<HTMLElement>('.lm-surface')!.hidden = true; });
    await view.sync();
    expect(firstRoot.visible).toBe(true);
    const fallbackOrigin = new THREE.Vector3(...getTabStoreSnapshot().tabs[0].originLocal);
    expect.soft(tube.geometry.parameters.path.getPoint(0).distanceTo(fallbackOrigin)).toBeLessThan(1e-6);
    expect.soft(socket.position.distanceTo(fallbackOrigin)).toBeLessThan(1e-6);
    expect.soft(disposeInitial).toHaveBeenCalledTimes(1);
    expect(tube.geometry).not.toBe(initialHud);
    // Return to orchestration, then unmount with a live dynamic tube installed.
    act(() => {
      const final = showContentSurface({ filepath: 'final.txt', language: 'text', code: 'final result' }, getContentSurfacePlacement(8));
      setMaterializedTabLifecycle(final.id, 'live'); focusWorkspace(final.id);
    });
    await view.sync();
    const finalHud = tube.geometry, disposeFinal = vi.spyOn(finalHud, 'dispose'); disposals.push(disposeFinal);
    expect(finalHud).not.toBe(initialHud);
    await view.close(); closed = true;
    expect.soft(disposeFinal).toHaveBeenCalledTimes(1);
    expect.soft(disposeInitial).toHaveBeenCalledTimes(1);
  } finally { if (!closed) await view.close(); for (const spy of disposals) spy.mockRestore(); }
});

it('an explicitly unseated standalone background placement keeps its own root through dock and fusion changes', async () => {
  const view = await mount(true, false);
  try {
    act(() => {
      updateMaterializedTab(view.first.id, { seatIndex: undefined, originLocal: [0.3, -1.4, 0.2] });
      const other = showContentSurface({ filepath: 'other.txt', language: 'text', code: 'other result' }, getContentSurfacePlacement(8));
      setMaterializedTabLifecycle(other.id, 'live'); focusWorkspace(other.id);
      setSpineFusion(0.84, [0.17, -0.03, 0.08]); setBrainDockScale(0.73);
    });
    await view.sync();
    const firstRoot = view.scene.children.find(root => root.getObjectByName('text:first.txt'))!;
    const tube = firstRoot.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
    const socket = firstRoot.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 7) as THREE.Mesh;
    const expected = new THREE.Vector3(0.3, -1.4, 0.2).multiplyScalar(0.73);
    expect.soft(tube.geometry.parameters.path.getPoint(0).distanceTo(expected)).toBeLessThan(1e-6);
    expect.soft(socket.position.distanceTo(expected)).toBeLessThan(1e-6);
  } finally { await view.close(); }
});

it.each([false, true])('the visible reader nerve follows the actual birth reach, never delaying readable work (reduced=%s)', async reducedMotion => {
  let now = 10_000;
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  const view = await mount(reducedMotion, true, 'beginner', true);
  try {
    const reader = screen.getByText('first retained content');
    const path = view.overlayRef.current!.querySelector('path')!;
    const contact = view.overlayRef.current!.querySelector('circle')!;
    const tube = view.scene.children[0].children.find(object => object instanceof THREE.Mesh && object.renderOrder === 6) as THREE.Mesh;
    expect(tube.geometry).toBeInstanceOf(THREE.TubeGeometry);
    const exposed = () => 1 - Number(path.getAttribute('stroke-dashoffset'));
    // A live DOM reader yields the original slab immediately, not its birth
    // owner. Compare the visible filament to the actual hidden 3D consumer.
    expect.soft(path.getAttribute('pathLength')).toBe('1');
    expect.soft(path.getAttribute('stroke-dasharray')).toBe('1');
    expect.soft(exposed()).toBeCloseTo(reducedMotion ? 1 : 0.03, 5);
    expect.soft(contact.style.visibility).toBe(reducedMotion ? 'visible' : 'hidden');
    for (const elapsed of [90, 450, 899, 900, 1100]) {
      now = 10_000 + elapsed;
      await view.sync();
      const count = tube.geometry.getIndex()!.count;
      expect.soft(Math.abs(exposed() - tube.geometry.drawRange.count / count)).toBeLessThanOrEqual(1 / count);
      expect.soft(contact.style.visibility).toBe(reducedMotion || elapsed >= 900 ? 'visible' : 'hidden');
      expect(reader).toBeVisible();
      expect(screen.getByRole('button', { name: 'Close workspace' })).toBeEnabled();
      expect(view.scene.children[0].visible).toBe(false);
    }
    expect(getTabStoreSnapshot().tabs[0].lifecycle).toBe(reducedMotion ? 'live' : 'unfurling');
  } finally { await view.close(); }
});

it('preserves the real painted nerve when the same result updates then closes between frames', async () => {
  let now=10_000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false,true,'beginner',true);
  try {
    now+=250;await view.sync();
    const nerve=view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry,THREE.ShaderMaterial>;
    const fibers=view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
    const before=nerve.material.uniforms.reach.value as number;
    const tab=getTabStoreSnapshot().tabs.find(value=>value.id===view.first.id)!;
    act(()=>updateMaterializedTab(tab.id,{content:{...tab.content!,code:'first retained content and a new chunk',streaming:true}}));
    await view.commit();
    act(()=>closeWorkspace(tab.id));await view.commit();
    act(()=>advance(1,false,view.store.getState()));
    expect(nerve.visible).toBe(true);expect(fibers.visible).toBe(true);
    expect(nerve.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(fibers.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(getTabStoreSnapshot().recoverableTabs?.find(value=>value.id===tab.id)?.content?.code).toBe('first retained content and a new chunk');
  } finally { await view.close(); }
});

it('retargets the real nerve contact after the body moves during return', async () => {
  let now=10_000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false,true);
  try {
    const nerve=view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry,THREE.ShaderMaterial>;
    const fibers=view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
    act(()=>closeWorkspace(view.first.id));await view.sync();now+=650;await view.sync();
    const before=(nerve.material.uniforms.p3.value as THREE.Vector3).clone();
    setBodyGroupWorldMatrix(new THREE.Matrix4().makeTranslation(0,1,0));
    act(()=>expect(reopenMaterializedTab(view.first.id)).toBe(true));await view.sync();
    expect((nerve.material.uniforms.p3.value as THREE.Vector3).distanceTo(before)).toBeLessThan(.00001);
    expect((fibers.material.uniforms.p3.value as THREE.Vector3).distanceTo(before)).toBeLessThan(.00001);
    now+=130;await view.sync();const midpoint=(nerve.material.uniforms.p3.value as THREE.Vector3).clone();
    now+=130;await view.sync();const end=nerve.material.uniforms.p3.value as THREE.Vector3;
    expect(end.distanceTo(before)).toBeGreaterThan(.01);
    expect(midpoint.distanceTo(before)).toBeGreaterThan(0);
    expect(midpoint.distanceTo(before)).toBeLessThan(end.distanceTo(before));
    expect(screen.getByText('first retained content')).toBeVisible();
  } finally { await view.close(); }
});

it('reopens from the real painted nerve and rim buffers without delaying the reader', async () => {
  let now=10_000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false,true);
  try {
    const nerve=view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry,THREE.ShaderMaterial>;
    const fibers=view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
    const rim=view.scene.getObjectByName('workspace-contact-rim') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
    act(()=>closeWorkspace(view.first.id));await view.sync();
    now+=650;await view.sync();
    const before=nerve.material.uniforms.reach.value as number;
    const positions=(rim.geometry.getAttribute('position').array as Float32Array).slice();
    const alpha=(rim.geometry.getAttribute('aReturnAlpha').array as Float32Array).slice();
    expect(rim.material.uniforms.uReturning.value).toBe(1);
    act(()=>expect(reopenMaterializedTab(view.first.id)).toBe(true));await view.sync();
    expect(screen.getByText('first retained content')).toBeVisible();
    expect(nerve.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(fibers.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(rim.material.uniforms.uReturning.value).toBe(1);
    expect(Array.from(rim.geometry.getAttribute('position').array)).toEqual(Array.from(positions));
    expect(Array.from(rim.geometry.getAttribute('aReturnAlpha').array)).toEqual(Array.from(alpha));
    now+=260;await view.sync();
    expect(nerve.material.uniforms.reach.value).toBe(1);
    expect(rim.material.uniforms.uReturning.value).toBe(0);
    expect(rim.material.uniforms.uVisible.value).toBe(1);
    expect(screen.getByText('first retained content')).toBeVisible();
  } finally { await view.close(); }
});
