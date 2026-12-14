import { act, createRef } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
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
  setMaterializedTabLifecycle,
  showContentSurface,
  updateMaterializedTab,
} from '../../superbrain/lib/tabStore';
import {
  __resetSpineFusionForTests,
  setBodyGroupWorldMatrix,
  setSpineFusion,
  setBrainDockScale,
} from '../../superbrain/lib/spineFusionBus';
import { getContentSurfacePlacement } from '../../superbrain/lib/materializedSurfaceAnchors';
import { LivingWorkspaceShell } from '../LivingWorkspaceShell';
import { WorkspaceConnectionOverlay } from './WorkspaceConnectionOverlay';
import { WorkspaceConnectionProjection } from './WorkspaceConnectionProjection';
import { setAmbientMotionPaused, useReducedMotion } from '../../superbrain/lib/reducedMotion';
import { POINTS_REABSORPTION_MS, POINTS_SLAB_RETRACT_MS } from '../../superbrain/lib/reabsorptionTiming';
import type { PhysicalBodyProjection } from '../../superbrain/lib/bodyPosture';
import { deriveBeingPresentation } from './semanticKernel';
import { derivePhysicalSnapshot } from './physicalSnapshot';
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

it('keeps the connection on the renderer when another canvas precedes it', async () => {
  vi.mocked(Element.prototype.getBoundingClientRect).mockImplementation(function (this: Element) {
    const value = this.matches('[data-decoy]')
      ? { x: 0, y: 0, width: 0, height: 0 }
      : this.matches('.lm-surface, .approval-panel')
        ? { x: 477, y: 200, width: 935, height: 450 }
        : { x: 0, y: 0, width: 1440, height: 900 };
    return { ...value, left: value.x, top: value.y, right: value.x + value.width,
      bottom: value.y + value.height, toJSON: () => value };
  });
  const view = await mount(false, true, 'beginner', false, false, undefined, undefined, true);
  try {
    expect(view.overlayRef.current!.querySelector('path')!.getAttribute('d')).not.toBe('');
    const nerve = view.scene.getObjectByName('workspace-nerve') as THREE.Mesh;
    expect(nerve.visible).toBe(true);
  } finally { await view.close(); }
});

it('signals admitted streaming changes on the real nerve and stays quiet when ambient motion is paused', async () => {
  let now = 10000;
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  const view = await mount(false);
  try {
    const original = getTabStoreSnapshot().tabs.find(tab => tab.id === view.first.id)!;
    act(() => updateMaterializedTab(original.id, { content: { ...original.content!, streaming: true } }));
    await view.sync();
    const nerve = view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>;
    const fibers = view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>;
    expect(nerve.material.uniforms.signal?.value).toBe(-1);
    expect(fibers.material.uniforms.signal?.value).toBe(-1);
    act(() => updateMaterializedTab(original.id, { content: { ...original.content!, code: 'first retained content + chunk', streaming: true } }));
    await view.sync();
    expect(nerve.material.uniforms.signal?.value).toBeCloseTo(0, 4);
    expect(fibers.material.uniforms.signal?.value).toBeCloseTo(0, 4);
    expect(nerve.material.fragmentShader).toContain('signal');
    expect(fibers.material.fragmentShader).toContain('signal');
    now += 200; await view.sync();
    expect(nerve.material.uniforms.signal?.value).toBeGreaterThan(0.35);
    expect(nerve.material.uniforms.signal?.value).toBeLessThan(0.65);
    act(() => setAmbientMotionPaused(true)); await view.sync();
    expect(nerve.material.uniforms.signal?.value).toBe(-1);
    act(() => updateMaterializedTab(original.id, { content: { ...original.content!, code: 'quiet update', streaming: true } }));
    await view.sync();
    act(() => setAmbientMotionPaused(false)); await view.sync();
    expect(nerve.material.uniforms.signal?.value).toBe(-1);
  } finally { await view.close(); }
});

