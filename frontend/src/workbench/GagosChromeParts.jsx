/**
 * GagosChrome's small components: local-work readiness, icons, the human-state
 * hint and the lazily loaded Expert panels.
 *
 * Moved verbatim out of GagosChrome.jsx on 2026-12-01 (frontend plan F3), so
 * the component's file fits GAGOS's 40,000-character bound and GAGOS can work
 * on its own face. Product only, like GagosChrome: not mirrored to the lab.
 */
import { lazy, useId, useLayoutEffect, useRef, useState } from 'react';
import { useResource } from '../livingMirror/resource';
import {
  localWorkReadinessAdvice,
} from './gagosChromeHelpers';

const localWorkReadinessRequest = { cache: 'no-store', redirect: 'error' };

function readLocalWorkReadiness(payload) {
  const status = payload?.status;
  if (!Object.hasOwn(localWorkReadinessAdvice, status)) {
    throw new Error('Unsupported Local-only Work readiness response');
  }
  const model = typeof payload.model === 'string' ? payload.model.trim() : '';
  if (status === 'ready' && !model) throw new Error('Local readiness did not identify an installed model');
  return { status, model };
}

const readinessIsEmpty = () => false;

function useLocalWorkReadiness(enabled = true) {
  const readiness = useResource(
    enabled ? '/api/v1/models/local/work-readiness' : null, readLocalWorkReadiness, readinessIsEmpty, localWorkReadinessRequest,
  );
  const checking = readiness.status === 'loading';
  const result = readiness.status === 'available' ? readiness.data : null;
  const advice = checking ? ' Checking Ollama…'
    : !result ? ' Could not check Ollama readiness.'
    : result.status === 'ready' && result.model ? ` ${result.model} is installed.`
    : localWorkReadinessAdvice[result.status];
  return { checking, result, advice, refresh: readiness.refresh };
}

export function LocalWorkRouteStatus({ id, job }) {
  const [requestedCheck, setRequestedCheck] = useState(false);
  const { checking, result, advice, refresh } = useLocalWorkReadiness();
  const canRecheck = requestedCheck || (!checking && result?.status !== 'ready');
  return (
    <div className="gagos-local-status">
      <p id={id} role="status">{job ? 'Work requests Local-only inference.' : 'Chat and jobs stay on this laptop.'}{advice}</p>
      {canRecheck ? (
        <button type="button" className="gagos-local-work" aria-disabled={checking}
          onClick={() => {
            if (checking) return;
            setRequestedCheck(true);
            refresh();
          }}>Check again</button>
      ) : null}
    </div>
  );
}

export function LocalWorkSetupCheck() {
  const id = useId();
  const resultRef = useRef(null);
  const [requestedCheck, setRequestedCheck] = useState(false);
  const { checking, advice, refresh } = useLocalWorkReadiness(requestedCheck);
  useLayoutEffect(() => {
    if (!requestedCheck) return;
    const result = resultRef.current;
    const context = result?.closest('.gagos-chat__context');
    if (!context?.clientHeight) return;
    const overflow = result.getBoundingClientRect().bottom - context.getBoundingClientRect().bottom;
    if (overflow > 0) context.scrollTop += overflow;
  }, [requestedCheck, advice]);
  return <>
    <button type="button" className="gagos-retry" aria-disabled={requestedCheck && checking}
      aria-describedby={requestedCheck ? id : undefined}
      onClick={() => {
        if (!requestedCheck) setRequestedCheck(true);
        else if (!checking) refresh();
      }}>{requestedCheck ? 'Check again' : 'Check local setup'}</button>
    <span ref={resultRef} id={id} role="status" className={requestedCheck ? 'gagos-local-check-result' : 'gagos-sr-only'}>
      {requestedCheck ? `Local setup.${advice}` : ''}
    </span>
  </>;
}

// These surfaces are Expert-only. Keep their modules out of Guided startup;
// the same components remain available when the technical mode is selected.
export const ExpertSwarmHUD = lazy(() => import('../superbrain/components/ui/SwarmHUD'));
export const ExpertCouncilDashboard = lazy(() => import('./CouncilDashboard'));
export const ExpertOperatorProfileCard = lazy(() => import('./OperatorProfileCard'));
export const ExpertTrustHalo = lazy(() => import('./TrustHalo'));

export function SendIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <line x1="22" y1="2" x2="11" y2="13" />
      <polygon points="22 2 15 22 11 13 2 9 22 2" />
    </svg>
  );
}

export function StopIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <rect x="4" y="4" width="16" height="16" rx="2" />
    </svg>
  );
}

export function MicIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
      <line x1="12" y1="19" x2="12" y2="23" />
      <line x1="8" y1="23" x2="16" y2="23" />
    </svg>
  );
}

export function SpeakerIcon({ muted }) {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
      {muted ? (
        <>
          <line x1="22" y1="9" x2="16" y2="15" />
          <line x1="16" y1="9" x2="22" y2="15" />
        </>
      ) : (
        <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
      )}
    </svg>
  );
}

/** Organ 30: the deterministic classify_human_state() guess, always visible
 *  and always correctable -- never gates or authorizes anything (the backend
 *  pins grants_authority: false on every hypothesis). A quiet, closable hint
 *  under the operator's own message, not a modal or an interruption. */
const HUMAN_STATE_LABELS = {
  frustrated: 'frustrated',
  rushed: 'in a hurry',
  decisive: 'decisive',
  uncertain: 'unsure',
  exploratory: 'exploring',
  neutral: 'neutral',
};

export function HumanStateHint({ humanState, open, onToggle, onCorrect }) {
  if (!humanState) return null;
  if (humanState.corrected) {
    return (
      <span className="gagos-humanstate gagos-humanstate--noted" aria-live="polite">
        noted
      </span>
    );
  }
  return (
    <span className="gagos-humanstate">
      <button
        type="button"
        className="gagos-humanstate__toggle"
        onClick={onToggle}
        aria-expanded={open}
        aria-label={`Sensed: ${HUMAN_STATE_LABELS[humanState.state] || humanState.state}. Correct this.`}
      >
        sensed: {HUMAN_STATE_LABELS[humanState.state] || humanState.state}
        <span className="gagos-humanstate__edit" aria-hidden="true">
          {' '}
          · not quite?
        </span>
      </button>
      {open ? (
        <span className="gagos-humanstate__picker" role="group" aria-label="Correct the sensed state">
          {Object.keys(HUMAN_STATE_LABELS).map((state) => (
            <button
              key={state}
              type="button"
              className="gagos-humanstate__option"
              disabled={state === humanState.state}
              onClick={() => onCorrect(state)}
            >
              {HUMAN_STATE_LABELS[state]}
            </button>
          ))}
        </span>
      ) : null}
    </span>
  );
}
