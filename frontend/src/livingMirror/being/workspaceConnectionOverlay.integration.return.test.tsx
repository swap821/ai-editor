import { act, cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRef, useState, type RefObject } from 'react';
import {
  Color,
  Matrix4,
  Mesh,
  PerspectiveCamera,
  Points,
  ShaderMaterial,
  Vector3,
} from 'three';
import { WorkspaceConnectionOverlay } from './WorkspaceConnectionOverlay';
import { WorkspaceConnectionProjection } from './WorkspaceConnectionProjection';
import {
  __resetSpineFusionForTests,
  setBodyGroupWorldMatrix,
  setCortexAnchor,
  setSpineFusion,
} from '../../superbrain/lib/spineFusionBus';
import {
  __resetTabStoreForTests,
  closeWorkspace,
  focusWorkspace,
  getTabStoreSnapshot,
  openWorkspacePanel,
  showContentSurface,
  showApprovalSurface,
  updateMaterializedTab,
  setMaterializedTabLifecycle,
  beginRetractingMaterializedTab,
} from '../../superbrain/lib/tabStore';
import ApprovalPanel from '../../superbrain/components/ui/ApprovalPanel';
import GuidedApprovalPanel from '../GuidedApprovalPanel';
import type { WorkspaceRimState } from './workspaceRim';
let frame: (state: { camera: PerspectiveCamera; gl: { domElement: HTMLCanvasElement; getPixelRatio:()=>number } }) => void;
let rimPaint: WorkspaceRimState | undefined;
let nervePaint: {mesh:Mesh;points:Points;material:ShaderMaterial;dustMaterial:ShaderMaterial}|undefined;
// The GPU is external here; retain its real projection/phase writer and inspect
// the same reusable uniforms/buffers that the installed Points consumes.
vi.mock('./WorkspaceRimPoints',()=>({WorkspaceRimPoints:({state}:{state:WorkspaceRimState})=>{rimPaint=state;return null;}}));
// Keep the production projection owner; replace only GPU objects with actual
// Three materials and geometry-free objects so visibility/uniforms are testable.
vi.mock('./workspaceNerveState',()=>({
  createWorkspaceNerve:()=>{
    const uniforms=()=>({p0:{value:new Vector3()},p1:{value:new Vector3()},p2:{value:new Vector3()},p3:{value:new Vector3()},
      radius:{value:0},reach:{value:0},dpr:{value:1},breath:{value:.5},signal:{value:-1},color:{value:new Color('#79ebff')}});
    return {mesh:new Mesh(),points:new Points(),material:new ShaderMaterial({uniforms:uniforms()}),
      dustMaterial:new ShaderMaterial({uniforms:uniforms()})};
  },
}));
vi.mock('./WorkspaceNerve',()=>({WorkspaceNerve:({state}:{state:typeof nervePaint})=>{nervePaint=state;return null;}}));
// WebGL is external to this DOM integration test. Keep the real seat store,
// fusion/matrix publication, camera projection and resulting SVG geometry.
vi.mock('@react-three/fiber', () => ({
  useFrame: (callback: typeof frame) => { frame = callback; },
  useThree: (selector: (state: { gl: { domElement: HTMLCanvasElement | null } }) => unknown) =>
    selector({ gl: { domElement: document.querySelector('canvas') } }),
}));
const camera = new PerspectiveCamera(90, 1, 0.1, 100);
camera.position.set(0, 0, 10);
camera.updateMatrixWorld();
const overlayRef = createRef<SVGSVGElement>();
function Surface({ renderer = true, decision = false, guided = false, motionHeld=false, attentionTargetRef, breathRef }: { renderer?: boolean; decision?: boolean; guided?: boolean; motionHeld?:boolean; breathRef?: {value:number};
  attentionTargetRef?: RefObject<{ targetId: string; lateral: number; vertical: number } | null> }) {
  const pending = { token: 'fixture-decision', prompt: 'Create a fixture', url: '', kind: 'create' as const, filepath: 'same.py',
    content: 'new proposal', diff: '+new proposal', command: '', summary: 'New proposal', explanation: '' };
  const [canvas, setCanvas] = useState<HTMLCanvasElement | null>(null);
  return <div className="lm-app">
    <canvas ref={setCanvas} /><section className="lm-surface" data-workspace-id={getTabStoreSnapshot().focusId ?? undefined} />
    <div className="gagos-chrome" data-approval-pending={decision ? 'true' : 'false'}>
      {decision && (guided ? <GuidedApprovalPanel pending={pending} onSettled={() => {}} />
        : <ApprovalPanel pending={pending} onSettled={() => {}} />)}
    </div>
    <WorkspaceConnectionOverlay overlayRef={overlayRef} />
    {renderer && canvas && <WorkspaceConnectionProjection {...{ overlayRef, snapshot: getTabStoreSnapshot(), attentionTargetRef, motionHeld, breathRef }} />}
  </div>;
}
function step(dpr=1) {
  act(() => frame({ camera, gl: { domElement: document.querySelector('canvas')!,getPixelRatio:()=>dpr } }));
}
function path() { return overlayRef.current!.querySelector('path')!.getAttribute('d'); }
beforeEach(() => {
  rimPaint=undefined;nervePaint=undefined;
  __resetTabStoreForTests();
  __resetSpineFusionForTests();
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const value = this.matches('canvas') ? { x: 100, y: 50, width: 400, height: 400 }
      : this.matches('.lm-surface') ? { x: 600, y: 100, width: 600, height: 600 }
        : { x: 20, y: 10, width: 1200, height: 800 };
    return { ...value, left: value.x, top: value.y, right: value.x + value.width, bottom: value.y + value.height, toJSON: () => value };
  });
  setSpineFusion(1, [0, 0, 0]);
  setBodyGroupWorldMatrix(new Matrix4());
  openWorkspacePanel('history', 'Recent observations');
});
afterEach(() => {
  cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); __resetTabStoreForTests(); __resetSpineFusionForTests();
});