it('cancels the real nerve cue when the operating system requests reduced motion', async () => {
  let now=10000, reduced=false;
  vi.spyOn(performance,'now').mockImplementation(()=>now);
  const media=new EventTarget();
  Object.defineProperty(media,'matches',{get:()=>reduced});
  vi.stubGlobal('matchMedia',()=>media);
  const view=await mount(false);
  try {
    const original=getTabStoreSnapshot().tabs.find(tab=>tab.id===view.first.id)!;
    act(()=>updateMaterializedTab(original.id,{content:{...original.content!,streaming:true}}));await view.sync();
    act(()=>updateMaterializedTab(original.id,{content:{...original.content!,code:'admitted chunk',streaming:true}}));await view.sync();
    const nerve=view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry,THREE.ShaderMaterial>;
    expect(nerve.material.uniforms.signal.value).toBe(0);
    reduced=true;act(()=>media.dispatchEvent(new Event('change')));await view.sync();
    expect(nerve.material.uniforms.signal.value).toBe(-1);
    now+=50;act(()=>updateMaterializedTab(original.id,{content:{...original.content!,code:'quiet chunk',streaming:true}}));await view.sync();
    reduced=false;act(()=>media.dispatchEvent(new Event('change')));await view.sync();
    expect(nerve.material.uniforms.signal.value).toBe(-1);
  } finally {await view.close();}
});

it('writes the shared breath to both actual nerve materials and settles when motion is paused',async()=>{
  const breathRef={value:.2};
  const view=await mount(false,true,'beginner',false,false,undefined,breathRef);
  expect(view.scene.getObjectByName(`gagos-workspace-${view.first.id}`)).toBeTruthy();
  const tube=view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry,THREE.ShaderMaterial>;
  const fibers=view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
  expect(tube.material.uniforms.breath.value).toBe(.2);expect(fibers.material.uniforms.breath.value).toBe(.2);
  breathRef.value=.9;await view.sync();
  expect(tube.material.uniforms.breath.value).toBe(.9);expect(fibers.material.uniforms.breath.value).toBe(.9);
  act(()=>setAmbientMotionPaused(true));await view.sync();
  expect(tube.material.uniforms.breath.value).toBe(.5);expect(fibers.material.uniforms.breath.value).toBe(.5);
  await view.close();
});

it('keeps the actual 3D nerve on the reader connection and retires it with the same return',async()=>{
  let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false);
  const tube=view.scene.getObjectByName('workspace-nerve') as THREE.Mesh<THREE.BufferGeometry,THREE.ShaderMaterial>;
  const fibers=view.scene.getObjectByName('workspace-nerve-fibers') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
  expect(tube.visible).toBe(true);expect(fibers.visible).toBe(true);
  expect(fibers.geometry.getAttribute('position').count).toBe(600);
  const readPath=()=>view.overlayRef.current!.querySelector('path')!.getAttribute('d')!;
  const project=(point:THREE.Vector3)=>{const p=point.clone().project(view.store.getState().camera);return [(p.x+1)*720,(1-p.y)*450];};
  const initial=readPath(), match=initial.match(/^M ([\d.-]+) ([\d.-]+)/)!;
  const [x,y]=project(tube.material.uniforms.p0.value);expect(x).toBeCloseTo(Number(match[1]),4);expect(y).toBeCloseTo(Number(match[2]),4);
  expect(fibers.material.uniforms.reach.value).toBe(1);
  now=3000;act(()=>closeWorkspace(view.first.id));await view.sync();
  expect(tube.visible).toBe(true);expect(fibers.visible).toBe(true);
  now=3650;setBodyGroupWorldMatrix(new THREE.Matrix4().makeTranslation(2,0,0));await view.sync();
  expect(readPath()).not.toBe(initial);
  expect(tube.material.uniforms.reach.value).toBeCloseTo(.5,4);
  expect(fibers.material.uniforms.reach.value).toBeCloseTo(.5,4);
  now=4300;await view.sync();expect(tube.visible).toBe(false);expect(fibers.visible).toBe(false);
  expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===view.first.id)?.content?.code).toBe('first retained content');
  await view.close();
});

