/**
 * How the Sovereign State panel says a measured value: a MetricEnvelope's
 * real value or an honest "unavailable", and the isolated executor's badge.
 * Moved out of SovereignStatePanel.jsx unchanged (2026-12-08).
 */
import { displayValue, fromEnvelope, isMeasured } from '../types/measuredState';

/** A MetricEnvelope-shaped field: {value, status, source, ...}. Renders the
 * real value when measured, an honest "unavailable" when not -- never a
 * silently-guessed default. */
export function envelopeText(envelope, formatValue = (v) => String(v)) {
  return displayValue(fromEnvelope(envelope), 'unavailable', formatValue);
}

/** Executor badge tone/text, with "unknown" kept distinct from "broken".
 *
 * Reachability is only meaningful once we know the executor is configured, so
 * the checks are ordered: unknown-configured first, then not-configured, then
 * unknown-reachability, and only then a real reachable/unreachable verdict.
 */
function executorState(executor) {
  const configured = fromEnvelope(executor?.configured);
  const reachable = fromEnvelope(executor?.reachable);
  if (!isMeasured(configured)) return 'unknown';
  if (!configured.value) return 'not-configured';
  if (!isMeasured(reachable)) return 'unknown-reachability';
  return reachable.value ? 'reachable' : 'unreachable';
}

const EXECUTOR_TONE = {
  reachable: 'ok',
  unreachable: 'danger',
  'not-configured': 'warn',
  'unknown-reachability': 'warn',
  unknown: 'warn',
};

const EXECUTOR_TEXT = {
  reachable: 'reachable',
  unreachable: 'unreachable',
  'not-configured': 'not configured',
  'unknown-reachability': 'reachability unknown',
  unknown: 'unavailable',
};

export function executorTone(executor) {
  return EXECUTOR_TONE[executorState(executor)];
}

export function executorSummary(executor) {
  return EXECUTOR_TEXT[executorState(executor)];
}
