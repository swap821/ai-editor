/**
 * The backend poll: trails, telemetry, autonomy and the metrics the being shows, and the poller that keeps them live.
 *
 * Moved verbatim out of aiosAdapter.ts on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. aiosAdapter.ts re-exports
 * what it exported before, so every importer is unchanged.
 */
import { AIOS_BASE, FETCH_CREDENTIALS, authHeaders } from './aiosHttp';
import { __resetSessionForTests } from './sessionId';
import { setPendingApprovalState } from './pendingApprovalStore';
import { setMetricBases, setMetricLink } from './metricsStore';
import { parseSkills, type SkillContract } from '../../livingMirror/contracts';
import { sendGuardedCommand, type CommandResult } from '../../livingMirror/commands';
import { readResource } from '../../livingMirror/resource';

// -------------------------------------------------------- trails + metrics

export interface TrailRow {
  skill_id: number;
  goal_pattern: string;
  status: string;
  quarantined: boolean;
  success_count: number;
  reuse_success_count: number;
  failure_count: number;
  reuse_failure_count: number;
  strength: number;
  freshness: number;
}

interface TrailMapResponse {
  trails?: TrailRow[];
  summary?: { verified: number; candidate: number; quarantined: number; superseded: number };
}

/** One successful poll's worth of REAL system truth — everything the HUD
 *  shows about link/latency/trails/metrics flows from this snapshot. */
export interface AiosTelemetry {
  link: boolean;
  latencyMs: number;
  trails: number;
  verified: number;
  candidate: number;
  quarantined: number;
  superseded: number;
  tasks: number;
  lessons: number;
  repeatedMistakes: number;
  blockedActions: number;
  interventionRate: number;
  avgToolCalls: number;
  /** Audit hash-chain status (sampled every few polls): true = intact,
   *  false = TAMPER, null = not yet checked / unavailable. */
  chainValid: boolean | null;
  chainEntries: number;
  /** Earned-autonomy ledger summary (sampled): how many YELLOW action classes
   *  the brain has earned the right to act on WITHOUT a human, by verified
   *  evidence. earned > 0 is the brain's visible "grown-up" capability count. */
  earnedAutonomy: { enabled: boolean; earned: number; probation: number; revoked: number };
}

export function trailLabel(goal: string): string {
  return goal.replace(/\s+/g, ' ').trim().slice(0, 48).toUpperCase();
}

const seenTrailTotals = new Map<number, number>();

const seenTrailFailures = new Map<number, number>();

const seenTrailStatus = new Map<number, string>();

let linkUp = false;

/** The live pheromone map as of the last successful poll (empty offline). */
let knownTrails: TrailRow[] = [];

let lastTelemetry: AiosTelemetry | null = null;

let pollCount = 0;

let chainValid: boolean | null = null;

let chainEntries = 0;

/** Earned-autonomy ledger snapshot: which YELLOW action classes the brain has
 *  earned the right to do without a human, by repeated verified success. */
export interface AutonomySnapshot {
  enabled: boolean;
  min_successes: number;
  entries: Array<{
    signature: string;
    action_type: string;
    target_shape: string;
    status: string;
    success_count: number;
    streak: number;
  }>;
  summary: { earned: number; probation: number; revoked: number };
}

let lastAutonomy: AutonomySnapshot | null = null;

const seenAutonomyStatus = new Map<string, string>();

/** The brain's actual trail field — what the grasp system may recall. */
export function getKnownTrails(): readonly TrailRow[] {
  return knownTrails;
}

/** The earned-autonomy ledger as of the last poll (null offline / older backend). */
export function getAutonomy(): AutonomySnapshot | null {
  return lastAutonomy;
}

/** True while the last poll reached the real backend. */
export function getLinkState(): boolean {
  return linkUp;
}

/** The most recent telemetry snapshot (null before the first successful poll). */
export function getLastTelemetry(): AiosTelemetry | null {
  return lastTelemetry;
}

export interface IntentPreview {
  intent: string;
  confidence: number;
  tool: string | null;
}

/** Lightweight rule-based intent preview for the command dock.
 *  Falls back to 'chat' if the backend is unreachable. */
