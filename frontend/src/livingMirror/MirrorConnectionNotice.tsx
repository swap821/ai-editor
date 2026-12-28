import { useEffect, useState } from 'react';
// Phase B: on a wide screen, at rest and working, the line waits without a
// panel (livingMirror.being.css, livingMirror.working.css) and its details
// stay closed, on demand.
import { BEING_REST_QUERY } from './beingRest';
import { createPortal } from 'react-dom';
import type { ExperienceMode } from './experienceMode';
import { getMirrorConnectionCopy, type MirrorConnectionIdentity } from './mirrorConnectionCopy';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { startMirrorClient, stopMirrorClient } from '../superbrain/lib/aiosMirror';
import { refreshSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import { RenderingQualityControls } from './RenderingQualityControls';
import { RestSlot } from './RestSlot';
import { useInRestMenu } from './restSlots';

const COMPACT_CONNECTION_QUERY = '(max-width: 767px)';

function detailsOpenByDefault(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return true;
  if (window.matchMedia(COMPACT_CONNECTION_QUERY).matches) return false;
  return !window.matchMedia(BEING_REST_QUERY).matches;
}

type MirrorConnectionNoticeProps = {
  experienceMode?: ExperienceMode;
  onOpenAuthority?: (trigger: HTMLButtonElement) => void;
  detailsHost?: HTMLElement | null;
  onPhoneAccountHost?: (element: HTMLSpanElement | null) => void;
  /** The measured operator session; signed out, the notice says so. */
  identity?: MirrorConnectionIdentity;
};

export function MirrorConnectionNotice({ experienceMode = 'beginner', onOpenAuthority, detailsHost = null, onPhoneAccountHost, identity }: MirrorConnectionNoticeProps) {
  const mirror = useMirrorStore();
  const copy = getMirrorConnectionCopy(mirror, experienceMode, identity);
  const [detailsOpen, setDetailsOpen] = useState(detailsOpenByDefault);
  const inMenu = useInRestMenu() && !detailsHost;
  const authorityWaits = Boolean(mirror.approvalRequired && onOpenAuthority && experienceMode === 'expert');

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;

    // The layout changed (a breakpoint): the details take its default again.
    const queries = [window.matchMedia(COMPACT_CONNECTION_QUERY), window.matchMedia(BEING_REST_QUERY)];
    const handleViewportChange = () => setDetailsOpen(detailsOpenByDefault());
    handleViewportChange();
    for (const query of queries) query.addEventListener('change', handleViewportChange);
    return () => { for (const query of queries) query.removeEventListener('change', handleViewportChange); };
  }, []);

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
    <summary>{inMenu
      ? <><span className="lm-rest-menu__label">Connection</span><span className="lm-rest-menu__value">{copy.tone === 'ready' ? 'Connected' : copy.label}</span></>
      : 'More connection details'}</summary>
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
      // At rest a good connection is only the dot on the menu (livingMirror.being.css).
      data-quiet={copy.tone === 'ready' && !authorityWaits ? 'true' : 'false'}
      role="status"
      aria-live="polite"
    >
      <span className="lm-connection__signal" aria-hidden="true" />
      <div className="lm-connection__message">
        <strong>{copy.label}</strong>
        {detailsHost ? createPortal(connectionDetails, detailsHost) : <RestSlot name="connection">{connectionDetails}</RestSlot>}
      </div>
      <div className="lm-connection__actions">
        {copy.canRetry ? <button type="button" onClick={retry}>Try again</button> : null}
        {authorityWaits ? (
          <button type="button" onClick={(event) => onOpenAuthority?.(event.currentTarget)}>Pending authority needs review</button>
        ) : null}
      </div>
    </div>
  );
}
