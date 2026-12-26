import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
  __resetAiosAdapterForTests,
  approvePendingApproval,
  getPendingApproval,
  rejectPendingApproval,
} from '../superbrain/lib/aiosAdapter';
import {
  __resetTabStoreForTests,
  closeWorkspace,
  focusMaterializedTab,
  getTabStoreSnapshot,
  setMaterializedTabLifecycle,
  showContentSurface,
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
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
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