export async function previewIntent(text: string): Promise<IntentPreview> {
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/intent/preview`, {
      method: 'POST',
      credentials: FETCH_CREDENTIALS,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ text }),
    });
    if (!res.ok) return { intent: 'chat', confidence: 0.5, tool: null };
    const data = (await res.json()) as Record<string, unknown>;
    return {
      intent: typeof data.intent === 'string' ? data.intent : 'chat',
      confidence: typeof data.confidence === 'number' ? data.confidence : 0.5,
      tool: typeof data.tool === 'string' ? data.tool : null,
    };
  } catch {
    return { intent: 'chat', confidence: 0.5, tool: null };
  }
}

export interface OnboardingState {
  firstDirective: boolean;
  firstApproval: boolean;
  firstVerify: boolean;
  firstCloudRoute: boolean;
  firstAutonomy: boolean;
}

/** Read which first-run milestones the operator has reached.
 *  Returns all-false if the backend is unreachable. */
export async function fetchOnboardingState(): Promise<OnboardingState> {
  const empty: OnboardingState = {
    firstDirective: false,
    firstApproval: false,
    firstVerify: false,
    firstCloudRoute: false,
    firstAutonomy: false,
  };
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/onboarding/state`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) return empty;
    const data = (await res.json()) as Record<string, unknown>;
    return {
      firstDirective: Boolean(data.firstDirective),
      firstApproval: Boolean(data.firstApproval),
      firstVerify: Boolean(data.firstVerify),
      firstCloudRoute: Boolean(data.firstCloudRoute),
      firstAutonomy: Boolean(data.firstAutonomy),
    };
  } catch {
    return empty;
  }
}

/** Something GAGOS asks its operator; the face puts the answers beside it. */
export interface GagosQuestion {
  kind: string;
  id: string;
  text: string;
  detail: string;
}

export interface GagosBrief {
  since: string;
  now: string;
  did: string[];
  waiting: string[];
  broke: string[];
  /** How things stand when nothing is wrong and nothing is his to do. */
  standing: string[];
  /** The short list at the top of HONEST_STATE.md, and the day it was written. */
  plan: { asOf: string; open: string[]; waiting: string[]; decided: string[] } | null;
  questions: GagosQuestion[];
  /** Yesterday in three sentences, with the first look of a day; each with its proof. */
  yesterday: Array<{ text: string; proof: string[] }>;
  quiet: boolean;
}

const BRIEF_PATH = ['api', 'gagos', 'brief'].join('/');

const questionsIn = (value: unknown): GagosQuestion[] => (Array.isArray(value) ? value : [])
  .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object')
  .map(({ kind, id, text, detail }) => ({
    kind: String(kind ?? ''), id: String(id ?? ''), text: String(text ?? ''), detail: String(detail ?? ''),
  }))
  .filter(({ id, text }) => id !== '' && text !== '');

/** Read GAGOS's own brief of what happened since `since`.
 *  Returns null when the backend is unreachable or has no brief. */
export async function fetchGagosBrief(since: string | null): Promise<GagosBrief | null> {
  try {
    const query = since ? `?since=${encodeURIComponent(since)}` : '';
    const res = await fetch(`${AIOS_BASE}/${BRIEF_PATH}${query}`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) return null;
    const data = (await res.json()) as Record<string, unknown>;
    const brief = data.brief as Record<string, unknown> | null | undefined;
    if (!brief || typeof brief !== 'object') return null;
    const strings = (value: unknown): string[] =>
      Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
    const plan = brief.plan as Record<string, unknown> | null | undefined;
    return {
      since: String(brief.since ?? ''),
      now: String(brief.now ?? ''),
      did: strings(brief.did),
      waiting: strings(brief.waiting),
      broke: strings(brief.broke),
      standing: strings(brief.standing),
      plan: plan && typeof plan === 'object'
        ? {
          asOf: String(plan.as_of ?? ''),
          open: strings(plan.open),
          waiting: strings(plan.waiting),
          decided: strings(plan.decided),
        }
        : null,
      questions: questionsIn(brief.questions),
      yesterday: (Array.isArray(brief.yesterday) ? brief.yesterday : [])
        .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object')
        .map((item) => ({ text: String(item.text ?? ''), proof: strings(item.proof) }))
        .filter(({ text }) => text !== ''),
      quiet: Boolean(brief.quiet),
    };
  } catch {
    return null;
  }
}

