import { render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SupervisedMark } from './sceneMarks';

const mocks = vi.hoisted(() => {
  const halo = { dispose: vi.fn() };
  return {
    halo,
    createHalo: vi.fn(() => halo),
    updateHalo: vi.fn(),
    useFrame: vi.fn<(callback: (state: { clock: { elapsedTime: number } }, delta: number) => void) => void>(),
  };
});

vi.mock('@/lib/supervisedHalo', () => ({
  createSupervisedHaloMaterial: mocks.createHalo,
  updateSupervisedHaloFrame: mocks.updateHalo,
}));

vi.mock('@react-three/fiber', () => ({ useFrame: mocks.useFrame }));

vi.mock('@/lib/phaseWeather', () => ({
  WONDER_CHORD: [],
  installWeather: vi.fn(),
  subscribeWeather: vi.fn(() => vi.fn()),
  wonderChordEnvelope: vi.fn(),
}));

vi.mock('@/lib/spineFusionBus', () => ({ getCortexAnchor: vi.fn() }));
vi.mock('@/lib/conversationPhaseBus', () => ({ getConversationPhase: vi.fn() }));
vi.mock('@/lib/organismPhaseBus', () => ({ getOrganismPhase: vi.fn() }));

describe('SupervisedMark', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('updates the halo with the frame time and reduced-motion setting', () => {
    const view = render(<SupervisedMark reducedMotion />);
    const frame = mocks.useFrame.mock.calls[0][0];

    frame({ clock: { elapsedTime: 2.5 } }, 0.016);

    expect(mocks.updateHalo).toHaveBeenCalledWith(mocks.halo, 2.5, true);
    view.unmount();
  });

  it('disposes its halo material when unmounted', () => {
    const view = render(<SupervisedMark reducedMotion={false} />);

    expect(mocks.halo.dispose).not.toHaveBeenCalled();
    view.unmount();
    expect(mocks.halo.dispose).toHaveBeenCalledOnce();
  });
});