it('keeps one decorative return after immediate Close, then retires its actual GPU paint on the existing timeline',async()=>{
  let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false);
  const rim=view.scene.getObjectByName('workspace-contact-rim') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
  expect(rim).toBeTruthy();expect(rim.visible).toBe(true);
  expect(rim.material.uniforms.uVisible.value).toBe(1);
  expect(rim.material.uniforms.uUnfurl.value).toBe(1);
  const positions=rim.geometry.getAttribute('position');
  expect(positions.count).toBe(2400);expect(positions.getX(0)).toBeGreaterThan(0);
  expect(rim.material.uniforms.uViewport.value.toArray()).toEqual([1440,900]);
  expect(view.scene.getObjectsByProperty('name','workspace-contact-rim')).toHaveLength(1);
  now=3000;act(()=>closeWorkspace(view.first.id));await view.sync();
  expect(getTabStoreSnapshot().focusId).toBeNull();
  expect(getTabStoreSnapshot().recoverableTabs?.some(tab=>tab.id===view.first.id)).toBe(true);
  expect(rim.visible).toBe(true);expect(rim.material.uniforms.uReturning?.value).toBe(1);
  now=3650;await view.sync();
  expect(rim.material.uniforms.uReturnTime?.value).toBe(.5);
  expect(rim.geometry.getAttribute('position')).toBe(positions);
  now=4300;await view.sync();
  expect(rim.visible).toBe(false);expect(rim.material.uniforms.uVisible.value).toBe(0);
  await view.close();
});

it.each([0,16])('preserves painted coverage and displacement when Close interrupts unfurl at %sms',async delta=>{
  let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
  const view=await mount(false,true,'beginner',true);
  try {
    act(()=>setMaterializedTabLifecycle(view.first.id,'unfurling',3000));now=3000+delta;await view.sync();
    const rim=view.scene.getObjectByName('workspace-contact-rim') as THREE.Points<THREE.BufferGeometry,THREE.ShaderMaterial>;
    const data=rim.geometry.getAttribute('aData'),normal=rim.geometry.getAttribute('aOutward'),position=rim.geometry.getAttribute('position');
    const alpha=new Float32Array(data.count),pixels=new Float32Array(data.count*2);
    const origin=rim.material.uniforms.uOrigin.value,unfurl=rim.material.uniforms.uUnfurl.value;
    const smooth=(lo:number,hi:number,x:number)=>{const t=Math.min(1,Math.max(0,(x-lo)/(hi-lo)));return t*t*(3-2*t);};
    // Independent oracle for the current birth shader, before RETURN can
    // mutate its buffers. These are CPU/installed-object witnesses, not pixels.
    const spread=1-Math.pow(1-unfurl,3);let painted=0;
    for(let i=0;i<data.count;i++) {
      const separation=Math.abs(data.getX(i)-origin),travel=Math.min(separation,1-separation)*2;
      const born=smooth(travel*.82,travel*.82+.18,spread),settle=smooth(0,.20,spread-travel*.82);
      alpha[i]=born*(.38+.46*data.getY(i)+.32*(1-settle));
      pixels[i*2]=position.getX(i)+normal.getX(i)*(1-settle)*10;
      pixels[i*2+1]=position.getY(i)+normal.getY(i)*(1-settle)*10;
      if(alpha[i]>.002)painted++;
    }
    if(delta===0)expect(painted).toBe(0);else{expect(painted).toBeGreaterThan(0);expect(painted).toBeLessThan(data.count);}
    now=3500;act(()=>closeWorkspace(view.first.id));await view.sync();
    if(painted===0)expect(rim.visible,'unpainted tissue must never appear on dismissal').toBe(false);
    else {
      expect(rim.visible).toBe(true);const returningAlpha=rim.geometry.getAttribute('aReturnAlpha');let returned=0;
      for(let i=0;i<data.count;i++) {
        expect(returningAlpha.getX(i)).toBeCloseTo(alpha[i],6);
        if(returningAlpha.getX(i)>.002) {
          returned++;expect(position.getX(i)).toBeCloseTo(pixels[i*2],3);expect(position.getY(i)).toBeCloseTo(pixels[i*2+1],3);
        }
      }
      expect(returned).toBe(painted);
    }
    expect(getTabStoreSnapshot().focusId).toBeNull();
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===view.first.id)?.content?.code).toBe('first retained content');
  } finally {await view.close();}
});

