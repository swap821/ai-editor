import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { __resetAiosAdapterForTests, approvePendingApproval, getPendingApproval, rejectPendingApproval } from '../superbrain/lib/aiosAdapter';
import { __resetTabStoreForTests, closeWorkspace, focusMaterializedTab, getTabStoreSnapshot, setMaterializedTabLifecycle, showContentSurface } from '../superbrain/lib/tabStore';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { setConversationPhase } from '../superbrain/lib/conversationPhaseBus';
import { beingFactsFromStores } from '../livingMirror/being/presentationFromStores';
import { EXPERIENCE_MODE_STORAGE_KEY, type ExperienceMode } from '../livingMirror/experienceMode';
import { publishCognition } from '../superbrain/lib/cognitionBus';
import { setEmergencyStopPresentation } from '../livingMirror/emergencyStopPresentation';

type Stream = { frame: (event: string, data?: object) => void; end: () => void; cancellations: () => number };
const streams = new Map<string, Stream>();
const initialMirror = useMirrorStore.getState();
let confirmedDecline = true;
let priorMode: string | null;
let priorLocalWork: string | null;
const stopTurnId = '1a459a17-e03c-4a63-8ab8-9328c202c0f2';
let stopRequests: string[];
let warmupRefusals: string[];
let localRejection: { detail: string, status: number, headers?: Record<string, string> } | null;
let fixtureOperator: string | null;
let readStopReceipt: {
  turn_id: string, status: string, approved_file_writes?: readonly { filepath: string, action: string }[],
} | null;
let interimStopReceipt: typeof readStopReceipt;
let stopNeedsSignIn: boolean;

// Substitute only HTTP. Actual adapter/session/SSE, both approval panels,
// submission hook, receipts, stores and reading DOM remain real. No live
// backend execution, WebGL/device or human-acceptance evidence is claimed.
beforeEach(() => {
  streams.clear();
  confirmedDecline = true;
  stopRequests = [];
  warmupRefusals = [];
  localRejection = null;
  fixtureOperator = null;
  readStopReceipt = null;
  interimStopReceipt = null;
  stopNeedsSignIn = false;
  priorMode = localStorage.getItem(EXPERIENCE_MODE_STORAGE_KEY);
  priorLocalWork = localStorage.getItem('gagos-work-local-only');
  localStorage.removeItem('gagos-work-local-only');
  sessionStorage.removeItem('gagos.composer.draft');
  sessionStorage.removeItem('gagos.composer.draft.v2');
  __resetAiosAdapterForTests();
  __resetTabStoreForTests();
  setConversationPhase('idle');
  setEmergencyStopPresentation('unknown');
  vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
    matches: false, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    addListener: vi.fn(), removeListener: vi.fn(), onchange: null, dispatchEvent: vi.fn(),
  })));
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/api/v1/auth/session')) {
      return Response.json({ authenticated: true, operatorId: fixtureOperator });
    }
    if (String(url).endsWith('/api/v1/auth/login')) {
      if (JSON.parse(String(init?.body)).credential !== 'synthetic-test-credential') throw new Error('Unexpected sign-in fixture');
      fixtureOperator = 'fixture-operator';
      return Response.json({ authenticated: true, operatorId: fixtureOperator });
    }
    if (String(url).endsWith('/api/v1/auth/reauth')) {
      if (JSON.parse(String(init?.body)).credential !== 'synthetic-test-credential') throw new Error('Unexpected credential fixture');
      return Response.json({ authenticated: true, operatorId: fixtureOperator });
    }
    if (String(url).endsWith('/api/v1/models/local/work-readiness')) {
      return Response.json({ status: 'ready', model: 'qwen2.5:3b' });
    }
    if (String(url).endsWith(`/api/generate/local/${stopTurnId}/stop`)) {
      stopRequests.push(String(init?.method));
      if (stopNeedsSignIn) return Response.json({ detail: 'The operator session ended.' }, {
        status: 401, headers: { 'X-AIOS-Rejection-Code': 'operator_session_required' },
      });
      if (init?.method === 'GET') {
        const receipt = interimStopReceipt ?? readStopReceipt;
        interimStopReceipt = null;
        return new Response(JSON.stringify(receipt || {}), {
          status: receipt ? 200 : 404,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ turn_id: stopTurnId, status: 'stopping' }), {
        status: 202, headers: { 'Content-Type': 'application/json' },
      });
    }
    if (/\/api\/generate(?:\/local)?$/.test(String(url))) {
      const body = JSON.parse(String(init?.body));
      const prompt = body.messages[0].content[0].text;
      const token = body.approvalTokens[0] ?? (prompt === 'create next.py' ? 'next' : prompt === 'Explain the change first' ? 'revised' : 'initial');
      if (!['create gated_file.py', 'create next.py', 'Explain the change first'].includes(prompt)) throw new Error('Unexpected replay prompt');
      if (localRejection) {
        const { detail, status, headers } = localRejection;
        localRejection = null;
        return new Response(JSON.stringify({ detail }), { status, headers });
      }
      if (warmupRefusals[0] === token) {
        warmupRefusals.shift();
        return new Response(JSON.stringify({ detail: { code: 'security_encoder_busy' } }), { status: 503 });
      }
      let closed = false;
      let cancellations = 0;
      const stream = new ReadableStream<Uint8Array>({ start(controller) {
        streams.set(token, {
          frame: (event, data = {}) => { if (!closed) controller.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)); },
          end: () => { if (!closed) { closed = true; controller.close(); } },
          cancellations: () => cancellations,
        });
      }, cancel() { closed = true; cancellations += 1; } });
      return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } });
    }
    if (String(url).endsWith('/api/v1/approval/req')) {
      const decision = JSON.parse(String(init?.body));
      if (decision.approve !== false || decision.approvalToken !== 'first-token') throw new Error('Wrong decline boundary');
      return new Response(JSON.stringify({ decision: confirmedDecline ? 'rejected' : 'unknown' }), { headers: { 'Content-Type': 'application/json' } });
    }
    return new Response('{}', { status: 503, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => {
  cleanup();
  __resetAiosAdapterForTests();
  __resetTabStoreForTests();
  useMirrorStore.setState(initialMirror);
  setEmergencyStopPresentation('unknown');
  if (priorMode === null) localStorage.removeItem(EXPERIENCE_MODE_STORAGE_KEY);
  else localStorage.setItem(EXPERIENCE_MODE_STORAGE_KEY, priorMode);
  if (priorLocalWork === null) localStorage.removeItem('gagos-work-local-only');
  else localStorage.setItem('gagos-work-local-only', priorLocalWork);
  vi.unstubAllGlobals();
});

function permission(token = 'first-token') {
  return { text: 'Permission to create the bounded file', input: {
    approvalToken: token, creations: [{ filepath: 'src/gated_file.py', content: 'print("proposal")' }],
  } };
}
async function stream(token: string) {
  await waitFor(() => expect(streams.has(token)).toBe(true));
  return streams.get(token)!;
}
async function heldWork(mode: ExperienceMode, closeInitial = true, initialEvent: 'code' | 'code_chunk' = 'code_chunk', beforePermission?: () => void) {
  localStorage.setItem(EXPERIENCE_MODE_STORAGE_KEY, mode);
  const { default: GagosChrome } = await import('./GagosChrome');
  const { LivingWorkspaceShell } = await import('../livingMirror/LivingWorkspaceShell');
  const view = render(<><GagosChrome integrated experienceMode={mode} /><LivingWorkspaceShell experienceMode={mode} /></>);
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'create gated_file.py' } });
  fireEvent.keyDown(input, { key: 'Enter' });
  const initial = await stream('initial');
  await act(async () => {
    if (localStorage.getItem('gagos-work-local-only') === 'true') initial.frame('turn.started', { localOnly: true });
    initial.frame(initialEvent, { code: 'print("partial")', language: 'python', filepath: 'src/gated_file.py' });
    beforePermission?.();
    initial.frame('human_required', permission());
    if (closeInitial) initial.end();
  });
  await waitFor(() => expect(getPendingApproval()?.token).toBe('first-token'));
  const tab = getTabStoreSnapshot().tabs.find((record) => record.kind === 'content')!;
  act(() => { setMaterializedTabLifecycle(tab.id, 'live'); focusMaterializedTab(tab.id); });
  const reader = await screen.findByText('print("partial")');
  reader.scrollTop = 31;
  return { id: tab.id, reader, decision: screen.getByRole('alertdialog'), initial, unmount: view.unmount };
}
async function allow(decision: HTMLElement) {
  fireEvent.click(within(decision).getByRole('button', { name: /^(Allow once|AUTHORIZE)$/ }));
  return stream('first-token');
}
function retained(id: string) {
  return getTabStoreSnapshot().tabs.find((record) => record.id === id)!;
}

