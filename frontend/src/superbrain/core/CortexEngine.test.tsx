import { act, Suspense, type ReactNode } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import CortexEngine from './CortexEngine';

const state = vi.hoisted(() => ({
  reducedMotion: false,
  panels: [] as Array<{ id: string; open: boolean }>,
  focusId: '',
  orchestrationFocus: '',
  speechFont: null as Promise<void> | null,
  cognitionCleanup: vi.fn(),
  lifecycleCleanup: vi.fn(),
  metabolismCleanup: vi.fn(),
}));

vi.mock('@/lib/cognitionBus', () => ({
  subscribeCognition: vi.fn(() => state.cognitionCleanup),
}));
vi.mock('@/lib/brainScene', () => ({ preloadBrainScene: vi.fn() }));
vi.mock('@react-three/fiber', () => ({ useFrame: vi.fn() }));
vi.mock('@react-three/drei', () => ({
  PerspectiveCamera: () => null,
  OrbitControls: (props: { enabled: boolean; autoRotate: boolean }) => (
    <div
      data-testid="controls"
      data-enabled={String(props.enabled)}
      data-rotate={String(props.autoRotate)}
    />
  ),
}));
vi.mock('./AccretionCore', () => ({ default: () => null }));
vi.mock('../components/canvas/CognitiveGrasp', () => ({ default: () => null }));
vi.mock('../components/canvas/PostFX', () => ({ default: () => null }));
vi.mock('../components/canvas/NervousSystem', () => ({ default: () => null }));
vi.mock('../components/canvas/CosmicBackground', () => ({ default: () => null }));
vi.mock('../components/canvas/AmbientFloat', () => ({
  default: (props: { paused: boolean; children: ReactNode }) => (
    <div data-testid="float" data-paused={String(props.paused)}>
      {props.children}
    </div>
  ),
}));
vi.mock('../components/canvas/CommandNerve3D', () => ({ default: () => null }));
vi.mock('../components/canvas/BodyIntakeAnchors', () => ({ default: () => null }));
vi.mock('../components/canvas/PresenceViewport', () => ({ default: () => null }));
vi.mock('../components/canvas/KnowledgeHorizon', () => ({ default: () => null }));
vi.mock('../components/canvas/MemoryGalaxy', () => ({ default: () => null }));
vi.mock('../components/canvas/BodySpeech', () => ({
  default: () => {
    if (state.speechFont) throw state.speechFont;
    return <i data-testid="speech" />;
  },
}));
vi.mock('../components/canvas/SubsystemErrorBoundary', () => ({
  SubsystemErrorBoundary: ({ children }: { children: ReactNode }) => children,
}));
vi.mock('@/lib/seededRandom', () => ({ createSeededRandom: () => () => 0.5 }));
vi.mock('@/lib/lifecycleStateMachine', () => ({
  subscribeLifecycle: vi.fn(() => state.lifecycleCleanup),
  LifecycleState: { BOOTING: 'booting' },
  ArrivalMode: { COALESCENCE: 'coalescence' },
}));
vi.mock('@/lib/openingMotion', () => ({
  coalescenceEnvelope: vi.fn(),
  ignitionPulse: vi.fn(),
  awakenNotice: vi.fn(),
}));
vi.mock('@/lib/reducedMotion', () => ({
  useReducedMotion: () => state.reducedMotion,
}));
vi.mock('@/lib/turnMetabolism', () => ({
  getTurnMetabolismSnapshot: () => ({ tint: '#ffffff' }),
  subscribeTurnMetabolism: vi.fn(() => state.metabolismCleanup),
}));
vi.mock('@/lib/bodyPosture', () => ({
  bodyHoldForProjection: vi.fn(),
  bodyMotionProfileForPosture: vi.fn(),
  deriveBodyPosture: vi.fn(),
  lifecyclePhaseForPhysicalProjection: vi.fn(),
  postureColor01: vi.fn(),
  POSTURE_DIAL: {},
}));
vi.mock('@/lib/organismPhaseBus', () => ({ getOrganismPhase: vi.fn() }));
vi.mock('@/lib/conversationPhaseBus', () => ({ getEffectiveOrganismPhase: vi.fn() }));
vi.mock('./Performance/FeatureGate', () => ({ FeatureGate: { isSleeping: false } }));
vi.mock('@/lib/tabStore', () => ({
  useTabStore: () => ({ panels: state.panels, focusId: state.focusId }),
}));
vi.mock('@/lib/livingOrchestrator', () => ({
  deriveLivingOrchestration: () => ({ focusId: state.orchestrationFocus }),
}));
vi.mock('../components/canvas/SuperbrainScene', () => ({
  SCENE_UNIFORMS: {},
  BrainModel: (props: { activity: number; tier: string; surface: string }) => (
    <div
      data-testid="brain"
      data-activity={props.activity}
      data-tier={props.tier}
      data-surface={props.surface}
    />
  ),
  PointerBrainClone: () => null,
  CameraDrift: () => null,
  OrganismFraming: () => null,
  WAVE_REGION_ANCHORS: [],
  waveOriginForLabel: vi.fn(),
  waveLabelForTool: vi.fn(),
  randomWaveOrigin: vi.fn(),
  BEING_MODE: 'points',
  VOYAGE_SPEED: 1,
  SHOW_MEMORY_GALAXY: false,
  HOLD_TINT: null,
  MODE_EMISSIVE: {},
  POSTURE_SCRATCH: null,
}));

