import { afterEach, describe, expect, it, vi } from 'vitest';
import * as THREE from 'three';
import { preloadBrainScene, useBrainScene } from './brainScene';

const h = vi.hoisted(() => ({
  load: vi.fn(),
  register: vi.fn(),
}));

vi.mock('three-stdlib', () => ({
  GLTFLoader: class {
    load = h.load;
    register = h.register;
  },
}));

type LoadArgs = [
  string,
  (gltf: { scene: THREE.Group }) => void,
  unknown,
  (err: unknown) => void,
];

function catchThrown(fn: () => unknown): unknown {
  try {
    fn();
  } catch (e) {
    return e;
  }
  return undefined;
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('brainScene', () => {
  it('shares one load, suspends until it resolves, then returns the cached scene', async () => {
    preloadBrainScene();
    expect(h.load).toHaveBeenCalledTimes(1);

    const firstThrown = catchThrown(() => useBrainScene());
    const secondThrown = catchThrown(() => useBrainScene());
    preloadBrainScene();

    expect(firstThrown).toBeInstanceOf(Promise);
    expect(secondThrown).toBe(firstThrown);
    expect(h.load).toHaveBeenCalledTimes(1);

    const [url, onLoad, onProgress, onError] = h.load.mock.calls[0] as LoadArgs;
    expect(typeof url).toBe('string');
    expect(onProgress).toBeUndefined();
    expect(typeof onError).toBe('function');

    const factory = h.register.mock.calls[0][0] as () => {
      beforeRoot: () => Promise<void>;
    };
    await expect(factory().beforeRoot()).resolves.toBeUndefined();

    const scene = new THREE.Group();
    onLoad({ scene });
    await firstThrown;

    expect(useBrainScene()).toBe(scene);
    expect(useBrainScene()).toBe(scene);

    preloadBrainScene();
    expect(h.load).toHaveBeenCalledTimes(1);
  });

  // 2026-12-28: the model failed to arrive once, and the being never came. The
  // promise was broken, so React asked again without a pause: 99% busy, for ever.
  it('asks again when the model did not arrive, and lets nobody spin meanwhile', async () => {
    vi.useFakeTimers();
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.resetModules();
    h.load.mockClear();
    const fresh = await import('./brainScene');
    const waiting = catchThrown(() => fresh.useBrainScene()) as Promise<void>;
    const told = vi.fn();
    waiting.then(told, told);
    const fail = () => (h.load.mock.lastCall as unknown as LoadArgs)[3](new Error('not found'));

    for (const [asked, pause] of [[1, 1000], [2, 2000], [3, 4000]]) {
      expect(h.load).toHaveBeenCalledTimes(asked);
      fail();
      await vi.advanceTimersByTimeAsync(pause - 1);
      expect(h.load).toHaveBeenCalledTimes(asked);
      await vi.advanceTimersByTimeAsync(1);
    }
    expect(told).not.toHaveBeenCalled();
    expect(catchThrown(() => fresh.useBrainScene())).toBe(waiting);

    for (let i = 0; i < 10; i += 1) {
      fail();
      await vi.advanceTimersByTimeAsync(30_000);
    }
    expect(h.load).toHaveBeenCalledTimes(14);

    const scene = new THREE.Group();
    (h.load.mock.lastCall as unknown as LoadArgs)[1]({ scene });
    await vi.advanceTimersByTimeAsync(0);
    expect(told).toHaveBeenCalledOnce();
    expect(fresh.useBrainScene()).toBe(scene);
  });
});
