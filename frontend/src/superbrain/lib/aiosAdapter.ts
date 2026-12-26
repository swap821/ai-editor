/**
 * aiosAdapter — binds the superbrain's nervous system to the REAL GAGOS backend.
 *
 * Everything the demo used to fake now has a true source:
 *   - the command bar streams a real supervised turn (POST /api/generate,
 *     SSE) and every frame becomes a cognition event — tool calls dispatch
 *     agents, verifier verdicts light the cortex, a human_required pause
 *     publishes 'approval-required' (the organism holds its breath);
 *   - the pheromone map (GET /api/v1/development/trails) and development
 *     metrics feed the HUD's intake channels and fire 'knowledge-acquired'
 *     when a real trail is genuinely reinforced.
 *
 * Fault-isolated by design: if the backend is unreachable the adapter says
 * so honestly on the bus and the demo's idle imagination carries on. No
 * listener, poller, or stream error can break the render loop.
 */

import { ensureSession } from './sessionId';
import { resetSwarmHUD } from './swarmHUDStore';
import { AIOS_BASE, FETCH_CREDENTIALS, authHeaders } from './aiosHttp';
import { pendingApproval, pendingApprovalRevision, setPendingApprovalState } from './pendingApprovalStore';
export { __resetAiosAdapterForTests, answerFactProposal, approveFactProposal, fetchFactGraph, fetchGagosBrief, fetchHiringProposals, fetchMaintenanceFindings, fetchMaintenanceScans, fetchOnboardingState, fetchOperatorModel, fetchPendingFacts, fetchSkills, getAutonomy, getKnownTrails, getLastTelemetry, getLinkState, pollOnce, previewIntent, rejectFactProposal, startAiosPolling, subscribeTelemetry, trailLabel } from './aiosPolling';
export type { AiosTelemetry, AutonomySnapshot, FactEdge, FactProposal, GagosBrief, IntentPreview, OnboardingState, OperatorModel, ProposalResolution, TelemetryListener, TrailRow } from './aiosPolling';
export { getPendingApproval, subscribePendingApproval } from './pendingApprovalStore';
export { AIOS_BASE } from './aiosHttp';


export function humanizeRedactionMarkers(text: string | null | undefined): string {
  if (!text) return text as string;
  return text.replace(BACKEND_REDACTION_MARKER_RE, '(a sensitive value was withheld)');
}

export const LOCAL_SECURITY_WARMUP_MESSAGE = 'The local security check is warming up. Try again in a moment.';
export const LOCAL_MODEL_INVENTORY_UNAVAILABLE = 'local_model_inventory_unavailable';
export const OPERATOR_SESSION_REQUIRED = 'operator_session_required';
const REJECTION_CODE_HEADER = 'X-AIOS-Rejection-Code';

export function localConversationRateNotice(seconds?: number): string {
  const wait = seconds === undefined ? 'a moment' : `about ${seconds} ${seconds === 1 ? 'second' : 'seconds'}`;
  return `Too many requests in this conversation. Wait ${wait}, then retry.`;
}
// Backend redaction markers (secret scanner / privacy filter) arrive as literal
// "[SENSITIVE: <id>]" (and sibling "[... REDACTED]") tokens. This is the ONE
// shared source pattern — GagosChrome's chip renderer imports it directly
// rather than keeping its own copy. It carries the /g flag, which is safe for
// String.prototype.split()/.replace() (today's two call sites; neither touches
// lastIndex) but NOT safe to share across a future .test()/.exec() caller in a
// loop — a stateful /g regex's lastIndex persists on the object between calls.
// Any future consumer needing test()/exec() semantics must clone this constant
// via `new RegExp(...)` first rather than calling test()/exec() on it directly.
export const BACKEND_REDACTION_MARKER_RE =
  /\[(?:SENSITIVE:\s*[^\]]*|CREDENTIAL REDACTED|PATH REDACTED|FILE CONTENT REDACTED[^\]]*)\]/g;



async function sessionBodyFields(): Promise<Record<string, string>> {
  const session = await ensureSession();
  return session.bodySessionId ? { sessionId: session.bodySessionId } : {};
}

