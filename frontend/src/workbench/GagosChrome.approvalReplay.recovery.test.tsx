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
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
  return input;
}
async function submitLocalWork(mode: ExperienceMode) {
  const input = await startLocalWork(mode);
  return { input, initial: await stream('initial') };
}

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
