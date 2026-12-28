import { cleanup, render } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CameraDrift, OrganismFraming } from './sceneCamera';
import type { WorkPane } from '@/lib/organismCameraFrame';

type FrameCallback = (state: unknown, delta: number) => void;

const mocks = vi.hoisted(() => ({
  frame: undefined as FrameCallback | undefined,
  three: {} as Record<string, unknown>,
  reducedMotion: false,
  tabs: [] as { kind: string; lifecycle: string }[],
  derive: vi.fn(),
}));

vi.mock('@react-three/fiber', () => ({
  useFrame: (callback: FrameCallback) => {
    mocks.frame = callback;
  },
  useThree: (selector: (state: Record<string, unknown>) => unknown) => selector(mocks.three),
}));
vi.mock('./BrainModel', () => ({ brainDriftX: () => 2 }));
vi.mock('@/lib/reducedMotion', () => ({ useReducedMotion: () => mocks.reducedMotion }));
vi.mock('@/lib/tabStore', () => ({ useTabStore: () => ({ tabs: mocks.tabs }) }));
vi.mock('@/lib/presenceProjection', () => ({ getPresenceDestination: () => undefined }));
vi.mock('@/lib/organismCameraFrame', () => ({ deriveOrganismCameraFrame: mocks.derive }));

function runFrame(state: unknown, delta: number) {
  if (!mocks.frame) throw new Error('no frame callback registered');
  mocks.frame(state, delta);
}

beforeEach(() => {
  mocks.frame = undefined;
  mocks.reducedMotion = false;
  mocks.tabs = [];
  mocks.derive.mockReset();
  mocks.derive.mockReturnValue({ fov: 40, targetY: -1 });
});

afterEach(cleanup);

describe('CameraDrift', () => {
  function drift(time: number, activity: number, pushValue: number, blend: number) {
    const camera = new THREE.PerspectiveCamera();
    const lookAt = vi.spyOn(camera, 'lookAt');
    const rotateX = vi.spyOn(camera, 'rotateX');
    render(
      <CameraDrift
        activity={activity}
        burst={{ current: { intensity: 0 } } as Parameters<typeof CameraDrift>[0]['burst']}
        push={{ current: { value: pushValue } } as Parameters<typeof CameraDrift>[0]['push']}
        idleRef={{ current: { yaw: 0, blend } } as Parameters<typeof CameraDrift>[0]['idleRef']}
      />,
    );
    // A very large delta makes the damping land on its target.
    runFrame({ clock: { elapsedTime: time }, pointer: { x: 0, y: 0 }, camera }, 100);
    return { camera, lookAt, rotateX };
  }

  it('moves to the resting frame and leads the brain drift without idle pitch', () => {
    const { camera, lookAt, rotateX } = drift(0, 0, 0, 0);
    expect(camera.position.x).toBeCloseTo(0);
    expect(camera.position.y).toBeCloseTo(-0.435);
    expect(camera.position.z).toBeCloseTo(9.6);
    expect(lookAt).toHaveBeenCalledWith(0.7, -1.6, -1.2);
    expect(rotateX).not.toHaveBeenCalled();
  });

  it('dollies in for activity and a directive push', () => {
    const { camera } = drift(0, 1, 1, 0);
    expect(camera.position.z).toBeCloseTo(9.6 - 0.14 - 0.45);
  });

  it('adds a pitch sway scaled by the idle blend', () => {
    // time * 0.25 = PI / 2, the peak of the sway.
    const { rotateX } = drift(Math.PI * 2, 0, 0, 0.5);
    expect(rotateX).toHaveBeenCalledTimes(1);
    expect(rotateX.mock.calls[0][0]).toBeCloseTo(THREE.MathUtils.degToRad(1));
  });
});