it.each([false, true])('keeps the mounted nerve with canonical work/hold/stop while an older reader returns (reduced=%s)', async reducedMotion => {
  vi.spyOn(performance, 'now').mockReturnValue(10000);
  const project = (stop: 'engaged' | 'clear', approvalPending = false) => derivePhysicalSnapshot(deriveBeingPresentation({
    lifecycle: 'reabsorbing', transport: 'connected', projection: 'fresh', mirrorStatus: 'online', hasSnapshot: true,
    taskActivity: 'streaming', verification: 'unknown', stop, approvalPending,
  }));
  const view = await mount(reducedMotion, false, 'beginner', false, true, project('engaged'));
  try {
    act(() => {
      const current = showContentSurface({ filepath: 'currently-working.txt', language: 'text', code: 'current partial', streaming: true }, getContentSurfacePlacement(8));
      setMaterializedTabLifecycle(current.id, 'live');
    });
    await view.sync();
    const owner = view.scene.children.find(node => node.getObjectByName('text:currently-working.txt'))!;
    const tube = owner.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry, THREE.MeshStandardMaterial>;
    const material = tube.material;
    const baseColor = material.color.clone(), baseEmissive = material.emissive.clone();
    act(() => closeWorkspace(view.first.id));
    for (const [physical, rgb, tint] of [
      [project('clear'), [123, 245, 251], 0.434],
      [project('clear', true), [255, 126, 64], 0.31],
      [project('engaged'), [158, 120, 245], 0],
    ] as const) {
      await view.setPhysical(physical);
      // Reduced motion retires the older record synchronously in its frame.
      // Paint the resulting committed snapshot before reading live materials.
      await view.sync();
      expect(view.scene.getObjectById(tube.id)).toBe(tube);
      expect(tube.material).toBe(material);
      const target = new THREE.Color(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255);
      const wantColor = baseColor.clone().lerp(target, tint).toArray();
      const wantEmissive = baseEmissive.clone().lerp(target, tint).toArray();
      for (let index = 0; index < 3; index++) {
        expect(material.color.toArray()[index]).toBeCloseTo(wantColor[index], 6);
        expect(material.emissive.toArray()[index]).toBeCloseTo(wantEmissive[index], 6);
      }
      const older = getTabStoreSnapshot().tabs.find(tab => tab.id === view.first.id);
      if (reducedMotion) expect(older).toBeUndefined();
      else expect(older?.lifecycle).toBe('retracting');
      expect(getTabStoreSnapshot().recoverableTabs?.some(tab => tab.id === view.first.id)).toBe(true);
    }
  } finally { await view.close(); }
});

