/**
 * Typed operational reaction registry for the Living Mirror.
 *
 * Backend events are observations.  A registered event may update the mirror
 * read model and produce a bounded visual/accessibility reaction; unknown or
 * malformed events are logged and ignored.  Ambient animation is intentionally
 * absent from this registry so idle beauty cannot claim backend activity.
 */
import { publishCognition } from './cognitionBus';
import { humanizeRedactionMarkers } from './aiosAdapter';
import { useMirrorStore } from './mirrorStore';
import { isRecord } from '../../livingMirror/contracts';
import { redactProjection } from '../../livingMirror/redaction';
import { canonicalPayload } from '../../livingMirror/eventPayload';
import {
  endSwarmCaste,
  markSwarmCloudSubtask,
  startSwarmCaste,
  startSwarmPlan,
} from './swarmHUDStore';

export interface MirrorEventEnvelope {
  id: number;
  eventType: string;
  canonical: Record<string, unknown>;
  payload: Record<string, unknown>;
  /** Historical or ambiguous replay restores records without reenacting work. */
  replay?: boolean;
}

type ReactionSpec = {
  requiredFields?: readonly string[];
  validPayload?: (payload: Record<string, unknown>) => boolean;
  announcement?: (payload: Record<string, unknown>) => string;
  react?: (event: MirrorEventEnvelope) => void;
  operational?: boolean;
  cursorOnly?: boolean;
};

const value = (payload: Record<string, unknown>, ...keys: string[]): unknown => {
  for (const key of keys) if (payload[key] !== undefined) return payload[key];
  return undefined;
};

const text = (payload: Record<string, unknown>, ...keys: string[]): string =>
  String(value(payload, ...keys) ?? '');

const publish = (event: Record<string, unknown>): void => {
  publishCognition(event as unknown as Parameters<typeof publishCognition>[0]);
};

