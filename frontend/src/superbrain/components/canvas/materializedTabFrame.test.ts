import { afterEach, describe, expect, it, vi } from 'vitest';
import type { RootState } from '@react-three/fiber';
import { MATERIALIZATION_REACH_MS, MATERIALIZATION_UNFURL_MS } from '@/lib/materializationTiming';
import {
  finishMaterializedTabRetraction,
  setMaterializedTabLifecycle,
} from '@/lib/tabStore';
import {
  CASCADE_STAGGER_MS,
  passSurfaceRaycast,
  skipDelegatedSurfaceRaycast,
} from './materializedTabConstants';
import {
  runMaterializedTabFrame,
  type RunMaterializedTabFrameInputs,
} from './materializedTabFrame';

vi.mock('@/lib/tabStore', () => ({
  finishMaterializedTabRetraction: vi.fn(),
  setMaterializedTabLifecycle: vi.fn(),
}));

vi.mock('./materializedTabOrientation', () => ({
  orientMaterializedTab: vi.fn(() => 1),
}));

const state = { clock: { elapsedTime: 0 } } as RootState;

function makeInputs(
  lifecycle: string,
  overrides: Record<string, unknown> = {},
): RunMaterializedTabFrameInputs {
  return {
    tab: {
      id: 'tab-1',
      kind: 'input',
      lifecycle,
      phaseStartedAt: 0,
      retractionToken: 'rev-1',
    },
    metabolism: { phase: 'idle', surfaceExcitation: 0, rootExcitation: 0 },
    outcome: { kind: 'none', surfaceGlow: 0, rootGlow: 0 },
    organMaterial: { role: 'normal' },
    conductor: { actuator: { role: 'resting', tension: 0 }, roots: [] },
    surfaceRef: { current: null },
    edgeDustRef: { current: null },
    tubeRef: { current: null },
    conductorRefs: { current: [] },
    conductorCoreRefs: { current: [] },
    rootNodeRef: { current: null },
    gripNodeRefs: { current: [] },
    slabRef: { current: null },
    bodyRef: { current: null },
    frameRef: { current: null },
    socketRef: { current: null },
    labelRef: { current: null },
    beadRefs: { current: [] },
    conductorBeadRefs: { current: [] },
    conductorPunctaRefs: { current: [] },
    conductorCurves: [],
    isFocused: true,
    reducedMotion: false,
    waitingIndex: 0,
    ...overrides,
  } as unknown as RunMaterializedTabFrameInputs;
}

describe('runMaterializedTabFrame', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
  });

  it('finishes a retraction immediately when reduced motion is enabled', () => {
    vi.spyOn(performance, 'now').mockReturnValue(100);
    const inputs = makeInputs('retracting', { reducedMotion: true });

    runMaterializedTabFrame(state, inputs);

    expect(finishMaterializedTabRetraction).toHaveBeenCalledOnce();
    expect(finishMaterializedTabRetraction).toHaveBeenCalledWith('tab-1', 'rev-1');
    expect(setMaterializedTabLifecycle).not.toHaveBeenCalled();
  });

  it('stagger-delays a waiting tab before advancing its reach', () => {
    const now = vi.spyOn(performance, 'now');
    const inputs = makeInputs('reaching', { isFocused: false, waitingIndex: 1 });
    const handoff = MATERIALIZATION_REACH_MS + 2 * CASCADE_STAGGER_MS;

    now.mockReturnValue(handoff - 1);
    runMaterializedTabFrame(state, inputs);
    expect(setMaterializedTabLifecycle).not.toHaveBeenCalled();

    now.mockReturnValue(handoff);
    runMaterializedTabFrame(state, inputs);
    expect(setMaterializedTabLifecycle).toHaveBeenCalledExactlyOnceWith(
      'tab-1',
      'unfurling',
      handoff,
    );
  });

  it('advances an unfurling tab to live when its duration completes', () => {
    vi.spyOn(performance, 'now').mockReturnValue(MATERIALIZATION_UNFURL_MS);

    runMaterializedTabFrame(state, makeInputs('unfurling'));

    expect(setMaterializedTabLifecycle).toHaveBeenCalledExactlyOnceWith(
      'tab-1',
      'live',
      MATERIALIZATION_UNFURL_MS,
    );
  });

  it('hides the delegated surface and restores it when the work plane closes', () => {
    vi.spyOn(performance, 'now').mockReturnValue(0);
    const surface = { visible: true, raycast: passSurfaceRaycast };
    const inputs = makeInputs('live', {
      domWorkPlane: true,
      surfaceRef: { current: surface },
    });

    runMaterializedTabFrame(state, inputs);
    expect(surface.visible).toBe(false);
    expect(surface.raycast).toBe(skipDelegatedSurfaceRaycast);

    inputs.domWorkPlane = false;
    runMaterializedTabFrame(state, inputs);
    expect(surface.visible).toBe(true);
    expect(surface.raycast).toBe(passSurfaceRaycast);
  });
});
