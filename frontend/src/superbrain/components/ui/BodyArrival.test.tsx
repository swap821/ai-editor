import { act, cleanup, render } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import BodyArrival, { ARRIVAL_WAIT_CAP_MS } from './BodyArrival';
import {
  ArrivalMode,
  LifecycleState,
  __resetLifecycleForTests,
  getLifecycleSnapshot,
} from '@/lib/lifecycleStateMachine';
import { __resetSpineFusionForTests, setCortexShape } from '@/lib/spineFusionBus';

let frames: FrameRequestCallback[] = [];
function runFrame() {
  const pending = frames;
  frames = [];
  act(() => pending.forEach((callback) => callback(performance.now())));
}
function publishBody() {
  const box = new THREE.Box3(new THREE.Vector3(-1, -1, -1), new THREE.Vector3(1, 1, 1));
  setCortexShape(new THREE.Object3D(), box, box);
}

describe('BodyArrival (Phase R: the body arrives, no overlay)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    frames = [];
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => frames.push(callback));
    vi.stubGlobal('cancelAnimationFrame', () => {});
    __resetLifecycleForTests();
    __resetSpineFusionForTests();
    window.localStorage.removeItem('gag-has-arrived-v1');
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('renders nothing and reports booted at once: controls never wait on the arrival', () => {
    const complete = vi.fn();
    const view = render(<BodyArrival onComplete={complete} />);
    expect(view.container).toBeEmptyDOMElement();
    expect(complete).toHaveBeenCalledOnce();
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.BOOTING);
  });

  it('begins when the point field has published its shape: coalescence on the first visit', () => {
    render(<BodyArrival onComplete={() => {}} />);
    runFrame();
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.BOOTING);
    publishBody();
    runFrame();
    expect(getLifecycleSnapshot()).toMatchObject({ state: LifecycleState.ARRIVING, arrivalMode: ArrivalMode.COALESCENCE });
  });

  it('awakens on a return visit', () => {
    window.localStorage.setItem('gag-has-arrived-v1', '1');
    publishBody();
    render(<BodyArrival onComplete={() => {}} />);
    runFrame();
    expect(getLifecycleSnapshot().arrivalMode).toBe(ArrivalMode.AWAKENING);
  });

  it('begins anyway at the cap when the field never publishes', () => {
    render(<BodyArrival onComplete={() => {}} />);
    act(() => vi.advanceTimersByTime(ARRIVAL_WAIT_CAP_MS));
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.ARRIVING);
  });

  it('a key or pointer press settles the arrival to rest', () => {
    publishBody();
    render(<BodyArrival onComplete={() => {}} />);
    runFrame();
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.ARRIVING);
    act(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' })));
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.REST);
  });

  it('a press made before the body exists skips the arrival when it begins', () => {
    render(<BodyArrival onComplete={() => {}} />);
    act(() => window.dispatchEvent(new Event('pointerdown')));
    publishBody();
    runFrame();
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.REST);
  });

  it('plays once per page: a remount after the arrival does nothing', () => {
    publishBody();
    const first = render(<BodyArrival onComplete={() => {}} />);
    runFrame();
    act(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' })));
    first.unmount();
    const complete = vi.fn();
    render(<BodyArrival onComplete={complete} />);
    runFrame();
    act(() => vi.advanceTimersByTime(ARRIVAL_WAIT_CAP_MS));
    expect(complete).toHaveBeenCalledOnce();
    expect(getLifecycleSnapshot().state).toBe(LifecycleState.REST);
  });
});