function generatedRequests() {
  return vi.mocked(fetch).mock.calls
    .filter(([url]) => /\/api\/generate(?:\/local)?$/.test(String(url)))
    .map(([url, options]) => ({ url: String(url), body: JSON.parse(String(options?.body)) }));
}

async function startLocalWork(mode: ExperienceMode) {
  const { default: GagosChrome } = await import('./GagosChrome');
  function Workbench() {
    const [experienceMode, setExperienceMode] = useState(mode);
    return <GagosChrome experienceMode={experienceMode} onExperienceModeChange={setExperienceMode} />;
  }
  render(<Workbench />);
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'create gated_file.py' } });
  const toggle = screen.getByRole('button', { name: 'Local-only Work' });
  if (toggle.getAttribute('aria-pressed') !== 'true') fireEvent.click(toggle);
  fireEvent.keyDown(input, { key: 'Enter' });
  return input;
}

async function submitLocalWork(mode: ExperienceMode) {
  const input = await startLocalWork(mode);
  return { input, initial: await stream('initial') };
}

it('leads from a strong session refusal in Guided to the Expert ceremony and preserves the request', async () => {
  fixtureOperator = 'fixture-operator';
  localRejection = {
    detail: 'This operation requires a fresh verification of your identity.',
    status: 403,
    headers: { 'X-AIOS-Rejection-Code': 'reauthentication_required' },
  };
  const input = await startLocalWork('beginner');
  const openBond = await screen.findByRole('button', { name: 'Open Sovereign Bond' });
  expect(screen.queryByRole('button', { name: 'Check local setup' })).not.toBeInTheDocument();
  fireEvent.click(openBond);
  expect(screen.getByRole('button', { name: 'Expert / Mirror' })).toHaveAttribute('aria-pressed', 'true');
  const dialog = await screen.findByRole('dialog', { name: 'Sovereign bond' });
  fireEvent.change(await within(dialog).findByLabelText('Re-present credential (rotates the session)'), {
    target: { value: 'synthetic-test-credential' },
  });
  fireEvent.click(within(dialog).getByRole('button', { name: /^rotate session$/i }));
  expect(await within(dialog).findByText('Session rotated. The bond holds.')).toBeVisible();
  fireEvent.click(within(dialog).getByRole('button', { name: /close/i }));
  fireEvent.click(screen.getByRole('button', { name: 'Edit original request: create gated_file.py' }));
  expect(input).toHaveValue('create gated_file.py');
  expect(screen.getByRole('button', { name: 'Local-only Work' })).toHaveAttribute('aria-pressed', 'true');
  expect(generatedRequests()).toHaveLength(1);
});

it('keeps other forbidden responses out of the strong re-authentication recovery', async () => {
  localRejection = { detail: 'unrelated operator policy refusal', status: 403 };
  await startLocalWork('beginner');
  expect(await screen.findByRole('button', { name: 'Check local setup' })).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Open Sovereign Bond' })).not.toBeInTheDocument();
});

it.each(['beginner', 'expert'] as const)('%s recovers the original Local-only draft after sign-in and rotation', async (mode) => {
  localRejection = {
    detail: 'The request needs an operator.', status: 401,
    headers: { 'X-AIOS-Rejection-Code': 'operator_session_required' },
  };
  const input = await startLocalWork(mode);
  const signIn = await screen.findByRole('button', { name: 'Sign in again' });
  expect(screen.queryByRole('button', { name: 'Check local setup' })).not.toBeInTheDocument();
  fireEvent.change(input, { target: { value: 'create next.py' } });
  fireEvent.click(signIn);
  const dialog = await screen.findByRole('dialog', { name: 'Sovereign bond' });
  expect(within(dialog).queryByRole('button', { name: /claim sovereignty/i })).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText('Credential'), { target: { value: 'synthetic-test-credential' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Sign in' }));
  const rotation = await within(dialog).findByLabelText('Re-present credential (rotates the session)');
  expect(rotation).toHaveValue('');
  // The panel moves focus in an effect after the bonded form commits, so the
  // field can be found a moment before it has focus (CI, 2026-11-30).
  await waitFor(() => expect(rotation).toHaveFocus());
  fireEvent.change(rotation, { target: { value: 'synthetic-test-credential' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /rotate session/i }));
  expect(await within(dialog).findByText('Session rotated. The bond holds.')).toBeVisible();
  expect(within(dialog).getByRole('button', { name: 'Close' })).toHaveFocus();
  fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
  await waitFor(() => expect(signIn).toHaveFocus());
  expect(input).toHaveValue('create next.py');
  expect(generatedRequests()).toHaveLength(1);
  const restore = screen.getByRole('button', { name: 'Edit original request: create gated_file.py' });
  expect(restore).toBeDisabled();
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.click(restore);
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Local-only Work' })).toHaveAttribute('aria-pressed', 'true');
  expect(generatedRequests()).toHaveLength(1);
  fireEvent.keyDown(input, { key: 'Enter' });
  await stream('initial');
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], []]);
  expect(generatedRequests().every(({ url }) => url.endsWith('/api/generate/local'))).toBe(true);
});

it('offers sign-in for the legacy operator-session refusal', async () => {
  localRejection = { detail: 'authenticated operator session required', status: 401 };
  await startLocalWork('beginner');
  expect(await screen.findByRole('button', { name: 'Sign in again' })).toBeVisible();
});

it('leaves other 401 responses in the usual recovery path', async () => {
  localRejection = {
    detail: 'authenticated operator session required', status: 401,
    headers: { 'X-AIOS-Rejection-Code': 'other_refusal' },
  };
  await startLocalWork('beginner');
  expect(await screen.findByRole('button', { name: 'Check local setup' })).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Sign in again' })).not.toBeInTheDocument();
});

it('retires the expired approval and offers sign-in with the original Local-only request', async () => {
  const { initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  localRejection = { detail: 'Session ended.', status: 401, headers: { 'X-AIOS-Rejection-Code': 'operator_session_required' } };
  const approval = await screen.findByRole('alertdialog');
  fireEvent.click(within(approval).getByRole('button', { name: 'Allow once' }));
  expect(await screen.findByRole('button', { name: 'Sign in again' })).toBeVisible();
  expect(getPendingApproval()).toBeNull();
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], ['first-token']]);
  expect(screen.getByRole('button', { name: 'Edit request' })).toBeVisible();
});