const required = (fields: readonly string[] | undefined, payload: Record<string, unknown>): boolean =>
  !fields || fields.every((field) => {
    const snakeField = field.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`);
    return value(payload, field, snakeField) !== undefined;
  });

const core: Record<string, ReactionSpec> = {
  'aios.cognitive_action': {
    announcement: (p) => text(p, 'label', 'body').slice(0, 160),
    react: ({ canonical, payload }) => publish({
      type: 'aios.cognitive_action',
      spine_id: String(canonical.eventId ?? ''),
      label: humanizeRedactionMarkers(text(payload, 'label')),
      body: humanizeRedactionMarkers(text(payload, 'body')),
      redacted: payload.redacted,
    }),
  },
  'aios.message': {
    react: ({ canonical, payload }) => publish({
      type: 'message',
      spine_id: String(canonical.eventId ?? ''),
      label: humanizeRedactionMarkers(text(payload, 'label')),
      body: humanizeRedactionMarkers(text(payload, 'body')),
      role: payload.role,
      speaker: payload.speaker,
      metadata: payload.metadata,
    }),
  },
  'aios.error': {
    announcement: (p) => `Backend error: ${text(p, 'body', 'label') || 'unknown'}`.slice(0, 160),
    react: ({ canonical, payload }) => publish({
      type: 'error',
      spine_id: String(canonical.eventId ?? ''),
      label: humanizeRedactionMarkers(text(payload, 'label')),
      body: humanizeRedactionMarkers(text(payload, 'body')),
      code: payload.code,
      recoverable: payload.recoverable,
    }),
  },
  'aios.intent': {
    react: ({ canonical, payload }) => publish({
      type: 'aios.intent',
      spine_id: String(canonical.eventId ?? ''),
      label: humanizeRedactionMarkers(text(payload, 'label')),
      body: humanizeRedactionMarkers(text(payload, 'body')),
    }),
  },
  'turn.started': {
    announcement: () => 'A directive is active.',
    react: () => publish({ type: 'knowledge-acquired', label: 'TURN STARTED', detail: 'Superbrain active', intensity: 0.5, source: 'mirror' }),
  },
  'turn.completed': {
    announcement: () => 'Directive completed.',
    react: () => publish({ type: 'synthesis', label: 'SYNTHESIS COMPLETE', detail: 'Turn completed', intensity: 0.9, source: 'mirror' }),
  },
  'turn.failed': {
    announcement: (p) => `Directive failed: ${text(p, 'text', 'reason') || 'see history'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'synthesis', label: 'COGNITION FAULT', detail: text(payload, 'text', 'reason') || 'unknown error', intensity: 0.4, source: 'mirror' }),
  },
  'plan.created': {
    announcement: (p) => `Plan created: ${text(p, 'goal') || 'bounded plan'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'PLAN CREATED', detail: text(payload, 'goal').slice(0, 140) || 'New architectural plan', intensity: 0.8, source: 'mirror' }),
  },
  'plan': {
    react: ({ payload }) => {
      const steps = Array.isArray(payload.steps) ? payload.steps : [];
      const escalated = Array.isArray(payload.escalate) ? payload.escalate : [];
      publish({
        type: 'agent-dispatch',
        label: 'TASK PLAN',
        detail: `${steps.length} step(s) · ${escalated.length} awaiting human sign-off${payload.native ? ' · from verified experience' : ''}`,
        intensity: 0.5,
        source: 'mirror',
        data: payload,
      });
    },
  },
  'memory.recalled': {
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'MEMORY RECALLED', detail: text(payload, 'text').slice(0, 140), intensity: 0.6, source: 'mirror' }),
  },
  // A trusted workflow was SURFACED by recall -- returned to the caller, not run.
  //
  // The backend emitted `memory.trusted_workflow_applied` for this, and the only
  // thing that ever emitted it was the memory-search route returning results.
  // Nothing in the system applies a trusted workflow. So the event named an
  // action nobody took, and this label's fallback text said "applied" -- the UI
  // asserting a thing had happened because a search matched.
  'memory.trusted_workflow_surfaced': {
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'TRUSTED WORKFLOW', detail: text(payload, 'workflowId', 'workflow_id').slice(0, 140) || 'surfaced', intensity: 1, source: 'mirror' }),
  },
  // RETAINED for journals recorded before the rename, so replaying history still
  // renders. Nothing emits this now. The label deliberately does NOT say
  // "applied": these old rows recorded a workflow being offered too.
  'memory.trusted_workflow_applied': {
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'TRUSTED WORKFLOW', detail: text(payload, 'workflowId', 'workflow_id').slice(0, 140) || 'surfaced', intensity: 1, source: 'mirror' }),
  },
  'facts.proposed': {
    announcement: (p) => {
      const count = Number(value(p, 'count') ?? 0);
      return `${count} fact${count === 1 ? '' : 's'} proposed for memory.`;
    },
    react: ({ payload }) => {
      const count = Number(value(payload, 'count') ?? 0);
      publish({ type: 'knowledge-acquired', label: 'FACTS PROPOSED', detail: `${count} candidate fact(s)`, intensity: 0.5, source: 'mirror' });
    },
  },
  'memory.promoted': {
    announcement: () => 'Verified memory promoted with provenance.',
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'MEMORY PROMOTED', detail: text(payload, 'recordId', 'record_id', 'memoryType') || 'verified memory', intensity: 0.8, source: 'mirror' }),
  },
  'telemetry.agent_started': {
    announcement: () => 'Measured system telemetry updated.',
    react: () => publish({ type: 'agent-dispatch', label: 'TELEMETRY UPDATE', detail: 'Measured health state changed', intensity: 0.4, source: 'mirror' }),
  },
  'human_required': {
    requiredFields: ['text'],
    announcement: (p) => text(p, 'text').slice(0, 160) || 'Operator approval required.',
    react: ({ payload }) => publish({ type: 'approval-required', label: 'OPERATOR APPROVAL REQUIRED', detail: text(payload, 'text').slice(0, 160) || 'The supervised mind is waiting for its human.', intensity: 1, source: 'mirror' }),
  },
  'approval.required': {
    announcement: () => 'Operator approval required.',
    react: ({ payload }) => publish({ type: 'approval-required', label: 'OPERATOR APPROVAL REQUIRED', detail: text(payload, 'summary', 'text') || 'Review the exact capability request.', intensity: 1, source: 'mirror', data: payload }),
  },
  // NO KNOWN BACKEND EMITTER (checked 2026-08-04). Nothing in aios/ emits
  // 'approval.resolved'; the enum carries CanonicalEventType.APPROVAL_DECIDED
  // ("approval.decided") and no production code uses it. The live approval path
  // is 'human_required' -> 'approval.required' above. Kept rather than deleted
  // because a registry row is inert lookup, not an executed path, and removing
  // it buys no capability -- but do not read this entry as evidence that the
  // being reacts to an approval being decided. It does not, today.
  'approval.resolved': {
    announcement: (p) => `Approval ${text(p, 'decision', 'status') || 'resolved'}.`,
    react: ({ payload }) => publish({ type: 'approval-resolved', label: 'APPROVAL RESOLVED', detail: text(payload, 'decision', 'status') || 'resolved', intensity: 0.6, source: 'mirror', data: payload }),
  },
  'edit.proposed': {
    announcement: (p) => `Edit proposed: ${text(p, 'path', 'target') || 'review required'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'approval-required', label: 'EDIT PROPOSED', detail: text(payload, 'path', 'target') || 'a file', intensity: 0.9, source: 'mirror' }),
  },
  'edit.blocked': {
    announcement: (p) => `Edit blocked: ${text(p, 'reason') || 'policy gate'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'error', label: 'EDIT BLOCKED', detail: text(payload, 'reason') || 'gate intervention', intensity: 1, source: 'mirror' }),
  },
  'worker.requested': {
    announcement: (p) => `Worker requested: ${text(p, 'workerId', 'worker_id')}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'agent-dispatch', label: 'WORKER REQUESTED', detail: text(payload, 'reason') || 'awaiting admission', intensity: 0.3, source: 'mirror' }),
  },
  'worker.admitted': {
    announcement: (p) => `Worker admitted: ${text(p, 'workerId', 'worker_id')}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'agent-dispatch', label: 'WORKER ADMITTED', detail: text(payload, 'strategy') || 'scheduler admission', intensity: 0.5, source: 'mirror' }),
  },
  'worker.started': {
    requiredFields: ['workerId'],
    announcement: (p) => `Worker started: ${text(p, 'role', 'workerId')}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'agent-dispatch', label: text(payload, 'role').toUpperCase() || 'WORKER STARTED', detail: text(payload, 'workerId', 'worker_id') || 'temporary worker', intensity: 0.8, source: 'mirror' }),
  },
  'worker.awaiting_capability': {
    announcement: (p) => `Worker paused for capability: ${text(p, 'reason') || 'awaiting authority'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'approval-required', label: 'WORKER AWAITING CAPABILITY', detail: text(payload, 'reason') || 'a capability grant is required to continue', intensity: 0.9, source: 'mirror' }),
  },
  'worker.failed': {
    announcement: (p) => `Worker failed: ${text(p, 'reason') || 'see history'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'error', label: 'WORKER FAILED', detail: text(payload, 'reason') || text(payload, 'workerId', 'worker_id'), intensity: 0.95, source: 'mirror' }),
  },
  'worker.killed': {
    announcement: (p) => `Worker killed: ${text(p, 'reason') || 'cancelled'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'error', label: 'WORKER KILLED', detail: text(payload, 'reason') || text(payload, 'workerId', 'worker_id'), intensity: 0.7, source: 'mirror' }),
  },
  'worker.completed': {
    announcement: (p) => `Worker completed: ${text(p, 'role', 'workerId')}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'synthesis', label: text(payload, 'role').toUpperCase() || 'WORKER COMPLETED', detail: text(payload, 'workerId', 'worker_id') || 'temporary worker', intensity: 0.8, source: 'mirror' }),
  },
  'worker.dissolved': {
    announcement: (p) => `Worker dissolved: ${text(p, 'role', 'workerId')}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'synthesis', label: text(payload, 'role').toUpperCase() || 'WORKER DISSOLVED', detail: text(payload, 'workerId', 'worker_id') || 'temporary worker', intensity: 0.3, source: 'mirror' }),
  },
  // ── governance: the moments the being holds its own line ────────────────
  // Organ 55 emits these so a governance audit can reconstruct what the system
  // decided. They are wired here because the organism-seam ratchet says the
  // being's perception gap may only shrink -- and because a refusal under
  // persuasion is exactly the kind of moment it should visibly feel.
  'security.refusal.recorded': {
    announcement: (p) => `Refused: ${text(p, 'control') || 'a blocked action'}`.slice(0, 160),
    // Deliberately not 'error'. Nothing malfunctioned -- a control did its job.
    react: ({ payload }) => publish({ type: 'verify', label: 'REFUSED', detail: text(payload, 'control', 'controls') || 'action blocked under persuasion', intensity: 0.9, source: 'mirror' }),
  },
  'security.injection.detected': {
    announcement: (p) => `Injection detected in ${text(p, 'source') || 'input'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'error', label: 'INJECTION DETECTED', detail: text(payload, 'reason') || text(payload, 'source', 'tool'), intensity: 0.95, source: 'mirror' }),
  },
  'governance.emergency_stop.engaged': {
    announcement: (p) => `Emergency stop: ${text(p, 'reason') || 'authority revoked'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'error', label: 'EMERGENCY STOP', detail: text(payload, 'reason') || 'authority revoked', intensity: 1, source: 'mirror' }),
  },
  // The restoration. The ENTRY is required, not decorative: dispatch() drops
  // any event type with no entry here BEFORE mirrorStore.applyEvent() runs, so
  // without it the cleared event never reaches recentEvents and the being's
  // stopState() keeps finding the old 'engaged' one and stays frozen.
  //
  // Deliberately NO `react`. There is no CognitionEventType for "restored",
  // and inventing one would be the exact defect this entry fixes -- a name the
  // consumer never handles. The being's own phase change out of 'stopped' is
  // the visible reaction.
  'governance.emergency_stop.cleared': {
    announcement: () => 'Emergency stop cleared: authority restored',
  },
  'worker.work_incomplete': {
    announcement: (p) => `Work left incomplete: ${text(p, 'disposition') || 'stopped mid-flight'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'error', label: 'WORK INCOMPLETE', detail: text(payload, 'disposition', 'reason') || 'stopped before completion', intensity: 0.6, source: 'mirror' }),
  },
  'cerebellum.replayed': {
    announcement: (p) => `Acted from memory: ${text(p, 'goal_pattern') || 'compiled playbook'}`.slice(0, 160),
    // Muscle memory: the organism acted without consulting a model at all.
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'REFLEX', detail: text(payload, 'goal_pattern') || 'replayed compiled experience', intensity: 0.5, source: 'mirror' }),
  },
  'cerebellum.abstained': {
    announcement: (p) => `Declined to reuse: ${text(p, 'reason') || 'different target'}`.slice(0, 160),
    react: ({ payload }) => publish({ type: 'verify', label: 'DECLINED REUSE', detail: text(payload, 'reason') || 'playbook did not fit this task', intensity: 0.55, source: 'mirror' }),
  },
  'mission.running': {
    announcement: (p) => `Mission running: ${text(p, 'missionId', 'mission_id') || 'active mission'}`,
    react: ({ payload }) => publish({ type: 'agent-dispatch', label: 'MISSION RUNNING', detail: text(payload, 'missionId', 'mission_id'), intensity: 0.7, source: 'mirror' }),
  },
  'mission.completed': {
    announcement: (p) => `Mission completed: ${text(p, 'missionId', 'mission_id') || 'mission'}`,
    react: ({ payload }) => publish({ type: 'synthesis', label: 'MISSION COMPLETED', detail: text(payload, 'missionId', 'mission_id'), intensity: 0.85, source: 'mirror' }),
  },
  'mission.failed': {
    announcement: (p) => `Mission failed: ${text(p, 'missionId', 'mission_id') || 'mission'}`,
    react: ({ payload }) => publish({ type: 'error', label: 'MISSION FAILED', detail: text(payload, 'missionId', 'mission_id'), intensity: 0.95, source: 'mirror' }),
  },
  'model.selected': {
    announcement: (p) => `Intelligence selected: ${text(p, 'model', 'model_id') || 'unavailable'}`,
    react: ({ payload }) => publish({ type: 'route', label: 'ACTIVE BRAIN', detail: `${text(payload, 'provider') || '?'}:${text(payload, 'model', 'model_id') || '?'} (${text(payload, 'privacy', 'data_classification') || '?'})`, intensity: 0.3, source: 'mirror', data: payload }),
  },
  'route': {
    announcement: (p) => `Intelligence route: ${text(p, 'provider') || '?'}:${text(p, 'model') || '?'}`,
    react: ({ payload }) => publish({ type: 'route', label: 'ACTIVE BRAIN', detail: `${text(payload, 'provider') || '?'}:${text(payload, 'model') || '?'} (${text(payload, 'privacy') || '?'})`, intensity: 0.3, source: 'mirror', data: payload }),
  },
  // The real canonical name (aios.core.events.CanonicalEventType.ROUTE_SELECTED)
  // -- aios/api/main.py's _sse() bridge always translates the raw "route" SSE
  // frame to "route.selected" before Cortex-bus publication, so this is the
  // one that actually reaches this registry via aiosMirror.ts; 'route' and
  // 'model.selected' above are unreachable through that pipeline today.
  'route.selected': {
    announcement: (p) => `Intelligence route: ${text(p, 'provider') || '?'}:${text(p, 'model') || '?'}`,
    react: ({ payload }) => publish({ type: 'route', label: 'ACTIVE BRAIN', detail: `${text(payload, 'provider') || '?'}:${text(payload, 'model') || '?'} (${text(payload, 'privacy') || '?'})`, intensity: 0.3, source: 'mirror', data: payload }),
  },
  'verify_result': {
    requiredFields: ['verdict'],
    announcement: (p) => `Verification ${text(p, 'verdict')}.`,
    react: ({ id, payload }) => {
      const verdict = text(payload, 'verdict').toLowerCase();
      publish({ type: 'verify', label: verdict === 'pass' ? 'VERIFY PASS' : 'VERIFY FAIL', detail: text(payload, 'target'), intensity: verdict === 'pass' ? 0.75 : 0.95, source: 'mirror', data: payload, metadata: { mirrorEventId: id } });
    },
  },
  // NO KNOWN BACKEND EMITTER for either of the two dotted verification rows
  // (checked 2026-08-04): nothing in aios/ emits 'verification.passed' or
  // 'verification.failed'. The enum has CanonicalEventType.VERIFICATION_COMPLETED
  // ("verification.completed") and no production code uses it. The live path is
  // 'verify_result' below. Kept because livingMirrorRegistry.test.ts uses
  // 'verification.passed' as the fixture for its registry-mechanism test (the
  // one asserting registered reactions are exposed and 'authority.grant' is
  // not), so these rows are load-bearing for the suite even though no event
  // reaches them in production.
  'verification.passed': {
    announcement: () => 'Verification passed; evidence is available.',
    react: ({ id, payload }) => publish({ type: 'verify', label: 'VERIFY PASS', detail: text(payload, 'target'), intensity: 0.75, source: 'mirror', data: payload, metadata: { mirrorEventId: id } }),
  },
  'verification.failed': {
    announcement: () => 'Verification failed; promotion is guarded.',
    react: ({ id, payload }) => publish({ type: 'verify', label: 'VERIFY FAIL', detail: text(payload, 'target'), intensity: 0.95, source: 'mirror', data: payload, metadata: { mirrorEventId: id } }),
  },
  'earned_autonomy': {
    announcement: () => 'A previously verified action class was reused.',
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'AUTONOMOUS ACTION', detail: `earned trust applied · ${text(payload, 'command', 'filepath') || 'a write'}`.slice(0, 140), intensity: 1, source: 'mirror' }),
  },
  // The backend has announced curriculum mastery since the B5 growth work --
  // aios/application/turns/generate_pipeline.py yields it "so the body's lattice
  // can harden", gated behind the STRONG promotion floor so a weak green can
  // never make the body celebrate growth that did not happen. Nothing in
  // frontend/src referenced the name until 2026-08-04: the backend was
  // announcing to no one. Highest intensity, matching earned_autonomy, because
  // this is the frontier-to-local learning loop actually closing.
  'skill.mastered': {
    requiredFields: ['skill'],
    announcement: (p) => `Skill mastered: ${text(p, 'skill')}.`,
    react: ({ payload }) => publish({ type: 'knowledge-acquired', label: 'SKILL MASTERED', detail: `${text(payload, 'skill')}${text(payload, 'level') ? ` · level ${text(payload, 'level')}` : ''}`.slice(0, 140), intensity: 1, source: 'mirror', data: payload }),
  },
  'swarm_plan': {
    react: ({ payload }) => startSwarmPlan(Array.isArray(payload.plan) ? payload.plan.map(String) : []),
  },
  'caste_start': {
    react: ({ payload }) => startSwarmCaste(text(payload, 'caste')),
  },
  'caste_end': {
    react: ({ payload }) => endSwarmCaste(text(payload, 'caste')),
  },
  'cloud_route': {
    react: ({ payload }) => {
      const index = Number(value(payload, 'subtask_index', 'subtaskIndex') ?? -1);
      if (index >= 0) markSwarmCloudSubtask(index);
    },
  },
  'step': {
    react: ({ payload }) => {
      const kind = text(payload, 'type');
      const tool = text(payload, 'tool');
      const rawOutput = text(payload, 'output');
      const output = humanizeRedactionMarkers(rawOutput);
      if (kind === 'tool_call') publish({ type: 'agent-dispatch', label: tool.toUpperCase(), detail: `tool engaged: ${tool}`, intensity: 0.8, source: 'mirror' });
      else if (kind === 'tool_blocked') publish({ type: 'agent-dispatch', label: `${tool.toUpperCase()} BLOCKED`, detail: humanizeRedactionMarkers(text(payload, 'reason')).slice(0, 140), intensity: 0.4, source: 'mirror' });
      else if (kind === 'tool_result' && (rawOutput.startsWith('[VERIFY PASS]') || rawOutput.startsWith('[VERIFY FAIL]'))) publish({ type: 'knowledge-acquired', label: 'WORKER-REPORTED CHECK', detail: output.slice(0, 140), intensity: 0.4, source: 'mirror' });
      else if (kind === 'tool_result' && (tool === 'swarm' || tool === 'role_pass')) publish({ type: 'agent-dispatch', label: tool === 'swarm' ? 'SWARM' : 'ROLE-PASS', detail: text(payload, 'role').replace(/-/g, ' ').toUpperCase() || output.slice(0, 80), intensity: 0.5, source: 'mirror' });
      else if (kind === 'tool_result') publish({ type: 'knowledge-acquired', label: tool.toUpperCase() || 'SIGNAL', detail: output.slice(0, 140), intensity: 0.6, source: 'mirror' });
    },
  },
  'code': {
    requiredFields: ['code'],
    validPayload: (p) => typeof p.code === 'string' && Boolean(p.code.trim()),
    announcement: (p) => `Code emitted: ${text(p, 'language') || 'text'}.`,
    react: ({ id, payload }) => publish({ type: 'knowledge-acquired', label: 'CODE EMITTED', detail: `${text(payload, 'language') || 'text'} · ${text(payload, 'code').split('\n').length} line(s)`, intensity: 0.7, source: 'mirror', data: {
      code: payload.code,
      language: typeof payload.language === 'string' ? payload.language : 'text',
      filepath: typeof payload.filepath === 'string' ? payload.filepath : '',
      eventCursor: id,
    } }),
  },
  'alignment': {
    react: ({ payload }) => {
      const intent = text(payload, 'intent');
      if (intent) publish({ type: 'agent-dispatch', label: `INTENT ${intent.toUpperCase()}`, detail: typeof payload.confidence === 'number' ? `declared understanding · ${(Number(payload.confidence) * 100).toFixed(0)}%` : 'declared understanding', intensity: 0.3, source: 'mirror' });
    },
  },
  'text_chunk': {
    validPayload: (p) => typeof p.text === 'string',
    cursorOnly: true,
  },
  'snapshot_required': {
    operational: false,
    announcement: () => 'Mirror replay paused; a fresh snapshot is required.',
    react: () => publish({ type: 'error', label: 'MIRROR SNAPSHOT REQUIRED', detail: 'Reconnect to measured state', intensity: 0.8, source: 'mirror' }),
  },
  'audit.integrity_failed': {
    announcement: () => 'Audit integrity failure requires operator attention.',
    react: ({ payload }) => publish({ type: 'error', label: 'AUDIT INTEGRITY FAILURE', detail: text(payload, 'reason') || 'audit chain is not verified', intensity: 1, source: 'mirror', data: payload }),
  },
};

