import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import type { ExperienceMode } from './experienceMode';
import { getMirrorConnectionCopy, type MirrorConnectionIdentity } from './mirrorConnectionCopy';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { startMirrorClient, stopMirrorClient } from '../superbrain/lib/aiosMirror';
import { refreshSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import { RenderingQualityControls } from './RenderingQualityControls';

const COMPACT_CONNECTION_QUERY = '(max-width: 767px)';
/** Frontend plan Phase B: at rest on a wide screen the line waits beside the
 *  being's intake (livingMirror.being.css) and its details stay closed, on
 *  demand. The same media query as that stylesheet. */
const BEING_REST_QUERY = '(min-width: 1200px) and (min-height: 700px)';

function detailsOpenByDefault(atRest: boolean): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return true;
  if (window.matchMedia(COMPACT_CONNECTION_QUERY).matches) return false;
  return !(atRest && window.matchMedia(BEING_REST_QUERY).matches);
}

type MirrorConnectionNoticeProps = {
  experienceMode?: ExperienceMode;
  onOpenAuthority?: (trigger: HTMLButtonElement) => void;
  detailsHost?: HTMLElement | null;
  onPhoneAccountHost?: (element: HTMLSpanElement | null) => void;
  /** The measured operator session; signed out, the notice says so. */
  identity?: MirrorConnectionIdentity;
  /** The face is at rest (no work open): on a wide screen the details wait closed. */
  atRest?: boolean;
};

export function MirrorConnectionNotice({ experienceMode = 'beginner', onOpenAuthority, detailsHost = null, onPhoneAccountHost, identity, atRest = false }: MirrorConnectionNoticeProps) {
  const mirror = useMirrorStore();
  const copy = getMirrorConnectionCopy(mirror, experienceMode, identity);
  const [detailsOpen, setDetailsOpen] = useState(() => detailsOpenByDefault(atRest));

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;

    // The layout changed (a breakpoint, or work opened or closed): the details
    // take that layout's default again.
    const queries = [window.matchMedia(COMPACT_CONNECTION_QUERY), window.matchMedia(BEING_REST_QUERY)];
    const handleViewportChange = () => setDetailsOpen(detailsOpenByDefault(atRest));
    handleViewportChange();
    for (const query of queries) query.addEventListener('change', handleViewportChange);
    return () => { for (const query of queries) query.removeEventListener('change', handleViewportChange); };
  }, [atRest]);

  const retry = () => {
    if (identity && (identity.measured !== 'measured' || !identity.sessionActive || identity.operatorId === null)) {
      void refreshSovereignStatus();
      return;
    }
    stopMirrorClient();
    void startMirrorClient();
  };

  const connectionDetails = <details className="lm-connection__details" open={detailsOpen}
    onToggle={(event) => setDetailsOpen(event.currentTarget.open)}>
    <summary>More connection details</summary>
    <span className="lm-connection__detail-content">
      <span className="lm-connection__detail">{copy.detail}</span>
      {experienceMode === 'expert' ? <span className="lm-connection__technical">{copy.technical}</span> : null}
      {mirror.snapshotReceivedAt ? <span className="lm-connection__snapshot">Snapshot {new Date(mirror.snapshotReceivedAt).toLocaleTimeString()}</span> : null}
      {mirror.compatibility ? <span>{mirror.compatibility}</span> : null}
      <RenderingQualityControls />
      {onPhoneAccountHost ? <span className="lm-account-control-slot" ref={onPhoneAccountHost} /> : null}
    </span>
  </details>;
  return (
    <div
      className={`lm-connection lm-connection--${copy.tone}`}
      data-details-open={detailsOpen ? 'true' : 'false'}
      role="status"
      aria-live="polite"
    >
      <span className="lm-connection__signal" aria-hidden="true" />
      <div className="lm-connection__message">
        <strong>{copy.label}</strong>
        {detailsHost ? createPortal(connectionDetails, detailsHost) : connectionDetails}
      </div>
      <div className="lm-connection__actions">
        {copy.canRetry ? <button type="button" onClick={retry}>Try again</button> : null}
        {mirror.approvalRequired && onOpenAuthority && experienceMode === 'expert' ? (
          <button type="button" onClick={(event) => onOpenAuthority(event.currentTarget)}>Pending authority needs review</button>
        ) : null}
      </div>
    </div>
  );
}