it('offers sign-in when an expired session leaves backend Stop unconfirmed', async () => {
  const { initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true, turn_id: stopTurnId, stopSupported: true });
    initial.frame('text_chunk', { text: 'Retain this partial reply.' });
  });
  stopNeedsSignIn = true;
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
  expect(await screen.findByRole('button', { name: 'Sign in again' })).toBeVisible();
  expect(screen.getByText(/backend termination is unconfirmed/i)).toBeVisible();
  expect(screen.getByText('Retain this partial reply.')).toBeVisible();
  expect(screen.queryByText('Stop confirmed.')).not.toBeInTheDocument();
  expect(stopRequests).toEqual(['POST']);
  expect(generatedRequests()).toHaveLength(1);
  initial.end();
});

it('shows the real Local-only wait and retries the exact request only on operator action', async () => {
  localRejection = {
    detail: 'The conversation is busy.', status: 429,
    headers: { 'X-AIOS-Rejection-Code': 'conversation_rate_limited', 'Retry-After': '8' },
  };
  await startLocalWork('beginner');
  expect(await screen.findByText(/wait about 8 seconds/i)).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Check local setup' })).not.toBeInTheDocument();
  expect(generatedRequests()).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Retry: create gated_file.py' }));
  await stream('initial');
  expect(generatedRequests()).toHaveLength(2);
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], []]);
  expect(generatedRequests().map(({ body }) => body.continueLocalConversation)).toEqual([true, true]);
});

it.each(['beginner', 'expert'] as const)('%s keeps the exact permission after a pre-admission throttle', async (mode) => {
  const { initial } = await submitLocalWork(mode);
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  localRejection = {
    detail: 'The conversation is busy.', status: 429,
    headers: { 'X-AIOS-Rejection-Code': 'conversation_rate_limited', 'Retry-After': '3' },
  };
  const authorize = async () => {
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: /^(Allow once|AUTHORIZE)$/ }));
  };
  await authorize();
  await waitFor(() => expect(screen.getByRole('alertdialog')).toHaveAccessibleDescription(expect.stringContaining('Wait about 3 seconds')));
  expect(getPendingApproval()?.token).toBe('first-token');
  expect(generatedRequests()).toHaveLength(2);
  await authorize();
  const replay = await stream('first-token');
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], ['first-token'], ['first-token']]);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('done', { answer: 'The work is complete.' });
    replay.end();
  });
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
});

it.each(['beginner', 'expert'] as const)('%s lets the operator retry the same permission after screening warms up', async (mode) => {
  warmupRefusals = ['first-token'];
  const { initial } = await submitLocalWork(mode);
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  const authorize = async () => {
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: /^(Allow once|AUTHORIZE)$/ }));
  };
  await authorize();
  const notice = 'The local security check is warming up. Try again in a moment.';
  await waitFor(() => expect(screen.getByRole('alertdialog')).toHaveAccessibleDescription(expect.stringContaining(notice)));
  expect(within(screen.getByRole('alertdialog')).getByRole('status')).toBeVisible();
  expect(getPendingApproval()?.token).toBe('first-token');
  expect(generatedRequests()).toHaveLength(2);
  await authorize();
  const replay = await stream('first-token');
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], ['first-token'], ['first-token']]);
  expect(generatedRequests().map(({ body }) => body.continueLocalConversation)).toEqual([true, true, true]);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('done', { answer: 'The work is complete.' });
    replay.end();
  });
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
});

it('keeps Local-only conversation history off on ordinary Work', async () => {
  await heldWork('beginner');
  expect(generatedRequests()).toHaveLength(1);
  expect(generatedRequests()[0].body).not.toHaveProperty('continueLocalConversation');
});

it('names Ollama memory exhaustion and offers a Local-only retry', async () => {
  const { initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('error', { code: 'model_out_of_memory' });
    initial.end();
  });
  expect(await screen.findByText('Ollama ran out of memory while running the local model.')).toBeVisible();
  expect(generatedRequests()).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Retry: create gated_file.py' }));
  await waitFor(() => expect(generatedRequests()).toHaveLength(2));
  expect(generatedRequests()[1].url).toMatch(/\/api\/generate\/local$/);
  expect(generatedRequests()[1].body.approvalTokens).toEqual([]);
});

it('shows Stopping after admission and waits for the same turn to stop', async () => {
  const { input, initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true, stopSupported: true, turn_id: stopTurnId });
    initial.frame('text_chunk', { text: 'The first received sentence.' });
  });
  fireEvent.click(screen.getByRole('button', { name: /^Stop$/ }));
  expect(await screen.findByRole('button', { name: 'Stopping' })).toBeDisabled();
  expect(stopRequests).toEqual(['POST']);
  expect(screen.queryByText('Stop confirmed.')).not.toBeInTheDocument();
  expect(generatedRequests()).toHaveLength(1);
  await act(async () => {
    initial.frame('turn.stopped', { turn_id: 'different-turn', status: 'stopped' });
  });
  expect(screen.getByRole('button', { name: 'Stopping' })).toBeDisabled();
  await act(async () => {
    initial.frame('turn.stopped', { turn_id: stopTurnId, status: 'stopped' });
    initial.end();
  });
  expect(await screen.findByText('Stop confirmed.')).toBeVisible();
  expect(screen.getByText('The first received sentence.')).toBeVisible();
  expect(screen.queryByText(/backend termination is unconfirmed/i)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Edit original request: create gated_file.py' }));
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
});

it.each([
  ['same turn', { turn_id: stopTurnId, status: 'stopped' }, true],
  ['different turn', { turn_id: 'different-turn', status: 'stopped' }, false],
  ['missing receipt', null, false],
] as const)('checks a lost Stop stream once with %s', async (_case, receipt, confirmed) => {
  readStopReceipt = receipt;
  const { input, initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true, stopSupported: true, turn_id: stopTurnId });
    initial.frame('text_chunk', { text: 'This partial answer was received.' });
  });
  fireEvent.click(screen.getByRole('button', { name: /^Stop$/ }));
  expect(await screen.findByRole('button', { name: 'Stopping' })).toBeDisabled();
  await act(async () => { initial.end(); });
  expect(await screen.findByText(confirmed ? 'Stop confirmed.' : /backend termination is unconfirmed/)).toBeVisible();
  if (!confirmed) expect(screen.queryByText('Stop confirmed.')).not.toBeInTheDocument();
  expect(screen.getByText('This partial answer was received.')).toBeVisible();
  expect(stopRequests).toEqual(['POST', 'GET']);
  expect(generatedRequests()).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Edit original request: create gated_file.py' }));
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
});