describe('OrganismFraming', () => {
  function mount(motionHeld: boolean) {
    const camera = new THREE.PerspectiveCamera(26);
    const lookAt = vi.spyOn(camera, 'lookAt');
    mocks.three = { camera, size: { width: 800, height: 400 } };
    const controls = { target: new THREE.Vector3(0, -0.5, 0) };
    const view = render(<OrganismFraming controlsRef={{ current: controls }} motionHeld={motionHeld} />);
    return { camera, lookAt, controls, view };
  }

  it('snaps to the derived frame on a zero-delta paint when motion is held', () => {
    mocks.tabs = [
      { kind: 'input', lifecycle: 'open' },
      { kind: 'work', lifecycle: 'retracting' },
      { kind: 'work', lifecycle: 'open' },
    ];
    const { camera, lookAt, controls } = mount(true);
    runFrame({}, 0);
    expect(mocks.derive).toHaveBeenCalledWith(expect.objectContaining({ aspect: 2, activeSurfaceCount: 1 }));
    expect(camera.fov).toBe(40);
    expect(controls.target.y).toBe(-1);
    expect(lookAt).toHaveBeenCalledWith(controls.target);
  });

  it('eases toward the frame when motion is allowed', () => {
    const { camera, lookAt, controls } = mount(false);
    runFrame({}, 0.1);
    expect(camera.fov).toBeGreaterThan(26);
    expect(camera.fov).toBeLessThan(40);
    expect(controls.target.y).toBeLessThan(-0.5);
    expect(controls.target.y).toBeGreaterThan(-1);
    expect(lookAt).not.toHaveBeenCalled();
  });

  it('publishes the live frame for proof and removes it on unmount', () => {
    mocks.reducedMotion = true;
    const { view } = mount(false);
    const host = window as typeof window & { __getOrganismCameraFrame?: () => unknown };
    runFrame({}, 0);
    expect(host.__getOrganismCameraFrame?.()).toEqual({ fov: 40, targetY: -1, aspect: 2 });
    view.unmount();
    expect(host.__getOrganismCameraFrame).toBeUndefined();
  });
});

describe('the front of the being, for work beside your words', () => {
  const degrees = THREE.MathUtils.radToDeg, radians = THREE.MathUtils.degToRad;
  function opened(from: number, { motionHeld = false, pane = 'beside' as WorkPane } = {}) {
    const camera = new THREE.PerspectiveCamera(26);
    const stand = (angle: number) => { camera.position.set(Math.sin(angle) * 14, 1.5, Math.cos(angle) * 14); };
    stand(radians(from));
    mocks.three = { camera, size: { width: 800, height: 400 } };
    mocks.derive.mockReturnValue({ fov: 26, targetY: -0.5 });
    const workPaneRef = { current: false as WorkPane };
    render(<OrganismFraming controlsRef={{ current: { target: new THREE.Vector3(0, -0.5, 0) } }} workPaneRef={workPaneRef} motionHeld={motionHeld} />);
    const angle = () => degrees(Math.atan2(camera.position.x, camera.position.z));
    const watch = (seconds: number) => {
      const seen = [angle()];
      for (let left = seconds; left > 1e-6; left -= 0.05) { runFrame({}, 0.05); seen.push(angle()); }
      return seen;
    };
    watch(0.1);
    expect(angle()).toBeCloseTo(from, 5);
    workPaneRef.current = pane;
    return { camera, angle, watch, stand, workPaneRef };
  }

  it.each([140, -100, 25])('turns to you once, the short way round and without a jump, from %s degrees', (from) => {
    const { camera, angle, watch } = opened(from);
    const seen = watch(1.7);
    expect(angle()).toBeCloseTo(0, 5);
    const steps = seen.slice(1).map((now, i) => (seen[i]! - now) * Math.sign(from));
    expect(Math.min(...steps)).toBeGreaterThanOrEqual(-1e-6); // never back, never the long way
    expect(steps[0]).toBeLessThan(Math.max(...steps) / 4); // it begins softly
    expect(Math.hypot(camera.position.x, camera.position.z)).toBeCloseTo(14, 5);
    expect(camera.position.y).toBe(1.5);
    // And there it stays.
    expect(new Set(watch(2).map((one) => one.toFixed(4)))).toEqual(new Set([angle().toFixed(4)]));
  });

  it('leaves it to your hand when you turn it yourself, on the way and afterwards', () => {
    const { angle, watch, stand } = opened(140);
    watch(0.4);
    stand(radians(60));
    watch(2);
    expect(angle()).toBeCloseTo(60, 5);
  });

  it('is there at once when motion is paused', () => {
    const { angle, watch } = opened(140, { motionHeld: true });
    watch(0.05);
    expect(angle()).toBeCloseTo(0, 5);
  });

  it('turns only for work beside your words, and again the next time you open some', () => {
    const elsewhere = opened(140, { pane: true });
    elsewhere.watch(2);
    expect(elsewhere.angle()).toBeCloseTo(140, 5);
    cleanup();
    const { angle, watch, stand, workPaneRef } = opened(80);
    watch(1.7);
    workPaneRef.current = true;
    watch(0.1);
    stand(radians(-70));
    watch(0.1);
    expect(angle()).toBeCloseTo(-70, 5);
    workPaneRef.current = 'beside';
    watch(1.7);
    expect(angle()).toBeCloseTo(0, 5);
  });
});