// ---------------------------------------------------------------- directives

export interface DirectiveResult {
  /** The stream completed (done frame) or paused for approval. */
  ok: boolean;
  /** The turn paused on a human_required frame — approval is pending. */
  paused: boolean;
  /** Final synthesized answer text (possibly empty when paused/offline). */
  answer: string;
  routeError?: string;
  /** The backend's own reason from this turn's error frame, when it sent one. */
  failureText?: string;
  /** Recognized Local-only refusal or terminal failure. */
  localFailureCode?: 'model_no_output' | 'model_timeout' | 'model_out_of_memory' | 'agent_loop' | 'approved_write_blocked'
    | 'approval_deferred' | 'security_encoder_busy' | 'reauthentication_required' | 'conversation_rate_limited'
    | typeof LOCAL_MODEL_INVENTORY_UNAVAILABLE | typeof OPERATOR_SESSION_REQUIRED;
  retryAfterSeconds?: number;
  /** Ollama model reported to have produced output on this completed Local-only turn. */
  localModel?: string;
  /** This completed Local-only replay reported a write matching its pending decision. */
  approvedWriteConfirmed?: true;
  /** Latest code from THIS request, not the shared legacy visualization cache. */
  emittedCode?: { code: string; language: string; filepath: string };
}

export interface SseFrame {
  event: string;
  data: Record<string, unknown>;
}

export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseFrame> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let event = '';
  let dataLines: string[] = [];
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let newline = buffer.indexOf('\n');
      while (newline >= 0) {
        const line = buffer.slice(0, newline).replace(/\r$/, '');
        buffer = buffer.slice(newline + 1);
        newline = buffer.indexOf('\n');
        if (line === '') {
          if (event) {
            let data: Record<string, unknown> = {};
            try {
              data = JSON.parse(dataLines.join('\n') || '{}');
            } catch {
              // Malformed frame: surface nothing rather than break the stream.
            }
            yield { event, data };
          }
          event = '';
          dataLines = [];
        } else if (line.startsWith('event:')) {
          event = line.slice('event:'.length).trim();
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice('data:'.length).trim());
        }
      }
    }
  } finally {
    // Terminal consumer return also owns cleanup. Do not wait for transport
    // cancellation to acknowledge an already admitted terminal frame; this is
    // local reader disposal, never a backend execution-stop receipt.
    void reader.cancel().catch(() => { /* An errored transport may already be closed. */ });
    reader.releaseLock();
  }
}



/** A pause the operator must resolve: the server-issued capability plus
 *  everything needed to judge it (the diff IS the decision surface). */
export interface PendingApproval {
  /** The backend confirmed the paused turn uses Local-only inference. */
  localOnly?: boolean;
  /** A pre-admission retry kept this exact permission available. */
  retryNotice?: string;
  token: string;
  /** The directive whose replay redeems the token. */
  prompt: string;
  /** Plain-language ask, e.g. "Approval required to create x.py". */
  summary: string;
  explanation: string;
  /** Unified diff for writes; empty for command approvals. */
  diff: string;
  /** The exact command, when the ask is a command. */
  command: string;
  /** Public URL when the ask is a browse fetch. */
  url: string;
  /** What kind of action is being authorized. */
  kind: 'create' | 'edit' | 'command' | 'browse' | 'other';
  /** Target file for write approvals (empty for commands / browse). */
  filepath: string;
  /** The full proposed file content for a CREATE (empty for edits/commands —
   *  edits carry only the unified `diff`). Lets a consumer (e.g. the forge
   *  editor) show the mind's ACTUAL proposed write, not a sample file. */
  content: string;
}

