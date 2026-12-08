/**
 * SovereignStatePanel — the operator's live dominion, in one read-out.
 *
 * The backend has carried these sovereignty surfaces for weeks with zero UI:
 * the earned-autonomy ledger (with the README's promised one-click revoke),
 * the quarantined fact-proposal queue, the pheromone trail map, and the mined
 * curriculum proposals. This panel wires all four, read-only except the
 * explicitly human actions each surface was designed around (revoke, fact
 * approve/reject, curriculum accept).
 *
 * Rendered inside the CouncilDashboard aside (its "Sovereign State" tab) and
 * styled entirely with existing council-dashboard classes — no new palette.
 */
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { fromEnvelope } from '../types/measuredState';
import { AlertTriangle, Cloud, FileText, RefreshCw, ShieldCheck } from 'lucide-react';
import {
  approveFactProposal,
  rejectFactProposal,
} from '../superbrain/lib/aiosAdapter';
import { API_BASE, API_HEADERS } from '../config';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { getSovereignStatus, subscribeSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import {
  IsolatedExecutorSection,
  PendingApprovalsSection,
  ProviderHealthSection,
  RoutingDecisionsSection,
} from './SovereignGovernanceSections';
import { envelopeText } from './sovereignEnvelope';

async function getJson(path, signal, credentials = 'include') {
  const response = await fetch(`${API_BASE}${path}`, {
    signal,
    credentials,
    headers: API_HEADERS,
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function readScope(identity) {
  if (identity.accessSuspended) return null;
  if (identity.measured !== 'measured') return undefined;
  return identity.sessionActive ? identity.operatorId : null;
}

async function postAction(path, body) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...API_HEADERS },
    body: JSON.stringify(body ?? {}),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function recordWithArray(value, field) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !Array.isArray(value[field])) {
    throw new Error(`Unsupported ${field} response`);
  }
  return value;
}

function arrayField(value, field) {
  return recordWithArray(value, field)[field];
}

function isAvailable(readStates, key) {
  return readStates?.[key] === 'fulfilled';
}

const AUTONOMY_TONE = { earned: 'ok', probation: 'warn', revoked: 'danger' };

function resourceTone(mode) {
  if (mode === 'normal') return 'ok';
  if (mode === 'conservation' || mode === 'hibernation') return 'warn';
  return 'danger';
}

function countOrUnavailable(value, label) {
  return typeof value === 'number' && Number.isFinite(value) ? `${value} ${label}` : `${label} unavailable`;
}

function textOrUnavailable(value) {
  return typeof value === 'string' && value.trim() ? value : 'unavailable';
}

function collectCasteCounts(council) {
  const counts = {};
  asArray(council?.missions).forEach((mission) => {
    const decree = mission.royalDecree || {};
    const contracts = [decree.scout_contract, ...asArray(decree.worker_contracts)];
    contracts.forEach((contract) => {
      const caste = contract?.metadata?.caste;
      if (!caste) return;
      counts[caste] = (counts[caste] || 0) + 1;
    });
  });
  return Object.entries(counts).sort(([a], [b]) => a.localeCompare(b));
}

export class ApprovalDecisionSurfaceAuthority {
  pendingCount({ facts, curriculum, council, selfAnalysis }) {
    const pendingApprovals = asArray(council?.missions).reduce(
      (total, mission) => total + asArray(mission.pendingApprovals).length,
      0,
    );
    const selfAnalysisPending = asArray(selfAnalysis?.proposals).filter((proposal) => (
      proposal?.status || 'proposed'
    ) === 'proposed').length;
    return facts.length + curriculum.length + pendingApprovals + selfAnalysisPending;
  }

  approveFact(factId) {
    return approveFactProposal(factId);
  }

  rejectFact(factId) {
    return rejectFactProposal(factId);
  }
}

export class TruthfulMirrorAuthority {
  normalizeGovernance(value) {
    return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
  }

  normalizeExecutor(value) {
    const payload = value && typeof value === 'object' && !Array.isArray(value) ? value : null;
    return payload?.executor && typeof payload.executor === 'object' ? payload.executor : null;
  }

  allUnavailable(results) {
    return results.every((result) => result.status === 'rejected');
  }
}

export class ProvenanceExplanationSurfaceAuthority {
  project(governance) {
    return {
      routingDecisions: asArray(governance?.routingDecisions),
      privacyAudits: asArray(governance?.privacyAudits),
    };
  }
}

const APPROVAL_DECISION_SURFACE_AUTHORITY = new ApprovalDecisionSurfaceAuthority();
const TRUTHFUL_MIRROR_AUTHORITY = new TruthfulMirrorAuthority();
const PROVENANCE_EXPLANATION_SURFACE_AUTHORITY = new ProvenanceExplanationSurfaceAuthority();


function scanSummary(surface) {
  if (!surface) return 'offline';
  if (!Object.prototype.hasOwnProperty.call(surface, 'lastScan')) return 'scan state unavailable';
  if (surface.lastScan === null) return 'not scanned';
  if (!surface.lastScan || typeof surface.lastScan !== 'object') return 'scan details unavailable';
  return `${countOrUnavailable(surface.lastScan.findingCount, 'finding(s)')} · ${countOrUnavailable(surface.lastScan.cloudCalls, 'cloud calls')}`;
}

function repoMapSummary(surface) {
  if (!surface) return 'offline';
  if (!Object.prototype.hasOwnProperty.call(surface, 'lastScan')) return 'scan state unavailable';
  if (surface.lastScan === null) return 'not scanned';
  if (!surface.lastScan || typeof surface.lastScan !== 'object') return 'scan details unavailable';
  return `${countOrUnavailable(surface.lastScan.symbolCount, 'symbols')} · ${textOrUnavailable(surface.activation)}`;
}

export class SovereignHeartbeatSurfaceAuthority {
  badge(engagedState, lastKnown = false) {
    const status = engagedState?._status;
    if (status === 'loading') return { className: 'warn is-pulsing', text: 'reconnecting...' };
    if (status !== 'measured') return { className: 'warn', text: 'unavailable' };
    if (lastKnown) return engagedState.value
      ? { className: 'danger', text: 'Last known · stopped' }
      : { className: 'warn', text: 'Last known' };
    return engagedState.value
      ? { className: 'danger', text: 'STOPPED' }
      : { className: 'ok', text: 'operational' };
  }
}

const SOVEREIGN_HEARTBEAT_SURFACE_AUTHORITY = new SovereignHeartbeatSurfaceAuthority();

export default function SovereignStatePanel() {
  const [autonomy, setAutonomy] = useState(null);
  const [facts, setFacts] = useState([]);
  const [trails, setTrails] = useState(null);
  const [curriculum, setCurriculum] = useState([]);
  const [v7, setV7] = useState({
    repoMap: null,
    resource: null,
    hibernation: null,
    pheromones: null,
    council: null,
    selfAnalysis: null,
  });
  const [v10, setV10] = useState(null);
  const [governance, setGovernance] = useState(null);
  const [executor, setExecutor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busyKey, setBusyKey] = useState('');
  const [readStates, setReadStates] = useState(null);
  const [checkedAt, setCheckedAt] = useState(null);
  const statusId = useId();
  const projection = useMirrorStore((state) => state.projection);
  const mounted = useRef(false);
  const pendingRead = useRef(null);
  const queuedRead = useRef(false);

  const load = useCallback(async function loadSnapshot(queueIfBusy = true) {
    if (!mounted.current) return;
    if (pendingRead.current) {
      if (queueIfBusy) queuedRead.current = true;
      else pendingRead.current.refreshGovernance = true;
      return;
    }
    const request = { controller: new AbortController(), refreshGovernance: false };
    pendingRead.current = request;
    const { signal } = request.controller;
    const publicOnly = readScope(getSovereignStatus()) === null;
    const readPrivate = (path) => publicOnly
      ? Promise.reject(new Error('Operator session required'))
      : getJson(path, signal);
    const readGovernance = () => getJson('/api/v1/mirror/governance', signal, publicOnly ? 'omit' : 'include');
    setLoading(true);
    setError('');
    // The public stop reading remains available during sign-out. Omitting
    // credentials also excludes private governance fields before DELETE settles.
    const results = await Promise.allSettled([
      readPrivate('/api/v1/development/autonomy').then((body) => recordWithArray(body, 'entries')),
      readPrivate('/api/v1/memory/facts/pending').then((body) => arrayField(body, 'proposals')),
      readPrivate('/api/v1/development/trails').then((body) => recordWithArray(body, 'trails')),
      readPrivate('/api/v1/development/curriculum/proposals').then((body) => recordWithArray(body, 'proposals')),
      readPrivate('/api/v1/projects/passport/status'),
      readPrivate('/api/v1/resource/status'),
      readPrivate('/api/v1/hibernation/status'),
      readPrivate('/api/v1/pheromones/surface'),
      readPrivate('/api/v1/council/missions?limit=8').then((body) => recordWithArray(body, 'missions')),
      readPrivate('/api/v1/self-analysis/proposals').then((body) => recordWithArray(body, 'proposals')),
      readPrivate('/api/v1/v10/status'),
      readGovernance(),
      readPrivate('/api/v1/mirror/executor'),
    ]);
    const [
      autonomyR,
      factsR,
      trailsR,
      curriculumR,
      repoMapR,
      resourceR,
      hibernationR,
      pheromonesR,
      councilR,
      selfAnalysisR,
      v10R,
      initialGovernance,
      executorR,
    ] = results;
    let governanceR = initialGovernance;
    // During a slow executor read, replay may have advanced past the first
    // stop reading. Check that public status again without repeating the batch.
    while (request.refreshGovernance && !signal.aborted) {
      request.refreshGovernance = false;
      [governanceR] = await Promise.allSettled([readGovernance()]);
    }
    if (signal.aborted || pendingRead.current !== request) return;
    pendingRead.current = null;
    setReadStates({
      autonomy: autonomyR.status,
      facts: factsR.status,
      trails: trailsR.status,
      curriculum: curriculumR.status,
      repoMap: repoMapR.status,
      resource: resourceR.status,
      hibernation: hibernationR.status,
      pheromones: pheromonesR.status,
      council: councilR.status,
      selfAnalysis: selfAnalysisR.status,
      v10: v10R.status,
      governance: governanceR.status,
      executor: executorR.status,
    });
    setAutonomy(autonomyR.status === 'fulfilled' ? autonomyR.value : null);
    setFacts(factsR.status === 'fulfilled' ? asArray(factsR.value) : []);
    setTrails(trailsR.status === 'fulfilled' ? trailsR.value : null);
    setCurriculum(curriculumR.status === 'fulfilled' ? asArray(curriculumR.value.proposals) : []);
    setV7({
      repoMap: repoMapR.status === 'fulfilled' ? repoMapR.value : null,
      resource: resourceR.status === 'fulfilled' ? resourceR.value : null,
      hibernation: hibernationR.status === 'fulfilled' ? hibernationR.value : null,
      pheromones: pheromonesR.status === 'fulfilled' ? pheromonesR.value : null,
      council: councilR.status === 'fulfilled' ? councilR.value : null,
      selfAnalysis: selfAnalysisR.status === 'fulfilled' ? selfAnalysisR.value : null,
    });
    setV10(v10R.status === 'fulfilled' ? v10R.value : null);
    setGovernance(governanceR.status === 'fulfilled' ? TRUTHFUL_MIRROR_AUTHORITY.normalizeGovernance(governanceR.value) : null);
    setExecutor(executorR.status === 'fulfilled' ? TRUTHFUL_MIRROR_AUTHORITY.normalizeExecutor(executorR.value) : null);
    if (TRUTHFUL_MIRROR_AUTHORITY.allUnavailable(results.map((result) => result === initialGovernance ? governanceR : result))) {
      setError('Sovereign state link offline');
    }
    else setCheckedAt(new Date());
    setLoading(false);
    if (queuedRead.current) {
      queuedRead.current = false;
      void loadSnapshot();
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    let scope = readScope(getSovereignStatus());
    const unsubscribeIdentity = subscribeSovereignStatus((identity) => {
      const nextScope = readScope(identity);
      if (nextScope === scope) return;
      scope = nextScope;
      pendingRead.current?.controller.abort();
      pendingRead.current = null;
      queuedRead.current = false;
      setCheckedAt(null);
      void load();
    });
    const unsubscribeMirror = useMirrorStore.subscribe(
      (state) => state.projection,
      (next) => {
        if (next === 'fresh') void load(false);
      },
    );
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    return () => {
      mounted.current = false;
      unsubscribeIdentity();
      unsubscribeMirror();
      pendingRead.current?.controller.abort();
      pendingRead.current = null;
      queuedRead.current = false;
    };
  }, [load]);

  const act = useCallback(
    async (key, run) => {
      setBusyKey(key);
      setActionError('');
      try {
        await run();
        void load();
      } catch (err) {
        setActionError(err?.message || `Action failed: ${key}`);
      } finally {
        setBusyKey('');
      }
    },
    [load],
  );

  const entries = Array.isArray(autonomy?.entries) ? autonomy.entries : null;
  const trailRows = Array.isArray(trails?.trails) ? trails.trails.slice(0, 8) : null;
  const repoMap = v7.repoMap;
  const resource = v7.resource;
  const hibernation = v7.hibernation;
  const pheromoneRows = Array.isArray(v7.pheromones?.pheromones) ? v7.pheromones.pheromones.slice(0, 4) : null;
  const casteCounts = collectCasteCounts(v7.council);
  const pendingCount = APPROVAL_DECISION_SURFACE_AUTHORITY.pendingCount({
    facts,
    curriculum,
    council: v7.council,
    selfAnalysis: v7.selfAnalysis,
  });
  const resourceMode = resource?.mode || 'unknown';
  const resourceCloud = typeof resource?.cloud_allowed === 'boolean'
    ? resource.cloud_allowed ? 'cloud allowed' : 'cloud blocked'
    : 'cloud posture unavailable';
  const resourceAvailability = readStates ? isAvailable(readStates, 'resource') : false;
  const repoLastScan = repoMap?.lastScan;
  const hibernationRun = hibernation && Object.prototype.hasOwnProperty.call(hibernation, 'lastRun') ? hibernation.lastRun : undefined;
  const hibernationSummary = !hibernation
    ? 'offline'
    : !Object.prototype.hasOwnProperty.call(hibernation, 'lastRun')
      ? 'run state unavailable'
      : hibernationRun === null
        ? 'not run · writes/cloud blocked'
        : hibernationRun && typeof hibernationRun === 'object'
          ? `${countOrUnavailable(hibernationRun.proposalCount, 'proposals')} · ${countOrUnavailable(hibernationRun.cloudCalls, 'cloud calls')}`
          : 'run details unavailable';
  const constitution = v10?.constitution;
  const metaLoop = v10?.metaLoop;
  const councilMemory = v10?.councilMemory;
  const provenance = PROVENANCE_EXPLANATION_SURFACE_AUTHORITY.project(governance);
  const lastKnown = Boolean(checkedAt && (loading || projection === 'stale' || projection === 'snapshot'));
  const stopBadge = SOVEREIGN_HEARTBEAT_SURFACE_AUTHORITY.badge(
    fromEnvelope(governance?.emergencyStop?.engaged),
    lastKnown,
  );
  const snapshotStatus = loading
    ? 'Checking sovereign state'
    : error ? 'Sovereign state unavailable' : lastKnown ? 'Showing last-known state' : 'Last checked';
  const governanceAvailable = isAvailable(readStates, 'governance');
  const factsAvailable = isAvailable(readStates, 'facts');
  const trailsAvailable = isAvailable(readStates, 'trails');
  const curriculumAvailable = isAvailable(readStates, 'curriculum');
  const autonomyAvailable = isAvailable(readStates, 'autonomy');
  const v7ApprovalSourcesAvailable = ['facts', 'curriculum', 'council', 'selfAnalysis'].every((key) => isAvailable(readStates, key));
  const pendingDisplay = !readStates ? 'loading' : v7ApprovalSourcesAvailable ? `${pendingCount} pending item(s)` : 'unavailable';

  return (
    <div className="council-dashboard__body" aria-label="Sovereign state" aria-describedby={statusId}>
      <div className="council-dashboard__snapshot-toolbar">
        <div className="council-dashboard__snapshot-status">
          <span id={statusId} role="status">{snapshotStatus}</span>
          {checkedAt ? (
            <time dateTime={checkedAt.toISOString()}>
              {checkedAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' })}
            </time>
          ) : null}
        </div>
        <button
          type="button"
          className={`council-dashboard__icon-btn${loading ? ' is-refreshing' : ''}`}
          onClick={() => { void load(); }}
          disabled={loading}
          aria-label="Refresh sovereign state"
          title="Refresh sovereign state"
        >
          <RefreshCw size={16} aria-hidden="true" />
        </button>
      </div>
      {loading && !checkedAt ? (
        <div className="council-dashboard__empty">Reading the sovereign ledgers…</div>
      ) : error ? (
        <div className="council-dashboard__empty">{error}</div>
      ) : (
        <div className="council-dashboard__detail">
          <section className="council-dashboard__section" aria-label="V10 truth surface">
            <h3>
              <ShieldCheck size={14} aria-hidden="true" /> Sovereign Organism v10
              <span className={`council-dashboard__badge is-${v10?.localOnly === true ? 'ok' : 'warn'}`}>
                {v10?.localOnly === true ? 'local only' : v10?.localOnly === false ? 'cloud-capable' : 'unavailable'}
              </span>
              <span className="council-dashboard__badge is-warn">
                {textOrUnavailable(v10?.authority)}
              </span>
            </h3>
            <div className="council-dashboard__grid">
              <span>
                <b>Constitution</b>
                {constitution
                  ? `${countOrUnavailable(constitution.casteCount, 'castes')} · ${constitution.frozenCoreProtected === true ? 'frozen core protected' : constitution.frozenCoreProtected === false ? 'frozen core unknown' : 'frozen-core status unavailable'}`
                  : 'offline'}
              </span>
              <span>
                <b>Vulture</b>
                {scanSummary(v10?.vulture)}
              </span>
              <span>
                <b>Ecosystem</b>
                {scanSummary(v10?.ecosystem)}
              </span>
              <span>
                <b>Council memory</b>
                {councilMemory ? countOrUnavailable(councilMemory.deliberationCount, 'deliberation(s)') : 'offline'}
              </span>
              <span>
                <b>Symbol RepoMap</b>
                {repoMapSummary(v10?.symbolRepoMap)}
              </span>
              <span>
                <b>Meta-loop</b>
                {metaLoop
                  ? `${textOrUnavailable(metaLoop.safetyStatus)} · ${countOrUnavailable(metaLoop.proposalCount, 'proposal(s)')}`
                  : 'offline'}
              </span>
            </div>
            <p className="council-dashboard__muted">
              These v10 organs are backend-backed advisory evidence; none can authorize action, mutate policy, self-apply, write files, or bypass approval.
            </p>
          </section>

          <section className="council-dashboard__section" aria-label="Constitution and emergency stop, measured">
            <h3>
              <ShieldCheck size={14} aria-hidden="true" /> Constitution &amp; Emergency Stop
              <span 
                className={`council-dashboard__badge is-${stopBadge.className}`}
                data-testid="emergency-stop-badge"
              >
                {stopBadge.text}
              </span>
            </h3>
            <p className="council-dashboard__muted">
              Distinct from the v10 section's own "Constitution" field above
              (an older, separate caste-count view) — this is the typed,
              digest-verified read-model surface (organs 47/48): every field
              below is either a real measured value or an honest
              "unavailable", never guessed.
            </p>
            <div className="council-dashboard__grid">
              <span>
                <b>Constitution version</b>
                {envelopeText(governance?.constitution?.version)}
              </span>
              <span>
                <b>Ratified by</b>
                {envelopeText(governance?.constitution?.ratified_by_operator_id)}
              </span>
              <span>
                <b>Snapshot digest</b>
                {envelopeText(governance?.constitution?.snapshot_digest, (v) => `${String(v).slice(0, 16)}…`)}
              </span>
              <span>
                <b>Foundation laws</b>
                {envelopeText(governance?.constitution?.foundation_laws_count)}
              </span>
              <span>
                <b>Emergency stop</b>
                {envelopeText(governance?.emergencyStop?.engaged, (v) => (v ? 'engaged' : 'clear'))}
              </span>
              <span>
                <b>Stop reason</b>
                {envelopeText(governance?.emergencyStop?.reason)}
              </span>
            </div>
          </section>

          <ProviderHealthSection governance={governance} available={governanceAvailable} />

          <PendingApprovalsSection governance={governance} available={governanceAvailable} />

          <RoutingDecisionsSection provenance={provenance} available={governanceAvailable} />

          <IsolatedExecutorSection executor={executor} lastKnown={lastKnown} />

          <section className="council-dashboard__section" aria-label="V7 truth surface">
            <h3>
              <ShieldCheck size={14} aria-hidden="true" /> Sovereign Superorganism v7
              <span className={`council-dashboard__badge is-${repoMap?.localOnly ? 'ok' : 'warn'}`}>
                {!readStates || !isAvailable(readStates, 'repoMap') ? 'unavailable' : repoMap?.localOnly ? 'local only' : 'status partial'}
              </span>
              <span className={`council-dashboard__badge is-${resourceAvailability ? resourceTone(resourceMode) : 'warn'}`}>
                {resourceAvailability ? resourceMode : readStates ? 'unavailable' : 'loading'}
              </span>
            </h3>
            <div className="council-dashboard__grid">
              <span>
                <b>RepoMap</b>
                {repoMap
                  ? !Object.prototype.hasOwnProperty.call(repoMap, 'lastScan')
                    ? 'scan state unavailable'
                    : repoLastScan === null
                      ? `not scanned · ${textOrUnavailable(repoMap.activation)}`
                      : repoLastScan && typeof repoLastScan === 'object'
                        ? `${String(repoLastScan.purpose || 'scanned').slice(0, 54)} · ${textOrUnavailable(repoMap.activation)}`
                        : 'scan details unavailable'
                  : 'offline'}
              </span>
              <span>
                <b>Resource</b>
                {!resourceAvailability ? (readStates ? 'unavailable' : 'loading') : resource
                  ? `${resourceMode} · ${resourceCloud}`
                  : 'offline'}
              </span>
              <span>
                <b>Hibernation</b>
                {hibernationSummary}
              </span>
              <span>
                <b>Pheromones</b>
                {!isAvailable(readStates, 'pheromones') || pheromoneRows === null ? 'unavailable' : `${pheromoneRows.length} advisory signal(s)`}
              </span>
              <span>
                <b>Caste contracts</b>
                {!isAvailable(readStates, 'council') ? 'unavailable' : casteCounts.length
                  ? casteCounts.map(([caste, count]) => `${caste} x${count}`).join(', ')
                  : 'none contracted'}
              </span>
              <span>
                <b>Pending proposals</b>
                {pendingDisplay}
              </span>
            </div>
            <p className="council-dashboard__muted">
              RepoMap and pheromones are proposal evidence only; security, verification, and King approval stay authoritative.
            </p>
            {pheromoneRows?.length ? (
              <div className="council-dashboard__route" aria-label="Pheromone trails">
                {pheromoneRows.map((trail) => (
                  <span key={`${trail.type}-${trail.resource}-${trail.id}`}>
                    {trail.type} · {String(trail.resource).slice(0, 42)} · {
                      typeof trail.strength === 'number' && Number.isFinite(trail.strength)
                        ? `${Math.round(trail.strength * 100)}%`
                        : 'strength unavailable'
                    }
                  </span>
                ))}
              </div>
            ) : null}
          </section>

          <section className="council-dashboard__section" aria-label="Earned autonomy ledger">
            <h3>
              <ShieldCheck size={14} aria-hidden="true" /> Earned Autonomy
              {autonomyAvailable && autonomy ? (
                <span className={`council-dashboard__badge is-${autonomy.enabled ? 'ok' : 'warn'}`}>
                  {autonomy.enabled ? `armed · floor ${autonomy.min_successes}` : 'disabled'}
                </span>
              ) : null}
            </h3>
            {!autonomyAvailable || entries === null ? (
              <p>Autonomy ledger unavailable.</p>
            ) : entries.length === 0 ? (
              <p>No action class has earned autonomy — every write still pauses for you.</p>
            ) : (
              entries.map((entry) => (
                <div key={entry.signature} className="council-dashboard__route">
                  <span className={`council-dashboard__badge is-${AUTONOMY_TONE[entry.status] || 'warn'}`}>
                    {entry.status}
                  </span>
                  <span>
                    {entry.action_type} · {entry.target_shape} · streak {entry.streak} (
                    {entry.success_count}✓/{entry.failure_count}✗)
                  </span>
                  {entry.status !== 'revoked' ? (
                    <button
                      type="button"
                      disabled={busyKey === entry.signature}
                      onClick={() =>
                        act(entry.signature, () =>
                          postAction(
                            `/api/v1/development/autonomy/revoke?signature=${encodeURIComponent(entry.signature)}`,
                          ),
                        )
                      }
                    >
                      Revoke
                    </button>
                  ) : null}
                </div>
              ))
            )}
          </section>

          <section className="council-dashboard__section" aria-label="Pending fact proposals">
            <h3>
              <AlertTriangle size={14} aria-hidden="true" /> Facts Awaiting Your Review
            </h3>
            {!factsAvailable ? (
              <p>Pending fact proposals are unavailable.</p>
            ) : facts.length === 0 ? (
              <p>Quarantine is empty — nothing waits to become knowledge.</p>
            ) : (
              facts.map((fact) => (
                <div key={fact.id} className="council-dashboard__route">
                  <span>
                    {fact.subject} — {fact.predicate} — {fact.object}
                  </span>
                  <button
                    type="button"
                    disabled={busyKey === `fact-${fact.id}`}
                    onClick={() =>
                      act(`fact-${fact.id}`, async () => {
                        // Adapter helper: sends the required resolvedBy and
                        // maps the backend's 409 to a contradiction verdict.
                        const result = await APPROVAL_DECISION_SURFACE_AUTHORITY.approveFact(fact.id);
                        if (result === 'contradiction') {
                          throw new Error(
                            `Fact #${fact.id} contradicts active knowledge — it stays pending for reconcile.`,
                          );
                        }
                        if (result !== 'approved') throw new Error(`Could not approve fact #${fact.id}`);
                      })
                    }
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    disabled={busyKey === `fact-${fact.id}`}
                    onClick={() =>
                      act(`fact-${fact.id}`, async () => {
                        const ok = await APPROVAL_DECISION_SURFACE_AUTHORITY.rejectFact(fact.id);
                        if (!ok) throw new Error(`Could not reject fact #${fact.id}`);
                      })
                    }
                  >
                    Reject
                  </button>
                </div>
              ))
            )}
          </section>

          <section className="council-dashboard__section" aria-label="Skill trails">
            <h3>
              <Cloud size={14} aria-hidden="true" /> Skill Trails
              {trails?.summary ? (
                <span className="council-dashboard__badge is-ok">
              {countOrUnavailable(trails.summary.verified, 'verified')} · {countOrUnavailable(trails.summary.candidate, 'candidate')}
                </span>
              ) : null}
            </h3>
            {!trailsAvailable || trailRows === null ? (
              <p>Skill trails are unavailable.</p>
            ) : trailRows.length === 0 ? (
              <p>No trails yet — experience is still being earned.</p>
            ) : (
              trailRows.map((trail, index) => (
                <div key={trail.skill_id ?? index} className="council-dashboard__route">
                  <span className={`council-dashboard__badge is-${trail.status === 'verified' ? 'ok' : 'warn'}`}>
                    {trail.quarantined ? 'quarantined' : trail.status}
                  </span>
                  <span>{String(trail.goal_pattern ?? trail.goal ?? '').slice(0, 64)}</span>
                  <span>{typeof trail.strength === 'number' && Number.isFinite(trail.strength) ? `${Math.round(trail.strength * 100)}%` : 'strength unavailable'}</span>
                </div>
              ))
            )}
          </section>

          <section className="council-dashboard__section" aria-label="Curriculum proposals">
            <h3>
              <FileText size={14} aria-hidden="true" /> Curriculum Proposals
            </h3>
            {!curriculumAvailable ? (
              <p>Curriculum proposals are unavailable.</p>
            ) : curriculum.length === 0 ? (
              <p>No mined proposals — the curriculum is current.</p>
            ) : (
              curriculum.map((proposal) => (
                <div key={proposal.fingerprint} className="council-dashboard__route">
                  <span>
                    {proposal.skill_name} L{proposal.level}: {String(proposal.prompt).slice(0, 64)}
                  </span>
                  <button
                    type="button"
                    disabled={busyKey === proposal.fingerprint}
                    onClick={() =>
                      act(proposal.fingerprint, () =>
                        postAction('/api/v1/development/curriculum/proposals/accept', {
                          fingerprint: proposal.fingerprint,
                        }),
                      )
                    }
                  >
                    Accept
                  </button>
                </div>
              ))
            )}
          </section>

          {actionError ? <p className="council-dashboard__error">{actionError}</p> : null}
        </div>
      )}
    </div>
  );
}
