import { cleanup, render } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CameraDrift, OrganismFraming } from './sceneCamera';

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
