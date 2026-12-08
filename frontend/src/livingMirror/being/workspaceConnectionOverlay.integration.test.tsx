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
import { __resetSpineFusionForTests, setBodyGroupWorldMatrix, setSpineFusion } from '../../superbrain/lib/spineFusionBus';
import {
  __resetTabStoreForTests,
  closeWorkspace,
  focusWorkspace,
  getTabStoreSnapshot,
  openWorkspacePanel,
  showContentSurface,
  updateMaterializedTab,
  setMaterializedTabLifecycle,
  reopenMaterializedTab,
} from '../../superbrain/lib/tabStore';
import ApprovalPanel from '../../superbrain/components/ui/ApprovalPanel';
import GuidedApprovalPanel from '../GuidedApprovalPanel';
import type { WorkspaceRimState } from './workspaceRim';
import { clearWorkPlaneContact, readWorkPlaneContact } from './workPlaneContact';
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

describe('body-to-workplane connection', () => {
  it('publishes where the nerve touches the plane, in its own px, for its formation and fold (Phase M)', () => {
    clearWorkPlaneContact();
    render(<Surface/>); step();
    const circle = overlayRef.current!.querySelector('circle')!;
    const focusId = getTabStoreSnapshot().focusId;
    // Overlay at (20, 10), plane at (600, 100) in this fixture.
    expect(readWorkPlaneContact(focusId)).toEqual({
      x: Math.round(Number(circle.getAttribute('cx')) + 20 - 600),
      y: Math.round(Number(circle.getAttribute('cy')) + 10 - 100),
    });
    expect(readWorkPlaneContact('another-workspace')).toBeNull();
  });
  it('coalesces real content changes and never replays a cue after a hold or completion', () => {
    let now=10000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'signal.py',code:'',language:'python',streaming:true},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);
    const view=render(<Surface/>);step();
    const value=()=>nervePaint!.material.uniforms.signal.value as number;
    expect(value()).toBe(-1);
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'first',streaming:true}}));
    view.rerender(<Surface/>);step();expect(value()).toBe(0);
    now+=200;
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'second',streaming:true}}));
    view.rerender(<Surface/>);step();expect(value()).toBeCloseTo(.5,4);
    now+=200;step();expect(value()).toBe(0);
    now+=401;step();expect(value()).toBe(-1);
    view.rerender(<Surface motionHeld/>);
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'held',streaming:true}}));
    view.rerender(<Surface motionHeld/>);step();expect(value()).toBe(-1);
    view.rerender(<Surface/>);step();expect(value()).toBe(-1);
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'resumed',streaming:true}}));
    view.rerender(<Surface/>);step();expect(value()).toBe(0);
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'finished',streaming:false}}));
    view.rerender(<Surface/>);step();expect(value()).toBe(-1);
  });

  it('drops stale queued cues and does not replay them when work is refocused', () => {
    let now=10000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'stale.py',code:'',language:'python',streaming:true},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);
    const view=render(<Surface/>);step();
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'first',streaming:true}}));
    view.rerender(<Surface/>);step();expect(nervePaint!.material.uniforms.signal.value).toBe(0);
    now+=100;act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'second',streaming:true}}));
    view.rerender(<Surface/>);step();expect(nervePaint!.material.uniforms.signal.value).toBeCloseTo(.25,4);
    now+=1000;step();expect(nervePaint!.material.uniforms.signal.value).toBe(-1);
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'third',streaming:true}}));
    view.rerender(<Surface/>);step();expect(nervePaint!.material.uniforms.signal.value).toBe(0);
    act(()=>focusWorkspace(null));view.rerender(<Surface/>);step();
    act(()=>focusWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.material.uniforms.signal.value).toBe(-1);
  });

  it('cancels the cue at an occluding decision even without a matching scene approval', async () => {
    let now=10000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'decision.py',code:'',language:'python',streaming:true},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);
    const view=render(<Surface/>);step();
    act(()=>updateMaterializedTab(artifact.id,{content:{...artifact.content!,code:'first',streaming:true}}));
    view.rerender(<Surface/>);step();expect(nervePaint!.material.uniforms.signal.value).toBe(0);
    now+=100;view.rerender(<Surface decision/>);await act(async()=>{});step();
    view.rerender(<Surface/>);await act(async()=>{});step();expect(nervePaint!.material.uniforms.signal.value).toBe(-1);
  });

  it('shares the body breath, freezes on a hold, and ignores nonfinite values',()=>{
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'breath.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);
    const breathRef={value:.2},view=render(<Surface breathRef={breathRef}/>);step();
    expect(nervePaint!.material.uniforms.breath.value).toBe(.2);expect(nervePaint!.dustMaterial.uniforms.breath.value).toBe(.2);
    breathRef.value=.8;step();expect(nervePaint!.material.uniforms.breath.value).toBe(.8);
    view.rerender(<Surface breathRef={breathRef} motionHeld/>);breathRef.value=.1;step();
    expect(nervePaint!.material.uniforms.breath.value).toBe(.8);expect(nervePaint!.dustMaterial.uniforms.breath.value).toBe(.8);
    view.rerender(<Surface breathRef={breathRef}/>);breathRef.value=NaN;step();
    expect(nervePaint!.material.uniforms.breath.value).toBe(.8);
    breathRef.value=9;step();expect(nervePaint!.material.uniforms.breath.value).toBe(1.35);
  });

  it('uses a still midpoint when reduced motion is requested',()=>{
    vi.stubGlobal('matchMedia',(query:string):MediaQueryList=>({matches:query.includes('reduced-motion'),media:query,onchange:null,
      addEventListener(){},removeEventListener(){},addListener(){},removeListener(){},dispatchEvent:()=>true}));
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'still.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);const breathRef={value:.9};render(<Surface breathRef={breathRef}/>);step();
    expect(nervePaint!.material.uniforms.breath.value).toBe(.5);expect(nervePaint!.dustMaterial.uniforms.breath.value).toBe(.5);
    breathRef.value=.1;step();expect(nervePaint!.material.uniforms.breath.value).toBe(.5);
  });

  it('matches the SVG birth front, settles under a hold, and hides for invalid DPR',()=>{
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'nerve.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);const view=render(<Surface/>);step();
    const svg=overlayRef.current!.querySelector('path')!;
    expect(nervePaint!.mesh.visible).toBe(true);expect(nervePaint!.points.visible).toBe(true);
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(1-Number(svg.getAttribute('stroke-dashoffset')),6);
    expect(nervePaint!.dustMaterial.uniforms.reach.value).toBe(nervePaint!.material.uniforms.reach.value);
    view.rerender(<Surface motionHeld/>);step();expect(nervePaint!.material.uniforms.reach.value).toBe(1);
    view.rerender(<Surface/>);step();expect(nervePaint!.material.uniforms.reach.value).toBe(1);
    step(0);expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
  });

  it('clears the old return at a committed hold even when no animation frame runs',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'return-nerve.py',code:'keep',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(true);expect(nervePaint!.points.visible).toBe(true);
    view.rerender(<Surface motionHeld/>);
    expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
    view.rerender(<Surface/>);now=3100;step();
    expect(nervePaint!.mesh.visible).toBe(false);expect(nervePaint!.points.visible).toBe(false);
  });

  it('returns only the already painted nerve without inventing an unborn rim',()=>{
    let now=2410;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'early-close.py',code:'partial',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);const view=render(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(true);expect(rimPaint!.paintedCount).toBe(0);
    const before=nervePaint!.material.uniforms.reach.value as number;
    now=2420;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.mesh.visible).toBe(true);expect(nervePaint!.points.visible).toBe(true);
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).not.toBe('');
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('partial');
  });

  it.each(['focus round-trip','hold pulse','Reopen round-trip'] as const)('latches committed %s cancellation even without an intervening renderer frame',interruption=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'committed-return.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    if(interruption==='focus round-trip') {
      act(()=>openWorkspacePanel('next-commit','Next work'));view.rerender(<Surface/>);
      act(()=>focusWorkspace(null));view.rerender(<Surface/>);
    } else if(interruption==='hold pulse'){view.rerender(<Surface motionHeld/>);view.rerender(<Surface/>);}
    else {
      act(()=>reopenMaterializedTab(artifact.id));view.rerender(<Surface/>);
      act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);
    }
    // Both changes above committed; no useFrame callback saw the middle state.
    now=3100;step();expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it.each(['new focus','permission','resize'] as const)('drops only the decorative return on %s and never resurrects its old envelope',async interruption=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'interrupt.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);
    const view=render(<Surface/>);step();now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    if(interruption==='new focus')act(()=>openWorkspacePanel('next-panel','Next work'));
    if(interruption==='resize')Object.defineProperty(view.container.querySelector('canvas')!,'getBoundingClientRect',{
      configurable:true,value:()=>new DOMRect(100,50,440,400),
    });
    now=3100;view.rerender(<Surface decision={interruption==='permission'}/>);
    await act(async()=>{});act(()=>window.dispatchEvent(new Event('resize')));step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    if(interruption==='permission')expect(view.container.querySelector('.approval-panel')).toBeTruthy();
    act(()=>focusWorkspace(null));now=3200;view.rerender(<Surface/>);await act(async()=>{});step();
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);expect(path()).toBe('');
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it.each([0,250,650])('reopens from the last painted return at %sms with the same identity', elapsed=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();
    const artifact=showContentSurface({filepath:'reversal.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);
    const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now+=elapsed;step();
    const nerveBefore=nervePaint!.material.uniforms.reach.value as number;
    const beforePositions=rimPaint!.positions.slice();
    const beforeAlpha=rimPaint!.returnAlpha.slice();
    expect(rimPaint!.uniforms.uReturning.value).toBe(1);
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    expect(getTabStoreSnapshot().focusId).toBe(artifact.id);
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(nerveBefore,6);
    expect(nervePaint!.dustMaterial.uniforms.reach.value).toBeCloseTo(nerveBefore,6);
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    expect(rimPaint!.uniforms.uReturning.value).toBe(1);
    expect(Array.from(rimPaint!.positions)).toEqual(Array.from(beforePositions));
    expect(Array.from(rimPaint!.returnAlpha)).toEqual(Array.from(beforeAlpha));
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('retargets the contact from its last return when the being moves before Reopen',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'moving-reopen.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3650;step();
    const endpoint=()=>{const d=path()!;const match=d.match(/,\s*(-?[\d.]+)\s+(-?[\d.]+)$/);if(!match)throw new Error(`Unexpected path: ${d}`);return {x:Number(match[1]),y:Number(match[2])};};
    const before=endpoint();
    setBodyGroupWorldMatrix(new Matrix4().makeTranslation(0,2,0));
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    const first=endpoint();expect(first.x).toBe(before.x);expect(first.y).toBe(before.y);
    now+=130;step();const middle=endpoint();
    now+=130;step();const end=endpoint();
    expect(end.y).not.toBe(before.y);
    expect(middle.y).toBeGreaterThanOrEqual(Math.min(before.y,end.y));
    expect(middle.y).toBeLessThanOrEqual(Math.max(before.y,end.y));
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('reverses toward the work and can close again from the exact intermediate paint',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'twice.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3650;step();
    const start=nervePaint!.material.uniforms.reach.value as number;
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    now+=100;step();
    const intermediate=nervePaint!.material.uniforms.reach.value as number;
    expect(intermediate).toBeGreaterThan(start);expect(intermediate).toBeLessThan(1);
    const positions=rimPaint!.positions.slice(),alpha=rimPaint!.returnAlpha.slice();
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);step();
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(intermediate,6);
    expect(Array.from(rimPaint!.positions)).toEqual(Array.from(positions));
    expect(Array.from(rimPaint!.returnAlpha)).toEqual(Array.from(alpha));
    now+=100;step();expect(nervePaint!.material.uniforms.reach.value).toBeLessThan(intermediate);
    expect(getTabStoreSnapshot().recoverableTabs?.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('preserves partially born rim paint through the return-to-birth handoff',()=>{
    let now=2530;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'partial-rim.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'unfurling',2400);const view=render(<Surface/>);step();
    expect(rimPaint!.paintedCount).toBeGreaterThan(0);expect(rimPaint!.paintedCount).toBeLessThan(2400);
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3650;step();
    setBodyGroupWorldMatrix(new Matrix4().makeTranslation(0,2,0));
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    const rendered=()=>{
      const rim=rimPaint!,u=rim.uniforms,positions=new Float32Array(rim.positions.length),alpha=new Float32Array(rim.offset.length);
      const smooth=(lo:number,hi:number,x:number)=>{const t=Math.min(1,Math.max(0,(x-lo)/(hi-lo)));return t*t*(3-2*t);};
      for(let i=0;i<alpha.length;i++){
        const sep=Math.abs(rim.data[i*2]-u.uOrigin.value),travel=Math.min(sep,1-sep)*2;
        const spread=1-Math.pow(1-u.uUnfurl.value,3),settle=smooth(0,.2,spread-travel*.82);
        const loft=u.uReturning.value>.5?0:(1-settle)*10;
        positions[i*3]=rim.positions[i*3]+rim.normals[i*2]*loft;
        positions[i*3+1]=rim.positions[i*3+1]+rim.normals[i*2+1]*loft;
        positions[i*3+2]=rim.positions[i*3+2];
        alpha[i]=u.uReturning.value>.5?rim.returnAlpha[i]:smooth(travel*.82,travel*.82+.18,spread)*(.38+.46*rim.data[i*2+1]+.32*(1-settle));
      }
      return {positions,alpha};
    };
    now+=181;step();const before=rendered();
    now+=1;step();const after=rendered();
    let largestDistance=0,largestAlpha=0;
    for(let i=0;i<before.alpha.length;i++){
      if(Math.max(before.alpha[i],after.alpha[i])>.002)largestDistance=Math.max(largestDistance,Math.hypot(before.positions[i*3]-after.positions[i*3],before.positions[i*3+1]-after.positions[i*3+1]));
      largestAlpha=Math.max(largestAlpha,Math.abs(before.alpha[i]-after.alpha[i]));
    }
    expect(largestDistance).toBeLessThan(1);expect(largestAlpha).toBeLessThan(.02);
    now+=78;step();expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
    const settled=rendered();now+=1;step();const live=rendered();
    let liveDistance=0,liveAlpha=0;
    for(let i=0;i<settled.alpha.length;i++){
      if(Math.max(settled.alpha[i],live.alpha[i])>.002)liveDistance=Math.max(liveDistance,Math.hypot(settled.positions[i*3]-live.positions[i*3],settled.positions[i*3+1]-live.positions[i*3+1]));
      liveAlpha=Math.max(liveAlpha,Math.abs(settled.alpha[i]-live.alpha[i]));
    }
    expect(liveDistance).toBeLessThan(1);expect(liveAlpha).toBeLessThan(.02);
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('reopens a partial nerve without manufacturing a rim that was never born',()=>{
    let now=2500;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'partial-nerve.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'reaching',2400);const view=render(<Surface/>);step();
    act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now+=300;step();
    const before=nervePaint!.material.uniforms.reach.value as number;
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    expect(nervePaint!.material.uniforms.reach.value).toBeCloseTo(before,6);
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
    now+=100;step();expect(nervePaint!.material.uniforms.reach.value).toBeGreaterThan(before);
    expect(rimPaint!.uniforms.uVisible.value).toBe(0);
  });

  it('does not replay a reversal after Stop detail appears between frames',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'stop-reopen.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3500;step();
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    const detail=document.createElement('div');detail.className='lm-stop__detail';
    view.container.querySelector('.lm-app')!.appendChild(detail);act(()=>window.dispatchEvent(new Event('resize')));
    detail.remove();act(()=>window.dispatchEvent(new Event('resize')));
    now+=20;step();
    expect(rimPaint!.uniforms.uReturning.value).toBe(0);
    expect(getTabStoreSnapshot().focusId).toBe(artifact.id);
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('drops the old reversal envelope when the canvas changes size',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'resize-reopen.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3500;step();
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    Object.defineProperty(view.container.querySelector('canvas')!,'getBoundingClientRect',{
      configurable:true,value:()=>new DOMRect(100,50,440,400),
    });
    act(()=>window.dispatchEvent(new Event('resize')));now+=10;step();
    expect(rimPaint!.uniforms.uReturning.value).toBe(0);
    expect(getTabStoreSnapshot().focusId).toBe(artifact.id);
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('latches a hold during Reopen even if no animation frame occurs during the hold',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'hold-no-frame.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3500;step();
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    view.rerender(<Surface motionHeld/>);view.rerender(<Surface/>);now+=20;step();
    expect(nervePaint!.material.uniforms.reach.value).toBe(1);
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);expect(rimPaint!.uniforms.uVisible.value).toBe(1);
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

  it('settles a reopen immediately on hold and does not replay the reversal after release',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'held-reopen.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3500;step();
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    now+=50;view.rerender(<Surface motionHeld/>);step();
    expect(nervePaint!.material.uniforms.reach.value).toBe(1);expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
    view.rerender(<Surface/>);now+=20;step();
    expect(nervePaint!.material.uniforms.reach.value).toBe(1);expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
  });

  it('completes a reopened reverse and keeps its rim settled without replay',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'settle.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',now);const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3500;step();
    act(()=>expect(reopenMaterializedTab(artifact.id)).toBe(true));view.rerender(<Surface/>);step();
    now+=260;step();
    expect(nervePaint!.material.uniforms.reach.value).toBe(1);
    expect(rimPaint!.uniforms.uVisible.value).toBe(1);expect(rimPaint!.uniforms.uReturning.value).toBe(0);
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
    now+=100;step();expect(rimPaint!.uniforms.uVisible.value).toBe(1);expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
  });

  it('Reopen reverses the old return and restores the same retained identity',()=>{
    let now=1000;vi.spyOn(performance,'now').mockImplementation(()=>now);
    __resetTabStoreForTests();const artifact=showContentSurface({filepath:'reopen.py',code:'keep this',language:'python'},{seatIndex:2});
    setMaterializedTabLifecycle(artifact.id,'live',1000);
    const view=render(<Surface/>);step();
    now=3000;act(()=>closeWorkspace(artifact.id));view.rerender(<Surface/>);now=3650;step();
    expect(rimPaint!.uniforms.uReturning.value).toBe(1);
    const lastPositions=rimPaint!.positions.slice(),lastAlpha=rimPaint!.returnAlpha.slice();
    now=3700;act(()=>{expect(reopenMaterializedTab(artifact.id)).toBe(true);});view.rerender(<Surface/>);step();
    expect(getTabStoreSnapshot().focusId).toBe(artifact.id);expect(rimPaint!.uniforms.uReturning.value).toBe(1);
    expect(Array.from(rimPaint!.positions)).toEqual(Array.from(lastPositions));
    expect(Array.from(rimPaint!.returnAlpha)).toEqual(Array.from(lastAlpha));
    now=4000;act(()=>setMaterializedTabLifecycle(artifact.id,'unfurling',3900));view.rerender(<Surface/>);step();
    expect(rimPaint!.uniforms.uUnfurl.value).toBe(1);
    expect(getTabStoreSnapshot().tabs.find(tab=>tab.id===artifact.id)?.content?.code).toBe('keep this');
  });

});