it.each([false, true])('retargets a moving HUD nerve without replacing its geometry or buffers (reduced=%s)', async reducedMotion => {
  const view = await mount(reducedMotion, true, 'beginner', false, true);
  let dispose: ReturnType<typeof vi.spyOn> | undefined;
  let closed = false;
  try {
    act(() => {
      const other = showContentSurface({ filepath: 'allocation-peer.txt', language: 'text', code: 'peer' }, getContentSurfacePlacement(8));
      setMaterializedTabLifecycle(other.id, 'live'); focusWorkspace(other.id);
    });
    await view.sync();
    const owner = view.scene.children.find(node => node.getObjectByName('text:first.txt'))!;
    const tube = owner.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
    const geometry = tube.geometry, material = tube.material;
    const position = geometry.getAttribute('position'), normal = geometry.getAttribute('normal');
    if (!(position instanceof THREE.BufferAttribute)) throw new Error('TubeGeometry must own a non-interleaved position buffer');
    if (!(normal instanceof THREE.BufferAttribute)) throw new Error('TubeGeometry must own a non-interleaved normal buffer');
    const uv = geometry.getAttribute('uv'), index = geometry.getIndex()!;
    const buffers = [position.array, normal.array, uv.array, index.array];
    const originalPositions = Array.from(position.array);
    const version = position.version, normalVersion = normal.version;
    geometry.computeBoundingBox(); geometry.computeBoundingSphere();
    dispose = vi.spyOn(geometry, 'dispose');
    for (const scale of [0.73, 0.91, 0.64]) {
      act(() => setBrainDockScale(scale));
      await view.sync();
      expect(tube.geometry).toBe(geometry);
      expect(tube.material).toBe(material);
      expect([geometry.getAttribute('position'), geometry.getAttribute('normal'), geometry.getAttribute('uv'), geometry.getIndex()])
        .toEqual([position, normal, uv, index]);
      for (const [at, attribute] of [position, normal, uv, index].entries()) expect(attribute.array).toBe(buffers[at]);
      // Seat2 is independent of the curve factory and buffer updater.
      const anchor = new THREE.Vector3(0, -0.92 - 1.93 * 2 / 11, -0.42 + 0.04 * Math.sin(Math.PI * 2 / 11)).multiplyScalar(scale);
      expect(geometry.parameters.path.getPoint(0).distanceTo(anchor)).toBeLessThan(1e-6);
      expect(position.count).toBe(363); expect(index.count).toBe(1920);
      const reference = new THREE.TubeGeometry(geometry.parameters.path, 32, geometry.parameters.radius, 10, false);
      try {
        for (const name of ['position', 'normal', 'uv']) expect(Array.from(geometry.getAttribute(name).array)).toEqual(Array.from(reference.getAttribute(name).array));
        expect(Array.from(index.array)).toEqual(Array.from(reference.getIndex()!.array));
        reference.computeBoundingBox(); reference.computeBoundingSphere();
        expect(geometry.boundingBox).toEqual(reference.boundingBox);
        expect(geometry.boundingSphere).toEqual(reference.boundingSphere);
      } finally { reference.dispose(); }
      expect(dispose).not.toHaveBeenCalled();
    }
    expect(Array.from(position.array)).not.toEqual(originalPositions);
    expect(position.version).toBeGreaterThan(version);
    expect(normal.version).toBeGreaterThan(normalVersion);
    await view.close(); closed = true;
    expect(dispose).toHaveBeenCalledTimes(1);
  } finally { if (!closed) await view.close(); dispose?.mockRestore(); }
});

it.each(['reaching', 'retracting'] as const)('keeps the partial nerve reveal on the retarget frame during HUD %s', async lifecycle => {
  let now = 10000;
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  const view = await mount(false, true, 'beginner', false, true);
  try {
    act(() => {
      const other = showContentSurface({ filepath: 'draw-range-peer.txt', language: 'text', code: 'peer' }, getContentSurfacePlacement(8));
      setMaterializedTabLifecycle(other.id, 'live'); focusWorkspace(other.id);
    });
    await view.sync();
    const owner = view.scene.children.find(node => node.getObjectByName('text:first.txt'))!;
    const tube = owner.children.find(node => node instanceof THREE.Mesh && node.renderOrder === 6) as THREE.Mesh<THREE.TubeGeometry>;
    const geometry = tube.geometry;
    act(() => {
      if (lifecycle === 'retracting') closeWorkspace(view.first.id);
      else setMaterializedTabLifecycle(view.first.id, lifecycle, now);
    });
    now += lifecycle === 'reaching' ? 150 : 1000;
    await view.sync();
    // A settled frame has the original partial lifecycle reveal.
    act(() => advance(1, false, view.store.getState()));
    expect(geometry.drawRange.count).toBeGreaterThan(0);
    expect(geometry.drawRange.count).toBeLessThan(geometry.getIndex()!.count);
    const visibleCount = geometry.drawRange.count;
    const position = geometry.getAttribute('position') as THREE.BufferAttribute;
    const positionVersion = position.version;
    act(() => setBrainDockScale(0.64));
    await view.sync();
    expect(tube.geometry).toBe(geometry);
    expect(position.version).toBeGreaterThan(positionVersion);
    // Retargeting changes the curve, not how much lifecycle progress is painted.
    expect(geometry.drawRange).toEqual({ start: 0, count: visibleCount });
    act(() => advance(1, false, view.store.getState()));
    expect(geometry.drawRange.count).toBeGreaterThan(0);
    expect(geometry.drawRange.count).toBeLessThan(geometry.getIndex()!.count);
  } finally { await view.close(); }
});

