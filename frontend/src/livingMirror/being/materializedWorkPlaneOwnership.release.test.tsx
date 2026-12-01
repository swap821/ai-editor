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
  showContentSurface,
  showApprovalSurface,
  updateMaterializedTab,
} from '../../superbrain/lib/tabStore';
import { __resetSpineFusionForTests, setBodyGroupWorldMatrix, setSpineFusion } from '../../superbrain/lib/spineFusionBus';
import { getContentSurfacePlacement, getApprovalSurfacePlacement } from '../../superbrain/lib/materializedSurfaceAnchors';
import type { PendingApproval } from '../../superbrain/lib/aiosAdapter';
import ApprovalPanel from '../../superbrain/components/ui/ApprovalPanel';
import GuidedApprovalPanel from '../GuidedApprovalPanel';
import { LivingWorkspaceShell } from '../LivingWorkspaceShell';
import { WorkspaceConnectionOverlay } from './WorkspaceConnectionOverlay';
import { WorkspaceConnectionProjection } from './WorkspaceConnectionProjection';
import { setAmbientMotionPaused, useReducedMotion } from '../../superbrain/lib/reducedMotion';
import { POINTS_SLAB_RETRACT_MS } from '../../superbrain/lib/reabsorptionTiming';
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
async function mountDecision(mode: 'beginner' | 'expert', reducedMotion: boolean, requestRef = 'conversation-approval', initiallyStopped = false) {
  const pending: PendingApproval = { token: 'fixture-only-capability', prompt: 'Create a fixture',
    summary: 'Create fixture.py', explanation: 'Synthetic proposal', kind: 'create', filepath: 'fixture.py',
    content: 'print("fixture")', diff: '', command: '', url: '' };
  const tab = showApprovalSurface({ requestRef, kindLabel: 'create', filepath: pending.filepath,
    summary: pending.summary, explanation: pending.explanation, content: pending.content, diff: '', command: '' },
  getApprovalSurfacePlacement(3));
  setMaterializedTabLifecycle(tab.id, 'live');
  const app = (present = !initiallyStopped, active = true) => <div className="lm-app" data-being-phase={initiallyStopped ? 'stopped' : undefined}><canvas />
    <div className="gagos-chrome" data-approval-pending={String(active)}>
      {present && (mode === 'beginner'
        ? <GuidedApprovalPanel pending={pending} onSettled={() => {}} />
        : <ApprovalPanel pending={pending} onSettled={() => {}} />)}
    </div>
  </div>;
  const dom = render(app());
  const canvas = dom.container.querySelector('canvas')!;
  const scene = new THREE.Scene();
  const root = createRoot(canvas);
  const store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene, frameloop: 'never', size: { width: 1440, height: 900, left: 0, top: 0 } });
  const sync = async () => {
    const record = getTabStoreSnapshot().tabs.find(record => record.id === tab.id)!;
    await act(async () => { root.render(<MaterializedTab tab={record} reducedMotion={reducedMotion} />); });
    act(() => advance(1, false, store.getState()));
  };
  await sync();
  return { tab, dom, scene, store, sync,
    dialog: async (present: boolean, active = true) => { await act(async () => { dom.rerender(app(present, active)); }); },
    close: async () => { await act(async () => root.unmount()); dom.unmount(); } };
}

