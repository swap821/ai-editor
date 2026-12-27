import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import SuperbrainApp from './SuperbrainApp';
import { setRendererFallbackPresentation } from '../livingMirror/rendererFallbackPresentation';

const rendererFailureState = vi.hoisted(() => ({ value: false }));
const contextTrackerState = vi.hoisted(() => ({ lost: vi.fn(), restored: vi.fn() }));
const originalVisualViewport = Object.getOwnPropertyDescriptor(window, 'visualViewport');
const originalInnerHeight = Object.getOwnPropertyDescriptor(window, 'innerHeight');

function restoreWindowDescriptor(name, descriptor) {
  if (descriptor) Object.defineProperty(window, name, descriptor);
  else delete window[name];
}

function installVisualViewport({ height, offsetTop = 0, scale = 1 }) {
  const viewport = new EventTarget();
  Object.assign(viewport, { height, offsetTop, scale });
  Object.defineProperty(window, 'visualViewport', { configurable: true, value: viewport });
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: 800 });
  return viewport;
}

// The graphics-fault harness does not load the GLB or mount the real scene.
vi.mock('@/components/canvas/SuperbrainScene', () => ({ SCENE_UNIFORMS: { uBreath: { value: 0.5 } } }));
vi.mock('@/components/ui/BodyArrival', () => ({
  default: () => null,
}));

vi.mock('@/components/canvas/WorkspaceCanvas', () => ({
  default: ({ children, inputAttentionActive = false }) => {
    if (rendererFailureState.value) throw new Error('renderer subtree failed');
    return <div className="scene-layer" data-input-attention={String(inputAttentionActive)}><canvas aria-hidden="true" />{children}</div>;
  },
}));

vi.mock('../workbench/GagosChrome', () => ({
  default: ({ beingFocused = false, onBeingFocusChange = () => {}, onInputAttentionChange = () => {} }) => (
    <div data-testid="gagos-chrome">
      <input aria-label="Fixture input" onFocus={() => onInputAttentionChange(true)} onBlur={() => onInputAttentionChange(false)} />
      <button
        type="button"
        aria-pressed={beingFocused}
        aria-label={beingFocused ? 'Return to full workspace controls' : 'Focus on the being'}
        onClick={() => onBeingFocusChange(!beingFocused)}
      >
        {beingFocused ? 'Full view' : 'Focus'}
      </button>
    </div>
  ),
}));

vi.mock('../workbench/SuperbrainReactiveEffects', () => ({
  default: ({ inputAttentionActive = false }) => <span data-testid="attention-projection" data-active={String(inputAttentionActive)} />,
}));

// WorkspaceCanvas above is a DOM fault harness, not an R3F root. Keep the
// real overlay; its actual projection/lifecycle is covered by the connection
// integration tests with a frame driver and real camera/seat transforms.
vi.mock('../livingMirror/being/WorkspaceConnectionProjection', () => ({ WorkspaceConnectionProjection: () => null }));
vi.mock('../livingMirror/being/WorkspaceThumbnailTargets', () => ({ WorkspaceThumbnailTargets: () => null }));

vi.mock('../livingMirror/LivingWorkspaceShell', () => ({
  LivingWorkspaceShell: () => null,
}));

vi.mock('../livingMirror/experienceMode', () => ({
  readExperienceMode: () => 'beginner',
  writeExperienceMode: vi.fn(),
}));

vi.mock('../livingMirror/being/useBeingPresentation', () => ({
  useBeingPresentation: () => ({
    phase: 'resting',
    taskState: 'idle',
    coherence: 'fresh',
    motion: 'calm',
    attention: 'none',
    signals: [],
    workers: [],
  }),
}));

vi.mock('../livingMirror/being/presentationFromStores', () => ({
  beingStatusText: () => 'GAGOS is ready.',
}));

vi.mock('../livingMirror/observability/contextRecovery', () => ({
  createContextRecoveryTracker: () => ({
    handleLost: contextTrackerState.lost,
    handleRestored: contextTrackerState.restored,
  }),
}));

vi.mock('../livingMirror/observability/frontendMetrics', () => ({
  createMirrorReconnectTracker: () => () => {},
  recordFrontendMetric: vi.fn(),
  startRafIntervalSampler: () => () => {},
}));

