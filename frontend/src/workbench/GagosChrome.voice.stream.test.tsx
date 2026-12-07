import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { act } from 'react';
import { __resetActiveBrainForTests } from '../superbrain/lib/activeBrain';
import { __resetTabStoreForTests, getTabStoreSnapshot } from '../superbrain/lib/tabStore';
import { __resetVoiceSpeakForTests, getVoiceSpeakState, setVoiceSpeakMuted } from './voiceSpeak';
import { __resetReplyVoiceForTests, getReplyVoice } from '../superbrain/lib/replyVoiceBus';
import { deriveBodySpeech } from '../superbrain/lib/bodySpeech';
import { dispatchLivingMirrorEvent } from '../superbrain/lib/livingMirrorRegistry';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { setEmergencyStopPresentation } from '../livingMirror/emergencyStopPresentation';
const LOCAL_TEST_VOICE: SpeechSynthesisVoice = {
  name: 'Local English', lang: 'en-US', localService: true, default: true, voiceURI: 'test-local',
};
const { sendDirective, sendVoiceTurn, approvePendingApproval, getLastEmittedCode, previewIntent, fetchOnboardingState, transcribeAudio, correctHumanState, isWorkIntent, recognitionProbe } = vi.hoisted(() => ({
  sendDirective: vi.fn().mockResolvedValue({ paused: false, answer: 'ok' }),
  sendVoiceTurn: vi.fn().mockResolvedValue('ok'),
  approvePendingApproval: vi.fn().mockResolvedValue({ paused: false, ok: true, answer: 'approved' }),
  getLastEmittedCode: vi.fn(() => null),
  previewIntent: vi.fn().mockResolvedValue({ intent: 'code', confidence: 0.9, tool: 'create_file' }),
  fetchOnboardingState: vi.fn().mockResolvedValue({
    firstDirective: true,
    firstApproval: true,
    firstVerify: true,
    firstCloudRoute: true,
    firstAutonomy: true,
  }),
  transcribeAudio: vi.fn().mockResolvedValue({ text: 'hello world', language: 'en', confidence: 0.95 }),
  correctHumanState: vi.fn().mockResolvedValue(true),
  isWorkIntent: vi.fn(() => true),
  recognitionProbe: { current: null as {
    onresult: ((event: unknown) => void) | null;
    onstart: (() => void) | null;
    onend: (() => void) | null;
    onerror: ((event: { error?: string }) => void) | null;
    start: () => void;
  } | null },
}));
vi.mock('../superbrain/SuperbrainApp', () => ({
  default: () => <div data-testid="mock-being">being</div>,
}));
vi.mock('../superbrain/lib/intentRouting', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/intentRouting')>(
    '../superbrain/lib/intentRouting',
  );
  return { ...actual, isWorkIntent };
});
vi.mock('../superbrain/lib/aiosAdapter', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/aiosAdapter')>(
    '../superbrain/lib/aiosAdapter',
  );
  return { ...actual, sendDirective, sendVoiceTurn, approvePendingApproval, getLastEmittedCode, previewIntent, fetchOnboardingState, transcribeAudio, correctHumanState };
});

