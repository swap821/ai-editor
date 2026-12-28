import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { act } from 'react';
import { __resetActiveBrainForTests } from '../superbrain/lib/activeBrain';
import { __resetTabStoreForTests } from '../superbrain/lib/tabStore';
import { __resetVoiceSpeakForTests, getVoiceSpeakState, setVoiceSpeakMuted } from './voiceSpeak';
import { publishCognition } from '../superbrain/lib/cognitionBus';
import { __resetReplyVoiceForTests, getReplyVoice } from '../superbrain/lib/replyVoiceBus';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { setEmergencyStopPresentation } from '../livingMirror/emergencyStopPresentation';
import { REST_SLOTS, RestSlotsContext, type RestSlots } from '../livingMirror/restSlots';
const LOCAL_TEST_VOICE: SpeechSynthesisVoice = {
  name: 'Local English', lang: 'en-US', localService: true, default: true, voiceURI: 'test-local',
};
const { sendDirective, sendVoiceTurn, approvePendingApproval, getLastEmittedCode, previewIntent, fetchOnboardingState, transcribeAudio, correctHumanState, recognitionProbe } = vi.hoisted(() => ({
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

  it('acknowledges measured microphone capture without a focused input or submitted turn', async () => {
    const reportInputAttention = vi.fn();
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome onInputAttentionChange={reportInputAttention} />);
    fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
    await waitFor(() => expect(recognitionProbe.current).not.toBeNull());
    const input = screen.getByLabelText('Talk to GAGOS');
    const mic = screen.getByRole('button', { name: /hold to speak/i });
    await act(async () => { fireEvent.pointerDown(mic); });
    expect(reportInputAttention).toHaveBeenLastCalledWith(true);
    expect(input).toHaveValue('');
    expect(document.activeElement).not.toBe(input);
    expect(sendDirective).not.toHaveBeenCalled();
    expect(sendVoiceTurn).not.toHaveBeenCalled();
    await act(async () => { fireEvent.pointerUp(mic); });
    expect(reportInputAttention.mock.calls).toEqual([[true], [false]]);
  });

  describe('actual capture-to-reply interruption', () => {
    type Utterance = { onstart: (() => void) | null; onend: (() => void) | null; onerror: (() => void) | null };
    function installReplyOutput(playing: boolean) {
      let utterance!: Utterance;
      vi.stubGlobal('speechSynthesis', {
        speak: vi.fn((next: Utterance) => { utterance = next; if (playing) next.onstart?.(); }),
        cancel: vi.fn(), // Real browsers need not deliver onend when cancelled.
        getVoices: vi.fn(() => [LOCAL_TEST_VOICE]), pause: vi.fn(), resume: vi.fn(),
      });
      return () => utterance;
    }
    async function startReply() {
      await act(async () => {
        setVoiceSpeakMuted(false); // Explicit output opt-in, independent of the shipped default.
        publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply', reply: 'A readable completed answer' } });
        publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply-complete' } });
      });
    }
    async function consentToBrowserCapture() {
      fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
      await waitFor(() => expect(recognitionProbe.current).not.toBeNull());
      return recognitionProbe.current!;
    }
    function expectNoSubmittedAction() {
      expect(sendDirective).not.toHaveBeenCalled();
      expect(sendVoiceTurn).not.toHaveBeenCalled();
      expect(approvePendingApproval).not.toHaveBeenCalled();
    }

    it.each([true, false])('confirmed browser capture interrupts playing=%s; request alone does not', async (playing) => {
      const getUtterance = installReplyOutput(playing);
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const recognition = await consentToBrowserCapture();
      vi.spyOn(recognition, 'start').mockImplementation(() => {}); // Delay the external start event.
      const input = screen.getByLabelText('Talk to GAGOS');
      fireEvent.change(input, { target: { value: 'Keep this microphone draft unsent' } });
      await startReply();
      expect(getVoiceSpeakState().speaking).toBe(playing);
      const beforeCapture = getReplyVoice();
      expect(beforeCapture).toMatchObject({ phase: playing ? 'streaming' : 'complete', text: 'A readable completed answer' });
      const mic = screen.getByRole('button', { name: /hold to speak/i });
      await act(async () => { fireEvent.pointerDown(mic); });
      expect(getVoiceSpeakState().speaking).toBe(playing);
      expect(getReplyVoice()).toBe(beforeCapture);
      await act(async () => { recognition.onstart?.(); });
      expect(screen.getByRole('button', { name: 'Stop microphone' })).toBeInTheDocument();
      expect(getVoiceSpeakState().speaking).toBe(false);
      expect(getReplyVoice()).toMatchObject({ phase: 'complete', text: 'A readable completed answer' });
      if (!playing) expect(getReplyVoice()).toBe(beforeCapture); // No fake end or renewed caption lease.
      const afterCapture = getReplyVoice();
      await act(async () => { getUtterance().onstart?.(); getUtterance().onend?.(); getUtterance().onerror?.(); });
      expect(getVoiceSpeakState().speaking).toBe(false);
      expect(getReplyVoice()).toBe(afterCapture);
      expect(input).toHaveValue('Keep this microphone draft unsent');
      expectNoSubmittedAction();
      await act(async () => { fireEvent.pointerUp(mic); });
    });

    it.each(['released', 'route-disabled'])('ignores a delayed browser start from an abandoned capture: %s', async (cause) => {
      installReplyOutput(true);
      const reportInputAttention = vi.fn();
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome onInputAttentionChange={reportInputAttention} />);
      const recognition = await consentToBrowserCapture();
      vi.spyOn(recognition, 'start').mockImplementation(() => {});
      const input = screen.getByLabelText('Talk to GAGOS');
      fireEvent.change(input, { target: { value: 'Keep the previous draft' } });
      await startReply();
      const beforeCapture = getReplyVoice();
      const mic = screen.getByRole('button', { name: /hold to speak/i });
      await act(async () => { fireEvent.pointerDown(mic); });
      const delayedStart = recognition.onstart!;
      await act(async () => {
        if (cause === 'released') fireEvent.pointerUp(mic);
        else fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
        delayedStart();
      });
      expect(screen.queryByRole('button', { name: 'Stop microphone' })).not.toBeInTheDocument();
      expect(reportInputAttention).not.toHaveBeenCalledWith(true);
      expect(getVoiceSpeakState().speaking).toBe(true);
      expect(getReplyVoice()).toBe(beforeCapture);
      expect(input).toHaveValue('Keep the previous draft');
      expectNoSubmittedAction();
    });

    it('unavailable or refused browser capture retains playback, the caption and typed fallback', async () => {
      installReplyOutput(true);
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const input = screen.getByLabelText('Talk to GAGOS');
      fireEvent.change(input, { target: { value: 'Typed input remains available' } });
      await startReply();
      const beforeCapture = getReplyVoice();
      const mic = screen.getByRole('button', { name: /hold to speak/i });
      await act(async () => { fireEvent.pointerDown(mic); fireEvent.pointerUp(mic); });
      expect(getVoiceSpeakState().speaking).toBe(true);
      expect(getReplyVoice()).toBe(beforeCapture);
      const recognition = await consentToBrowserCapture();
      vi.spyOn(recognition, 'start').mockImplementation(() => { throw new Error('Capture refused'); });
      await act(async () => { fireEvent.pointerDown(mic); });
      expect(screen.queryByRole('button', { name: 'Stop microphone' })).not.toBeInTheDocument();
      expect(getVoiceSpeakState().speaking).toBe(true);
      expect(getReplyVoice()).toBe(beforeCapture);
      expect(input).toHaveValue('Typed input remains available');
      expect(input).not.toBeDisabled();
      expectNoSubmittedAction();
    });

    it.each([true, false])('successful local recording interrupts playing=%s, not a pending or denied permission request', async (playing) => {
      const getUtterance = installReplyOutput(playing);
      vi.stubGlobal('fetch', vi.fn(async (url) => String(url).endsWith('/api/v1/voice/models')
        ? new Response(JSON.stringify({ stt: { enabled: true }, tts: { enabled: false } }), { status: 200 })
        : new Response('Unavailable test endpoint', { status: 503 })));
      let resolveCapture!: (stream: MediaStream) => void;
      let rejectCapture!: (error: Error) => void;
      const getUserMedia = vi.fn(() => new Promise<MediaStream>((resolve, reject) => { resolveCapture = resolve; rejectCapture = reject; }));
      vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { mediaDevices: { getUserMedia } }));
      const track = { stop: vi.fn() };
      const stream = { getTracks: () => [track] } as unknown as MediaStream;
      vi.stubGlobal('MediaRecorder', class {
        state = 'inactive'; mimeType = 'audio/webm';
        ondataavailable = null; onerror = null; onstop: (() => void) | null = null;
        static isTypeSupported() { return true; }
        start() { this.state = 'recording'; }
        stop() { this.state = 'inactive'; this.onstop?.(); }
      });
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      await screen.findByText('Voice input ready');
      const input = screen.getByLabelText('Talk to GAGOS');
      fireEvent.change(input, { target: { value: 'Retain this local voice draft' } });
      await startReply();
      const beforeCapture = getReplyVoice();
      const mic = screen.getByRole('button', { name: /hold to speak/i });
      await act(async () => { fireEvent.pointerDown(mic); });
      expect(getVoiceSpeakState().speaking).toBe(playing);
      expect(getReplyVoice()).toBe(beforeCapture);
      await act(async () => { rejectCapture(Object.assign(new Error('Denied'), { name: 'NotAllowedError' })); });
      expect(screen.queryByRole('button', { name: 'Stop microphone' })).not.toBeInTheDocument();
      expect(getVoiceSpeakState().speaking).toBe(playing);
      expect(getReplyVoice()).toBe(beforeCapture);
      await act(async () => { fireEvent.pointerDown(mic); resolveCapture(stream); });
      expect(screen.getByRole('button', { name: 'Stop microphone' })).toBeInTheDocument();
      expect(getVoiceSpeakState().speaking).toBe(false);
      expect(getReplyVoice()).toMatchObject({ phase: 'complete', text: 'A readable completed answer' });
      if (!playing) expect(getReplyVoice()).toBe(beforeCapture);
      const afterCapture = getReplyVoice();
      await act(async () => { getUtterance().onstart?.(); getUtterance().onend?.(); });
      expect(getVoiceSpeakState().speaking).toBe(false);
      expect(getReplyVoice()).toBe(afterCapture);
      expect(input).toHaveValue('Retain this local voice draft');
      expectNoSubmittedAction();
    });
  });

  it('renders the language toggle button showing EN by default', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const langBtn = screen.getByRole('button', { name: /voice language/i });
    expect(langBtn).toBeInTheDocument();
    expect(langBtn.textContent).toBe('EN');
  });

  it('cycles language from EN to HI on click and persists to localStorage', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const langBtn = screen.getByRole('button', { name: /voice language/i });
    await act(async () => {
      fireEvent.click(langBtn);
    });

    expect(langBtn.textContent).toBe('HI');
    expect(localStorage.getItem('gagos-voice-lang')).toBe('hi-IN');
  });

  it('does not auto-submit when transcription is received via browser path', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
    await waitFor(() => expect(recognitionProbe.current).not.toBeNull());

    const input = screen.getByLabelText('Talk to GAGOS') as HTMLInputElement;
    const micBtn = screen.getByRole('button', { name: /hold to speak/i });
    await act(async () => {
      fireEvent.pointerDown(micBtn);
      recognitionProbe.current?.onresult?.({
        results: [{ isFinal: true, 0: { transcript: 'open the readme' } }],
      });
    });

    expect(input).toHaveValue('open the readme');
    expect(sendDirective).not.toHaveBeenCalled();
    expect(sendVoiceTurn).not.toHaveBeenCalled();
    fireEvent.pointerUp(micBtn);
  });

  it('keeps a spoken approval phrase as draft text and never authorizes a pending mutation', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    const approvalHost = window as unknown as {
      __injectApproval?: (over?: Record<string, unknown>) => void;
      __clearApproval?: () => void;
    };
    approvalHost.__clearApproval?.();
    render(<GagosChrome experienceMode="beginner" />);

    fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
    await waitFor(() => expect(recognitionProbe.current).not.toBeNull());

    act(() => {
      approvalHost.__injectApproval?.({
        summary: 'Approval required to run the project tests',
        kind: 'command',
        command: 'npm test',
      });
    });
    const approval = await screen.findByRole('alertdialog', { name: 'GAGOS permission request' });
    expect(approval).toBeInTheDocument();

    const input = screen.getByLabelText('Talk to GAGOS') as HTMLInputElement;
    const micBtn = screen.getByRole('button', { name: /hold to speak/i });
    await act(async () => {
      fireEvent.pointerDown(micBtn);
      recognitionProbe.current?.onresult?.({
        results: [{ isFinal: true, 0: { transcript: 'yes, go ahead' } }],
      });
    });

    expect(input).toHaveValue('yes, go ahead');
    expect(approvePendingApproval).not.toHaveBeenCalled();
    expect(screen.getByRole('alertdialog', { name: 'GAGOS permission request' })).toBeInTheDocument();
    fireEvent.pointerUp(micBtn);
  });

  it('applies has-transcript class to input after transcription populates draft', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
    await waitFor(() => expect(recognitionProbe.current).not.toBeNull());

    const input = screen.getByLabelText('Talk to GAGOS') as HTMLInputElement;
    const micBtn = screen.getByRole('button', { name: /hold to speak/i });
    await act(async () => {
      fireEvent.pointerDown(micBtn);
      recognitionProbe.current?.onresult?.({
        results: [{ isFinal: true, 0: { transcript: 'transcribed text' } }],
      });
    });

    expect(input).toHaveValue('transcribed text');
    expect(input.className).toContain('has-transcript');

    // Typing manually clears transcriptPending, so the class goes away.
    await act(async () => {
      fireEvent.change(input, { target: { value: 'transcribed text edited' } });
    });
    expect(input.className).not.toContain('has-transcript');

    fireEvent.pointerUp(micBtn);
  });

  it('speaker button shows interrupt label while speaking', async () => {
    vi.stubGlobal('speechSynthesis', {
      speak: vi.fn((u: { onstart?: (() => void) | null }) => { if (u.onstart) u.onstart(); }),
      cancel: vi.fn(),
      getVoices: vi.fn(() => [LOCAL_TEST_VOICE]),
      pause: vi.fn(),
      resume: vi.fn(),
    });

    const { publishCognition } = await import('../superbrain/lib/cognitionBus');
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    await act(async () => {
      setVoiceSpeakMuted(false);
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply', reply: 'Hi' } });
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply-complete' } });
    });

    await waitFor(() => {
      const speakerBtn = screen.getByRole('button', { name: /interrupt speech/i });
      expect(speakerBtn).toBeInTheDocument();
    });
  });

  it('voice output opt-in: the real speaker control starts quiet and explicitly enables subsequent playback', async () => {
    vi.stubGlobal('speechSynthesis', {
      speak: vi.fn((utter: { onstart?: () => void }) => utter.onstart?.()),
      cancel: vi.fn(), getVoices: vi.fn(() => [LOCAL_TEST_VOICE]), pause: vi.fn(), resume: vi.fn(),
    });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    expect(getVoiceSpeakState().supported).toBe(true);
    await screen.findByRole('button', { name: 'Unmute GAGOS voice' });
    await act(async () => {
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply', reply: 'A silent readable answer' } });
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply-complete' } });
    });
    expect(getVoiceSpeakState()).toMatchObject({ muted: true, speaking: false });
    expect(getReplyVoice()).toMatchObject({ phase: 'complete', text: 'A silent readable answer' });
    const control = screen.getByRole('button', { name: 'Unmute GAGOS voice' });
    expect(control).toHaveAttribute('aria-pressed', 'true');
    await act(async () => { fireEvent.click(control); });
    expect(screen.getByRole('button', { name: 'Mute GAGOS voice' })).toHaveAttribute('aria-pressed', 'false');
    await act(async () => {
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply', reply: 'An opted-in spoken answer' } });
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply-complete' } });
    });
    expect(screen.getByRole('button', { name: 'Interrupt speech' })).toBeInTheDocument();
    expect(getVoiceSpeakState()).toMatchObject({ muted: false, speaking: true });
    expect(sendDirective).not.toHaveBeenCalled();
    expect(sendVoiceTurn).not.toHaveBeenCalled();
    expect(approvePendingApproval).not.toHaveBeenCalled();
  });

  it('mic button receives --mic-level CSS variable', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const micBtn = screen.getByRole('button', { name: /hold to speak/i });
    // The CSS variable is set via inline style; default level is 0
    expect(micBtn.style.getPropertyValue('--mic-level')).toBe('0');
  });

  it('keeps voice inclusive while stating that risky actions still require approval', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="beginner" />);

    expect(screen.getByText('Say it, type it, or choose an example. I explain first and ask before I act.')).toBeInTheDocument();
    expect(screen.getByText('Voice is for conversation; actions still need your approval.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /hold to speak/i })).toBeInTheDocument();
  });

  it('says what voice may do beside the words while it listens; at rest that waits in the menu', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    const slots = Object.fromEntries(REST_SLOTS.map((name) => [name, document.body.appendChild(document.createElement('div'))])) as RestSlots;
    const { unmount } = render(<RestSlotsContext.Provider value={slots}><GagosChrome experienceMode="beginner" /></RestSlotsContext.Provider>);
    const inTheMenu = () => slots.talk.contains(screen.getByText('Voice is for conversation; actions still need your approval.'));
    expect(inTheMenu()).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: /use browser recognition/i }));
    await act(async () => { fireEvent.pointerDown(screen.getByRole('button', { name: /hold to speak/i })); });
    expect(inTheMenu()).toBe(false);
    act(() => { recognitionProbe.current!.onend?.(); });
    expect(inTheMenu()).toBe(true);
    unmount();
    for (const slot of Object.values(slots)) slot.remove();
  });

  it('keeps browser voice consent explicit without making it compete with the first-run paths', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="beginner" />);

    const options = document.querySelector('.gagos-voice-options') as HTMLDetailsElement;
    expect(options).toBeInTheDocument();
    expect(options.open).toBe(false);
    expect(screen.getByRole('checkbox', { name: /use browser recognition/i })).toBeInTheDocument();

    fireEvent.click(screen.getByText('Voice options (optional)'));
    expect(options.open).toBe(true);
    expect(screen.getByText(/voice is for conversation/i)).toBeInTheDocument();
  });

  it('offers three guided beginner paths that prefill the chat without submitting', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="beginner" />);

    const input = screen.getByLabelText('Talk to GAGOS') as HTMLInputElement;
    fireEvent.click(screen.getByRole('button', { name: /^Guide me/i }));

    expect(input.value).toBe('Guide me through one safe first task');
    expect(sendDirective).not.toHaveBeenCalled();
  });

  it('renders the chat model toggle showing LOCAL by default', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    const modelBtn = screen.getByRole('button', { name: /chat model/i });
    expect(modelBtn).toBeInTheDocument();
    expect(modelBtn.textContent).toBe('Chat: LOCAL');
    expect(modelBtn).toHaveAccessibleName('Chat model: Local (Ollama). Click to switch to Auto (your routing rules).');
  });

  it('cycles the chat model LOCAL, AUTO, SONNET, GPT and back, and persists it', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    const modelBtn = screen.getByRole('button', { name: /chat model/i });
    const seen: Array<[string | null, string | null]> = [];
    for (let i = 0; i < 4; i += 1) {
      await act(async () => {
        fireEvent.click(modelBtn);
      });
      seen.push([modelBtn.textContent, localStorage.getItem('gagos-chat-model')]);
    }
    expect(seen).toEqual([
      ['Chat: AUTO', 'auto'],
      ['Chat: SONNET', 'plan.claude-sonnet-5-5'],
      ['Chat: GPT', 'plan.gpt-6.1-sol'],
      ['Chat: LOCAL', null],
    ]);
  });

  it('shows LOCAL for a saved choice no longer offered (Gemini, until 2026-11-03)', async () => {
    localStorage.setItem('gagos-chat-model', 'gemini.gemini-2.5-flash');
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);
    expect(screen.getByRole('button', { name: /chat model/i }).textContent).toBe('Chat: LOCAL');
  });

  it('threads the selected chat model into sendVoiceTurn for a CHAT turn', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    const modelBtn = screen.getByRole('button', { name: /chat model/i });
    await act(async () => {
      fireEvent.click(modelBtn);
    });
    await act(async () => {
      fireEvent.click(modelBtn);
    });
    expect(modelBtn.textContent).toBe('Chat: SONNET');

    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'what is the weather like' } });
    });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });

    await waitFor(() => expect(sendVoiceTurn).toHaveBeenCalled());
    const [, opts] = sendVoiceTurn.mock.calls[0];
    expect(opts.modelId).toBe('plan.claude-sonnet-5-5');
  });

});