it('a replacement and same-result Reopen use their own reach without replaying on streamed reader updates', async () => {
  let now = 10_000;
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  const view = await mount(false, true, 'beginner', true);
  try {
    const path = view.overlayRef.current!.querySelector('path')!;
    const contact = view.overlayRef.current!.querySelector('circle')!;
    const exposed = () => 1 - Number(path.getAttribute('stroke-dashoffset'));
    now += 450; await view.sync();
    const grown = exposed();
    let second = '';
    act(() => { second = showContentSurface({ filepath: 'second.txt', language: 'text', code: 'second result' }, getContentSurfacePlacement(3)).id; focusWorkspace(second); });
    await view.sync();
    expect.soft(exposed()).toBeCloseTo(0.03, 5);
    expect.soft(contact.style.visibility).toBe('hidden');
    expect(screen.getByText('second result')).toBeVisible();
    act(() => focusWorkspace(view.first.id)); await view.sync();
    expect.soft(exposed()).toBeCloseTo(grown, 5); // focus is not another birth
    const reader = screen.getByText('first retained content');
    act(() => updateMaterializedTab(view.first.id, { content: { filepath: 'first.txt', language: 'text', code: 'first retained content\nmore incoming work' } }));
    await view.sync();
    expect.soft(exposed()).toBeCloseTo(grown, 5);
    expect(screen.getByText(/^first retained content/)).toBe(reader);
    const nerve = view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>;
    const fibers = view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>;
    expect(nerve.material.uniforms.reach.value).toBeCloseTo(grown, 5);
    act(() => closeWorkspace(view.first.id)); await view.sync();
    expect(path.getAttribute('d')).not.toBe('');
    expect(exposed()).toBeCloseTo(grown, 5); // return begins from the last painted nerve
    expect(nerve.visible).toBe(true); expect(fibers.visible).toBe(true);
    expect(nerve.material.uniforms.reach.value).toBeCloseTo(grown, 5);
    expect(fibers.material.uniforms.reach.value).toBeCloseTo(grown, 5);
    now += 50;
    act(() => { expect(reopenMaterializedTab(view.first.id)).toBe(true); }); await view.sync();
    expect.soft(exposed()).toBeCloseTo(grown, 5); // retarget from the last painted return
    expect.soft(contact.style.visibility).toBe('hidden');
    expect(screen.getByText(/^first retained content/)).toBe(reader);
    expect(getTabStoreSnapshot().tabs.find(tab => tab.id === second)).toBeDefined();
    act(() => setAmbientMotionPaused(true));
    await view.sync();
    expect.soft(exposed()).toBe(1); // actual sovereign motion policy is reactive
    expect.soft(contact.style.visibility).toBe('visible');
    expect.soft(getTabStoreSnapshot().tabs.find(tab => tab.id === view.first.id)?.lifecycle).toBe('live');
    now += 50;
    act(() => setAmbientMotionPaused(false)); await view.sync();
    expect.soft(exposed()).toBe(1); // unpause cannot replay a settled birth
    expect.soft(contact.style.visibility).toBe('visible');
    expect(screen.getByText(/^first retained content/)).toBe(reader);
  } finally { await view.close(); }
});

it.each([false, true])('the real selected DOM reader owns the result without a slab across the body (reduced=%s)', async reducedMotion => {
  const view = await mount(reducedMotion);
  try {
    const slab = view.scene.children[0];
    expect(slab).toBeInstanceOf(THREE.Group);
    expect(slab.visible).toBe(false);
    expect(screen.getByText('first retained content')).toBeVisible();
    expect(view.overlayRef.current!.querySelector('path')!.getAttribute('d')).not.toBe('');
    expect(getTabStoreSnapshot().tabs[0]).toMatchObject({ id: view.first.id, lifecycle: 'live', seatIndex: 2 });
  } finally { await view.close(); }
});

it('changing readers restores the old background representation without duplicating the new attended result', async () => {
  const view = await mount(false);
  try {
    const reader = screen.getByText('first retained content');
    const body = reader.closest<HTMLElement>('.lm-surface__body')!;
    body.scrollTop = 70;
    fireEvent.scroll(body);
    const oldSlab = view.scene.children[0];
    let secondId = '';
    act(() => {
      secondId = showContentSurface({ filepath: 'second.txt', language: 'text', code: 'second content' }, getContentSurfacePlacement(3)).id;
      setMaterializedTabLifecycle(secondId, 'live'); focusWorkspace(secondId);
    });
    await view.sync();
    expect(oldSlab.visible).toBe(true);
    expect(view.scene.children[1].visible).toBe(false);
    expect(screen.getByText('second content')).toBeVisible();
    act(() => focusWorkspace(view.first.id)); await view.sync();
    expect(oldSlab.visible).toBe(false);
    expect(view.scene.children[1].visible).toBe(true);
    expect(screen.getByText('first retained content')).toBe(reader);
    expect(body.scrollTop).toBe(70);
  } finally { await view.close(); }
});

it('Close keeps the delegated geometry quiet through retirement and Reopen keeps the same reader identity', async () => {
  const view = await mount(false);
  try {
    const reader = screen.getByText('first retained content');
    const slab = view.scene.children[0];
    expect(slab.visible).toBe(false);
    act(() => closeWorkspace(view.first.id)); await view.sync();
    expect(slab.visible).toBe(false);
    expect(reader).not.toBeVisible();
    expect(getTabStoreSnapshot().recoverableTabs?.[0].id).toBe(view.first.id);
    act(() => reopenMaterializedTab(view.first.id)); await view.sync();
    expect(slab.visible).toBe(false);
    expect(screen.getByText('first retained content')).toBe(reader);
    expect(reader).toBeVisible();
  } finally { await view.close(); }
});