function captureApproval(text: string, data: Record<string, unknown>, localOnly: boolean): void {
  const input = (data.input ?? {}) as Record<string, unknown>;
  const commands = Array.isArray(input.commands) ? input.commands : [];
  // The backend names the exact target: creations carry {filepath, content},
  // edits carry the structured edit triple. Surface it so the panel can
  // title the decision precisely.
  const creations = Array.isArray(input.creations) ? input.creations : [];
  const edits = Array.isArray(input.edits) ? input.edits : [];
  const firstPath = (rows: unknown[]): string => {
    const head = (rows[0] ?? {}) as Record<string, unknown>;
    return String(head.filepath ?? head.path ?? '');
  };
  const firstContent = (rows: unknown[]): string => {
    const head = (rows[0] ?? {}) as Record<string, unknown>;
    return String(head.content ?? '');
  };
  const rawCommand = commands.length > 0 ? String(commands[0]) : '';
  const isBrowse = rawCommand.startsWith('browse ');
  const kind: PendingApproval['kind'] =
    creations.length > 0 ? 'create' : edits.length > 0 ? 'edit' : isBrowse ? 'browse' : commands.length > 0 ? 'command' : 'other';
  setPendingApprovalState({
    ...(localOnly || data.localOnly === true ? { localOnly: true } : {}),
    token: String(input.approvalToken ?? ''),
    prompt: text,
    summary: String(data.text ?? 'Approval required'),
    explanation: String(input.explanation ?? ''),
    diff: String(input.diff ?? ''),
    command: isBrowse ? '' : rawCommand,
    url: isBrowse ? rawCommand.slice(7).trim() : '',
    kind,
    filepath: kind === 'create' ? firstPath(creations) : kind === 'edit' ? firstPath(edits) : '',
    content: kind === 'create' ? firstContent(creations) : '',
  });
}

/** Swarm opt-in (the command bar's toggle). Module singleton — like the
 *  pending-approval state — so approval REPLAYS (streamTurn with tokens)
 *  inherit the operator's current choice instead of silently dropping the
 *  colony mid-turn. LAB-SYNC: this block + the `swarm` body field + the
 *  `plan` SSE case below must be mirrored into the lab before `npm run port`. */
let swarmMode = false;

export function setSwarmMode(enabled: boolean): void {
  swarmMode = enabled;
}

export function getSwarmMode(): boolean {
  return swarmMode;
}

interface LocalWorkControl {
  onStopAvailable?: (turnId: string) => void;
  onStopped?: (turnId: string, approvedWriteConfirmed: boolean) => void;
  onStopStreamLost?: (turnId: string) => Promise<void>;
}

type ApprovedWriteTarget = Pick<PendingApproval, 'kind' | 'filepath'>;
type LocalStopReceipt = {
  status: 'stopping' | 'stopped' | 'paused' | 'finished' | 'unconfirmed';
  approvedWriteConfirmed?: true;
  operatorSessionRequired?: true;
};

function needsOperatorSession(code: string | null, detail: unknown): boolean {
  return code === OPERATOR_SESSION_REQUIRED
    || (code === null && detail === 'authenticated operator session required');
}

function matchesApprovedWrite(writes: unknown, approval?: ApprovedWriteTarget): boolean {
  return Boolean(
    approval?.filepath && (approval.kind === 'create' || approval.kind === 'edit')
    && Array.isArray(writes) && writes.some((write: unknown) =>
      write !== null && typeof write === 'object'
      && 'filepath' in write && write.filepath === approval.filepath
      && 'action' in write && write.action === approval.kind),
  );
}

async function fetchLocalTurnStop(
  turnId: string, signal: AbortSignal, method: 'GET' | 'POST', approval?: ApprovedWriteTarget,
): Promise<LocalStopReceipt> {
  const response = await fetch(`${AIOS_BASE}/api/generate/local/${encodeURIComponent(turnId)}/stop`, {
    method, credentials: FETCH_CREDENTIALS, headers: authHeaders(), redirect: 'error', cache: 'no-store', signal,
  });
  if (response.status === 401) {
    const rejection = await response.json().catch(() => null);
    return needsOperatorSession(response.headers.get(REJECTION_CODE_HEADER), rejection?.detail)
      ? { status: 'unconfirmed', operatorSessionRequired: true }
      : { status: 'unconfirmed' };
  }
  if (!response.ok) return { status: 'unconfirmed' };
  const receipt = await response.json();
  if (receipt?.turn_id !== turnId) return { status: 'unconfirmed' };
  const approvedWriteConfirmed = matchesApprovedWrite(receipt.approved_file_writes, approval) ? true : undefined;
  switch (receipt.status) {
    case 'stopping':
      if (response.status === (method === 'POST' ? 202 : 200)) {
        return { status: 'stopping', approvedWriteConfirmed };
      }
      break;
    case 'stopped':
    case 'paused':
    case 'finished':
    case 'unconfirmed':
      if (response.status === 200) return { status: receipt.status, approvedWriteConfirmed };
      break;
  }
  return { status: 'unconfirmed' };
}