describe('body-to-workplane connection', () => {  it('does not revive an old nerve after switching to Conversation before Close without a frame', () => {
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'conversation.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface/>);step();
    act(()=>focusWorkspace(null));view.rerender(<Surface/>);
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(false);expect(path()).toBe('');
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('preserves the painted nerve across a streamed update and Close before the next frame', () => {
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'same-owner.py',code:'first',language:'python',streaming:true},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface/>);step();
    const before=nervePaint!.material.uniforms.reach.value as number;
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'first plus next chunk',streaming:true}}));
    view.rerender(<Surface/>); // a committed same-owner update, but no renderer frame
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(true);
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('first plus next chunk');
  });

  it('returns only the already painted nerve when Close interrupts its growth', () => {
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'early.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface/>);step();
    const before=nervePaint!.material.uniforms.reach.value as number;
    const paintedPath=path();
    expect(before).toBeGreaterThan(.03);expect(before).toBeLessThan(1);
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(getTabStoreSnapshot().focusId).toBeNull();
    expect(path()).toBe(paintedPath);
    expect(nervePaint!.mesh.visible).toBe(true);
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(nervePaint!.dustMaterial.uniforms.reach.value).toBeCloseTo(before,6);
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    now+=650;step();
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(before/2,6);
    expect(1-Number(overlayRef.current!.querySelector('path')!.getAttribute('stroke-dashoffset'))).toBeCloseTo(before/2,6);
    now+=650;step();
    expect(nervePaint!.mesh.visible).toBe(false);expect(path()).toBe('');
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it.each(['new focus','hold'] as const)('cancels a partially grown return on %s without reviving it later', interruption => {
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'early-interrupt.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface/>);step();
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(true);
    if(interruption==='new focus')act(()=>openWorkspacePanel('next-panel','Next work'));
    view.rerender(<Surface motionHeld={interruption==='hold'}/>);step();
    if(interruption==='new focus')act(()=>focusWorkspace(null));
    view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(false);expect(path()).toBe('');
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('latches an intervening hold even if no return frame is drawn', () => {
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'early-hold.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface/>);step();
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);
    view.rerender(<Surface motionHeld/>);view.rerender(<Surface/>);
    now+=100;step();
    expect(nervePaint!.mesh.visible).toBe(false);expect(path()).toBe('');
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
  });

  it('does not create a return when Close occurs before any nerve frame was painted', () => {
    vi.spyOn(performance,'now').mockReturnValue(2500);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'unpainted.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface/>);
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(false);expect(path()).toBe('');
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
  });

  it('reduced motion keeps explicit Close immediate and retains the result without drawing a return',()=>{
    vi.stubGlobal('matchMedia',(query:string):MediaQueryList=>({matches:query.includes('reduced-motion'),media:query,onchange:null,
      addEventListener(){},removeEventListener(){},addListener(){},removeListener(){},dispatchEvent:()=>true}));
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'reduced-return.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live');const view=render(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(true);expect(nervePaint!.material.uniforms.reach.value).toBe(1);
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(getTabStoreSnapshot().focusId).toBeNull();expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
    expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('returns the last painted reader into its moving seat after Close without retaining focus or changing the owner clock',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'return.py',code:'retained partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);
    const attentionTargetRef=createRef<{targetId:string;lateral:number;vertical:number}|null>();
    const view=render(<Surface attentionTargetRef={attentionTargetRef}/>);step();
    const before=path();expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface attentionTargetRef={attentionTargetRef}/>);step();
    const retired=getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)!;
    expect(getTabStoreSnapshot().focusId).toBeNull();expect(attentionTargetRef.current).toBeNull();
    expect(retired.lifecycle).toBe('retracting');expect(retired.phaseStartedAt).toBe(3000);
    expect(rimPaint!.uniforms.uVisible.value,'the DOM owner closed; only decorative matter returns').toBe(1);
    expect(path()).toBe(before);
    now=3650;setBodyGroupWorldMatrix(new Matrix4().makeTranslation(2,0,0));step(1.5);
    expect(rimPaint!.uniforms.uDpr.value).toBe(1.5);
    expect(path()).not.toBe(before);
    expect(path()!.split(',').pop()).toBe(before!.split(',').pop());
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)).toBe(retired);
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('retained partial');
    now=4300;step();expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)).toBe(retired);
  });

  it('does not replay an interrupted return when the canonical hold is released',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'held-return.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);
    const view=render(<Surface/>);step();now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    now=3100;view.rerender(<Surface motionHeld/>);step();expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
    now=3200;view.rerender(<Surface/>);step();expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
  });

  it('observes a new birth while the actual reader is hidden and the cable projection cannot paint',()=>{
    let now=2410;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'fixture.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);
    const view=render(<Surface motionHeld />);step();
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
    const reader=view.container.querySelector<HTMLElement>('.lm-surface')!;
    reader.hidden=true;now=3010;setMaterializedTabLifecycle(artifact.id,'reaching',3000);
    view.rerender(<Surface />);act(()=>window.dispatchEvent(new Event('resize')));step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
    reader.hidden=false;now=4030;setMaterializedTabLifecycle(artifact.id,'unfurling',3900);
    view.rerender(<Surface />);act(()=>window.dispatchEvent(new Event('resize')));step();
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(.25);
  });

  it('settles new decorative growth under the existing canonical Stop hold without advancing the tab owner',()=>{
    vi.spyOn(performance,'now').mockReturnValue(2530);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'fixture.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'unfurling',2400);
    const view=render(<Surface motionHeld />);step();
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
    expect(getTabStoreSnapshot().tabs[0].lifecycle).toBe('unfurling');
    view.rerender(<Surface motionHeld={false} />);step();
    expect(rimPaint!.uniforms.uUnfurl.value,'a short Stop release cannot replay the same birth').toBe(1);
    view.unmount();
  });

  it('feeds the rim from the selected owner epoch and retires it across decision, Conversation and renderer loss',async()=>{
    let now=2530;
    vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'fixture.py',code:'readable partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'unfurling',2400);
    const view=render(<Surface />);step();
    expect(rimPaint,'one rim in the existing render owner').toBeDefined();
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(.25);
    const originalPaint=rimPaint;
    // Streams do not reset the tab's epoch or replace its render buffers.
    updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'readable partial plus next chunk'}});
    now=2660;view.rerender(<Surface />);step();
    expect(rimPaint).toBe(originalPaint);expect(rimPaint!.uniforms.uUnfurl.value).toBe(.5);
    view.rerender(<Surface decision />);await act(async()=>{});step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    view.rerender(<Surface />);await act(async()=>{});step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    act(()=>focusWorkspace(null));view.rerender(<Surface />);step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    act(()=>focusWorkspace(artifact.id));view.rerender(<Surface />);step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    view.rerender(<Surface renderer={false} />);
    expect(originalPaint!.uniforms.uVisible.value).toBe(0);
    expect(getTabStoreSnapshot().tabs[0].content?.code).toBe('readable partial plus next chunk');
  });

  it('publishes the actual cortex-to-plane direction and retires only its own target on Conversation or renderer loss', () => {
    setCortexAnchor([0, 0, 0]); // declared external geometry, not the pre-publish fallback at y=.1
    const attentionTargetRef = createRef<{ targetId: string; lateral: number; vertical: number } | null>();
    const view = render(<Surface attentionTargetRef={attentionTargetRef} />); step();
    // Actual camera projects the cortex at (300,250), independently of the
    // lower vertebra feeding the cable. Measured plane centre is (900,400).
    expect.soft(attentionTargetRef.current).toEqual({ targetId: 'history', lateral: 1, vertical: 0.75 });
    const plane = view.container.querySelector('.lm-surface')!;
    let rect = new DOMRect(20, 100, 100, 300);
    // The inherited prototype method is already a shared mock. Spying on it
    // again changes the canvas/overlay too; supply only this plane's boundary.
    Object.defineProperty(plane, 'getBoundingClientRect', { configurable: true, value: () => rect });
    act(() => window.dispatchEvent(new Event('resize'))); step();
    expect.soft(attentionTargetRef.current).toEqual({ targetId: 'history', lateral: -1, vertical: 0 });
    rect = new DOMRect(100, 500, 400, 200);
    act(() => window.dispatchEvent(new Event('resize'))); step();
    expect.soft(attentionTargetRef.current).toEqual({ targetId: 'history', lateral: 0, vertical: 1 });
    const measurementCount = vi.mocked(Element.prototype.getBoundingClientRect).mock.calls.length;
    for (let n = 0; n < 30; n++) step();
    expect(vi.mocked(Element.prototype.getBoundingClientRect).mock.calls.length, 'frames reuse measured layout').toBe(measurementCount);
    act(() => focusWorkspace(null)); view.rerender(<Surface attentionTargetRef={attentionTargetRef} />); step();
    expect(attentionTargetRef.current).toBeNull();
    act(() => focusWorkspace('history')); view.rerender(<Surface attentionTargetRef={attentionTargetRef} />); step();
    expect.soft(attentionTargetRef.current?.targetId).toBe('history');
    view.rerender(<Surface renderer={false} attentionTargetRef={attentionTargetRef} />);
    expect(attentionTargetRef.current).toBeNull();
  });

  // Missing the pending-dialog target draws no connection (or the older
  // reader's seat). The independent oracle is seat 6's projected pixel and
  // the actual dialog edge, not the projection helper under test.
  it.each([[false, false], [false, true], [true, false], [true, true]])(
    'connects the owned decision, preserving same-path reading and immediate reduced motion (guided=%s, reduced=%s)',
    async (guided, reduced) => {
      vi.stubGlobal('matchMedia', (query: string): MediaQueryList => ({ matches: reduced && query.includes('reduced-motion'),
        media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {},
        addListener: () => {}, removeListener: () => {}, dispatchEvent: () => true }));
      __resetTabStoreForTests();
      const older = showContentSurface({ filepath: 'same.py', code: 'older result', language: 'python' }, { seatIndex: 2 });
      setMaterializedTabLifecycle(older.id, 'live');
      const newer = showContentSurface({ filepath: 'writing', code: '', language: 'python' }, { seatIndex: 5 });
      updateMaterializedTab(newer.id, { content: { filepath: 'same.py', code: 'new proposal', language: 'python', completion: 'awaiting-approval' } });
      const attentionTargetRef = createRef<{ targetId: string; lateral: number; vertical: number } | null>();
      const view = render(<Surface guided={guided} attentionTargetRef={attentionTargetRef} />); step();
      const readerPath = path();
      let decisionRect = new DOMRect(650, 160, 500, 300);
      vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
        return this.matches('canvas') ? new DOMRect(100, 50, 400, 400)
          : this.matches('.approval-panel') ? decisionRect
            : this.matches('.lm-surface') ? new DOMRect(600, 100, 600, 600)
              : new DOMRect(20, 10, 1200, 800);
      });
      const approval = showApprovalSurface({ requestRef: 'conversation-approval', kindLabel: 'create',
        filepath: 'same.py', summary: 'New proposal', explanation: '', content: 'new proposal', diff: '+new proposal', command: '' }, { seatIndex: 6 });
      // A critical decision connects on the next frame, not after its old
      // materialization timer. The reader remains selected and selectable.
      view.rerender(<Surface guided={guided} decision attentionTargetRef={attentionTargetRef} />);
      await act(async () => {}); step();
      expect(nervePaint!.mesh.visible).toBe(true);expect(nervePaint!.points.visible).toBe(true);
      expect(nervePaint!.material.uniforms.color.value.getHexString()).toBe('ffc36e');
      expect(nervePaint!.dustMaterial.uniforms.color.value.getHexString()).toBe('ffc36e');
      expect(nervePaint!.material.uniforms.signal.value).toBe(-1);
      expect(nervePaint!.material.uniforms.breath.value).toBe(.5);
      expect(nervePaint!.material.uniforms.reach.value).toBe(1);
      expect.soft(path()).toBe('M 280 278 C 454 278, 454 278, 628 278');
      expect.soft(attentionTargetRef.current?.targetId, 'body aim and cable own the same decision').toBe(approval.id);
      expect.soft(overlayRef.current!.querySelector('circle')).toHaveStyle({ visibility: 'visible' });
      expect.soft(overlayRef.current!.querySelector('path')).toHaveAttribute('stroke-dashoffset', '0');
      decisionRect = new DOMRect(100, 500, 400, 200);
      act(() => window.dispatchEvent(new Event('resize'))); step();
      expect.soft(path()).toBe('M 280 278 C 280 383, 280 383, 280 488');
      expect(getTabStoreSnapshot().focusId).toBe(older.id);
      expect(getTabStoreSnapshot().tabs.filter(tab => tab.kind === 'content').map(tab => [tab.id, tab.seatIndex, tab.content?.code]))
        .toEqual([[older.id, 2, 'older result'], [newer.id, 5, 'new proposal']]);
      expect(view.container.innerHTML).not.toContain('fixture-decision');
      act(() => focusWorkspace(null));
      view.rerender(<Surface guided={guided} decision />); await act(async () => {}); step();
      expect(path(), 'the owned decision also connects from explicit Conversation').toBe('M 280 278 C 280 383, 280 383, 280 488');
      expect(getTabStoreSnapshot().focusId).toBeNull();
      for (const seat of [null, 12, -1, 2.5]) {
        act(() => updateMaterializedTab(approval.id, { seatIndex: seat }));
        view.rerender(<Surface guided={guided} decision />); await act(async () => {}); step();
        expect(path(), 'no fabricated decision seat or older reader fallback').toBe('');
        expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
      }
      act(() => updateMaterializedTab(approval.id, { seatIndex: 6,
        approval: { ...approval.approval!, requestRef: 'dev-approval' } }));
      view.rerender(<Surface guided={guided} decision />); await act(async () => {}); step();
      expect(path(), 'a lab proposal does not own the operational dialog').toBe('');
      expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
      act(() => updateMaterializedTab(approval.id, { approval: approval.approval }));
      view.rerender(<Surface guided={guided} decision />); await act(async () => {}); step();
      expect(path()).toBe('M 280 278 C 280 383, 280 383, 280 488');
      act(() => beginRetractingMaterializedTab(approval.id));
      view.rerender(<Surface guided={guided} decision />); await act(async () => {}); step();
      expect(path(), 'a retiring record cannot attach to a lingering decision').toBe('');
      expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
      act(() => focusWorkspace(older.id));
      view.rerender(<Surface guided={guided} />); await act(async () => {}); step();
      expect(path()).toBe(readerPath);
      expect(nervePaint!.material.uniforms.color.value.getHexString()).toBe('79ebff');
    },
  );

  it('follows actual workspace focus and removes the connection on Conversation', () => {
    const view = render(<Surface />);
    step();
    const first = path();
    expect(first).toMatch(/^M 280 /);
    act(() => openWorkspacePanel('terminal', 'Terminal'));
    view.rerender(<Surface />); step();
    expect(path()).not.toBe(first);
    act(() => focusWorkspace('history'));
    view.rerender(<Surface />); step();
    expect(path()).toBe(first);
    act(() => focusWorkspace(null));
    view.rerender(<Surface />); step();
    expect(path()).toBe('');
    expect(overlayRef.current!.querySelector('circle')).toHaveStyle({ visibility: 'hidden' });
    expect(overlayRef.current).toHaveAttribute('aria-hidden', 'true');
  });

  it('does not draw from a fabricated pre-load body matrix or after explicit close', () => {
    __resetSpineFusionForTests();
    const view = render(<Surface />); step();
    expect(path()).toBe('');
    setSpineFusion(1, [0, 0, 0]); setBodyGroupWorldMatrix(new Matrix4()); step();
    expect(path()).not.toBe('');
    act(() => closeWorkspace('history'));
    view.rerender(<Surface />); step();
    expect(path()).toBe('');
  });

  it('clears the old geometry when the renderer unmounts, without touching workspace records', () => {
    const view = render(<Surface />); step();
    expect(path()).not.toBe('');
    view.rerender(<Surface renderer={false} />);
    expect(path()).toBe('');
    expect(overlayRef.current!.querySelector('circle')).toHaveStyle({ visibility: 'hidden' });
    expect(overlayRef.current).toHaveStyle({ visibility: 'hidden' });
    expect(getTabStoreSnapshot().focusId).toBe('history');
    expect(getTabStoreSnapshot().panels?.[0].open).toBe(true);
    view.rerender(<Surface />); step();
    expect(path()).not.toBe('');
  });

  it('refreshes the measured edge on resize, without changing the selected seat', () => {
    const view = render(<Surface />); step();
    const plane = view.container.querySelector('.lm-surface')!;
    Object.defineProperty(plane, 'getBoundingClientRect', { configurable: true,
      value: () => ({ left: 700, top: 100, width: 500, height: 600 }),
    });
    act(() => window.dispatchEvent(new Event('resize'))); step();
    expect(path()).toMatch(/, 678 [\d.]+$/);
    expect(getTabStoreSnapshot().panels?.[0].seatIndex).toBe(2);
  });

  it('draws no phantom connection for readable-only History and connects after a real seat is freed', () => {
    __resetTabStoreForTests();
    for (let n = 0; n < 12; n++) openWorkspacePanel(`panel-${n}`, `Panel ${n}`);
    openWorkspacePanel('history', 'Recent observations');
    const view = render(<Surface />); step();
    expect(getTabStoreSnapshot().panels?.find((panel) => panel.id === 'history')?.seatIndex).toBeNull();
    expect(path()).toBe('');
    act(() => { closeWorkspace('panel-0'); focusWorkspace('history'); });
    view.rerender(<Surface />); step();
    expect(path()).not.toBe('');
  });

  it.each([false, true])('retires an occluded older reader socket without attaching a same-path decision to that seat; reduced=%s', async reduced => {
    vi.stubGlobal('matchMedia', (query: string): MediaQueryList => ({ matches: reduced && query.includes('reduced-motion'),
      media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {},
      addListener: () => {}, removeListener: () => {}, dispatchEvent: () => true }));
    __resetTabStoreForTests();
    const older = showContentSurface({ filepath: 'same.py', code: 'older result', language: 'python' }, { seatIndex: 2 });
    setMaterializedTabLifecycle(older.id, 'live');
    const newer = showContentSurface({ filepath: 'writing', code: '', language: 'python' }, { seatIndex: 5 });
    updateMaterializedTab(newer.id, { content: { filepath: 'same.py', code: 'new proposal', language: 'python', completion: 'awaiting-approval' } });
    const view = render(<Surface />); step();
    const readerPath = path();
    expect(readerPath).not.toBe('');
    // The decision covers the reader's contact rim, as on the compact phone.
    // Real panel/store/projection; only external layout and WebGL are supplied.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      const value = this.matches('canvas') ? { x: 100, y: 50, width: 400, height: 400 }
        : this.matches('.lm-surface, .approval-panel') ? { x: 600, y: 100, width: 600, height: 600 }
          : { x: 20, y: 10, width: 1200, height: 800 };
      return { ...value, left: value.x, top: value.y, right: value.x + value.width, bottom: value.y + value.height, toJSON: () => value };
    });
    view.rerender(<Surface decision />);
    await act(async () => {}); step();
    expect(path()).toBe('');
    expect(overlayRef.current!.querySelector('circle')).toHaveStyle({ visibility: 'hidden' });
    expect(getTabStoreSnapshot().focusId).toBe(older.id);
    expect(getTabStoreSnapshot().tabs.filter(tab => tab.kind === 'content').map(tab => [tab.id, tab.seatIndex, tab.content?.code]))
      .toEqual([[older.id, 2, 'older result'], [newer.id, 5, 'new proposal']]);
    view.rerender(<Surface />);
    await act(async () => {}); step();
    expect(path()).toBe(readerPath);
    expect(overlayRef.current!.querySelector('circle')).toHaveStyle({ visibility: 'visible' });
  });

});