// Its own timeout, as the repo's other heavy renderer tests have: on a loaded
// CI runner (2026-12-14, #914's push run) the waiting=11 case took 5181 ms against
// the 5000 ms default. A timed-out case keeps running after afterEach has reset
// the shared tab store and restored performance.now, so the next case failed too.
it.each([[false, 3], [true, 3], [false, 11], [true, 11]] as const)('fits and separates background slab vertices through current camera pane, focus and resize (reduced=%s, waiting=%s)', async (reducedMotion, backgroundCount) => {
  // This case observes the still-painted closing slab as well as its eventual
  // disappearance. Async renderer work must not choose that lifecycle instant.
  let now = 10000; // integer origin keeps exact millisecond boundaries representable
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  const view = await mount(reducedMotion, true, 'beginner', false, true);
  try {
    act(() => {
      const seats = backgroundCount === 3 ? [4, 8, 10] : Array.from({ length: 12 }, (_, index) => index).filter(seat => seat !== 2);
      for (const seat of seats) {
        const tab = showContentSurface({ filepath: `background-${seat}.txt`, language: 'text', code: 'retained background work' }, getContentSurfacePlacement(seat));
        setMaterializedTabLifecycle(tab.id, 'live');
      }
      focusWorkspace(view.first.id);
    });
    let expectedPaintedSlabs = backgroundCount;
    const point = new THREE.Vector3(), pixel = new THREE.Vector2();
    const check = async (width: number, height: number, left: number, top: number, separated = false) => {
      const camera = view.store.getState().camera as THREE.PerspectiveCamera;
      camera.setViewOffset(width, height, -left, -top, 1440, 900);
      await view.sync(); view.scene.updateMatrixWorld(true);
      let slabs = 0;
      const centers: THREE.Vector2[] = [];
      const paintedBoxes: THREE.Box2[] = [];
      for (const root of view.scene.children) {
        if (!root.visible) continue;
        root.traverse(node => {
          if (!(node instanceof THREE.Mesh) || node.geometry.type !== 'ExtrudeGeometry') return;
          slabs++;
          const positions = node.geometry.getAttribute('position');
          const box = new THREE.Box2();
          for (let vertex = 0; vertex < positions.count; vertex++) {
            point.fromBufferAttribute(positions, vertex).applyMatrix4(node.matrixWorld).project(camera);
            box.expandByPoint(pixel.set((point.x + 1) * 720, (1 - point.y) * 450));
          }
          const marginX = Math.min(12, width / 5), marginY = Math.min(12, height / 5);
          expect.soft(box.min.x).toBeGreaterThanOrEqual(left + marginX);
          expect.soft(box.max.x).toBeLessThanOrEqual(left + width - marginX);
          expect.soft(box.min.y).toBeGreaterThanOrEqual(top + marginY);
          expect.soft(box.max.y).toBeLessThanOrEqual(top + height - marginY);
          centers.push(box.getCenter(new THREE.Vector2()));
          paintedBoxes.push(box);
        });
      }
      // Include every added point and its maximum 1 CSS-pixel raster radius;
      // the existing mesh-only framing assertion cannot establish this boundary.
      let dustCount=0;
      for (const dust of view.scene.getObjectsByProperty('name','waiting-workspace-edge') as THREE.Points[]) {
        let visible=true;for(let owner:THREE.Object3D|null=dust;owner;owner=owner.parent)if(!owner.visible)visible=false;
        if(!visible)continue;
        dustCount++;
        const positions=dust.geometry.getAttribute('position');
        for(let vertex=0;vertex<positions.count;vertex++){
          point.fromBufferAttribute(positions,vertex).applyMatrix4(dust.matrixWorld).project(camera);
          const x=(point.x+1)*720,y=(1-point.y)*450;
          expect.soft(x-1).toBeGreaterThanOrEqual(left);expect.soft(x+1).toBeLessThanOrEqual(left+width);
          expect.soft(y-1).toBeGreaterThanOrEqual(top);expect.soft(y+1).toBeLessThanOrEqual(top+height);
        }
      }
      // This lab baseline paints dust only on its first two waiting surfaces.
      expect(dustCount).toBe(Math.min(2, expectedPaintedSlabs));
      expect(slabs).toBe(expectedPaintedSlabs); // Only the actual dissolve boundary may remove paint.
      for (let index = 0; index < centers.length; index++) {
        for (const other of centers.slice(index + 1)) expect.soft(centers[index].distanceTo(other)).toBeGreaterThan(1);
      }
      if (separated) for (let index = 0; index < paintedBoxes.length; index++) {
        for (const other of paintedBoxes.slice(index + 1)) expect.soft(paintedBoxes[index].intersectsBox(other)).toBe(false);
      }
      expect(screen.getByRole('region', { name: 'Selected workspace' })).toBeVisible();
    };
    await check(460, 720, 0, 180);
    const camera = view.store.getState().camera;
    camera.position.set(7, 2, 7); camera.lookAt(0, 0, 0); camera.updateMatrixWorld(true);
    await check(330, 460, 12, 250);
    // Real product lens and inherited body transform, not a wide/unscaled
    // surrogate. Positive exhausted panes still need an explicit fit policy.
    view.scene.scale.setScalar(3.02);
    (camera as THREE.PerspectiveCamera).fov = 24;
    await check(366, 56, 12, 250);
    await check(366, 20, 12, 250);
    act(() => focusWorkspace(getTabStoreSnapshot().tabs.find(tab => tab.seatIndex === 8)!.id));
    // Focus changes which actual slab yields to its persistent reader.
    await check(460, 720, 0, 180);
    expect(screen.getByText('retained background work')).toBeVisible();
    if (backgroundCount === 11) {
      const original = getTabStoreSnapshot().tabs.map(tab => ({ id: tab.id, seatIndex: tab.seatIndex }));
      const selected = getTabStoreSnapshot().focusId;
      const reader = screen.getByRole('region', { name: 'Selected workspace' });
      await check(460, 720, 0, 180, true);
      const closing = getTabStoreSnapshot().tabs.find(tab => tab.seatIndex === 4)!;
      act(() => { closeWorkspace(closing.id); });
      if (reducedMotion) expectedPaintedSlabs--; // existing immediate reduced-motion retirement
      // The closing slab is still painted: it must not borrow the first live
      // waiting slot. This also checks the real retained DOM consumer.
      await check(460, 720, 0, 180, true);
      expect(getTabStoreSnapshot().tabs.map(tab => ({ id: tab.id, seatIndex: tab.seatIndex })))
        .toEqual(reducedMotion ? original.filter(tab => tab.id !== closing.id) : original);
      expect(getTabStoreSnapshot().focusId).toBe(selected);
      expect(screen.getByRole('region', { name: 'Selected workspace' })).toBe(reader);
      expect(screen.getByText('retained background work')).toBeVisible();
      if (!reducedMotion) {
        // Keep every existing outline/vertex/pair check at the last painted
        // instant, then prove that the record outlives its dissolved slab.
        now += POINTS_SLAB_RETRACT_MS - 1;
        await check(460, 720, 0, 180, true);
        expect(getTabStoreSnapshot().tabs.map(tab => tab.id)).toEqual(original.map(tab => tab.id));
        now++;
        expectedPaintedSlabs--;
        await check(460, 720, 0, 180, true);
        expect(getTabStoreSnapshot().tabs.map(tab => tab.id)).toEqual(original.map(tab => tab.id));
        now += POINTS_REABSORPTION_MS - POINTS_SLAB_RETRACT_MS;
        await check(460, 720, 0, 180, true);
        expect(getTabStoreSnapshot().tabs.map(tab => tab.id)).toEqual(original.filter(tab => tab.id !== closing.id).map(tab => tab.id));
        expect(getTabStoreSnapshot().recoverableTabs?.map(tab => tab.id)).toContain(closing.id);
        expect(getTabStoreSnapshot().focusId).toBe(selected);
        expect(screen.getByRole('region', { name: 'Selected workspace' })).toBe(reader);
      }
    }
  } finally { await view.close(); }
}, 15000);