export function requestLocalTurnStop(turnId: string, signal: AbortSignal, approval?: ApprovedWriteTarget) {
  return fetchLocalTurnStop(turnId, signal, 'POST', approval);
}

export function readLocalTurnStop(turnId: string, signal: AbortSignal, approval?: ApprovedWriteTarget) {
  return fetchLocalTurnStop(turnId, signal, 'GET', approval);
}

async function streamTurn(
  text: string,
  tokens: string[],
  signal?: AbortSignal,
  onChunk?: (answer: string) => void,
  onCodeChunk?: (code: string, language: string, filepath?: string) => void,
  localOnly = false,
  control?: LocalWorkControl,
  approval?: ApprovedWriteTarget,
): Promise<DirectiveResult> {
  let answer = '';
  let paused = false;
  let completed = false;
  let routeConfirmed = !localOnly;
  let controlledTurnId: string | undefined;
  let reportedError = false;
  let failureText = '';
  let emittedCode: DirectiveResult['emittedCode'];
  const confirmedWrite = (writes: unknown) => localOnly && matchesApprovedWrite(writes, approval);
  const checkAborted = () => {
    if (signal?.aborted) throw Object.assign(new Error('Turn aborted by operator'), { name: 'AbortError' });
  };
  try {
    const sessionFields = await sessionBodyFields();
    checkAborted();
    const response = await fetch(`${AIOS_BASE}/api/generate${localOnly ? '/local' : ''}`, {
      method: 'POST',
      signal,
      credentials: FETCH_CREDENTIALS,
      ...(localOnly ? { redirect: 'error' } : {}),
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({
        messages: [{ role: 'user', content: [{ text }] }],
        modelId: 'auto',
        ...sessionFields,
        approvalTokens: tokens,
        ...(localOnly ? { continueLocalConversation: true } : {}),
        ...(swarmMode ? { swarm: true } : {}),
      }),
    });
    checkAborted();
    if (response.status === 401 || response.status === 403
      || (localOnly && (response.status === 429 || response.status === 503))) {
      const code = response.headers.get(REJECTION_CODE_HEADER);
      const rejection = await response.json().catch(() => null);
      checkAborted();
      // The exact legacy text is for older backends without a refusal header.
      if (response.status === 401 && needsOperatorSession(code, rejection?.detail)) {
        return { ok: false, paused: false, answer: '', localFailureCode: OPERATOR_SESSION_REQUIRED };
      }
      if (response.status === 403 && (code === 'reauthentication_required'
        || (code === null && rejection?.detail === 'recent strong Human Sovereign re-authentication required'))) {
        return { ok: false, paused: false, answer: '', localFailureCode: 'reauthentication_required' };
      }
      if (response.status === 429 && (code === 'conversation_rate_limited'
        || (code === null && typeof rejection?.detail === 'string'
          && rejection.detail.startsWith('Too many conversation turns; slow down.')))) {
        const hint = response.headers.get('Retry-After');
        const seconds = hint && /^\d+$/.test(hint) ? Number(hint) : undefined;
        return {
          ok: false, paused: false, answer: '', localFailureCode: 'conversation_rate_limited',
          retryAfterSeconds: seconds !== undefined && Number.isSafeInteger(seconds) && seconds > 0 ? seconds : undefined,
        };
      }
      if (response.status === 503 && rejection?.detail?.code === 'security_encoder_busy') {
        return { ok: false, paused: false, answer: '', localFailureCode: 'security_encoder_busy' };
      }
    }
    if (!response.ok || !response.body) {
      throw new Error(`backend responded ${response.status}`);
    }
    for await (const frame of readSse(response.body)) {
      // Fetch can already have buffered frames when the operator cancels.
      // Local abort is an admission boundary, not a backend-stop receipt.
      checkAborted();
      if (!routeConfirmed) {
        if (frame.event !== 'turn.started' || frame.data.localOnly !== true) {
          throw new Error('Backend did not confirm the requested Local-only Work route');
        }
        routeConfirmed = true;
        if (frame.data.stopSupported === true && typeof frame.data.turn_id === 'string'
            && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(frame.data.turn_id)) {
          controlledTurnId = frame.data.turn_id;
          control?.onStopAvailable?.(controlledTurnId);
        }
      }
      switch (frame.event) {
        case 'turn.stopped':
          if (controlledTurnId && frame.data.turn_id === controlledTurnId && frame.data.status === 'stopped') {
            control?.onStopped?.(controlledTurnId, confirmedWrite(frame.data.approved_file_writes));
            return { ok: false, paused: false, answer, ...(emittedCode ? { emittedCode } : {}) };
          }
          break;
        case 'text_chunk':
          answer += String(frame.data.text ?? '');
          onChunk?.(answer);
          break;
        case 'human_required':
          paused = true;
          captureApproval(text, frame.data, localOnly);
          return { ok: true, paused, answer, ...(emittedCode ? { emittedCode } : {}) };
        case 'code_chunk': {
          const code = String(frame.data.code ?? '');
          const language = String(frame.data.language ?? 'text');
          emittedCode = { code, language, filepath: String(frame.data.filepath ?? '') || emittedCode?.filepath || '' };
          lastEmittedCode = emittedCode;
          onCodeChunk?.(code, language, emittedCode.filepath);
          break;
        }
        case 'code': {
          const code = String(frame.data.code ?? '');
          const language = String(frame.data.language ?? 'text');
          emittedCode = { code, language, filepath: String(frame.data.filepath ?? '') || emittedCode?.filepath || '' };
          lastEmittedCode = emittedCode;
          break;
        }
        case 'done': {
          completed = true;
          const approvedWriteConfirmed = confirmedWrite(frame.data.approved_file_writes);
          const servedModelId = frame.data.served_model_id;
          const localModel = localOnly && frame.data.model_produced_output === true && typeof servedModelId === 'string'
            ? /^ollama\.([a-zA-Z0-9][a-zA-Z0-9._:/-]*)$/.exec(servedModelId)?.[1]
            : undefined;
          return {
            ok: completed, paused: false, answer,
            ...(emittedCode ? { emittedCode } : {}),
            ...(approvedWriteConfirmed ? { approvedWriteConfirmed: true } : {}),
            ...(localModel ? { localModel } : {}),
          };
        }
        case 'error': {
          const code = frame.data.code;
          reportedError = true;
          const approvedWriteConfirmed = confirmedWrite(frame.data.approved_file_writes);
          const localFailureCode = localOnly && (code === 'model_no_output' || code === 'model_timeout'
            || code === 'model_out_of_memory'
            || code === LOCAL_MODEL_INVENTORY_UNAVAILABLE
            || code === 'agent_loop' || code === 'approved_write_blocked'
            || code === 'approval_deferred') ? code : undefined;
          if (localFailureCode || approvedWriteConfirmed) {
            return {
              ok: false, paused: false, answer,
              ...(localFailureCode ? { localFailureCode } : {}),
              ...(approvedWriteConfirmed ? { approvedWriteConfirmed: true } : {}),
              ...(emittedCode ? { emittedCode } : {}),
            };
          }
          failureText = typeof frame.data.text === 'string' ? frame.data.text.trim().slice(0, 300) : '';
          throw new Error(failureText || 'the backend reported an error');
        }
        default:
          break;
      }
    }
    checkAborted();
    if (controlledTurnId) await control?.onStopStreamLost?.(controlledTurnId);
    // The SSE connection closing is not itself proof the turn finished --
    // only a real terminal frame ('done') or a legitimate pause
    // ('human_required') is. A drop with neither (backend crash, proxy
    // timeout, network failure) must never be reported as success, even
    // when partial text already streamed.
    return { ok: completed || paused, paused, answer, ...(emittedCode ? { emittedCode } : {}) };
  } catch (err) {
    if (signal?.aborted || (err instanceof Error && err.name === 'AbortError')) {
      throw Object.assign(new Error('Turn aborted by operator'), { name: 'AbortError' });
    }
    if (controlledTurnId && !reportedError) await control?.onStopStreamLost?.(controlledTurnId);
    
    return {
      ok: false, paused: false, answer, ...(emittedCode ? { emittedCode } : {}),
      ...(failureText ? { failureText } : {}),
      ...(localOnly && !routeConfirmed ? { routeError: 'Local-only Work could not start. Check the backend and installed local model, then retry.' } : {}),
    };
  }
}