it.each([
  ['beginner', true], ['expert', false],
] as const)('%s offers Local-only editing after a decline (server confirmed: %s)', async (mode, confirmed) => {
  confirmedDecline = confirmed;
  const { input, initial } = await submitLocalWork(mode);
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  const dialog = await screen.findByRole('alertdialog');
  fireEvent.click(within(dialog).getByRole('button', { name: /^(Don't allow|REJECT)$/ }));
  const receipt = await screen.findByRole('status', { name: confirmed ? 'I did not do that.' : 'Decline unconfirmed' });
  const edit = within(receipt).getByRole('button', { name: 'Edit request' });
  fireEvent.change(input, { target: { value: 'Keep this unsent draft' } });
  expect(edit).toBeDisabled();
  expect(input).toHaveValue('Keep this unsent draft');
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.click(edit);
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
  expect(generatedRequests()).toHaveLength(1);
  expect(getPendingApproval()).toBeNull();
  expect(receipt).toBeInTheDocument();
  fireEvent.change(input, { target: { value: 'Explain the change first' } });
  fireEvent.keyDown(input, { key: 'Enter' });
  const revised = await stream('revised');
  expect(receipt).not.toBeInTheDocument();
  expect(screen.getByText(confirmed
    ? 'Stood down — that action was declined.'
    : 'No approval was sent. The decline is unconfirmed by the server.')).toBeVisible();
  expect(generatedRequests()[1]).toMatchObject({
    url: expect.stringMatching(/\/api\/generate\/local$/),
    body: { approvalTokens: [] },
  });
  await act(async () => {
    revised.frame('turn.started', { localOnly: true });
    revised.frame('text_chunk', { text: 'Here is the explanation.' });
    revised.frame('done');
    revised.end();
  });
});

it('offers Local-only editing after a real confidence hold with a text question', async () => {
  const { input, initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('confidence.gated', { question: 'Which folder should I use?' });
    initial.frame('text_chunk', { text: 'Which folder should I use?' });
    initial.frame('done');
    initial.end();
  });
  expect(await screen.findByText('Which folder should I use?')).toBeVisible();
  expect(beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot()).taskActivity).toBe('idle');
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Edit original request: create gated_file.py' }));
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription(/Work requests Local-only inference/);
  expect(generatedRequests()).toHaveLength(1);
});

it('attributes each completed Local-only reply to its own terminal model', async () => {
  const { input, initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('route', { model: 'provisional:3b', localOnly: true });
    initial.frame('text_chunk', { text: 'Here is the explanation.' });
  });
  expect(screen.queryByText(/Local model used/)).not.toBeInTheDocument();
  await act(async () => {
    initial.frame('done', { model_produced_output: true, served_model_id: 'ollama.qwen2.5-coder:7b' });
    initial.end();
  });
  const firstReply = (await screen.findByText('Here is the explanation.')).closest('.gagos-msg') as HTMLElement;
  expect(within(firstReply).getByText('Local model used · qwen2.5-coder:7b')).toBeVisible();
  expect(beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot()).taskActivity).toBe('idle');
  expect(screen.queryByText(/provisional:3b/)).not.toBeInTheDocument();
  fireEvent.click(within(firstReply).getByRole('button', { name: /Edit original request/ }));
  fireEvent.change(input, { target: { value: 'Explain the change first' } });
  fireEvent.keyDown(input, { key: 'Enter' });
  const revised = await stream('revised');
  await act(async () => {
    revised.frame('turn.started', { localOnly: true });
    revised.frame('code', { code: 'print("revised")', language: 'python', filepath: 'src/revised.py' });
    revised.frame('done', { model_produced_output: true, served_model_id: 'ollama.qwen2.5:3b' });
    revised.end();
  });
  const secondReply = (await screen.findByText(/I've materialized src\/revised.py/)).closest('.gagos-msg') as HTMLElement;
  expect(within(secondReply).getByText('Local model used · qwen2.5:3b')).toBeInTheDocument();
  expect(within(firstReply).getByText('Local model used · qwen2.5-coder:7b')).toBeInTheDocument();
});

it.each([
  {}, { model_produced_output: false, served_model_id: 'ollama.qwen2.5:3b' },
  { model_produced_output: true, served_model_id: 'openai.gpt-example' },
])('keeps unattributed Local-only replies readable with terminal evidence %j', async (evidence) => {
  const { initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('text_chunk', { text: 'Which folder should I use?' });
    initial.frame('done', evidence);
    initial.end();
  });
  expect(await screen.findByText('Which folder should I use?')).toBeVisible();
  expect(beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot()).taskActivity).toBe('idle');
  expect(screen.queryByText(/Local model used/)).not.toBeInTheDocument();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s attributes completed Local-only approval replay to the replay model', async (mode) => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork(mode);
  expect(screen.queryByText(/Local model used/)).not.toBeInTheDocument();
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('code', { code: 'print("replayed")', language: 'python', filepath: 'src/gated_file.py' });
    replay.frame('done', { model_produced_output: true, served_model_id: 'ollama.qwen2.5:3b' });
    replay.end();
  });
  const reply = (await screen.findByText(/Created src\/gated_file.py/)).closest('.gagos-msg') as HTMLElement;
  expect(within(reply).getByText('Local model used · qwen2.5:3b')).toBeInTheDocument();
  expect(retained(work.id).content?.code).toBe('print("replayed")');
});

it.each([
  ['beginner', [{ filepath: 'src/gated_file.py', action: 'create' }], true],
  ['expert', [{ filepath: 'src/gated_file.py', action: 'create' }], true],
  ['beginner', [{ filepath: 'src/other.py', action: 'create' }], false],
  ['expert', [{ filepath: 'src/gated_file.py', action: 'edit' }], false],
  ['beginner', undefined, false],
] as const)('%s attributes only an exact approved write on a prose replay (%j)', async (mode, writes, confirmed) => {
  const { initial } = await submitLocalWork(mode);
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  const replay = await allow(await screen.findByRole('alertdialog'));
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('text_chunk', { text: 'The file is ready.' });
    replay.frame('done', { approved_file_writes: writes });
    replay.end();
  });
  const expected = confirmed ? /File write confirmed for src\/gated_file\.py/ : /the file outcome is unconfirmed/;
  expect(await screen.findByText(expected)).toBeVisible();
  expect(screen.queryByText(confirmed ? /the file outcome is unconfirmed/ : /File write confirmed/)).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Review partial work' })).not.toBeInTheDocument();
  expect(screen.queryByText(/verification passed/i)).not.toBeInTheDocument();
  expect(generatedRequests()).toHaveLength(2);
});

it.each([
  ['beginner', { filepath: 'src/gated_file.py', action: 'create' }, true],
  ['expert', { filepath: 'src/gated_file.py', action: 'create' }, true],
  ['beginner', { filepath: 'src/other.py', action: 'create' }, false],
  ['expert', { filepath: 'src/gated_file.py', action: 'edit' }, false],
] as const)('%s distinguishes a confirmed file write from the failed reply (%j)', async (mode, write, confirmed) => {
  const { input, initial } = await submitLocalWork(mode);
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  const replay = await allow(await screen.findByRole('alertdialog'));
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('error', {
      code: 'model_timeout',
      text: 'Internal fixture detail',
      approved_file_writes: [write],
    });
    replay.end();
  });

  const failure = await screen.findByText('The local model took too long to reply.');
  expect(failure).toBeVisible();
  const receipt = within(screen.getByRole('log', { name: 'Conversation with GAGOS' }));
  if (confirmed) {
    expect(receipt.getByText(/File write confirmed for src\/gated_file\.py/)).toBeVisible();
  } else {
    expect(receipt.queryByText(/File write confirmed/)).not.toBeInTheDocument();
  }
  expect(screen.queryByText(/verification passed/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/Internal fixture detail/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Edit request' }));
  expect(input).toHaveValue('create gated_file.py');
  expect(generatedRequests()).toHaveLength(2);
});

it('keeps the pending Local-only route visible next to Stop after Send', async () => {
  const { input, initial } = await submitLocalWork('beginner');
  const waiting = await screen.findByText('Waiting for Local-only Work.', { selector: 'p' });
  expect(waiting).toBeVisible();
  const stop = screen.getByRole('button', { name: 'Stop' });
  expect(stop).toHaveAccessibleDescription('Waiting for Local-only Work.');
  expect(input).toHaveValue('');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('text_chunk', { text: 'Here is the explanation.' });
    initial.frame('done');
    initial.end();
  });
  expect(screen.queryByText('Waiting for Local-only Work.')).not.toBeInTheDocument();
});