it('a missing or unmeasurable DOM reader keeps standalone geometry instead of silently removing work', async () => {
  const view = await mount(false, false);
  try {
    expect(view.scene.children[0].visible).toBe(true);
    const plane = document.createElement('section');
    plane.className = 'lm-surface'; plane.dataset.workspaceId = view.first.id;
    plane.style.display = 'none';
    await act(async () => view.dom.container.querySelector('.lm-app')!.append(plane));
    expect(view.scene.children[0].visible).toBe(true);
    await act(async () => { plane.style.display = ''; });
    expect(view.scene.children[0].visible).toBe(false);
    await act(async () => { plane.hidden = true; });
    expect(view.scene.children[0].visible).toBe(true);
  } finally { await view.close(); }
});

it('frame callbacks do not repeatedly measure the DOM reader', async () => {
  const view = await mount(true);
  try {
    const measure = vi.mocked(Element.prototype.getBoundingClientRect);
    const before = measure.mock.calls.length;
    const svg = view.overlayRef.current!;
    const path = svg.querySelector('path')!, contact = svg.querySelector('circle')!;
    const readNodes = vi.spyOn(svg, 'querySelector');
    const readAttributes = vi.spyOn(path, 'getAttribute');
    const readVisibility = vi.spyOn(contact.style, 'visibility', 'get');
    const writeAttributes = vi.spyOn(path, 'setAttribute');
    // Read-only frame advancement with a steady reader; no layout or observer event.
    // The actual connection and surface callbacks run, not a mocked render hook.
    const canvas = view.dom.container.querySelector('canvas')!;
    for (let time = 2; time <= 100; time++) act(() => advance(time, false, _roots.get(canvas)!.store.getState()));
    expect(measure.mock.calls.length).toBe(before);
    expect.soft(readNodes).not.toHaveBeenCalled();
    expect.soft(readAttributes).not.toHaveBeenCalled();
    expect.soft(readVisibility).not.toHaveBeenCalled();
    expect.soft(writeAttributes).not.toHaveBeenCalled();
  } finally { await view.close(); }
});

it('the delegated slab cannot capture a pointer, and standalone focus restores its actual ray hits', async () => {
  const view = await mount(true);
  try {
    const slab = view.scene.children[0];
    let body: THREE.Mesh | undefined;
    slab.traverse(object => {
      if (object instanceof THREE.Mesh && object.geometry.type === 'ExtrudeGeometry') body = object;
    });
    const hits = () => {
      view.scene.updateMatrixWorld(true);
      const target = body!.getWorldPosition(new THREE.Vector3());
      return new THREE.Raycaster(target.clone().add(new THREE.Vector3(0, 0, 10)), new THREE.Vector3(0, 0, -1))
        .intersectObject(slab, true);
    };
    expect(body).toBeInstanceOf(THREE.Mesh);
    expect(hits()).toHaveLength(0);
    act(() => focusWorkspace(null)); await view.sync();
    expect(slab.visible).toBe(true);
    expect(hits().length).toBeGreaterThan(0);
  } finally { await view.close(); }
});

it('a compact collapsed reader keeps ownership through its reachable header', async () => {
  vi.stubGlobal('matchMedia', vi.fn((query: string) => ({ matches: query.includes('max-width'), media: query,
    addEventListener() {}, removeEventListener() {} })));
  const view = await mount(true, true, 'expert');
  try {
    const slab = view.scene.children[0];
    const reader = screen.getByText('first retained content');
    expect(slab.visible).toBe(false);
    expect(screen.getByRole('button', { name: 'Expand workspace' })).toBeVisible();
    expect(reader).not.toBeVisible();
    expect(slab.visible).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Expand workspace' }));
    expect(screen.getByText('first retained content')).toBe(reader);
    expect(reader).toBeVisible();
    expect(slab.visible).toBe(false);
  } finally { await view.close(); }
});