/** Stream one REAL supervised turn through GAGOS and narrate it on the bus. */
export async function sendDirective(
  text: string,
  signal?: AbortSignal,
  onChunk?: (answer: string) => void,
  onCodeChunk?: (code: string, language: string, filepath?: string) => void,
  localOnly = false,
  control?: LocalWorkControl,
): Promise<DirectiveResult> {
  setPendingApprovalState(null);
  resetSwarmHUD();
  return streamTurn(text, [], signal, onChunk, onCodeChunk, localOnly, control);
}

export function sendLocalDirective(
  text: string,
  signal?: AbortSignal,
  onChunk?: (answer: string) => void,
  onCodeChunk?: (code: string, language: string, filepath?: string) => void,
  control?: LocalWorkControl,
): Promise<DirectiveResult> {
  return sendDirective(text, signal, onChunk, onCodeChunk, true, control);
}

/** Stream one CONVERSATIONAL turn through the GAGOS voice mind (POST
 *  /api/v1/chat) and narrate it on the bus. This is the spoken channel: it is a
 *  DIRECTIVE/conversation, never consent — the endpoint runs NO tools and has NO
 *  approval mechanism, so a spoken word can never redeem an approval token (a
 *  spoken "yes" cannot authorize anything; the agentic forge stays on the typed
 *  sendDirective path). Reuses the adapter's base/auth/shared-session + SSE
 *  reader, and publishes ONLY existing cognition events (directive on send, the
 *  real route, synthesis on done) so the brain reacts through its current
 *  handlers and the conversation organs refresh — no new scene wiring. `onChunk`
 *  reports the reply as it streams; resolves with the full reply or throws on a
 *  transport/backend error (callers surface it honestly, never a fake reply). */