export interface OperatorModel {
  preferences: Array<{ predicate: string; object: string }>;
  attributes: Record<string, string>;
  projectContext: Array<{ predicate: string; object: string }>;
}

/** Read the structured snapshot of what the system knows about the operator.
 *  A confirmed empty response is distinct from an unavailable local service;
 *  callers must preserve that distinction in their UI. */
export async function fetchOperatorModel(): Promise<OperatorModel> {
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/operator/model`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) throw new Error(`Operator records could not be read (HTTP ${res.status}).`);
    const data = (await res.json()) as Record<string, unknown>;
    return {
      preferences: Array.isArray(data.preferences) ? (data.preferences as OperatorModel['preferences']) : [],
      attributes: (data.attributes && typeof data.attributes === 'object'
        ? (data.attributes as Record<string, string>)
        : {}),
      projectContext: Array.isArray(data.project_context)
        ? (data.project_context as OperatorModel['projectContext'])
        : [],
    };
  } catch (error) {
    if (error instanceof Error && error.message.startsWith('Operator records could not be read')) throw error;
    throw new Error('Local operator records are unavailable.');
  }
}

/** Test seam: clear the module's poll memory between test cases. */
export function __resetAiosAdapterForTests(): void {
  __resetSessionForTests();
  seenTrailTotals.clear();
  seenTrailFailures.clear();
  seenTrailStatus.clear();
  linkUp = false;
  knownTrails = [];
  setPendingApprovalState(null);
  lastTelemetry = null;
  pollCount = 0;
  chainValid = null;
  chainEntries = 0;
  lastAutonomy = null;
  seenAutonomyStatus.clear();
}

/** Audit hash-chain probe — sampled every few polls (it walks the ledger). */
const CHAIN_PROBE_EVERY = 5;

/** One trails+metrics poll. Exported for tests; production runs it through
 *  {@link startAiosPolling}. */
export async function pollOnce(): Promise<void> {
  try {
    const startedAt = performance.now();
    const [trailsRes, metricsRes] = await Promise.all([
      fetch(`${AIOS_BASE}/api/v1/development/trails`, {
        credentials: FETCH_CREDENTIALS,
        headers: authHeaders(),
      }),
      fetch(`${AIOS_BASE}/api/v1/development/metrics`, {
        credentials: FETCH_CREDENTIALS,
        headers: authHeaders(),
      }),
    ]);
    if (!trailsRes.ok || !metricsRes.ok) throw new Error('bad status');
    const trailMap = (await trailsRes.json()) as TrailMapResponse;
    const metrics = (await metricsRes.json()) as Record<string, unknown>;
    const latencyMs = Math.max(1, Math.round(performance.now() - startedAt));
    const trails = trailMap.trails ?? [];

    if (!linkUp) {
      linkUp = true;
      setMetricLink(true);
      
    }

    knownTrails = trails;
    const verified = trails.filter((t) => t.status === 'verified');
    const avg = (rows: TrailRow[], pick: (t: TrailRow) => number) =>
      rows.length ? rows.reduce((sum, t) => sum + pick(t), 0) / rows.length : NaN;
    const num = (value: unknown): number => (typeof value === 'number' ? value : NaN);
    setMetricBases({
      research: num(metrics.verified_success_rate) * 100,
      tools: num(metrics.verification_coverage) * 100,
      memory: avg(verified, (t) => t.strength) * 100,
      signals: avg(trails, (t) => t.freshness) * 100,
    });

    for (const trail of trails) {
      const total = trail.success_count + trail.reuse_success_count;
      const previous = seenTrailTotals.get(trail.skill_id);
      if (previous !== undefined && total > previous) {
        
      }
      seenTrailTotals.set(trail.skill_id, total);

      // MASTERY: a trail the system itself promoted candidate -> verified is
      // the rarest, most-earned event the brain has. The scene answers with
      // the full synapse storm.
      const previousStatus = seenTrailStatus.get(trail.skill_id);
      if (
        previousStatus !== undefined &&
        previousStatus !== 'verified' &&
        trail.status === 'verified'
      ) {
        
      }
      seenTrailStatus.set(trail.skill_id, trail.status);

      // The dark side of stigmergy is signal too: failures weaken a trail.
      const failures = (trail.failure_count ?? 0) + (trail.reuse_failure_count ?? 0);
      const previousFailures = seenTrailFailures.get(trail.skill_id);
      if (previousFailures !== undefined && failures > previousFailures) {
        
      }
      seenTrailFailures.set(trail.skill_id, failures);
    }

    // Tamper-evidence: walk the audit hash-chain every few polls (it scans
    // the ledger — not a per-poll cost; first verdict ~5 polls after boot).
    pollCount += 1;
    if (pollCount % CHAIN_PROBE_EVERY === 0) {
      try {
        const chainRes = await fetch(`${AIOS_BASE}/api/v1/audit/verify`, {
          credentials: FETCH_CREDENTIALS,
          headers: authHeaders(),
        });
        if (chainRes.ok) {
          const chain = (await chainRes.json()) as { valid?: boolean; total_entries?: number };
          const wasValid = chainValid;
          chainValid = chain.valid === true ? true : chain.valid === false ? false : null;
          chainEntries = typeof chain.total_entries === 'number' ? chain.total_entries : 0;
          if (chainValid === false && wasValid !== false) {
            
          }
        }
      } catch {
        chainValid = null; // unknown, never asserted
      }
    }

    // Earned autonomy: the brain's GROWN capabilities, read every poll so the
    // HUD shows them promptly (cheap ledger). A class crossing probation ->
    // earned means the mind earned the right to act without a human on that
    // class. Best-effort and SEPARATE from the critical trails+metrics fetch:
    // an older backend without the endpoint never breaks the poll/link.
    try {
      const autRes = await fetch(`${AIOS_BASE}/api/v1/development/autonomy`, {
        credentials: FETCH_CREDENTIALS,
        headers: authHeaders(),
      });
      if (autRes.ok) {
        lastAutonomy = (await autRes.json()) as AutonomySnapshot;
        for (const entry of lastAutonomy.entries ?? []) {
          const prev = seenAutonomyStatus.get(entry.signature);
          if (prev !== undefined && prev !== 'earned' && entry.status === 'earned') {
            
          }
          seenAutonomyStatus.set(entry.signature, entry.status);
        }
      }
    } catch {
      // autonomy is advisory to the scene; never break the poll on its absence
    }

    const summary = trailMap.summary;
    lastTelemetry = {
      link: true,
      latencyMs,
      trails: trails.length,
      verified: summary?.verified ?? verified.length,
      candidate: summary?.candidate ?? trails.filter((t) => t.status === 'candidate').length,
      quarantined: summary?.quarantined ?? trails.filter((t) => t.quarantined).length,
      superseded: summary?.superseded ?? 0,
      tasks: num(metrics.tasks) || 0,
      lessons: num(metrics.lessons) || 0,
      repeatedMistakes: num(metrics.repeated_mistakes) || 0,
      blockedActions: num(metrics.blocked_actions) || 0,
      interventionRate: num(metrics.human_intervention_rate) || 0,
      avgToolCalls: num(metrics.average_tool_calls) || 0,
      chainValid,
      chainEntries,
      earnedAutonomy: {
        enabled: lastAutonomy?.enabled ?? false,
        earned: lastAutonomy?.summary?.earned ?? 0,
        probation: lastAutonomy?.summary?.probation ?? 0,
        revoked: lastAutonomy?.summary?.revoked ?? 0,
      },
    };
    notifyTelemetry();
  } catch {
    if (linkUp) {
      linkUp = false;
      setMetricLink(false);
      lastTelemetry = lastTelemetry ? { ...lastTelemetry, link: false } : null;
      notifyTelemetry();
    }
  }
}

export type TelemetryListener = () => void;

const telemetryListeners = new Set<TelemetryListener>();

export function subscribeTelemetry(listener: TelemetryListener): () => void {
  telemetryListeners.add(listener);
  return () => telemetryListeners.delete(listener);
}

function notifyTelemetry(): void {
  for (const listener of telemetryListeners) listener();
}

/* -------------------------------------------------------- facts graph */

/** A single edge from the backend knowledge-graph. */
export interface FactEdge {
  subject: string;
  predicate: string;
  object: string;
  depth: number;
}

interface FactGraphResponse {
  edges?: FactEdge[];
}

/**
 * Fetch the knowledge-graph neighbourhood around `start`.
 * Returns the edge array, or [] on any error (never throws).
 */
export async function fetchFactGraph(
  start = 'project',
  depth = 2,
): Promise<FactEdge[]> {
  try {
    const res = await fetch(
      `${AIOS_BASE}/api/v1/memory/facts/graph?start=${encodeURIComponent(start)}&depth=${depth}`,
      { credentials: FETCH_CREDENTIALS, headers: authHeaders() },
    );
    if (!res.ok) return [];
    const body = (await res.json()) as FactGraphResponse;
    return Array.isArray(body.edges) ? body.edges : [];
  } catch {
    return [];
  }
}

/* ------------------------------------------------- pending fact proposals */

/** One auto-extracted fact awaiting the operator's touch (B4 memory halo). */
export interface FactProposal {
  id: number;
  subject: string;
  predicate: string;
  object: string;
  source: string;
}

interface PendingFactsResponse {
  proposals?: FactProposal[];
}

/** Fetch the quarantined pending-fact queue. [] on any error (never throws). */
export async function fetchPendingFacts(): Promise<FactProposal[]> {
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/memory/facts/pending`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const body = (await res.json()) as PendingFactsResponse;
    return Array.isArray(body.proposals) ? body.proposals : [];
  } catch {
    return [];
  }
}