it.each([
  ['model_no_output', 'The local model did not provide a final reply.', false],
  ['model_timeout', 'The local model took too long to reply.', false],
  ['local_model_inventory_unavailable', 'Ollama could not provide its installed model list.', true],
  ['agent_loop', 'The local run stopped after repeating a step without progress.', true],
] as const)('shows an editable Local-only failure for %s', async (code, message, partial) => {
  const { input, initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    if (partial) initial.frame('text_chunk', { text: 'This is an unfinished answer.' });
    initial.frame('error', { code, text: 'Internal fixture detail' });
    initial.frame('done');
    initial.end();
  });
  const edit = await screen.findByRole('button', { name: 'Edit original request: create gated_file.py' });
  expect(screen.getByText(message, { exact: !partial })).toBeVisible();
  expect(beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot()).taskActivity).toBe('failed');
  if (partial) expect(screen.getByText(/This is an unfinished answer/)).toBeVisible();
  expect(screen.queryByText(/Internal fixture detail/)).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /^Retry/ })).not.toBeInTheDocument();
  expect(getPendingApproval()).toBeNull();
  if (code === 'local_model_inventory_unavailable') {
    const setup = screen.getByRole('button', { name: 'Check local setup' });
    fireEvent.click(setup);
    expect(await screen.findByText('Local setup. qwen2.5:3b is installed.')).toBeVisible();
    expect(input).toHaveValue('');
    expect(generatedRequests()).toHaveLength(1);
  }
  fireEvent.click(edit);
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription(/Work requests Local-only inference/);
  expect(generatedRequests()).toHaveLength(1);
});

it.each(['stop', 'disconnect'] as const)('lets the operator edit a Local-only request after %s without replaying it', async (ending) => {
  const { input, initial } = await submitLocalWork('beginner');
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('text_chunk', { text: 'This is a partial reply.' });
    if (ending === 'disconnect') initial.end();
  });
  fireEvent.change(input, { target: { value: 'Keep this unsent draft' } });
  if (ending === 'stop') fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
  const edit = await screen.findByRole('button', { name: 'Edit original request: create gated_file.py' });
  expect(screen.getByText(ending === 'stop' ? /backend termination is unconfirmed/i : /partial reply.*response interrupted/is)).toBeVisible();
  if (ending === 'stop') {
    const retainedReply = within(screen.getByRole('log', { name: 'Conversation with GAGOS' }));
    expect(retainedReply.getByText('Partial reply')).toBeVisible();
    expect(retainedReply.getByText('This is a partial reply.')).toBeVisible();
  }
  expect(edit).toBeDisabled();
  expect(input).toHaveValue('Keep this unsent draft');
  expect(screen.queryByRole('button', { name: /^Retry/ })).not.toBeInTheDocument();
  if (ending === 'stop') {
    await act(async () => {
      initial.frame('text_chunk', { text: 'This late reply must stay out of the transcript.' });
      initial.frame('human_required', permission());
      initial.end();
    });
    expect(getPendingApproval()).toBeNull();
    expect(screen.queryByText(/This late reply/)).not.toBeInTheDocument();
  }
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.click(edit);
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription(/Work requests Local-only inference/);
  expect(generatedRequests()).toHaveLength(1);
  fireEvent.change(input, { target: { value: 'Explain the change first' } });
  fireEvent.keyDown(input, { key: 'Enter' });
  const revised = await stream('revised');
  expect(generatedRequests()[1]).toMatchObject({
    url: expect.stringMatching(/\/api\/generate\/local$/),
    body: { approvalTokens: [] },
  });
  await act(async () => { revised.end(); });
});

it.each(['beginner', 'expert'] as const)('%s offers only draft recovery when an approved write produced no result', async (mode) => {
  const { input, initial } = await submitLocalWork(mode);
  await act(async () => {
    initial.frame('turn.started', { localOnly: true });
    initial.frame('human_required', permission());
    initial.end();
  });
  const replay = await allow(await screen.findByRole('alertdialog'));
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('error', { code: 'approved_write_blocked' });
    replay.end();
  });
  const receipt = await screen.findByRole('status', { name: 'That did not work.' });
  expect(within(receipt).getAllByRole('button').map((button) => button.textContent)).toEqual(['Edit request']);
  const edit = within(receipt).getByRole('button', { name: 'Edit request' });
  fireEvent.change(input, { target: { value: 'Keep this unsent draft' } });
  expect(edit).toBeDisabled();
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.click(edit);
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveFocus();
  expect(input).toHaveAccessibleDescription(/Work requests Local-only inference/);
  expect(generatedRequests()).toHaveLength(2);
});

it.each([
  ['beginner', 'model_no_output', 'The local model did not provide a final reply.'],
  ['expert', 'model_no_output', 'The local model did not provide a final reply.'],
  ['beginner', 'local_model_inventory_unavailable', 'Ollama could not provide its installed model list.'],
  ['expert', 'local_model_inventory_unavailable', 'Ollama could not provide its installed model list.'],
  ['beginner', 'approved_write_blocked', 'An approved change could not be applied. Edit the request to start again.'],
  ['expert', 'approved_write_blocked', 'An approved change could not be applied. Edit the request to start again.'],
] as const)('explains Local-only approval replay failure in %s (%s)', async (mode, code, message) => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('error', { code, text: 'Internal fixture detail' });
    replay.end();
  });
  const receipt = await screen.findByRole('status', { name: 'That did not work.' });
  expect(receipt).toHaveTextContent(message);
  expect(screen.queryByText(/Failed to authorize|Internal fixture detail/)).not.toBeInTheDocument();
  expect(retained(work.id).content).toMatchObject({ code: 'print("partial")', streaming: false, completion: 'incomplete' });
  expect(within(receipt).getByRole('button', { name: 'Review partial work' })).toBeInTheDocument();
  expect(within(receipt).queryByRole('button', { name: 'See what failed' })).not.toBeInTheDocument();
  expect(getPendingApproval()).toBeNull();
  if (code === 'local_model_inventory_unavailable') {
    fireEvent.click(screen.getByRole('button', { name: 'Check local setup' }));
    expect(await screen.findByText('Local setup. qwen2.5:3b is installed.')).toBeVisible();
    expect(generatedRequests()).toHaveLength(2);
  }
  fireEvent.click(within(receipt).getByRole('button', { name: 'Edit request' }));
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveAccessibleDescription(/Work requests Local-only inference/);
  expect(generatedRequests()).toHaveLength(2);
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], ['first-token']]);
  if (code === 'approved_write_blocked' || code === 'local_model_inventory_unavailable') {
    fireEvent.change(input, { target: { value: 'Explain the change first' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    const fresh = await stream('revised');
    await act(async () => {
      fresh.frame('turn.started', { localOnly: true });
      fresh.frame('text_chunk', { text: 'The revised request is running locally.' });
      fresh.frame('done');
      fresh.end();
    });
    expect(await screen.findByText('The revised request is running locally.')).toBeVisible();
    expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], ['first-token'], []]);
    expect(generatedRequests()[2]?.url).toMatch(/\/api\/generate\/local$/);
  }
});

it('shows the clarification and keeps a deferred approval editable', async () => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('text_chunk', { text: 'Which location should I use?' });
    replay.frame('error', { code: 'approval_deferred' });
    replay.end();
  });
  const receipt = await screen.findByRole('status', { name: 'That did not work.' });
  expect(receipt).toHaveTextContent('Clarification is needed before the approved action can run.');
  expect(screen.getByText('Which location should I use?')).toBeVisible();
  expect(screen.queryByText(/File write confirmed/)).not.toBeInTheDocument();
  fireEvent.click(within(receipt).getByRole('button', { name: 'Edit request' }));
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveValue('create gated_file.py');
  expect(generatedRequests().map(({ body }) => body.approvalTokens)).toEqual([[], ['first-token']]);
});