/** Organ 30: the six states `classify_human_state()` can guess. Advisory only
 *  — never gates or authorizes anything (the backend pins `grants_authority:
 *  false` on every hypothesis). */
export type HumanState =
  | 'frustrated'
  | 'rushed'
  | 'decisive'
  | 'uncertain'
  | 'exploratory'
  | 'neutral';

export interface HumanStateHypothesis {
  turnId: string;
  state: HumanState;
  confidence: number;
  visibleReason: string;
}

export async function sendVoiceTurn(
  transcript: string,
  opts: {
    onChunk?: (reply: string) => void;
    onHumanState?: (hypothesis: HumanStateHypothesis) => void;
    signal?: AbortSignal;
    modelId?: string;
  } = {},
): Promise<string> {
  const text = transcript.trim();
  if (!text) return '';

  let reply = '';
  const { signal, modelId } = opts;
  const assertActive = () => {
    if (signal?.aborted) throw Object.assign(new Error('Turn aborted by operator'), { name: 'AbortError' });
  };
  try {
    assertActive();
    const sessionFields = await sessionBodyFields();
    assertActive();
    const response = await fetch(`${AIOS_BASE}/api/v1/chat`, {
      method: 'POST',
      signal,
      credentials: FETCH_CREDENTIALS,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ transcript: text, modelId, ...sessionFields }),
    });
    if (signal?.aborted) {
      void response.body?.cancel().catch(() => { /* Native fetch may already have retired the body. */ });
      assertActive();
    }
    if (!response.ok || !response.body) {
      throw new Error(`voice backend responded ${response.status}`);
    }
    for await (const frame of readSse(response.body)) {
      // Buffered frames can outlive abort, even when transport ignores it.
      // Admit no text, hypothesis or terminal state from that generation.
      assertActive();
      const data = frame.data as Record<string, unknown>;
      if (frame.event === 'text_chunk') {
        reply += String(data.text ?? '');
        opts.onChunk?.(reply);
      } else if (frame.event === 'human_state') {
        const state = data.state;
        const turnId = data.turn_id;
        if (typeof state === 'string' && typeof turnId === 'string') {
          opts.onHumanState?.({
            turnId,
            state: state as HumanState,
            confidence: typeof data.confidence === 'number' ? data.confidence : 0,
            visibleReason:
              typeof data.visible_reason === 'string' ? data.visible_reason : '',
          });
        }
      } else if (frame.event === 'route' && typeof data.model === 'string' && data.model) {
        // (route event handled by aiosMirror)
      } else if (frame.event === 'error') {
        throw new Error(String(data.text ?? 'The voice mind could not answer.'));
      } else if (frame.event === 'done') {
        // Terminal admission, not TCP EOF, settles the reply and disposes the
        // reader through readSse's finally. Later frames cannot extend it.
        return reply;
      }
    }

    throw new Error('The response was interrupted before completion.');
  } catch (err) {
    if (signal?.aborted || (err instanceof Error && err.name === 'AbortError')) {
      throw Object.assign(new Error('Turn aborted by operator'), { name: 'AbortError' });
    }
    
    throw err;
  }
}