it('another workspace identity never withdraws this surface, and removing the reader restores geometry', async () => {
  const view = await mount(true, false);
  try {
    const plane = document.createElement('section');
    plane.className = 'lm-surface'; plane.dataset.workspaceId = 'different-reader';
    await act(async () => view.dom.container.querySelector('.lm-app')!.append(plane));
    expect(view.scene.children[0].visible).toBe(true);
    await act(async () => { plane.dataset.workspaceId = view.first.id; });
    expect(view.scene.children[0].visible).toBe(false);
    await act(async () => { plane.remove(); });
    expect(view.scene.children[0].visible).toBe(true);
  } finally { await view.close(); }
});

it.each([['beginner', false], ['beginner', true], ['expert', false], ['expert', true]] as const)(
  'the readable decision owns approval without a second 3D card (%s, reduced=%s)', async (mode, reducedMotion) => {
    const view = await mountDecision(mode, reducedMotion);
    try {
      const slab = view.scene.children[0];
      expect(slab.visible).toBe(false);
      expect(screen.getAllByRole('alertdialog')).toHaveLength(1);
      expect(screen.getByRole('button', { name: mode === 'beginner' ? 'Allow once' : 'AUTHORIZE' })).toBeEnabled();
      expect(screen.getByRole('button', { name: mode === 'beginner' ? "Don't allow" : 'REJECT' })).toBeEnabled();
      let body: THREE.Mesh | undefined;
      slab.traverse(object => { if (object instanceof THREE.Mesh && object.geometry.type === 'ExtrudeGeometry') body = object; });
      expect(body).toBeInstanceOf(THREE.Mesh);
      view.scene.updateMatrixWorld(true);
      const target = body!.getWorldPosition(new THREE.Vector3());
      expect(new THREE.Raycaster(target.clone().add(new THREE.Vector3(0, 0, 10)), new THREE.Vector3(0, 0, -1))
        .intersectObject(slab, true)).toHaveLength(0);
      expect(getTabStoreSnapshot().tabs.find(record => record.id === view.tab.id)).toMatchObject({
        id: view.tab.id, lifecycle: 'live', seatIndex: 3, approval: { requestRef: 'conversation-approval', filepath: 'fixture.py' },
      });
    } finally { await view.close(); }
  },
);

it.each(['conversation-approval', 'dev-approval'])(
  'cold Stop observation preserves the product boundary without suppressing an unrelated lab owner (%s)', async requestRef => {
    const view = await mountDecision('beginner', true, requestRef, true);
    try {
      const slab = view.scene.children[0];
      expect(slab.visible).toBe(requestRef !== 'conversation-approval');
      const host = view.dom.container.querySelector('.lm-app')!;
      await act(async () => { host.setAttribute('data-being-phase', 'resting'); });
      expect(slab.visible).toBe(true);
      await act(async () => { host.setAttribute('data-being-phase', 'stopped'); });
      expect(slab.visible).toBe(requestRef !== 'conversation-approval');
    } finally { await view.close(); }
  },
);

it('a missing, hidden or non-pending dialog restores the still-live approval card, never silently hiding the boundary', async () => {
  const view = await mountDecision('beginner', true);
  try {
    const slab = view.scene.children[0];
    expect(slab.visible).toBe(false);
    const dialog = screen.getByRole('alertdialog');
    await act(async () => { dialog.hidden = true; });
    expect(slab.visible).toBe(true);
    await act(async () => { dialog.hidden = false; });
    expect(slab.visible).toBe(false);
    await view.dialog(true, false);
    expect(slab.visible).toBe(true);
    await view.dialog(true);
    expect(slab.visible).toBe(false);
    await view.dialog(false);
    expect(slab.visible).toBe(true);
    await view.dialog(true);
    expect(slab.visible).toBe(false);
  } finally { await view.close(); }
});