it.each([false, true])('replay lifetime: unmount retains incomplete work (chunk admitted: %s)', async (admitted) => {
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  if (admitted) await act(async () => { replay.frame('code_chunk', { code: 'print("replay partial")', language: 'python', filepath: 'src/gated_file.py' }); });
  work.unmount();
  await act(async () => { replay.frame('code', { code: 'obsolete final', filepath: 'src/gated_file.py' }); replay.frame('done'); replay.end(); });
  expect(retained(work.id).content).toMatchObject({
    code: admitted ? 'print("replay partial")' : 'print("partial")',
    streaming: false, completion: 'incomplete',
  });
  expect(getPendingApproval()).toBeNull();
});

it.each([
  ['beginner', 'reject'], ['expert', 'reject'], ['beginner', 'authorize'], ['expert', 'authorize'],
] as const)('%s returns typing focus after %s when the previous busy control becomes disabled', async (mode, decision) => {
  // A real asynchronous permission frame can arrive while Stop has keyboard
  // focus. On hold it becomes disabled Send (the submitted draft is empty).
  // No fixture-toolbar focus, mocked focus API or dialog replacement is used.
  const work = await heldWork(mode, true, 'code_chunk', () => screen.getByRole('button', { name: 'Stop' }).focus());
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  const action = within(work.decision).getByRole('button', { name: decision === 'reject' ? /^(Don't allow|REJECT)$/ : /^(Allow once|AUTHORIZE)$/ });
  action.focus(); fireEvent.click(action);
  if (decision === 'authorize') {
    const replay = await stream('first-token');
    await act(async () => {
      replay.frame('code_chunk', { code: 'print("finished")', language: 'python', filepath: 'src/gated_file.py' });
      replay.end();
    });
  }
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(input).toHaveFocus();
  expect(input).toHaveValue('');
  expect(retained(work.id).content?.code).toBe(decision === 'reject' ? 'print("partial")' : 'print("finished")');
  expect(getPendingApproval()).toBeNull();
});

it.each(['beginner', 'expert'] as const)('%s preserves an explicit composer handoff while a decision settles', async mode => {
  const work = await heldWork(mode, true, 'code_chunk', () => screen.getByRole('button', { name: 'Stop' }).focus());
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep this explicit typing draft.' } });
  input.setSelectionRange(5, 13);
  await act(async () => {
    const reject = within(work.decision).getByRole('button', { name: /^(Don't allow|REJECT)$/ });
    reject.focus(); fireEvent.click(reject); input.focus();
  });
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(input).toHaveFocus();
  expect(input).toHaveValue('Keep this explicit typing draft.');
  expect([input.selectionStart, input.selectionEnd]).toEqual([5, 13]);
  expect(retained(work.id).content?.code).toBe('print("partial")');
});

it.each([
  ['beginner', 'pass'], ['expert', 'pass'], ['beginner', 'fail'], ['expert', 'fail'],
] as const)('%s retains an observed %s check when replay settles the identical artifact', async (mode, verdict) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => replay.frame('code_chunk', { code: 'print("checked")', language: 'python', filepath: 'src/gated_file.py' }));
  act(() => publishCognition({ type: 'verify', source: 'mirror', data: { verdict, target: 'src/gated_file.py', output: 'Reported check' } }));
  expect(retained(work.id).content?.verifyVerdict).toBe(verdict);
  await act(async () => { replay.frame('done'); replay.end(); });
  await waitFor(() => expect(retained(work.id).content?.streaming).toBe(false));
  expect(retained(work.id).content).toMatchObject({ code: 'print("checked")', verifyVerdict: verdict, verifyOutput: 'Reported check' });
  expect(screen.getByRole('status', { name: verdict === 'pass' ? 'Done' : 'That did not work.' })).toBeVisible();
});
it('does not carry a check onto a different terminal code snapshot', async () => {
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  await act(async () => replay.frame('code_chunk', { code: 'print("checked")', language: 'python', filepath: 'src/gated_file.py' }));
  act(() => publishCognition({ type: 'verify', source: 'mirror', data: { verdict: 'pass', target: 'src/gated_file.py' } }));
  await act(async () => { replay.frame('code', { code: 'print("changed")', language: 'python', filepath: 'src/gated_file.py' }); replay.frame('done'); replay.end(); });
  await waitFor(() => expect(retained(work.id).content?.streaming).toBe(false));
  expect(retained(work.id).content?.code).toBe('print("changed")');
  expect(retained(work.id).content?.verifyVerdict).toBeUndefined();
  expect(screen.getByRole('status', { name: 'Finished, but not verified' })).toBeVisible();
});

it.each([
  ['beginner', 'pass', 'code'], ['beginner', 'pass', 'code_chunk'],
  ['beginner', 'fail', 'code_chunk'], ['expert', 'pass', 'code_chunk'], ['expert', 'fail', 'code_chunk'],
] as const)('%s keeps the observed %s check when %s repeats the same replay snapshot', async (mode, verdict, event) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  const snapshot = { code: 'print("checked")', language: 'python', filepath: 'src/gated_file.py' };
  await act(async () => replay.frame('code_chunk', snapshot));
  act(() => publishCognition({ type: 'verify', source: 'mirror', data: { verdict, target: 'src/gated_file.py', output: 'Reported check' } }));
  expect(retained(work.id).content?.verifyVerdict).toBe(verdict);
  await act(async () => { replay.frame(event, snapshot); replay.frame('done'); replay.end(); });
  await waitFor(() => expect(retained(work.id).content?.streaming).toBe(false));
  expect(retained(work.id).content).toMatchObject({ ...snapshot, verifyVerdict: verdict, verifyOutput: 'Reported check' });
  expect(screen.getByText('print("checked")')).toBe(work.reader);
  expect(screen.getByRole('status', { name: verdict === 'pass' ? 'Done' : 'That did not work.' })).toBeVisible();
});

it.each([
  ['code', { code: 'print("changed")', language: 'python', filepath: 'src/gated_file.py' }],
  ['path', { code: 'print("checked")', language: 'python', filepath: 'other/gated_file.py' }],
  ['language', { code: 'print("checked")', language: 'text', filepath: 'src/gated_file.py' }],
] as const)('invalidates the observed replay check when a chunk changes its %s', async (_, changed) => {
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  await act(async () => replay.frame('code_chunk', { code: 'print("checked")', language: 'python', filepath: 'src/gated_file.py' }));
  act(() => publishCognition({ type: 'verify', source: 'mirror', data: { verdict: 'pass', target: 'src/gated_file.py', output: 'Reported check' } }));
  expect(retained(work.id).content?.verifyVerdict).toBe('pass');
  await act(async () => { replay.frame('code_chunk', changed); replay.frame('done'); replay.end(); });
  await waitFor(() => expect(retained(work.id).content?.streaming).toBe(false));
  expect(retained(work.id).content).toMatchObject(changed);
  expect(retained(work.id).content?.verifyVerdict).toBeUndefined();
  expect(screen.getByRole('status', { name: 'Finished, but not verified' })).toBeVisible();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s holds the partial reader without pretending to write or finish', async (mode) => {
  const work = await heldWork(mode);
  expect(retained(work.id).content).toMatchObject({ streaming: false, completion: 'awaiting-approval' });
  expect(beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot()).approvalPending).toBe(true);
  expect(screen.getByText(/generation is waiting for your permission/i)).toBeVisible();
  expect(screen.queryByText('Finished, but not verified')).not.toBeInTheDocument();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s preserves the original reader when replay reaches a renewed permission boundary', async (mode) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => { replay.frame('human_required', permission('second-token')); replay.end(); });
  await waitFor(() => expect(getPendingApproval()?.token).toBe('second-token'));
  expect(retained(work.id)).toMatchObject({ lifecycle: 'live', content: { code: 'print("partial")', streaming: false, completion: 'awaiting-approval' } });
  expect(screen.getByText('print("partial")')).toBe(work.reader);
  expect(work.reader.scrollTop).toBe(31);
  expect(screen.queryByText('Finished, but not verified')).not.toBeInTheDocument();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s retains partial work after replay EOF without done', async (mode) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => replay.end());
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(retained(work.id)).toMatchObject({ lifecycle: 'live', content: { code: 'print("partial")', streaming: false, completion: 'incomplete' } });
  expect(screen.getByText('print("partial")')).toBe(work.reader);
  expect(screen.getByText(/generation interrupted.*partial result/i)).toBeVisible();
  expect(screen.queryByText('Finished, but not verified')).not.toBeInTheDocument();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s declines the action without hiding the partial reader or claiming completion', async (mode) => {
  const work = await heldWork(mode);
  fireEvent.click(within(work.decision).getByRole('button', { name: /^(Don't allow|REJECT)$/ }));
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(retained(work.id)).toMatchObject({ lifecycle: 'live', content: { code: 'print("partial")', streaming: false, completion: 'declined' } });
  expect(screen.getByText('print("partial")')).toBe(work.reader);
  expect(screen.getByText(/action declined locally.*partial result/i)).toBeVisible();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s completes with replay-owned code, not the approval proposal or a basename guess', async (mode) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('code', { code: 'print("replayed")', language: 'python', filepath: 'src/gated_file.py' });
    replay.frame('done'); replay.end();
  });
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(retained(work.id).content).toMatchObject({ code: 'print("replayed")', language: 'python', filepath: 'src/gated_file.py', streaming: false });
  expect(retained(work.id).content?.completion).toBeUndefined();
  expect(retained(work.id).content?.verifyVerdict).toBeUndefined();
  expect(screen.getByText('print("replayed")')).toBe(work.reader);
  expect(work.reader.scrollTop).toBe(31);
  expect(screen.getByText('Finished, but not verified')).toBeVisible();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s distinguishes submitted permission from an actual replayed code stream', async (mode) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  const waiting = retained(work.id).content;
  const waitingNotice = screen.queryByText(/permission submitted.*waiting for the replay response/i);
  await act(async () => replay.frame('code_chunk', { code: 'print("replay partial")', language: 'python', filepath: 'src/gated_file.py' }));
  // Finish the controlled stream even on RED so no abandoned request survives
  // test cleanup. Capture the intermediate state before settlement.
  await act(async () => Promise.resolve());
  const streaming = retained(work.id).content;
  await act(async () => replay.end());
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(waiting).toMatchObject({ streaming: false, completion: 'awaiting-replay' });
  expect(waitingNotice).not.toBeNull();
  expect(streaming).toMatchObject({ code: 'print("replay partial")', streaming: true });
  expect(streaming?.completion).toBeUndefined();
  expect(retained(work.id).content).toMatchObject({ code: 'print("replay partial")', streaming: false, completion: 'incomplete' });
  expect(screen.getByText('print("replay partial")')).toBe(work.reader);
});

it('requires Stop before sending a new request during approval replay', async () => {
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'create next.py' } });
  fireEvent.keyDown(input, { key: 'Enter' });
  expect(input).toHaveValue('create next.py');
  expect(generatedRequests()).toHaveLength(2);
  fireEvent.click(screen.getByRole('button', { name: /^Stop$/ }));
  fireEvent.keyDown(input, { key: 'Enter' });
  const next = await stream('next');
  await act(async () => {
    replay.frame('code', { code: 'print("obsolete replay")', language: 'python', filepath: 'src/gated_file.py' });
    replay.frame('done'); replay.end();
    next.frame('code', { code: 'print("next")', language: 'python', filepath: 'next.py' });
    next.frame('done'); next.end();
  });
  await waitFor(() => expect(getTabStoreSnapshot().tabs.find((tab) => tab.content?.filepath === 'next.py')?.content?.streaming).toBe(false));
  expect(retained(work.id).content).toMatchObject({ code: 'print("partial")', streaming: false, completion: 'cancelled' });
  expect(screen.queryByText('print("obsolete replay")')).not.toBeInTheDocument();
  expect(screen.queryByText('Finished, but not verified')).not.toBeInTheDocument();
  expect(getTabStoreSnapshot().tabs.find((tab) => tab.content?.filepath === 'next.py')?.content?.code).toBe('print("next")');
});

it.each(['beginner', 'expert'] as const)('%s can stop the Local-only approval replay and recover its draft', async (mode) => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  const request = vi.mocked(fetch).mock.calls.find(([url, options]) =>
    String(url).endsWith('/api/generate/local') && JSON.parse(String(options?.body)).approvalTokens[0] === 'first-token');
  const stop = screen.getByRole('button', { name: /^Stop$/ });
  expect(stop).toHaveAccessibleDescription('Waiting for Local-only Work to resume.');
  await act(async () => {
    replay.frame('turn.started', { localOnly: true });
    replay.frame('text_chunk', { text: 'Unverified assumptions before proceeding: fixture only\n\nThe file starts with a short outline.\n```python\nprint("text snapshot")' });
    replay.frame('code_chunk', { code: 'print("latest partial")', language: 'python', filepath: 'src/gated_file.py' });
  });
  fireEvent.click(stop);
  expect(request?.[1]?.signal?.aborted).toBe(true);
  expect(retained(work.id).content).toMatchObject({ code: 'print("latest partial")', streaming: false, completion: 'cancelled' });
  const log = within(screen.getByRole('log', { name: 'Conversation with GAGOS' }));
  expect(log.getByText(/backend termination is unconfirmed/i)).toBeVisible();
  expect(log.getByText('Partial reply')).toBeVisible();
  expect(log.getByText('The file starts with a short outline.')).toBeVisible();
  expect(log.queryByText(/fixture only|text snapshot|latest partial/)).not.toBeInTheDocument();
  await act(async () => { replay.frame('human_required', permission('late-token')); replay.end(); });
  expect(getPendingApproval()).toBeNull();
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  const edit = screen.getByRole('button', { name: 'Edit original request: create gated_file.py' });
  fireEvent.change(input, { target: { value: 'Keep this unsent draft' } });
  expect(edit).toBeDisabled();
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.click(edit);
  expect(input).toHaveValue('create gated_file.py');
  expect(input).toHaveAccessibleDescription(/Work requests Local-only inference/);
  expect(generatedRequests()).toHaveLength(2);
});

