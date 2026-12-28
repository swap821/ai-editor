// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { areWordsBeside } from '../superbrain/lib/replyVoiceBus';
import { WorkBesideContext } from '../livingMirror/besideWork';
import { GagosConversation } from './GagosConversation';

const mocks = vi.hoisted(() => ({
  snapshot: vi.fn(),
  retract: vi.fn(),
  swarmMode: vi.fn(),
}));

vi.mock('../livingMirror/StarterPaths', () => ({ StarterPaths: () => null }));
vi.mock('../livingMirror/BootstrapReadiness', () => ({ BootstrapReadiness: () => null }));
vi.mock('../livingMirror/experience/ReceiptCard', () => ({
  ReceiptCard: ({ onDiscard }) => <button type="button" onClick={onDiscard}>Discard result</button>,
}));
vi.mock('../superbrain/lib/tabStore', () => ({
  beginRetractingMaterializedTab: mocks.retract,
  getTabStoreSnapshot: mocks.snapshot,
  openWorkspacePanel: vi.fn(),
}));
vi.mock('../superbrain/lib/aiosAdapter', () => ({ setSwarmMode: mocks.swarmMode }));
vi.mock('./gagosChromeHelpers', () => ({
  ASK_CLAUDE: 'claude',
  LOOK_IT_UP: 'web',
  EXAMPLE_DIRECTIVE: 'example directive',
  deriveCoachCards: () => [],
  renderWithRedactionChips: (value) => value,
  revealAccessoryFocus: () => {},
}));
vi.mock('./GagosChromeParts', () => ({
  HumanStateHint: () => null,
  LocalWorkRouteStatus: () => null,
  LocalWorkSetupCheck: () => null,
  MicIcon: () => null,
  SendIcon: () => null,
  SpeakerIcon: () => null,
  StopIcon: () => null,
}));
vi.mock('./voiceSpeak', () => ({ interruptSpeech: vi.fn(), setVoiceSpeakMuted: vi.fn() }));

function makeProps(overrides = {}) {
  return {
    backendVoice: { stt: false },
    busy: false,
    canSend: true,
    chatModel: { name: 'Alpha', label: 'A' },
    nextChatModel: { name: 'Beta', label: 'B' },
    dock: { active: false, minimized: false, intensity: 0 },
    draft: '',
    draftRouteId: 'route-id',
    experienceMode: 'expert',
    guided: true,
    inputRef: { current: null },
    messages: [],
    onboarded: true,
    voice: { supported: false },
    workTabIdsRef: { current: [] },
    editLocalRequest: vi.fn(),
    pushMessage: vi.fn(),
    setDraft: vi.fn(),
    setDraftLocalOnly: vi.fn(),
    setLocalWork: vi.fn(),
    setSwarmOn: vi.fn(),
    setTranscriptPending: vi.fn(),
    stopMic: vi.fn(),
    stopTurn: vi.fn(),
    submit: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  mocks.snapshot.mockReset();
  mocks.retract.mockReset();
  mocks.swarmMode.mockReset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear(); // whether you hid the conversation is remembered there
});

describe('the line at the foot of the words', () => {
  const morning = { id: 'm1', role: 'gagos', text: 'Good morning.' };
  const asked = { id: 'm2', role: 'user', text: 'What did you learn?' };
  const page = (wide, props, workBeside = false) => {
    vi.stubGlobal('matchMedia', (query) => ({ media: query, matches: wide && query.includes('min-width: 768px'),
      addEventListener() {}, removeEventListener() {} }));
    const { container } = render(<WorkBesideContext.Provider value={workBeside}><GagosConversation {...makeProps(props)} /></WorkBesideContext.Provider>);
    return container.querySelector('.gagos-chat').dataset.line;
  };

  it('goes there with your first words, not with a message GAGOS wrote by itself', () => {
    expect(page(true, { messages: [morning] })).toBeUndefined();
    cleanup();
    expect(page(true, { messages: [morning, asked] })).toBe('words');
  });

  it('stays where it is in a small window, on a phone and while you hide the conversation', () => {
    expect(page(false, { messages: [morning, asked] })).toBeUndefined();
    cleanup();
    expect(page(true, { messages: [morning, asked] })).toBe('words');
    fireEvent.click(screen.getByRole('button', { name: 'Transcript', expanded: true }));
    expect(document.querySelector('.gagos-chat').dataset.line).toBeUndefined();
  });

  it('stands there too while work is open beside the being, as long as words are shown', () => {
    expect(page(true, { messages: [morning], workspaceFocusId: 'files' }, true)).toBe('words');
    expect(areWordsBeside()).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Transcript', expanded: true }));
    expect(document.querySelector('.gagos-chat').dataset.line).toBeUndefined();
    expect(areWordsBeside()).toBe(false);
    cleanup();
    expect(page(true, { messages: [], workspaceFocusId: 'files' }, true)).toBeUndefined();
  });

  it('tells the being whether its words stand beside it', () => {
    page(false, { messages: [morning] });
    expect(areWordsBeside()).toBe(false);
    cleanup();
    page(true, { messages: [morning] });
    expect(areWordsBeside()).toBe(true);
    cleanup();
    expect(areWordsBeside()).toBe(false);
    page(true, { messages: [morning], workspaceFocusId: 'files' });
    expect(areWordsBeside()).toBe(false);
  });
});