it.each([['beginner', false], ['beginner', true], ['expert', false], ['expert', true]] as const)(
  'observed Stop cannot resurrect a pickable approval slab when the DOM decision is held (%s, reduced=%s)', async (mode, reduced) => {
    const view = await mountDecision(mode, reduced);
    try {
      const slab = view.scene.children[0];
      const host = view.dom.container.querySelector('.lm-app')!;
      // The actual product publishes stopped and removes its actionable
      // permission panel. Missing-panel fallback must not resurrect it in 3D.
      await act(async () => { host.setAttribute('data-being-phase', 'stopped'); });
      await view.dialog(false, false);
      expect.soft(slab.visible, 'Stop holds the same request, not a second approval route').toBe(false);
      let body: THREE.Mesh | undefined;
      slab.traverse(object => { if (object instanceof THREE.Mesh && object.geometry.type === 'ExtrudeGeometry') body = object; });
      view.scene.updateMatrixWorld(true);
      const target = body!.getWorldPosition(new THREE.Vector3());
      expect.soft(new THREE.Raycaster(target.clone().add(new THREE.Vector3(0, 0, 10)), new THREE.Vector3(0, 0, -1))
        .intersectObject(slab, true), 'a held slab must not retain 3D pointer targets').toHaveLength(0);
      expect(getTabStoreSnapshot().tabs.find(record => record.id === view.tab.id)).toMatchObject({
        lifecycle: 'live', approval: { requestRef: 'conversation-approval', content: 'print("fixture")' },
      });
      await act(async () => { host.setAttribute('data-being-phase', 'resting'); });
      expect(slab.visible, 'without Stop or a readable owner, standalone fallback remains available').toBe(true);
      await act(async () => { host.setAttribute('data-being-phase', 'stopped'); });
      expect(slab.visible, 'Stop publication alone must work even when no dialog is mounted').toBe(false);
      await view.dialog(true);
      await act(async () => { host.setAttribute('data-being-phase', 'awaiting-human'); });
      expect(slab.visible).toBe(false);
      expect(screen.getByRole('button', { name: mode === 'beginner' ? 'Allow once' : 'AUTHORIZE' })).toBeEnabled();
    } finally { await view.close(); }
  },
);

it('a lab-owned approval is not withdrawn by an unrelated conversation dialog', async () => {
  const view = await mountDecision('beginner', true, 'dev-approval');
  try {
    expect(view.scene.children[0].visible).toBe(true);
    expect(screen.getByRole('alertdialog')).toBeVisible();
  } finally { await view.close(); }
});

it('an unmeasurable or off-stage dialog cannot withdraw the remaining live approval surface', async () => {
  const view = await mountDecision('beginner', true);
  try {
    const slab = view.scene.children[0];
    const dialog = screen.getByRole('alertdialog');
    for (const box of [
      { x: 477, y: 200, width: 0, height: 450 },
      { x: 1440, y: 200, width: 935, height: 450 },
    ]) {
      // The prototype is already spied for this no-layout DOM environment.
      // Give only this dialog an own method; re-spying the inherited mock
      // otherwise moves the canvas too and cannot exercise off-stage fallback.
      Object.defineProperty(dialog, 'getBoundingClientRect', { configurable: true,
        value: () => ({ ...box, left: box.x, top: box.y,
          right: box.x + box.width, bottom: box.y + box.height, toJSON: () => box }),
      });
      await act(async () => { window.dispatchEvent(new Event('resize')); });
      expect(slab.visible, JSON.stringify({ box, dialog: dialog.getBoundingClientRect(),
        stage: view.dom.container.querySelector('canvas')!.getBoundingClientRect(),
        lifecycle: getTabStoreSnapshot().tabs.find(record => record.id === view.tab.id)?.lifecycle })).toBe(true);
    }
    Reflect.deleteProperty(dialog, 'getBoundingClientRect');
    await act(async () => { window.dispatchEvent(new Event('resize')); });
    expect(slab.visible).toBe(false);
  } finally { await view.close(); }
});

it('retiring delegated approval stays quiet after its dialog leaves, with no frame-loop DOM reads', async () => {
  // Observe the actual retirement interval, not the reduced-motion frame
  // which intentionally finishes/removes a retiring non-content record.
  const view = await mountDecision('beginner', false);
  try {
    const slab = view.scene.children[0];
    const measure = vi.mocked(Element.prototype.getBoundingClientRect);
    const before = measure.mock.calls.length;
    for (let time = 2; time <= 100; time++) act(() => advance(time, false, view.store.getState()));
    expect(measure.mock.calls.length).toBe(before);
    act(() => setMaterializedTabLifecycle(view.tab.id, 'retracting'));
    await view.sync();
    await view.dialog(false);
    expect(slab.visible).toBe(false);
    expect(getTabStoreSnapshot().tabs.find(record => record.id === view.tab.id)?.lifecycle).toBe('retracting');
  } finally { await view.close(); }
});