it.each(['beginner', 'expert'] as const)('%s confirms the active Local-only replay and its retained file', async (mode) => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true, stopSupported: true, turn_id: stopTurnId });
    replay.frame('code_chunk', { code: 'print("retained")', language: 'python', filepath: 'src/gated_file.py' });
    replay.frame('text_chunk', { text: 'Received before the replay stopped.' });
  });
  fireEvent.click(screen.getByRole('button', { name: /^Stop$/ }));
  expect(await screen.findByRole('button', { name: 'Stopping' })).toBeDisabled();
  expect(stopRequests).toEqual(['POST']);
  await act(async () => {
    replay.frame('turn.stopped', { turn_id: stopTurnId, status: 'stopped' });
    replay.end();
  });
  expect(await screen.findByText('Stop confirmed.')).toBeVisible();
  expect(screen.getByText('Received before the replay stopped.')).toBeVisible();
  expect(screen.getByText('GAGOS stopped this run. Partial result retained.')).toBeVisible();
  expect(retained(work.id).content).toMatchObject({ code: 'print("retained")', completion: 'stopped' });
});

it.each([
  ['beginner', 'stream', 'src/gated_file.py', 'create', true],
  ['expert', 'readback', 'src/gated_file.py', 'create', true],
  ['expert', 'pending readback', 'src/gated_file.py', 'create', true],
  ['beginner', 'readback', 'src/other.py', 'create', false],
  ['expert', 'stream', 'src/gated_file.py', 'edit', false],
] as const)('%s matches the Stop write receipt from %s to this replay', async (mode, delivery, filepath, action, confirmed) => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('turn.started', { localOnly: true, stopSupported: true, turn_id: stopTurnId });
  });
  fireEvent.click(screen.getByRole('button', { name: /^Stop$/ }));
  expect(await screen.findByRole('button', { name: 'Stopping' })).toBeDisabled();
  const receipt = { turn_id: stopTurnId, status: 'stopped', approved_file_writes: [{ filepath, action }] };
  await act(async () => {
    if (delivery === 'stream') replay.frame('turn.stopped', receipt);
    else readStopReceipt = receipt;
    if (delivery === 'pending readback') interimStopReceipt = { turn_id: stopTurnId, status: 'stopping' };
    replay.end();
  });
  const log = within(screen.getByRole('log', { name: 'Conversation with GAGOS' }));
  if (confirmed) {
    expect(await log.findByText('Stop confirmed. File write confirmed for src/gated_file.py.')).toBeVisible();
  } else {
    expect(await log.findByText('Stop confirmed.')).toBeVisible();
    expect(log.queryByText(/File write confirmed/)).not.toBeInTheDocument();
  }
  expect(log.queryByText(/verification passed/i)).not.toBeInTheDocument();
  expect(log.getByRole('button', { name: 'Edit original request: create gated_file.py' })).toBeVisible();
  expect(stopRequests).toEqual(
    delivery === 'pending readback' ? ['POST', 'GET', 'GET'] : delivery === 'stream' ? ['POST'] : ['POST', 'GET'],
  );
  expect(generatedRequests()).toHaveLength(2);
});