/** Organ 30: record a real correction for one turn's `human_state` guess.
 *  The frame has carried `user_correctable: true` since it shipped; this is
 *  the first real place to exercise it. Never authoritative — corrects only
 *  the durable ground-truth record, never re-classifies or changes the
 *  reply already given. Resolves `false` (not a throw) on any transport or
 *  server failure — a failed correction is a soft, retryable UI concern,
 *  never worth breaking the conversation over. */
export async function correctHumanState(
  turnId: string,
  correctedState: HumanState,
): Promise<boolean> {
  try {
    const sessionFields = await sessionBodyFields();
    const response = await fetch(`${AIOS_BASE}/api/v1/chat/human-state/correct`, {
      method: 'POST',
      credentials: FETCH_CREDENTIALS,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ turnId, correctedState, ...sessionFields }),
    });
    return response.ok;
  } catch {
    return false;
  }
}

export interface HumanStateAccuracyReport {
  totalCorrected: number;
  agreements: number;
  accuracy: number | null;
  byState: Record<string, { total: number; agreements: number }>;
}

/** Organ 30: the classifier's real measured accuracy against every
 *  correction recorded so far. Resolves `null` (not a throw) on any
 *  transport failure — this is a diagnostic read, never worth breaking a
 *  caller over. */
export async function getHumanStateAccuracy(): Promise<HumanStateAccuracyReport | null> {
  try {
    const response = await fetch(`${AIOS_BASE}/api/v1/chat/human-state/accuracy`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!response.ok) return null;
    const data = (await response.json()) as Record<string, unknown>;
    return {
      totalCorrected: Number(data.total_corrected ?? 0),
      agreements: Number(data.agreements ?? 0),
      accuracy: typeof data.accuracy === 'number' ? data.accuracy : null,
      byState: (data.by_state as HumanStateAccuracyReport['byState']) ?? {},
    };
  } catch {
    return null;
  }
}

/** POST audio to local STT backend. Returns transcribed text. */
export async function transcribeAudio(
  audioBlob: Blob,
  opts: { signal?: AbortSignal; language?: string } = {},
): Promise<{ text: string; language: string; confidence: number }> {
  const form = new FormData();
  form.append('file', audioBlob, 'recording.wav');
  if (opts.language) form.append('language', opts.language);
  const response = await fetch(`${AIOS_BASE}/api/v1/voice/transcribe`, {
    method: 'POST',
    signal: opts.signal,
    credentials: FETCH_CREDENTIALS,
    headers: authHeaders(),
    body: form,
  });
  if (!response.ok) throw new Error(`STT backend responded ${response.status}`);
  return response.json();
}