it('keeps the edge study on waiting surfaces and follows workspace identity when focus changes',async()=>{
  const view=await mount(false);
  let other='';
  act(()=>{
    other=showContentSurface({filepath:'waiting.txt',language:'text',code:'waiting result'},getContentSurfacePlacement(4)).id;
    setMaterializedTabLifecycle(other,'live');focusWorkspace(view.first.id);
  });
  await view.sync();
  const findDust=()=>view.scene.getObjectsByProperty('name','waiting-workspace-edge') as THREE.Points[];
  let dust=findDust();expect(dust).toHaveLength(1);
  expect(dust[0].geometry.getAttribute('position').count).toBe(144);
  const material=dust[0].material as THREE.ShaderMaterial;
  expect(material.uniforms.uGain.value).toBe(1);
  let now=10000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  act(()=>setMaterializedTabLifecycle(other,'unfurling',now));await view.sync();
  expect(material.uniforms.uGain.value).toBe(0);
  now+=260;await view.sync();expect(material.uniforms.uGain.value).toBeCloseTo(.5,4);
  act(()=>setMaterializedTabLifecycle(other,'live',now));await view.sync();expect(material.uniforms.uGain.value).toBe(1);
  let owner:THREE.Object3D|null=dust[0];while(owner&&owner.name!==`gagos-workspace-${other}`)owner=owner.parent;
  expect(owner).not.toBeNull();
  act(()=>focusWorkspace(other));await view.sync();
  dust=findDust();expect(dust).toHaveLength(1);
  owner=dust[0];while(owner&&owner.name!==`gagos-workspace-${view.first.id}`)owner=owner.parent;
  expect(owner).not.toBeNull();
  await view.close();
});

it('fades waiting edge particles on the existing return timeline',async()=>{
  let now=10000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false);
  try {
    let other='';act(()=>{
      other=showContentSurface({filepath:'returning.txt',language:'text',code:'retained'},getContentSurfacePlacement(4)).id;
      setMaterializedTabLifecycle(other,'live',now);focusWorkspace(view.first.id);
    });
    await view.sync();const dust=view.scene.getObjectByName('waiting-workspace-edge') as THREE.Points;
    expect(dust).toBeTruthy();const material=dust.material as THREE.ShaderMaterial;expect(material.uniforms.uGain.value).toBe(1);
    act(()=>closeWorkspace(other));await view.sync();expect(material.uniforms.uGain.value).toBe(1);
    now+=POINTS_SLAB_RETRACT_MS/2;await view.sync();expect(material.uniforms.uGain.value).toBeCloseTo(.5,4);
    now+=POINTS_SLAB_RETRACT_MS/2;await view.sync();expect(material.uniforms.uGain.value).toBe(0);
  } finally {await view.close();}
});

it('waiting edge breath follows the real shared body uniform and holds still for reduced motion', async () => {
  const breathRef = { value: 0.2 };
  const view = await mount(false, true, 'beginner', false, true, undefined, breathRef);
  try {
    act(() => {
      const waiting = showContentSurface({ filepath: 'breathing.txt', language: 'text', code: 'waiting' }, getContentSurfacePlacement(4));
      setMaterializedTabLifecycle(waiting.id, 'live');
      focusWorkspace(view.first.id);
    });
    await view.sync();
    const dust = view.scene.getObjectByName('waiting-workspace-edge') as THREE.Points;
    expect(dust).toBeTruthy();
    let material = dust.material as THREE.ShaderMaterial;
    expect(material.uniforms.uBreath.value).toBe(0.2);
    expect(material.fragmentShader).toMatch(/uBreath/);
    breathRef.value = 0.8;
    await view.sync();
    expect(material.uniforms.uBreath.value).toBe(0.8);
    act(() => setAmbientMotionPaused(true));
    await view.sync();
    material = (view.scene.getObjectByName('waiting-workspace-edge') as THREE.Points).material as THREE.ShaderMaterial;
    expect(material.uniforms.uBreath.value).toBe(0.5);
    breathRef.value = 0.1;
    await view.sync();
    expect(material.uniforms.uBreath.value).toBe(0.5);
  } finally { await view.close(); }
});