it('cancels approval replay when Emergency Stop is observed before replay output arrives', async () => {
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  const request = vi.mocked(fetch).mock.calls.find(([url, options]) =>
    String(url).endsWith('/api/generate') && JSON.parse(String(options?.body)).approvalTokens[0] === 'first-token');
  await act(async () => { setEmergencyStopPresentation('engaged'); });
  expect(request?.[1]?.signal?.aborted).toBe(true);
  await act(async () => { replay.frame('code', { code: 'obsolete content' }); replay.frame('done'); replay.end(); });
  expect(retained(work.id).content).toMatchObject({ code: 'print("partial")', streaming: false, completion: 'cancelled' });
  expect(screen.queryByText('Finished, but not verified')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: /^Send$/ })).toBeDisabled();
});

it.each([[40, 248], [0, 0]])('restores the established conversation scroll behavior after closing replay work at %s', async (scrollTop, expected) => {
  localStorage.setItem('gagos-work-local-only', 'true');
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  fireEvent.click(screen.getByRole('button', { name: /^Stop$/ }));
  await act(async () => { replay.end(); });
  const scroll = document.getElementById('gagos-chat-context')!;
  Object.defineProperties(scroll, { scrollHeight: { value: 248 }, clientHeight: { value: 177 } });
  scroll.scrollTop = scrollTop;
  fireEvent.scroll(scroll);
  act(() => { closeWorkspace(work.id); });
  expect(scroll.scrollTop).toBe(expected);
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s admits permission hold immediately without waiting for HTTP EOF', async (mode) => {
  const work = await heldWork(mode, false);
  try {
    await waitFor(() => expect(retained(work.id).content).toMatchObject({ streaming: false, completion: 'awaiting-approval' }));
    expect(work.initial.cancellations()).toBe(1);
  } finally {
    await act(async () => work.initial.end());
  }
});

it('done settles the replay immediately and discards queued post-terminal code', async () => {
  const work = await heldWork('beginner');
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('code', { code: 'print("terminal")', language: 'python', filepath: 'src/gated_file.py' });
    replay.frame('done');
    replay.frame('code', { code: 'print("post-terminal")', language: 'python', filepath: 'src/gated_file.py' });
  });
  try {
    await waitFor(() => expect(retained(work.id).content).toMatchObject({ code: 'print("terminal")', streaming: false }));
    expect(replay.cancellations()).toBe(1);
    expect(screen.queryByText('print("post-terminal")')).not.toBeInTheDocument();
  } finally {
    await act(async () => replay.end());
  }
});

it('an old verified reader cannot supply completion or verification while the replay response is pending', async () => {
  const work = await heldWork('beginner');
  act(() => {
    const other = showContentSurface({ code: 'print("older verified")', language: 'python', filepath: 'older.py', streaming: false, verifyVerdict: 'pass' });
    focusMaterializedTab(other.id);
  });
  const heldFacts = beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot());
  const replay = await allow(work.decision);
  const pendingFacts = beingFactsFromStores(useMirrorStore.getState(), getTabStoreSnapshot());
  await act(async () => replay.end());
  expect(heldFacts.taskActivity).toBe('idle');
  expect(heldFacts.verification).toBe('unknown');
  expect(pendingFacts.taskActivity).toBe('awaiting-replay');
  expect(pendingFacts.verification).toBe('unknown');
});

it.each(['authorize', 'decline'])('a stale %s capability cannot replace the current visible decision', async (action) => {
  const work = await heldWork('beginner');
  let decision;
  await act(async () => {
    decision = action === 'authorize'
      ? await approvePendingApproval({ expectedToken: 'obsolete-token' })
      : await rejectPendingApproval('obsolete-token');
  });
  expect(decision).toMatchObject(action === 'authorize' ? { ok: false, paused: false } : { confirmed: false });
  expect(getPendingApproval()?.token).toBe('first-token');
  expect(work.decision).toBeVisible();
  expect(retained(work.id).content?.completion).toBe('awaiting-approval');
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s keeps replay-owned fenced text at terminal settlement instead of the proposal', async (mode) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => {
    replay.frame('text_chunk', { text: '```python\nprint("text replay")\n```' });
    replay.frame('done'); replay.end();
  });
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(retained(work.id).content).toMatchObject({ code: 'print("text replay")', language: 'python', filepath: 'src/gated_file.py', streaming: false });
  expect(retained(work.id).content?.completion).toBeUndefined();
  expect(screen.getByText('print("text replay")')).toBe(work.reader);
  expect(work.reader.scrollTop).toBe(31);
  expect(screen.queryByText('print("proposal")')).not.toBeInTheDocument();
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s keeps the code snapshot admitted immediately before permission, including after decline', async (mode) => {
  const work = await heldWork(mode, true, 'code');
  expect(retained(work.id).content).toMatchObject({ code: 'print("partial")', filepath: 'src/gated_file.py', streaming: false, completion: 'awaiting-approval' });
  fireEvent.click(within(work.decision).getByRole('button', { name: /^(Don't allow|REJECT)$/ }));
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(retained(work.id)).toMatchObject({ lifecycle: 'live', content: { code: 'print("partial")', streaming: false, completion: 'declined' } });
  expect(screen.getByText('print("partial")')).toBe(work.reader);
  expect(work.reader.scrollTop).toBe(31);
});

it.each<ExperienceMode>(['beginner', 'expert'])('%s does not promote a proposed file when the completed replay supplies no artifact', async (mode) => {
  const work = await heldWork(mode);
  const replay = await allow(work.decision);
  await act(async () => { replay.frame('done'); replay.end(); });
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  expect(retained(work.id).content).toMatchObject({ code: 'print("partial")', streaming: false, completion: 'incomplete' });
  expect(screen.getByText('print("partial")')).toBe(work.reader);
  expect(screen.queryByText('print("proposal")')).not.toBeInTheDocument();
  expect(screen.queryByText('Finished, but not verified')).not.toBeInTheDocument();
});