/** POST text to local TTS backend. Returns audio ArrayBuffer (WAV). */
export async function speakText(
  text: string,
  opts: { voice?: string; signal?: AbortSignal } = {},
): Promise<ArrayBuffer> {
  const response = await fetch(`${AIOS_BASE}/api/v1/voice/speak`, {
    method: 'POST',
    signal: opts.signal,
    credentials: FETCH_CREDENTIALS,
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ text, voice: opts.voice }),
  });
  if (!response.ok) throw new Error(`TTS backend responded ${response.status}`);
  return response.arrayBuffer();
}

/** The operator authorizes: redeem the capability by replaying the turn with
 *  the server-issued token. The replay may pause again on the NEXT caution
 *  action — a fresh PendingApproval is captured and the panel continues. */
export interface DirectiveReplayOptions extends LocalWorkControl {
  /** Bind a visible decision to its server-issued capability, never a newer ask. */
  expectedToken?: string;
  signal?: AbortSignal;
  onChunk?: (answer: string) => void;
  onCodeChunk?: (code: string, language: string, filepath?: string) => void;
}

export async function approvePendingApproval(options: DirectiveReplayOptions = {}): Promise<DirectiveResult> {
  const pending = pendingApproval;
  if (!pending?.token || (options.expectedToken !== undefined && options.expectedToken !== pending.token)) {
    return { ok: false, paused: false, answer: '' };
  }
  const replayRevision = setPendingApprovalState(null);
  const result = await streamTurn(pending.prompt, [pending.token], options.signal, options.onChunk, options.onCodeChunk,
    pending.localOnly === true, options, { kind: pending.kind, filepath: pending.filepath });
  const retryNotice = result.localFailureCode === 'security_encoder_busy' ? LOCAL_SECURITY_WARMUP_MESSAGE
    : result.localFailureCode === 'conversation_rate_limited' ? localConversationRateNotice(result.retryAfterSeconds)
      : undefined;
  if (retryNotice && !options.signal?.aborted && pendingApprovalRevision === replayRevision) {
    setPendingApprovalState({ ...pending, retryNotice });
    return { ...result, paused: true };
  }
  return result;
}

/** The operator declines: the rejection is recorded through the real
 *  endpoint (audited server-side) and the organism stands down. The
 *  capability token is discarded locally either way (the decline is always
 *  safe -- nothing gets authorized), but `confirmed` tells the caller
 *  whether the server actually acknowledged the decision, so an
 *  unreachable backend can be narrated honestly as unconfirmed instead of
 *  silently reported the same as a confirmed decline. */
export async function rejectPendingApproval(expectedToken?: string): Promise<{ confirmed: boolean }> {
  const pending = pendingApproval;
  if (!pending?.token || (expectedToken !== undefined && expectedToken !== pending.token)) {
    return { confirmed: false };
  }
  setPendingApprovalState(null);
  let confirmed = false;
  try {
    const sessionFields = await sessionBodyFields();
    const response = await fetch(`${AIOS_BASE}/api/v1/approval/req`, {
      method: 'POST',
      credentials: FETCH_CREDENTIALS,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({
        approvalToken: pending.token,
        ...(pending.command ? { command: pending.command } : {}),
        ...sessionFields,
        approve: false,
      }),
    });
    if (response.ok) {
      const result = (await response.json()) as { decision?: string };
      confirmed = result.decision === 'rejected';
    }
  } catch {
    // The token simply expires unredeemed; the visual still stands down.
  }
  return { confirmed };
}

/** The operator cancelled the turn while an approval slab was showing.
 *  The surface retracts immediately; the server token is left to expire
 *  (a rejected call would race the operator's intent and is unnecessary). */
export function cancelPendingApproval(): void {
  const pending = pendingApproval;
  if (!pending) return;
  setPendingApprovalState(null);
  
}

/** The brain's most-recent emitted code artifact (the `code` SSE frame), captured
 *  so the forge can show what it actually wrote (was previously discarded). Null
 *  until the first emission this session. */
let lastEmittedCode: { code: string; language: string; filepath: string } | null = null;

export function getLastEmittedCode(): { code: string; language: string; filepath: string } | null {
  return lastEmittedCode;
}