it('starts a newly created waiting nerve at its current reach instead of showing the full tube', async () => {
  const now = 10000;
  vi.spyOn(performance, 'now').mockReturnValue(now);
  const view = await mount(false, true, 'beginner', false, true);
  try {
    act(() => {
      showContentSurface({ filepath: 'new-waiting.txt', language: 'text', code: 'waiting' }, getContentSurfacePlacement(8));
      focusWorkspace(view.first.id);
    });
    await view.sync();
    const owner = view.scene.children.find(node => node.getObjectByName('text:new-waiting.txt'))!;
    const tube = owner.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
    expect(tube.geometry.drawRange.count).toBe(Math.max(2, Math.floor(tube.geometry.getIndex()!.count * 0.03)));
    expect(tube.geometry.drawRange.count).toBeLessThan(tube.geometry.getIndex()!.count);
  } finally { await view.close(); }
});

it('stages a crowded compact pair at distinct heights without changing workspace identities', async () => {
  const view=await mount(true,true,'beginner',false,true);
  const ids:string[]=[];
  try {
    act(()=>{
      for(const seat of [0,1,3,4,5,6,7,8,9,10,11]){
        const tab=showContentSurface({filepath:`organic-${seat}.txt`,language:'text',code:'waiting'},getContentSurfacePlacement(seat));
        ids.push(tab.id);setMaterializedTabLifecycle(tab.id,'live');
      }
      focusWorkspace(view.first.id);
      view.store.getState().setSize(390,844);
    });
    await view.sync();view.scene.updateMatrixWorld(true);
    const left=view.scene.getObjectByName(`gagos-workspace-${ids[2]}`)!;
    const right=view.scene.getObjectByName(`gagos-workspace-${ids[3]}`)!;
    expect(left).toBeTruthy();expect(right).toBeTruthy();
    const a=left.getWorldPosition(new THREE.Vector3()),b=right.getWorldPosition(new THREE.Vector3());
    expect(Math.abs(a.y-b.y)).toBeGreaterThan(0.005);
    const fartherLeft=view.scene.getObjectByName(`gagos-workspace-${ids[4]}`)!;
    expect(Math.abs(a.x-fartherLeft.getWorldPosition(new THREE.Vector3()).x)).toBeGreaterThan(0.01);
    expect(getTabStoreSnapshot().tabs.map(tab=>tab.id)).toEqual([view.first.id,...ids]);
    expect(getTabStoreSnapshot().focusId).toBe(view.first.id);
    expect(screen.getByRole('region',{name:'Selected workspace'})).toBeVisible();
  } finally {await view.close();}
});

it.each([false,true])('keeps staggered compact workspace geometry inside a phone-sized pane (reduced=%s)', async reducedMotion=>{
  const view=await mount(reducedMotion,true,'beginner',false,true);
  try {
    act(()=>{
      for(const seat of [0,1,3,4,5,6,7,8,9,10,11]){
        const tab=showContentSurface({filepath:`phone-pane-${seat}.txt`,language:'text',code:'waiting'},getContentSurfacePlacement(seat));
        setMaterializedTabLifecycle(tab.id,'live');
      }
      focusWorkspace(view.first.id);view.store.getState().setSize(390,844);
    });
    const camera=view.store.getState().camera as THREE.PerspectiveCamera;
    camera.setViewOffset(390,280,0,-150,390,844);
    await view.sync();view.scene.updateMatrixWorld(true);
    const point=new THREE.Vector3(),pixel=new THREE.Vector2(),boxes:THREE.Box2[]=[];
    for(const root of view.scene.children){
      if(!root.visible)continue;
      root.traverse(node=>{
        if(!(node instanceof THREE.Mesh)||node.geometry.type!=='ExtrudeGeometry')return;
        const positions=node.geometry.getAttribute('position'),box=new THREE.Box2();
        for(let vertex=0;vertex<positions.count;vertex++){
          point.fromBufferAttribute(positions,vertex).applyMatrix4(node.matrixWorld).project(camera);
          box.expandByPoint(pixel.set((point.x+1)*195,(1-point.y)*422));
        }
        expect.soft(box.min.x).toBeGreaterThanOrEqual(0);expect.soft(box.max.x).toBeLessThanOrEqual(390);
        expect.soft(box.min.y).toBeGreaterThanOrEqual(150);expect.soft(box.max.y).toBeLessThanOrEqual(430);
        boxes.push(box);
      });
    }
    expect(boxes).toHaveLength(11);
    for(let i=0;i<boxes.length;i++)for(const other of boxes.slice(i+1))expect.soft(boxes[i].intersectsBox(other)).toBe(false);
    expect(screen.getByRole('region',{name:'Selected workspace'})).toBeVisible();
  } finally {await view.close();}
});
