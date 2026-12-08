/**
 * The Sovereign State panel's read-only governance sections: provider
 * health, pending approvals, routing decisions and the isolated executor.
 *
 * Moved out of SovereignStatePanel.jsx unchanged (2026-12-08), so the panel
 * fits the size GAGOS may edit. The organ authority classes stay in the
 * panel, where organs 48-51's evidence names them.
 */
import { AlertTriangle, ShieldCheck } from 'lucide-react';
import { booleanTone, fromEnvelope, isMeasured } from '../types/measuredState';
import { envelopeText, executorSummary, executorTone } from './sovereignEnvelope';

/** Providers with at least one real recorded call outcome. */
export function ProviderHealthSection({ governance, available }) {
  return (
    <section className="council-dashboard__section" aria-label="Provider health, measured">
        <h3>
          <ShieldCheck size={14} aria-hidden="true" /> Provider Health
        <span className={`council-dashboard__badge is-${available ? 'ok' : 'warn'}`}>
          {available ? `${(governance?.providerHealth ?? []).length} observed` : 'unavailable'}
        </span>
      </h3>
      <p className="council-dashboard__muted">
        Only providers with at least one real recorded call outcome are shown — a never-called provider is never presented as "healthy".
      </p>
      {!available ? (
        <p>Provider observations are unavailable.</p>
      ) : (governance?.providerHealth ?? []).length === 0 ? (
        <p>No provider calls observed yet this process.</p>
      ) : (
        (governance?.providerHealth ?? []).map((p) => (
          <div key={p.provider} className="council-dashboard__route">
            {/* `p.reachable?.value ? 'ok' : 'danger'` painted a provider
                we simply have not measured as FAILING. An unmeasured
                provider is unknown, not unhealthy. */}
            <span
              className={`council-dashboard__badge is-${booleanTone(
                fromEnvelope(p.reachable),
                { whenTrue: 'ok', whenFalse: 'danger', whenUnknown: 'warn' },
              )}`}
            >
              {envelopeText(p.circuit_state)}
            </span>
            <span>
              {p.provider} · {envelopeText(p.recent_failure_count)} recent failure(s)
            </span>
          </div>
        ))
      )}
    </section>
  );
}

/** Capabilities awaiting consumption, read-only. */
export function PendingApprovalsSection({ governance, available }) {
  return (
    <section className="council-dashboard__section" aria-label="Pending approvals, measured">
        <h3>
          <AlertTriangle size={14} aria-hidden="true" /> Pending Approvals
        <span className="council-dashboard__badge is-warn">
          {available ? `${(governance?.approvals ?? []).length} pending` : 'unavailable'}
        </span>
      </h3>
      <p className="council-dashboard__muted">
        A real, read-only enumeration of every capability awaiting consumption (CapabilityAuthority) — never exposes a usable bearer token.
      </p>
      {!available ? (
        <p>Pending approvals are unavailable.</p>
      ) : (governance?.approvals ?? []).length === 0 ? (
        <p>Nothing awaiting consumption right now.</p>
      ) : (
        (governance?.approvals ?? []).map((a, index) => (
          <div key={index} className="council-dashboard__route">
            <span>{envelopeText(a.requested_action)}</span>
            <span>{envelopeText(a.mission_id)}</span>
            <span>{envelopeText(a.scope)}</span>
          </div>
        ))
      )}
    </section>
  );
}

/** Why the router picked a model, and what each cloud call had removed. */
export function RoutingDecisionsSection({ provenance, available }) {
  return (
    <section className="council-dashboard__section" aria-label="Routing decisions, measured">
        <h3>
          <ShieldCheck size={14} aria-hidden="true" /> Provenance &amp; Explanation
        <span className={`council-dashboard__badge is-${available ? 'ok' : 'warn'}`}>
          {available ? `${provenance.routingDecisions.length} recent turn(s)` : 'unavailable'}
        </span>
      </h3>
      <p className="council-dashboard__muted">
        Why the router picked a model, for the most recent real turns — sourced from durably recorded routing metadata, never guessed.
      </p>
      {!available ? (
        <p>Routing decisions are unavailable.</p>
      ) : provenance.routingDecisions.length === 0 ? (
        <p>No routed turn recorded yet this session.</p>
      ) : (
        provenance.routingDecisions.map((d, index) => (
          <div key={index} className="council-dashboard__route">
            {/* This compared the DISPLAY STRING to 'cloud', so an
                unmeasured privacy status rendered as 'unavailable',
                failed the comparison, and was painted green -- an
                unknown privacy posture shown as safe. Of the three
                badge bugs here this was the dangerous one: it is a
                reassuring claim about exactly the thing an operator
                most needs the truth about. Decided on the envelope's
                real status now, not on rendered text. */}
            <span
              className={`council-dashboard__badge is-${
                !isMeasured(fromEnvelope(d.privacy))
                  ? 'warn'
                  : envelopeText(d.privacy) === 'cloud'
                    ? 'warn'
                    : 'ok'
              }`}
            >
              {envelopeText(d.privacy)}
            </span>
            <span>
              {envelopeText(d.provider)} · {envelopeText(d.model)} · {envelopeText(d.task)}
            </span>
            <span>{envelopeText(d.recorded_at)}</span>
          </div>
        ))
      )}
      <p className="council-dashboard__muted" style={{ marginTop: '8px' }}>
        What was sent / what was removed before a cloud call — real per-call redaction counts, never a second logging sink.
      </p>
      {!available ? (
        <p>Privacy audits are unavailable.</p>
      ) : provenance.privacyAudits.length === 0 ? (
        <p>No cloud call audited yet this session.</p>
      ) : (
        provenance.privacyAudits.map((a, index) => (
          <div key={index} className="council-dashboard__route" aria-label="Privacy audit">
            <span>{envelopeText(a.provider)}</span>
            <span>
              {envelopeText(a.redacted_paths)} path(s) · {envelopeText(a.redacted_credentials)} credential(s) · {envelopeText(a.redacted_secrets)} secret(s)
            </span>
            <span>{envelopeText(a.recorded_at)}</span>
          </div>
        ))
      )}
    </section>
  );
}

/** The isolated executor's configuration and reachability. */
export function IsolatedExecutorSection({ executor, lastKnown }) {
  return (
    <section className="council-dashboard__section" aria-label="Isolated executor, measured">
      <h3>
        <ShieldCheck size={14} aria-hidden="true" /> Isolated Executor
        {/* Raw `?.value` again: an executor whose reachability was
            never measured was reported as 'unreachable', which is a
            failure claim we did not observe. "not configured" is
            likewise only true when `configured` was actually measured
            false -- otherwise the honest answer is that we do not know. */}
        <span
          className={`council-dashboard__badge is-${lastKnown && executor ? 'warn' : executorTone(executor)}`}
        >
          {lastKnown && executor ? 'Last known' : executorSummary(executor)}
        </span>
      </h3>
      <div className="council-dashboard__grid">
        <span>
          <b>Configured</b>
          {envelopeText(executor?.configured, (v) => (v ? 'yes' : 'no'))}
        </span>
        <span>
          <b>Reachable</b>
          {envelopeText(executor?.reachable, (v) => (v ? 'yes' : 'no'))}
        </span>
        <span>
          <b>Runtime</b>
          {envelopeText(executor?.runtime)}
        </span>
        <span>
          <b>Reason</b>
          {envelopeText(executor?.reason)}
        </span>
      </div>
    </section>
  );
}