describe('GagosChrome voice UX', () => {  beforeEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    __resetActiveBrainForTests();
    __resetTabStoreForTests();
    __resetVoiceSpeakForTests();
    __resetReplyVoiceForTests();
    setEmergencyStopPresentation('unknown');
    useMirrorStore.setState({ recentEvents: [], lastEventId: null,
      lastTurnStartedEventId: null, lastVerificationEventId: null });
    sendDirective.mockClear();
    sendVoiceTurn.mockReset().mockResolvedValue('ok');
    approvePendingApproval.mockClear().mockResolvedValue({ paused: false, ok: true, answer: 'approved' });
    transcribeAudio.mockClear();
    correctHumanState.mockClear().mockResolvedValue(true);
    isWorkIntent.mockReset().mockReturnValue(true);
    recognitionProbe.current = null;
    localStorage.clear();
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
    vi.stubGlobal('SpeechRecognition', class {
      continuous = false;
      interimResults = true;
      lang = 'en-IN';
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onresult: ((e: unknown) => void) | null = null;
      constructor() { recognitionProbe.current = this; }
      start() { this.onstart?.(); }
      stop() { this.onend?.(); }
      abort() { this.onend?.(); }
    });
    vi.stubGlobal('speechSynthesis', {
      speak: vi.fn(),
      cancel: vi.fn(),
      getVoices: vi.fn(() => [LOCAL_TEST_VOICE]),
      pause: vi.fn(),
      resume: vi.fn(),
    });
    vi.stubGlobal('SpeechSynthesisUtterance', class {
      text: string;
      voice = null;
      rate = 1;
      pitch = 1;
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(text: string) { this.text = text; }
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response('Unavailable test endpoint', { status: 503 })));
  });
  afterEach(() => {
    (window as unknown as { __clearApproval?: () => void }).__clearApproval?.();
  });

  it('omits modelId from sendVoiceTurn for a CHAT turn when Local is selected', async () => {
    isWorkIntent.mockReturnValue(false);
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'what is the weather like' } });
    });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });

    await waitFor(() => expect(sendVoiceTurn).toHaveBeenCalled());
    const [, opts] = sendVoiceTurn.mock.calls[0];
    expect(opts.modelId).toBeUndefined();
  });

  it('renders the real chat reply in the accessible conversation log', async () => {
    isWorkIntent.mockReturnValue(false);
    sendVoiceTurn.mockResolvedValue('Here is what I can help with.');
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'what can you help me with' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });

    await waitFor(() => {
      expect(screen.getByText('Here is what I can help with.')).toBeInTheDocument();
    });
    expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).toHaveTextContent(
      'GAGOS: Here is what I can help with.',
    );
  });

  it('real composer Stop retires the streaming caption, keeps prior answers and the unsent draft, and rejects late chunks', async () => {
    isWorkIntent.mockReturnValue(false);
    const firstAnswer = 'A completed answer remains readable.';
    sendVoiceTurn.mockImplementationOnce(async (_text: string, opts: { onChunk: (text: string) => void }) => {
      opts.onChunk(firstAnswer);
      return firstAnswer;
    });
    let lateChunk!: (text: string) => void;
    let resolveLate!: (text: string) => void;
    let signal!: AbortSignal;
    sendVoiceTurn.mockImplementationOnce((_text: string, opts: { onChunk: (text: string) => void; signal: AbortSignal }) => {
      lateChunk = opts.onChunk;
      signal = opts.signal;
      opts.onChunk('An unfinished answer');
      return new Promise<string>((resolve) => { resolveLate = resolve; });
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'Explain the first idea' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).toHaveTextContent(firstAnswer);
    expect(deriveBodySpeech({ ...getReplyVoice(), sinceMs: 100, reducedMotion: false })).toMatchObject({ active: true, visibleText: firstAnswer });
    await act(async () => {
      fireEvent.change(input, { target: { value: 'Explain the second idea' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(getReplyVoice()).toMatchObject({ phase: 'streaming', text: 'An unfinished answer' });
    fireEvent.change(input, { target: { value: 'Keep this draft unsent' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop' })); });
    expect(signal.aborted).toBe(true);
    expect(deriveBodySpeech({ ...getReplyVoice(), sinceMs: 0, reducedMotion: false }).active).toBe(false);
    expect(input).toHaveValue('Keep this draft unsent');
    expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).toHaveTextContent(firstAnswer);
    await act(async () => {
      lateChunk('A late cancelled answer');
      resolveLate('A late cancelled answer');
    });
    expect(getReplyVoice()).toMatchObject({ phase: 'idle', text: '' });
    expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).not.toHaveTextContent('A late cancelled answer');
    expect(input).toHaveValue('Keep this draft unsent');
    expect(sendVoiceTurn).toHaveBeenCalledTimes(2);
    expect(sendDirective).not.toHaveBeenCalled();
  });

  const startEndlessReply = async () => {
    isWorkIntent.mockReturnValue(false);
    let signal!: AbortSignal;
    sendVoiceTurn.mockImplementationOnce((_text: string, opts: { onChunk: (text: string) => void; signal: AbortSignal }) => {
      signal = opts.signal;
      opts.onChunk('An unfinished answer');
      return new Promise<string>(() => {});
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'Explain an endless idea' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(signal.aborted).toBe(false);
    return { input, signal };
  };

  it('Escape on the page stops the streaming reply and keeps the unsent draft', async () => {
    const { input, signal } = await startEndlessReply();
    fireEvent.change(input, { target: { value: 'Keep this draft unsent' } });
    await act(async () => { fireEvent.keyDown(document.body, { key: 'Escape' }); });
    expect(signal.aborted).toBe(true);
    expect(input).toHaveValue('Keep this draft unsent');
  });

  it('Escape in the composer stops the streaming reply and leaves the draft unchanged', async () => {
    const { input, signal } = await startEndlessReply();
    fireEvent.change(input, { target: { value: 'Keep this draft unsent' } });
    await act(async () => { fireEvent.keyDown(input, { key: 'Escape' }); });
    expect(signal.aborted).toBe(true);
    expect(input).toHaveValue('Keep this draft unsent');
  });

  it('Escape inside a dialog does not stop the streaming reply, while the Stop button still does', async () => {
    const { signal } = await startEndlessReply();
    const dialog = document.createElement('div');
    dialog.setAttribute('role', 'dialog');
    const dialogButton = document.createElement('button');
    dialog.appendChild(dialogButton);
    document.body.appendChild(dialog);
    await act(async () => { fireEvent.keyDown(dialogButton, { key: 'Escape' }); });
    expect(signal.aborted).toBe(false);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop' })); });
    expect(signal.aborted).toBe(true);
    dialog.remove();
  });

  it('chat stream: renders chunks in one log message and settles its busy announcement on completion', async () => {
    isWorkIntent.mockReturnValue(false);
    let chunk!: (text: string) => void;
    let finish!: (text: string) => void;
    sendVoiceTurn.mockImplementationOnce((_text: string, opts: { onChunk: (text: string) => void }) => {
      chunk = opts.onChunk;
      return new Promise<string>(resolve => { finish = resolve; });
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'Explain a streamed answer' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    await act(async () => { chunk('A readable partial'); });
    const log = screen.getByRole('log', { name: 'Conversation with GAGOS' });
    expect(log).toHaveTextContent('A readable partial');
    expect(log).toHaveAttribute('aria-busy', 'true');
    const message = screen.getByText('A readable partial').closest('.gagos-msg');
    await act(async () => { chunk('A readable partial answer'); });
    expect(screen.getByText('A readable partial answer').closest('.gagos-msg')).toBe(message);
    await act(async () => { finish('A readable partial answer'); });
    expect(screen.getAllByText('A readable partial answer')).toHaveLength(1);
    expect(screen.getByText('A readable partial answer').closest('.gagos-msg')).toBe(message);
    expect(log).toHaveAttribute('aria-busy', 'false');
  });

  it('chat stream: keeps an interrupted partial reply readable and clears the log busy state', async () => {
    isWorkIntent.mockReturnValue(false);
    let interrupt!: (error: Error) => void;
    sendVoiceTurn.mockImplementationOnce((_text: string, opts: { onChunk: (text: string) => void }) => {
      opts.onChunk('An actual partial reply survives');
      return new Promise<string>((_resolve, reject) => { interrupt = reject; });
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'Explain an interrupted answer' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    await act(async () => { interrupt(new Error('The response ended before completion')); });
    const log = screen.getByRole('log', { name: 'Conversation with GAGOS' });
    expect(log).toHaveTextContent('An actual partial reply survives');
    expect(log).toHaveTextContent(/interrupted/i);
    expect(log).toHaveAttribute('aria-busy', 'false');
    expect(screen.getByRole('button', { name: 'Retry: Explain an interrupted answer' })).toBeVisible();
  });

  describe('canonical emergency Stop reaches the local reply owner', () => {
    // Break caught: Stop observation cancels an old turn, but an already
    // engaged latch still lets Enter/Send/Retry clear a draft and start a new
    // model/work request. Exercise real UI/owner state, not the disabled label.
    it.each([
      ['Enter', false], ['Send', false], ['Retry', false],
      ['Enter', true], ['Send', true], ['Retry', true],
    ] as const)('keeps a new draft/history while already stopped: %s work=%s; Clear does not send it', async (entry, work) => {
      isWorkIntent.mockReturnValue(false);
      const oldAnswer = 'A completed answer remains in history.';
      sendVoiceTurn.mockImplementation(async (_text: string, opts: { onChunk: (text: string) => void }) => {
        opts.onChunk(oldAnswer); return oldAnswer;
      });
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome integrated />);
      const input = screen.getByLabelText('Talk to GAGOS');
      await act(async () => {
        fireEvent.change(input, { target: { value: 'Explain the original idea' } });
        fireEvent.keyDown(input, { key: 'Enter' });
      });
      if (entry === 'Retry') {
        sendVoiceTurn.mockRejectedValueOnce(new Error('A fixture failure keeps its retry available'));
        await act(async () => {
          fireEvent.change(input, { target: { value: 'Explain the failed idea' } });
          fireEvent.keyDown(input, { key: 'Enter' });
        });
        expect(screen.getByRole('button', { name: 'Retry: Explain the failed idea' })).toBeEnabled();
      }
      await act(async () => { setEmergencyStopPresentation('engaged'); });
      const history = screen.getByRole('log', { name: 'Conversation with GAGOS' });
      const historyBefore = history.textContent;
      const draft = work ? 'Build a stopped draft without sending it' : 'Explain this stopped draft without sending it';
      isWorkIntent.mockReturnValue(work);
      await act(async () => { fireEvent.change(input, { target: { value: draft } }); });
      await act(async () => {
        if (entry === 'Enter') fireEvent.keyDown(input, { key: 'Enter' });
        else fireEvent.click(screen.getByRole('button', {
          name: entry === 'Send' ? 'Send' : 'Retry: Explain the failed idea',
        }));
      });
      expect(input, 'a known Stop must not consume the draft or create a new turn').toHaveValue(draft);
      expect(history.textContent).toBe(historyBefore);
      expect(history).toHaveTextContent(oldAnswer);
      expect(getReplyVoice()).toMatchObject({ phase: 'idle', text: '' });
      expect(sendVoiceTurn).toHaveBeenCalledTimes(entry === 'Retry' ? 2 : 1);
      expect(sendDirective).not.toHaveBeenCalled();
      expect(approvePendingApproval).not.toHaveBeenCalled();
      expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
      expect(getTabStoreSnapshot().tabs.filter(tab => tab.kind === 'content')).toHaveLength(0);
      expect(getTabStoreSnapshot().recoverableTabs ?? []).toHaveLength(0);
      expect(screen.getByText(/new requests cannot be sent/i)).toBeInTheDocument();
      await act(async () => { setEmergencyStopPresentation('clear'); });
      expect(input).toHaveValue(draft);
      expect(history.textContent).toBe(historyBefore);
      expect(sendVoiceTurn).toHaveBeenCalledTimes(entry === 'Retry' ? 2 : 1);
      expect(sendDirective).not.toHaveBeenCalled();
      expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
      // Clear is not replay. A NEW deliberate action starts the next turn.
      isWorkIntent.mockReturnValue(false);
      sendVoiceTurn.mockImplementation(async (_text: string, opts: { onChunk: (text: string) => void }) => {
        opts.onChunk('A new explicitly submitted answer.'); return 'A new explicitly submitted answer.';
      });
      await act(async () => { fireEvent.keyDown(input, { key: 'Enter' }); });
      expect(input).toHaveValue('');
      expect(history).toHaveTextContent(oldAnswer);
      expect(history).toHaveTextContent('A new explicitly submitted answer.');
      expect(getReplyVoice()).toMatchObject({ phase: 'complete', text: 'A new explicitly submitted answer.' });
      expect(sendDirective).not.toHaveBeenCalled();
      expect(approvePendingApproval).not.toHaveBeenCalled();
    });
    it('an admitted Stop cancels the stream and caption without deleting prior answers or draft', async () => {
      isWorkIntent.mockReturnValue(false);
      const firstAnswer = 'A completed answer remains readable.';
      sendVoiceTurn.mockImplementationOnce(async (_text: string, opts: { onChunk: (text: string) => void }) => {
        opts.onChunk(firstAnswer); return firstAnswer;
      });
      let lateChunk!: (text: string) => void;
      let resolveLate!: (text: string) => void;
      let signal!: AbortSignal;
      sendVoiceTurn.mockImplementationOnce((_text: string, opts: { onChunk: (text: string) => void; signal: AbortSignal }) => {
        lateChunk = opts.onChunk; signal = opts.signal;
        opts.onChunk('An unfinished answer');
        return new Promise<string>(resolve => { resolveLate = resolve; });
      });
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const input = screen.getByLabelText('Talk to GAGOS');
      await act(async () => {
        fireEvent.change(input, { target: { value: 'Explain the first idea' } });
        fireEvent.keyDown(input, { key: 'Enter' });
      });
      await act(async () => {
        fireEvent.change(input, { target: { value: 'Explain the second idea' } });
        fireEvent.keyDown(input, { key: 'Enter' });
      });
      expect(getReplyVoice()).toMatchObject({ phase: 'streaming', text: 'An unfinished answer' });
      fireEvent.change(input, { target: { value: 'Keep this emergency draft unsent' } });
      await act(async () => {
        expect(dispatchLivingMirrorEvent({ id: 1, eventType: 'governance.emergency_stop.engaged',
          canonical: { eventId: 'fixture-stop-1', eventType: 'governance.emergency_stop.engaged',
            schema_version: '1', payload: { reason: 'Test-only observed stop' }, reason: 'Test-only observed stop' },
          payload: { reason: 'Test-only observed stop' } })).toBe(true);
      });
      expect(signal.aborted, 'canonical Stop must cancel the same local stream').toBe(true);
      expect(getReplyVoice()).toMatchObject({ phase: 'idle', text: '' });
      expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).toHaveTextContent(firstAnswer);
      expect(input).toHaveValue('Keep this emergency draft unsent');
      await act(async () => { lateChunk('A late cancelled answer'); resolveLate('A late cancelled answer'); });
      expect(getReplyVoice()).toMatchObject({ phase: 'idle', text: '' });
      expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).not.toHaveTextContent('A late cancelled answer');
      expect(sendVoiceTurn).toHaveBeenCalledTimes(2);
      expect(sendDirective).not.toHaveBeenCalled();
      expect(approvePendingApproval).not.toHaveBeenCalled();
    });

    it.each([true, false])('an observed Stop retires playing=%s after network completion and ignores stale audio callbacks', async playing => {
      isWorkIntent.mockReturnValue(false);
      const answer = 'A completed answer remains in the conversation.';
      sendVoiceTurn.mockImplementation(async (_text: string, opts: { onChunk: (text: string) => void }) => {
        opts.onChunk(answer); return answer;
      });
      let utterance!: { onstart: (() => void) | null; onend: (() => void) | null; onerror: (() => void) | null };
      vi.stubGlobal('speechSynthesis', {
        speak: (next: typeof utterance) => { utterance = next; if (playing) next.onstart?.(); },
        cancel() {}, // Cancellation need not emit a browser callback.
        getVoices: () => [LOCAL_TEST_VOICE], pause() {}, resume() {},
      });
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const input = screen.getByLabelText('Talk to GAGOS');
      await act(async () => {
        setVoiceSpeakMuted(false);
        fireEvent.change(input, { target: { value: 'Explain this idea' } });
        fireEvent.keyDown(input, { key: 'Enter' });
      });
      expect(utterance).toBeDefined();
      expect(getVoiceSpeakState().speaking).toBe(playing);
      expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument(); // Network is already finished.
      fireEvent.change(input, { target: { value: 'Retain this playback draft' } });
      await act(async () => { setEmergencyStopPresentation('unknown'); });
      expect(getVoiceSpeakState().speaking).toBe(playing); // Unknown is not a confirmed Stop.
      await act(async () => { setEmergencyStopPresentation('engaged'); });
      expect(getVoiceSpeakState().speaking).toBe(false);
      expect(getReplyVoice()).toMatchObject({ phase: 'idle', text: '' });
      await act(async () => {
        utterance.onstart?.(); utterance.onend?.(); utterance.onerror?.();
        setEmergencyStopPresentation('clear');
      });
      expect(getVoiceSpeakState().speaking).toBe(false);
      expect(getReplyVoice()).toMatchObject({ phase: 'idle', text: '' }); // Clear must not restart retired output.
      expect(screen.getByRole('log', { name: 'Conversation with GAGOS' })).toHaveTextContent(answer);
      expect(input).toHaveValue('Retain this playback draft');
      expect(sendVoiceTurn).toHaveBeenCalledTimes(1);
      expect(sendDirective).not.toHaveBeenCalled();
      expect(approvePendingApproval).not.toHaveBeenCalled();
    });
  });

  it('organ 30: renders the human-state hint and submits a real correction', async () => {
    isWorkIntent.mockReturnValue(false);
    sendVoiceTurn.mockImplementation(async (_text: string, opts: { onHumanState?: (h: unknown) => void }) => {
      opts.onHumanState?.({
        turnId: 'turn-test-1',
        state: 'frustrated',
        confidence: 0.6,
        visibleReason: 'message contains repeated-complaint markers',
      });
      return 'ok';
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'ugh still broken' } });
    });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });

    const toggle = await screen.findByRole('button', {
      name: 'Sensed: frustrated. Correct this.',
    });

    await act(async () => {
      fireEvent.click(toggle);
    });
    const neutralOption = screen.getByRole('button', { name: 'neutral' });
    await act(async () => {
      fireEvent.click(neutralOption);
    });

    await waitFor(() =>
      expect(correctHumanState).toHaveBeenCalledWith('turn-test-1', 'neutral'),
    );
    expect(screen.getByText('noted')).toBeTruthy();
  });

  it('organ 30: never submits a correction with a missing turnId (regression guard for a real closure-timing bug caught by live verification)', async () => {
    isWorkIntent.mockReturnValue(false);
    sendVoiceTurn.mockImplementation(async (_text: string, opts: { onHumanState?: (h: unknown) => void }) => {
      opts.onHumanState?.({
        turnId: 'turn-test-2',
        state: 'rushed',
        confidence: 0.6,
        visibleReason: 'urgency markers',
      });
      return 'ok';
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'need this asap' } });
    });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });

    const toggle = await screen.findByRole('button', {
      name: 'Sensed: in a hurry. Correct this.',
    });
    await act(async () => {
      fireEvent.click(toggle);
    });
    const decisiveOption = screen.getByRole('button', { name: 'decisive' });
    await act(async () => {
      fireEvent.click(decisiveOption);
    });

    await waitFor(() => expect(correctHumanState).toHaveBeenCalledTimes(1));
    expect(correctHumanState).toHaveBeenCalledWith('turn-test-2', 'decisive');
  });

  it('reading position: a reader who scrolled up is not pulled down by a streaming reply, and their own next message brings them back', async () => {
    isWorkIntent.mockReturnValue(false);
    let onChunk: ((text: string) => void) | undefined;
    let finish!: (text: string) => void;
    sendVoiceTurn.mockImplementation((_text: string, opts: { onChunk: (text: string) => void }) => {
      onChunk = opts.onChunk;
      return new Promise<string>((resolve) => { finish = resolve; });
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    const context = document.querySelector('.gagos-chat__context') as HTMLElement;
    Object.defineProperty(context, 'scrollHeight', { configurable: true, value: 1000 });
    Object.defineProperty(context, 'clientHeight', { configurable: true, value: 200 });
    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'tell me a long story' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    await waitFor(() => expect(typeof onChunk).toBe('function'));
    await act(async () => { onChunk!('Once upon a time'); });
    expect(context.scrollTop).toBe(1000);
    await act(async () => {
      context.scrollTop = 120;
      fireEvent.scroll(context);
    });
    await act(async () => { onChunk!('Once upon a time there was a being'); });
    expect(context.scrollTop).toBe(120);
    await act(async () => { finish('Once upon a time there was a being'); });
    expect(context.scrollTop).toBe(120);
    await act(async () => {
      fireEvent.change(input, { target: { value: 'and then?' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(context.scrollTop).toBe(1000);
    await act(async () => { finish('The end.'); });
  });

  it("retry while busy: a failed turn's Retry is disabled while a newer reply streams, and works again after it", async () => {
    isWorkIntent.mockReturnValue(false);
    let finish!: (text: string) => void;
    sendVoiceTurn
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockImplementationOnce(() => new Promise<string>((resolve) => { finish = resolve; }))
      .mockResolvedValue('Back again.');
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'first question' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    const retry = screen.getByRole('button', { name: 'Retry: first question' });
    expect(retry).not.toBeDisabled();
    await act(async () => {
      fireEvent.change(input, { target: { value: 'second question' } });
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(sendVoiceTurn).toHaveBeenCalledTimes(2);
    expect(retry).toBeDisabled();
    await act(async () => { fireEvent.click(retry); });
    expect(sendVoiceTurn).toHaveBeenCalledTimes(2);
    await act(async () => { finish('Second answer.'); });
    expect(retry).not.toBeDisabled();
    await act(async () => { fireEvent.click(retry); });
    expect(sendVoiceTurn).toHaveBeenCalledTimes(3);
    expect(sendVoiceTurn.mock.calls[2][0]).toBe('first question');
  });

});