describe('GagosConversation', () => {
  it('shows a reply exactly as it was written, code included', () => {
    const text = 'if (a < b && c > d) return <Header title="R&D"><Button>Go</Button></Header>;';
    render(<GagosConversation {...makeProps({ messages: [{ id: 'm1', role: 'gagos', text }] })} />);

    expect(screen.getByRole('log').textContent).toContain(text);
  });

  it.each([
    ['the face focusing the box', (input) => fireEvent.focus(input), 0],
    ['a click into it', (input) => fireEvent.pointerDown(input), 1],
    ['the first letter', (input) => fireEvent.change(input, { target: { value: 'h' } }), 1],
  ])('loads the model on his own act: %s', (_name, act, loads) => {
    const asked = vi.fn(async () => new Response('{}'));
    vi.stubGlobal('fetch', asked);
    try {
      render(<GagosConversation {...makeProps({ setFocused: vi.fn() })} />);
      act(screen.getByRole('textbox', { name: 'Talk to GAGOS' }));
      expect(asked.mock.calls.filter(([url]) => url.endsWith('/api/v1/chat/warm'))).toHaveLength(loads);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('does not load the laptop\'s model when he talks to GPT', () => {
    const asked = vi.fn(async () => new Response('{}'));
    vi.stubGlobal('fetch', asked);
    try {
      const gpt = { id: 'plan.gpt-6.1-sol', label: 'GPT', name: 'GPT-6.1 sol (your plan)' };
      render(<GagosConversation {...makeProps({ setFocused: vi.fn(), chatModel: gpt })} />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.pointerDown(input);
      fireEvent.change(input, { target: { value: 'h' } });
      expect(asked.mock.calls.filter(([url]) => url.endsWith('/api/v1/chat/warm'))).toHaveLength(0);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('asks again soon when it was refused: he opens the page signed out and signs in then', async () => {
    vi.useFakeTimers();
    let answer = new Response('{}', { status: 403 });
    const asked = vi.fn(async () => answer);
    vi.stubGlobal('fetch', asked);
    const loads = () => asked.mock.calls.filter(([url]) => url.endsWith('/api/v1/chat/warm')).length;
    try {
      render(<GagosConversation {...makeProps({ setFocused: vi.fn() })} />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      const press = async () => { fireEvent.pointerDown(input); await vi.advanceTimersByTimeAsync(0); };
      await press();
      await press();
      expect(loads()).toBe(1); // not with every key
      await vi.advanceTimersByTimeAsync(5_000);
      answer = new Response('{}');
      await press();
      expect(loads()).toBe(2);
      await vi.advanceTimersByTimeAsync(5_000);
      await press();
      expect(loads()).toBe(2); // it was loaded this time
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });

  it('submits on Enter and Send, but leaves Enter to an active input method', () => {
    const props = makeProps({ draft: 'build it' });
    render(<GagosConversation {...props} />);
    const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });

    fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 });
    expect(props.submit).not.toHaveBeenCalled();

    // Shift and Enter begin a new row: the browser does it, and nothing is sent.
    expect(fireEvent.keyDown(input, { key: 'Enter', shiftKey: true })).toBe(true);
    expect(props.submit).not.toHaveBeenCalled();

    expect(fireEvent.keyDown(input, { key: 'Enter' })).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(props.submit.mock.calls).toEqual([['build it'], ['build it']]);
  });

  it('stops a busy turn on Escape or the Stop button without clearing the draft', () => {
    const props = makeProps({ busy: true, draft: 'keep me' });
    render(<GagosConversation {...props} />);

    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' });
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));

    expect(props.stopTurn).toHaveBeenCalledTimes(2);
    expect(props.setDraft).not.toHaveBeenCalled();
    expect(props.submit).not.toHaveBeenCalled();
  });

  it('steps out of the line on Escape and never throws away what you wrote', () => {
    const props = makeProps({ draft: 'first row\nsecond row', setFocused: vi.fn() });
    render(<GagosConversation {...props} />);
    const input = screen.getByRole('textbox');
    input.focus();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(props.setDraft).not.toHaveBeenCalled();
    expect(input).not.toHaveFocus();
  });

  it('retries with the local-only flag and blocks editing over an existing draft', () => {
    const props = makeProps({
      draft: 'unsent',
      messages: [{ id: 'm1', role: 'gagos', text: 'Failed', retry: 'hello', retryLocalOnly: true }],
    });
    render(<GagosConversation {...props} />);

    expect(screen.getByRole('button', { name: 'Edit failed request: hello' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Retry: hello' }));
    expect(props.submit).toHaveBeenCalledWith('hello', { localOnly: true, jobQuestion: null });
  });

  it('says under a question about a job that the next message answers it, until it is dropped', () => {
    const asked = { id: 'm1', role: 'gagos', text: 'The bell or the list?', asksAboutJob: true };
    const props = makeProps({ messages: [asked], dropJobQuestion: vi.fn() });
    const { rerender } = render(<GagosConversation {...props} />);

    expect(screen.getByText('Your next message answers this.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Never mind' }));
    expect(props.dropJobQuestion).toHaveBeenCalledTimes(1);
    rerender(<GagosConversation {...props} messages={[asked, { id: 'm2', role: 'user', text: 'the bell' }]} />);
    expect(screen.queryByText('Your next message answers this.')).toBeNull();
  });

  it('persists the local-only choice when it is switched on', () => {
    const setItem = vi.fn();
    vi.stubGlobal('localStorage', { setItem });
    const props = makeProps({ showDraftRoute: true, localDraft: false });
    render(<GagosConversation {...props} />);

    fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));

    expect(props.setLocalWork).toHaveBeenCalledWith(true);
    expect(props.setDraftLocalOnly).not.toHaveBeenCalled();
    expect(setItem).toHaveBeenCalledWith('gagos-work-local-only', 'true');
  });

  it('starts the draft as a job, and an edited job goes with Enter as before', () => {
    const props = makeProps({ showDraftRoute: true, draft: 'scaffold a page' });
    const { rerender } = render(<GagosConversation {...props} />);
    fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
    expect(props.setDraft).toHaveBeenCalledWith('');
    expect(props.submit).toHaveBeenCalledExactlyOnceWith('scaffold a page', { work: true });

    rerender(<GagosConversation {...props} jobDraft localDraft />);
    expect(screen.queryByRole('button', { name: 'Make it a job' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
    expect(props.setDraftLocalOnly).toHaveBeenCalledExactlyOnceWith(false);
    rerender(<GagosConversation {...props} canSend={false} />);
    expect(screen.queryByRole('button', { name: 'Make it a job' })).toBeNull();
  });

  it('keeps the result tracked when it cannot be retracted', () => {
    mocks.snapshot.mockReturnValue({ tabs: [{ id: 't1', kind: 'content' }], recoverableTabs: [] });
    mocks.retract.mockReturnValue(false);
    const props = makeProps({ receipt: { targetTabId: 't1' }, workTabIdsRef: { current: ['t1', 't2'] } });
    render(<GagosConversation {...props} />);

    fireEvent.click(screen.getByRole('button', { name: 'Discard result' }));

    expect(props.workTabIdsRef.current).toEqual(['t1', 't2']);
    expect(props.pushMessage).toHaveBeenCalledWith('gagos', expect.stringContaining('Kept this result open'));
  });

  it('closes a retractable result and reports that it can be reopened', () => {
    mocks.snapshot
      .mockReturnValueOnce({ tabs: [{ id: 't1', kind: 'content' }], recoverableTabs: [] })
      .mockReturnValue({ tabs: [], recoverableTabs: [{ id: 't1' }] });
    mocks.retract.mockReturnValue(true);
    const props = makeProps({ receipt: { targetTabId: 't1' }, workTabIdsRef: { current: ['t1', 't2'] } });
    render(<GagosConversation {...props} />);

    fireEvent.click(screen.getByRole('button', { name: 'Discard result' }));

    expect(mocks.retract).toHaveBeenCalledWith('t1');
    expect(props.workTabIdsRef.current).toEqual(['t2']);
    expect(props.pushMessage).toHaveBeenCalledWith('gagos', expect.stringContaining('Reopen it from Recent activity'));
  });

  it('flips swarm mode through the state updater in expert view', () => {
    const props = makeProps({ guided: false, swarmOn: false });
    render(<GagosConversation {...props} />);

    fireEvent.click(screen.getByRole('button', { name: /Swarm mode off/ }));
    const update = props.setSwarmOn.mock.calls[0][0];

    expect(update(false)).toBe(true);
    expect(mocks.swarmMode).toHaveBeenCalledWith(true);
  });

  const answer = (id, more = {}) => ({ id, role: 'gagos', text: `Answer ${id}`, question: 'What now?', ...more });

  it('offers Claude under the newest finished answer, and sends that question', () => {
    const submit = vi.fn();
    render(<GagosConversation {...makeProps({ submit, messages: [answer(1), answer(2)] })} />);
    fireEvent.click(screen.getByRole('button', { name: 'Ask Claude' }));
    expect(submit).toHaveBeenCalledExactlyOnceWith('What now?', { modelId: 'claude' });
  });

  it('makes a job of what was just asked and answered', () => {
    const submit = vi.fn();
    render(<GagosConversation {...makeProps({ submit, canSend: false, messages: [answer(1)] })} />);
    fireEvent.click(screen.getByRole('button', { name: 'Make it a job: What now?' }));
    expect(submit).toHaveBeenCalledExactlyOnceWith('Do this: What now?', { work: true });
  });

  it('says which answer came from Claude, and does not offer to ask again', () => {
    render(<GagosConversation {...makeProps({ messages: [answer(1, { modelId: 'claude' })] })} />);
    expect(screen.getByText('Answered by Claude')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ask Claude' })).toBeNull();
  });

  it('offers it neither for an unfinished answer nor while something runs or is stopped', () => {
    const { rerender } = render(<GagosConversation {...makeProps({ messages: [{ id: 1, role: 'gagos', text: 'Ans', streaming: true }] })} />);
    expect(screen.queryByRole('button', { name: 'Ask Claude' })).toBeNull();
    rerender(<GagosConversation {...makeProps({ busy: true, messages: [answer(1)] })} />);
    expect(screen.getByRole('button', { name: 'Ask Claude' })).toBeDisabled();
    rerender(<GagosConversation {...makeProps({ emergencyStopped: true, messages: [answer(1)] })} />);
    expect(screen.getByRole('button', { name: 'Ask Claude' })).toBeDisabled();
  });

  it('looks the question up on the internet, from the draft and under an answer', () => {
    const submit = vi.fn();
    const { rerender } = render(<GagosConversation {...makeProps({ submit, canSend: false, messages: [answer(1)] })} />);
    fireEvent.click(screen.getByRole('button', { name: 'Look it up: What now?' }));
    expect(submit).toHaveBeenLastCalledWith('What now?', { modelId: 'web' });
    rerender(<GagosConversation {...makeProps({ submit, canSend: true, showDraftRoute: true, draft: 'And then?', messages: [] })} />);
    fireEvent.click(screen.getByRole('button', { name: 'Look it up' }));
    expect(submit).toHaveBeenLastCalledWith('And then?', { modelId: 'web' });
  });

  it('shows an answer from the internet with its pages as links', () => {
    const text = 'Version 5.\n\nSources:\n1. a.example: Releases\nhttps://a.example/r';
    render(<GagosConversation {...makeProps({ messages: [answer(1, { modelId: 'web', text })] })} />);
    expect(screen.getByRole('link', { name: 'a.example Releases' })).toHaveAttribute('href', 'https://a.example/r');
    expect(screen.getByText('Version 5.')).toBeInTheDocument();
    expect(screen.getByText('Looked up on the internet')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Look it up/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Ask Claude' })).toBeInTheDocument();
  });

  it('says on request how it knows', () => {
    render(<GagosConversation {...makeProps({ messages: [{ id: 1, role: 'gagos', text: 'Yesterday:', proofs: ['Hours that ran: 2', 'gd-1'] }] })} />);
    const proof = screen.getByText('How I know').closest('details');
    expect(proof).not.toHaveAttribute('open');
    expect(proof).toHaveTextContent('Hours that ran: 2 gd-1');
    // It floats: without a break it would slip in front of a short last line.
    expect(proof.previousElementSibling.tagName).toBe('BR');
  });
});
