import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { __resetAiosAdapterForTests, getPendingApproval } from '../superbrain/lib/aiosAdapter';
import {
  __resetTabStoreForTests,
  focusMaterializedTab,
  getTabStoreSnapshot,
  setMaterializedTabLifecycle,
} from '../superbrain/lib/tabStore';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { setConversationPhase } from '../superbrain/lib/conversationPhaseBus';
import { beingFactsFromStores } from '../livingMirror/being/presentationFromStores';
import { EXPERIENCE_MODE_STORAGE_KEY, type ExperienceMode } from '../livingMirror/experienceMode';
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
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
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
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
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