export type ProposalResolution = 'approved' | 'contradiction' | 'failed';

/** The operator's yes or no to one proposal. The server first answers 428 with a
 *  one-time token that must come back; without that, no answer from the face counted
 *  between 2026-07-15 and 2026-12-27. */
export function answerFactProposal(id: number, answer: 'approve' | 'reject'): Promise<CommandResult> {
  return sendGuardedCommand(`/api/v1/memory/facts/pending/${id}/${answer}`, { resolvedBy: 'operator' });
}

/** Approve one proposal — the operator's touch mints knowledge THROUGH the
 *  backend's contradiction check. 'contradiction' (409) means the fact stays
 *  pending for an explicit reconcile; the halo flares and holds the mote. */
export async function approveFactProposal(id: number): Promise<ProposalResolution> {
  const { status, httpStatus } = await answerFactProposal(id, 'approve');
  if (httpStatus === 409) return 'contradiction';
  return status === 'accepted' ? 'approved' : 'failed';
}

/** Reject one proposal — it resolves without ever touching recall. */
export async function rejectFactProposal(id: number): Promise<boolean> {
  return (await answerFactProposal(id, 'reject')).status === 'accepted';
}

/* ------------------------------------------------- living mirror extensions */

export async function fetchHiringProposals(): Promise<Record<string, unknown>[]> {
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/hiring/proposals`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const body = await res.json();
    return Array.isArray(body?.items) ? body.items : [];
  } catch {
    return [];
  }
}

export async function fetchSkills(): Promise<SkillContract[]> {
  return (await readResource('/api/v1/skills', parseSkills)).items;
}

export async function fetchMaintenanceFindings(): Promise<Record<string, unknown>[]> {
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/maintenance/findings`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const body = await res.json();
    return Array.isArray(body?.items) ? body.items : [];
  } catch {
    return [];
  }
}

export async function fetchMaintenanceScans(): Promise<Record<string, unknown>[]> {
  try {
    const res = await fetch(`${AIOS_BASE}/api/v1/maintenance/scans`, {
      credentials: FETCH_CREDENTIALS,
      headers: authHeaders(),
    });
    if (!res.ok) return [];
    const body = await res.json();
    return Array.isArray(body?.items) ? body.items : [];
  } catch {
    return [];
  }
}

/** Start the trails/metrics poll. Returns a stop function. */
export function startAiosPolling(intervalMs = 20_000): () => void {
  if (typeof window === 'undefined') return () => undefined;
  void pollOnce();
  const handle = window.setInterval(() => void pollOnce(), intervalMs);
  return () => window.clearInterval(handle);
}