vi.mock('./lib/aiosMirror', () => ({
  startMirrorClient: vi.fn(async () => {}),
  stopMirrorClient: vi.fn(),
}));

vi.mock('./lib/tabStore', () => ({
  useTabStore: () => ({ panels: [], tabs: [], focusId: null, attention: null }),
}));

vi.mock('./lib/mirrorStore', () => ({
  useMirrorStore: Object.assign(
    () => ({ connection: 'disconnected' }),
    { subscribe: () => () => {} },
  ),
}));

describe('SuperbrainApp renderer fallback bridge', () => {
  afterEach(() => {
    cleanup();
    rendererFailureState.value = false;
    contextTrackerState.lost.mockClear();
    contextTrackerState.restored.mockClear();
    vi.restoreAllMocks();
    setRendererFallbackPresentation(false);
    document.body.innerHTML = '';
    restoreWindowDescriptor('visualViewport', originalVisualViewport);
    restoreWindowDescriptor('innerHeight', originalInnerHeight);
  });

  it('keeps a scoped loading indication until the current canvas reports readiness', async () => {
    render(<SuperbrainApp />);
    const input=screen.getByRole('textbox',{name:'Fixture input'});
    await waitFor(()=>expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
    const canvas=document.querySelector('.scene-layer canvas');
    expect(document.querySelector('.lm-scene .lm-scene-loading')).toBeInTheDocument();
    expect(screen.getByRole('status',{name:'Visual organism loading'})).toBeInTheDocument();
    const other=document.createElement('canvas');document.body.append(other);
    act(()=>window.dispatchEvent(new CustomEvent('gagos:ready',{detail:{canvas:other}})));
    expect(screen.getByRole('status',{name:'Visual organism loading'})).toBeInTheDocument();
    act(()=>window.dispatchEvent(new CustomEvent('gagos:ready',{detail:{canvas}})));
    expect(screen.queryByRole('status',{name:'Visual organism loading'})).not.toBeInTheDocument();
    expect(screen.getByRole('textbox',{name:'Fixture input'})).toBe(input);
    const replacement=document.createElement('canvas');canvas.replaceWith(replacement);
    await waitFor(()=>expect(screen.getByRole('status',{name:'Visual organism loading'})).toBeInTheDocument());
    act(()=>window.dispatchEvent(new CustomEvent('gagos:ready',{detail:{canvas}})));
    expect(screen.getByRole('status',{name:'Visual organism loading'})).toBeInTheDocument();
    const fallback=document.createElement('div');fallback.className='webgl-fallback';document.querySelector('.lm-stage').append(fallback);
    await waitFor(()=>expect(screen.queryByRole('status',{name:'Visual organism loading'})).not.toBeInTheDocument());
    fallback.remove();
    await waitFor(()=>expect(screen.getByRole('status',{name:'Visual organism loading'})).toBeInTheDocument());
    act(()=>window.dispatchEvent(new CustomEvent('gagos:ready',{detail:{canvas:replacement}})));
    expect(screen.queryByRole('status',{name:'Visual organism loading'})).not.toBeInTheDocument();
    expect(screen.getByRole('textbox',{name:'Fixture input'})).toBe(input);
  });

  it('relays only local engagement through the existing product scene prop', async () => {
    // Prop wiring qualification only. Actual input ownership and current
    // targets are covered separately; this fault harness does not render GPU.
    render(<SuperbrainApp />);
    const input = screen.getByRole('textbox', { name: 'Fixture input' });
    await waitFor(() => expect(screen.getByTestId('attention-projection')).toHaveAttribute('data-active', 'false'));
    expect(document.querySelector('.scene-layer')).toHaveAttribute('data-input-attention', 'false');
    fireEvent.focus(input);
    expect(screen.getByTestId('attention-projection')).toHaveAttribute('data-active', 'true');
    expect(document.querySelector('.scene-layer')).toHaveAttribute('data-input-attention', 'true');
    fireEvent.change(input, { target: { value: 'unsent' } });
    fireEvent.blur(input);
    expect(screen.getByTestId('attention-projection')).toHaveAttribute('data-active', 'false');
    expect(document.querySelector('.scene-layer')).toHaveAttribute('data-input-attention', 'false');
    expect(input).toHaveValue('unsent');
  });

  it('keeps the app composer within the visible viewport while a text field is focused', async () => {
    const viewport = installVisualViewport({ height: 300 });
    render(<SuperbrainApp />);
    const app = document.querySelector('.lm-app');
    if (!app) throw new Error('Expected the GAGOS app root to mount.');

    const chat = document.createElement('section');
    chat.className = 'gagos-chat';
    const input = document.createElement('input');
    input.type = 'text';
    chat.append(input);
    app.append(chat);
    input.focus();

    await waitFor(() => expect(app).toHaveAttribute('data-keyboard-open', 'true'));
    expect(app.style.getPropertyValue('--lm-keyboard-inset')).toBe('500px');
    expect(app.style.getPropertyValue('--lm-visible-viewport-height')).toBe('300px');

    viewport.height = 420;
    viewport.offsetTop = 10;
    viewport.dispatchEvent(new Event('resize'));
    await waitFor(() => expect(app.style.getPropertyValue('--lm-keyboard-inset')).toBe('370px'));

    input.blur();
    await waitFor(() => expect(app).not.toHaveAttribute('data-keyboard-open', 'true'));
    expect(app.style.getPropertyValue('--lm-keyboard-inset')).toBe('');
    expect(app.style.getPropertyValue('--lm-visible-viewport-height')).toBe('');
  });

  it('toggles the organism-first presentation without unmounting the conversation shell', async () => {
    render(<SuperbrainApp />);

    const app = document.querySelector('.lm-app');
    if (!app) throw new Error('Expected the GAGOS app root to mount.');
    expect(app).toHaveAttribute('data-being-focus', 'false');
    expect(screen.getByTestId('gagos-chrome')).toBeInTheDocument();
    await waitFor(() => expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
    const canvas = document.querySelector('.scene-layer canvas');
    const shell = screen.getByTestId('gagos-chrome');
    expect(canvas.closest('.lm-stage')).toBeInTheDocument();
    expect(canvas.closest('.lm-scene')).toBeNull();
    expect(document.querySelector('.lm-scene')).toHaveAttribute('aria-hidden', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Focus on the being' }));
    expect(app).toHaveAttribute('data-being-focus', 'true');
    expect(screen.getByRole('button', { name: 'Return to full workspace controls' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Return to full workspace controls' }));
    expect(app).toHaveAttribute('data-being-focus', 'false');
    expect(screen.getByTestId('gagos-chrome')).toBeInTheDocument();
    expect(document.querySelectorAll('.scene-layer canvas')).toHaveLength(1);
    expect(document.querySelector('.scene-layer canvas')).toBe(canvas);
    expect(screen.getByTestId('gagos-chrome')).toBe(shell);
  });

  it('measures keyboard occlusion from the app bounds when its minimum height exceeds the viewport', async () => {
    const viewport = installVisualViewport({ height: 180 });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 390 });
    render(<SuperbrainApp />);
    const app = document.querySelector('.lm-app');
    if (!app) throw new Error('Expected the GAGOS app root to mount.');
    app.getBoundingClientRect = () => ({ bottom: 520, height: 520 });

    const chat = document.createElement('section');
    chat.className = 'gagos-chat';
    const input = document.createElement('input');
    input.type = 'text';
    chat.append(input);
    app.append(chat);
    input.focus();

    await waitFor(() => expect(app).toHaveAttribute('data-keyboard-open', 'true'));
    expect(app.style.getPropertyValue('--lm-keyboard-inset')).toBe('340px');
    expect(viewport.height).toBe(180);
  });

  it('tracks the composer\'s measured dock edge as it moves', async () => {
    render(<SuperbrainApp />);
    const app = document.querySelector('.lm-app');
    if (!app) throw new Error('Expected the GAGOS app root to mount.');

    const chat = document.createElement('section');
    chat.className = 'gagos-chat';
    app.append(chat);
    app.getBoundingClientRect = () => ({ bottom: 844, height: 844 });
    let chatTop = 620;
    chat.getBoundingClientRect = () => ({ top: chatTop, height: 92 });

    window.dispatchEvent(new Event('resize'));
    await waitFor(() => expect(app.style.getPropertyValue('--lm-workspace-dock-clearance')).toBe('236px'));

    chatTop = 510;
    window.dispatchEvent(new Event('resize'));
    await waitFor(() => expect(app.style.getPropertyValue('--lm-workspace-dock-clearance')).toBe('346px'));
  });

  it('does not move the composer for non-text focus or pinch zoom', async () => {
    const viewport = installVisualViewport({ height: 300 });
    render(<SuperbrainApp />);
    const app = document.querySelector('.lm-app');
    if (!app) throw new Error('Expected the GAGOS app root to mount.');

    const chat = document.createElement('section');
    chat.className = 'gagos-chat';
    const button = document.createElement('button');
    chat.append(button);
    app.append(chat);
    button.focus();
    viewport.dispatchEvent(new Event('resize'));
    await waitFor(() => expect(app).not.toHaveAttribute('data-keyboard-open', 'true'));

    const input = document.createElement('input');
    input.type = 'text';
    button.replaceWith(input);
    input.focus();
    viewport.scale = 1.5;
    viewport.dispatchEvent(new Event('resize'));
    await waitFor(() => expect(app).not.toHaveAttribute('data-keyboard-open', 'true'));
  });

  it('projects the managed fallback into the human-facing shell and clears after recovery', async () => {
    render(<SuperbrainApp />);

    expect(screen.queryByTestId('renderer-fallback-notice')).not.toBeInTheDocument();

    const fallback = document.createElement('div');
    fallback.className = 'webgl-fallback';
    document.body.append(fallback);

    await waitFor(() => expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument());
    expect(screen.getByTestId('renderer-fallback-notice')).toHaveTextContent('GAGOS controls are still working.');

    fallback.remove();
    await waitFor(() => expect(screen.queryByTestId('renderer-fallback-notice')).not.toBeInTheDocument());
  });

  it('keeps the conversation shell mounted when the renderer subtree throws', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    rendererFailureState.value = true;

    render(<SuperbrainApp />);

    await waitFor(() => expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument());
    expect(screen.getByTestId('gagos-chrome')).toBeInTheDocument();
    expect(screen.getByText(/^GAGOS controls are still working\./)).toBeInTheDocument();
  });

  it('retries a buttonless renderer fallback without reloading the operational shell', async () => {
    const navigationErrors = [];
    const recordNavigationError = error => {
      if (/not implemented.*navigation/i.test(error.message)) navigationErrors.push(error.message);
    };
    globalThis.jsdom.virtualConsole.on('jsdomError', recordNavigationError);
    try {
      render(<SuperbrainApp />);
      const input = screen.getByRole('textbox', { name: 'Fixture input' });
      fireEvent.change(input, { target: { value: 'Unsent while graphics are unavailable.' } });
      await waitFor(() => expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
      const canvas = document.querySelector('.scene-layer canvas');
      const fallback = document.createElement('div');
      fallback.className = 'webgl-fallback';
      document.body.append(fallback);
      await waitFor(() => expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument());

      fireEvent.click(screen.getByRole('button', { name: 'Retry visual organism' }));

      expect(navigationErrors).toEqual([]);
      await waitFor(() => {
        expect(document.querySelectorAll('.scene-layer canvas')).toHaveLength(1);
        expect(document.querySelector('.scene-layer canvas')).not.toBe(canvas);
      });
      expect(document.querySelectorAll('.scene-layer canvas')).toHaveLength(1);
      expect(screen.getByRole('textbox', { name: 'Fixture input' })).toBe(input);
      expect(input).toHaveValue('Unsent while graphics are unavailable.');
      // This external fallback remains measured: a retry is not a claim that
      // unavailable graphics recovered. The harness does not create WebGL.
      expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument();
    } finally {
      globalThis.jsdom.virtualConsole.removeListener('jsdomError', recordNavigationError);
    }
  });

  it('shows the product fallback while a measured WebGL context is lost and clears after restoration', async () => {
    render(<SuperbrainApp />);

    await waitFor(() => expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
    const canvas = document.querySelector('.scene-layer canvas');
    if (!canvas) throw new Error('Expected the managed scene canvas to mount.');

    fireEvent(canvas, new Event('webglcontextlost', { cancelable: true }));
    expect(contextTrackerState.lost).toHaveBeenCalledOnce();
    await waitFor(() => expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument());
    expect(screen.getByTestId('renderer-fallback-notice')).toHaveTextContent('Visual organism unavailable.');

    fireEvent(canvas, new Event('webglcontextrestored'));
    await waitFor(() => expect(screen.queryByTestId('renderer-fallback-notice')).not.toBeInTheDocument());
  });

  it('removes a lost canvas before retrying a fresh renderer while keeping the shell mounted', async () => {
    render(<SuperbrainApp />);

    await waitFor(() => expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
    const canvas = document.querySelector('.scene-layer canvas');
    if (!canvas) throw new Error('Expected the managed scene canvas to mount.');

    fireEvent(canvas, new Event('webglcontextlost', { cancelable: true }));
    await waitFor(() => expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument());
    expect(document.querySelector('.scene-layer canvas')).not.toBeInTheDocument();
    expect(screen.getByTestId('gagos-chrome')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Retry visual organism' }));

    await waitFor(() => expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
    const freshCanvas = document.querySelector('.scene-layer canvas');
    expect(contextTrackerState.restored).not.toHaveBeenCalled();
    expect(screen.getByTestId('gagos-chrome')).toBeInTheDocument();

    act(() => window.dispatchEvent(new CustomEvent('gagos:ready', { detail: { canvas: freshCanvas } })));
    expect(contextTrackerState.restored).toHaveBeenCalledOnce();
    act(() => window.dispatchEvent(new CustomEvent('gagos:ready', { detail: { canvas: freshCanvas } })));
    expect(contextTrackerState.restored).toHaveBeenCalledOnce();
  });

  it('brings a lost picture back by itself, later each time it is lost again, and in the end rests', async () => {
    // 2026-12-27: the scene was taken away at the first sign of a loss, so the healing
    // inside it never got its turn, and the being stayed gone until Retry was pressed.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const canvas = () => document.querySelector('.scene-layer canvas');
    const pass = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
    try {
      render(<SuperbrainApp />);
      await waitFor(() => expect(canvas()).toBeInTheDocument());
      const input = screen.getByRole('textbox', { name: 'Fixture input' });
      for (const [tooEarly, soon] of [[1000, 700], [4300, 900], [14000, 1200], [29000, 1300]]) {
        fireEvent(canvas(), new Event('webglcontextlost', { cancelable: true }));
        await waitFor(() => expect(canvas()).not.toBeInTheDocument());
        expect(screen.getByTestId('renderer-fallback-notice')).toHaveTextContent('comes back by itself');
        await pass(tooEarly);
        expect(canvas()).not.toBeInTheDocument();
        await pass(soon);
        await waitFor(() => expect(canvas()).toBeInTheDocument());
        expect(screen.queryByTestId('renderer-fallback-notice')).not.toBeInTheDocument();
        expect(screen.getByRole('textbox', { name: 'Fixture input' })).toBe(input);
      }
      // Lost a fifth time within two minutes: the button stays, the page rests.
      fireEvent(canvas(), new Event('webglcontextlost', { cancelable: true }));
      await pass(60000);
      expect(canvas()).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Retry visual organism' })).toBeEnabled();
      fireEvent.click(screen.getByRole('button', { name: 'Retry visual organism' }));
      await waitFor(() => expect(canvas()).toBeInTheDocument());
      // It held for two minutes: the next loss is a new one, and heals soon again.
      await pass(121000);
      fireEvent(canvas(), new Event('webglcontextlost', { cancelable: true }));
      await pass(1700);
      await waitFor(() => expect(canvas()).toBeInTheDocument());
    } finally { vi.useRealTimers(); }
  });

  it('does not count readiness from the lost canvas as a recovery', async () => {
    render(<SuperbrainApp />);

    await waitFor(() => expect(document.querySelector('.scene-layer canvas')).toBeInTheDocument());
    const canvas = document.querySelector('.scene-layer canvas');
    if (!canvas) throw new Error('Expected the managed scene canvas to mount.');

    fireEvent(canvas, new Event('webglcontextlost', { cancelable: true }));
    await waitFor(() => expect(screen.getByTestId('renderer-fallback-notice')).toBeInTheDocument());

    act(() => window.dispatchEvent(new CustomEvent('gagos:ready', { detail: { canvas } })));
    expect(contextTrackerState.restored).not.toHaveBeenCalled();
  });
});