afterEach(() => {
  cleanup();
  state.reducedMotion = false;
  state.panels = [];
  state.focusId = '';
  state.orchestrationFocus = '';
  state.speechFont = null;
  vi.clearAllMocks();
});

describe('CortexEngine', () => {
  it('passes defaults and mode-specific activity to the brain', () => {
    const { rerender } = render(<CortexEngine mode="observe" activity={0.3} />);

    expect(screen.getByTestId('brain').dataset).toMatchObject({
      activity: '0.3',
      tier: 'high',
      surface: 'web',
    });

    rerender(<CortexEngine mode="synthesize" activity={0.3} />);
    expect(screen.getByTestId('brain').dataset.activity).toBe('1');

    rerender(<CortexEngine mode="orchestrate" activity={0.3} />);
    expect(screen.getByTestId('brain').dataset.activity).toBe('0.78');
  });

  it('pauses motion for attention and reduced motion', () => {
    const { rerender } = render(<CortexEngine mode="observe" activity={0} />);
    expect(screen.getByTestId('controls').dataset.rotate).toBe('true');
    expect(screen.getByTestId('float').dataset.paused).toBe('false');

    rerender(<CortexEngine mode="observe" activity={0} inputAttentionActive />);
    expect(screen.getByTestId('controls').dataset.enabled).toBe('false');
    expect(screen.getByTestId('controls').dataset.rotate).toBe('false');
    expect(screen.getByTestId('float').dataset.paused).toBe('true');

    state.panels = [{ id: 'reader', open: true }];
    state.focusId = 'reader';
    rerender(<CortexEngine mode="observe" activity={0} />);
    expect(screen.getByTestId('controls').dataset.enabled).toBe('true');
    expect(screen.getByTestId('controls').dataset.rotate).toBe('false');

    state.panels = [];
    state.reducedMotion = true;
    rerender(<CortexEngine mode="observe" activity={0} />);
    expect(screen.getByTestId('controls').dataset.rotate).toBe('false');
    expect(screen.getByTestId('float').dataset.paused).toBe('true');
  });

  it('shows the being before the font of its speech has arrived', async () => {
    let arrive!: () => void;
    state.speechFont = new Promise<void>((resolve) => {
      arrive = () => {
        state.speechFont = null;
        resolve();
      };
    });
    render(
      <Suspense fallback={<p>nothing yet</p>}>
        <CortexEngine mode="observe" activity={0} />
      </Suspense>,
    );
    const brain = screen.getByTestId('brain');
    expect(screen.queryByTestId('speech')).toBeNull();

    await act(async () => arrive());
    expect(screen.getByTestId('speech')).toBeInTheDocument();
    expect(screen.getByTestId('brain')).toBe(brain);
  });

  it('unsubscribes from its event sources on unmount', () => {
    const { unmount } = render(<CortexEngine mode="observe" activity={0} />);
    unmount();

    expect(state.cognitionCleanup).toHaveBeenCalledOnce();
    expect(state.lifecycleCleanup).toHaveBeenCalledOnce();
    expect(state.metabolismCleanup).toHaveBeenCalledOnce();
  });
});