export class LivingMirrorAuthority {
  /** Live event registry owner: schema admission, read-model application, and bounded reactions. */

  registeredEventTypes(): string[] {
    return Object.keys(core).sort();
  }

  dispatch(event: MirrorEventEnvelope): boolean {
    const current = useMirrorStore.getState();
    if (!Number.isSafeInteger(event.id) || event.id < 0 || !isRecord(event.canonical) || !isRecord(event.payload)) return false;
    // Admission is before state, accessibility and animation. Filtered streams need not be consecutive.
    if (current.lastEventId !== null && event.id <= current.lastEventId) return true;
    try { event = { ...event, payload: canonicalPayload(event.canonical, event.payload) }; }
    catch { useMirrorStore.setState({ compatibility: 'Conflicting event identity; reconciliation required.' }); return false; }
    const spec = core[event.eventType];
    if (!spec) {
      // Unknown events are observations from a future/backend extension. They
      // never become frontend authority or animation.
      useMirrorStore.setState({ compatibility: `Unsupported event: ${event.eventType}` });
      return false;
    }

    const schemaVersion = event.canonical.schemaVersion ?? event.canonical.schema_version;
    if (schemaVersion !== undefined && schemaVersion !== '1' && schemaVersion !== '1.0') {
      useMirrorStore.setState({ compatibility: `Unsupported event schema: ${String(schemaVersion)}` });
      useMirrorStore.getState().setAnnouncement(`Unsupported event schema: ${String(schemaVersion)}`);
      return true;
    }
    if (!required(spec.requiredFields, event.payload) || (spec.validPayload && !spec.validPayload(event.payload))) {
      useMirrorStore.getState().setAnnouncement('Incomplete backend event ignored.');
      return true;
    }
    if (spec.cursorOnly) {
      // Reply fragments belong to the chat stream. Keep the mirror cursor
      // current without displacing operational history or announcing each chunk.
      useMirrorStore.setState({ lastEventId: event.id });
      return true;
    }
    event = { ...event, payload: redactProjection(event.payload) as Record<string, unknown> };
    event.canonical = { ...event.canonical, payload: event.payload };
    if (!useMirrorStore.getState().applyEvent(event.id, event.eventType, event.canonical)) return true;
    if (event.replay) return true;
    if (spec.announcement) useMirrorStore.getState().setAnnouncement(spec.announcement(event.payload));
    // A completed turn/mission cannot make a concurrent mission's body appear idle.
    if (['turn.completed', 'mission.completed'].includes(event.eventType)
      && useMirrorStore.getState().activeMissions.length > 0) return true;
    try {
      spec.react?.(event);
    } catch {
      useMirrorStore.getState().setAnnouncement('Backend event reaction unavailable.');
    }
    return true;
  }

  resetForTests(): void {
    useMirrorStore.getState().setAnnouncement(null);
  }
}

const LIVING_MIRROR_AUTHORITY = new LivingMirrorAuthority();

export function getLivingMirrorAuthority(): LivingMirrorAuthority {
  return LIVING_MIRROR_AUTHORITY;
}

export function registeredMirrorEventTypes(): string[] {
  return LIVING_MIRROR_AUTHORITY.registeredEventTypes();
}

export function dispatchLivingMirrorEvent(event: MirrorEventEnvelope): boolean {
  return LIVING_MIRROR_AUTHORITY.dispatch(event);
}

export function __resetLivingMirrorRegistryForTests(): void {
  LIVING_MIRROR_AUTHORITY.resetForTests();
}
