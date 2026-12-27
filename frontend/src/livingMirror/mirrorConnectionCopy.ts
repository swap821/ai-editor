import type { ExperienceMode } from './experienceMode';

export type MirrorConnectionTone = 'offline' | 'unavailable' | 'checking' | 'stale' | 'ready';

export type MirrorConnectionState = {
  status: 'offline' | 'online' | 'stale';
  connection: 'disconnected' | 'connecting' | 'connected';
  projection: 'unknown' | 'synchronizing' | 'snapshot' | 'fresh' | 'stale' | 'unavailable';
  snapshotReceivedAt: string | null;
  lastEventId: number | null;
  /** Product-owned transport explanation; never shown raw in Guided mode. */
  lastAnnouncement?: string | null;
};

/** The measured operator session (sovereignIdentity's SovereignStatus). */
export type MirrorConnectionIdentity = {
  sessionActive: boolean;
  operatorId?: string | null;
  measured: 'unknown' | 'measured';
};

export type MirrorConnectionCopy = {
  label: string;
  detail: string;
  tone: MirrorConnectionTone;
  canRetry: boolean;
  technical: string;
};

/**
 * Keep transport, snapshot, and continuity separate in the words shown to a
 * person. A socket opening is not evidence that the live projection is
 * current; only the mirror's explicit `fresh` projection earns ready copy.
 */
export function getMirrorConnectionCopy(
  state: MirrorConnectionState,
  mode: ExperienceMode = 'beginner',
  identity?: MirrorConnectionIdentity,
): MirrorConnectionCopy {
  const hasSnapshot = Boolean(state.snapshotReceivedAt);
  const technical = `transport ${state.connection}; projection ${state.projection}; cursor ${state.lastEventId ?? 'unavailable'}`;

  if (state.projection === 'fresh' && state.connection === 'connected' && state.status === 'online') {
    return {
      label: mode === 'expert' ? 'Live projection ready' : 'Live picture is current',
      detail: mode === 'expert' ? 'Continuity has been confirmed.' : 'Connected and up to date.',
      tone: 'ready',
      canRetry: false,
      technical,
    };
  }

  // Access rejection, failed transport and invalid data can all leave the
  // projection unavailable. That state alone proves neither service reachability
  // nor an authentication failure; keep the explanation neutral even after a
  // reconnect replaces the original announcement. Never expose raw errors in Guided.
  // The one state that proves an authentication cause is a measured signed-out
  // session: the backend's session route answered, and no operator is signed in
  // (2026-11-16: a signed-out face said "check the connection").
  const mirrorAccessUnavailable = state.projection === 'unavailable'
    || /(?:http\s*(?:401|403)|unauthori[sz]ed)/i.test(state.lastAnnouncement ?? '');
  if (mirrorAccessUnavailable && identity?.measured === 'measured' && (!identity.sessionActive || identity.operatorId === null)) {
    return {
      label: 'Not signed in',
      detail: mode === 'expert'
        ? 'The backend answered: this browser has no operator session. The operational picture needs one.'
        : 'GAGOS is running, but this browser is not signed in. Sign in to see the live picture.',
      tone: 'unavailable',
      // Trying again signs nobody in; the account control beside it does.
      canRetry: false,
      technical,
    };
  }
  if (mirrorAccessUnavailable) {
    return {
      label: 'Operational picture unavailable',
      detail: mode === 'expert'
        ? 'The operational picture is unconfirmed. Check the service connection or operator session.'
        : 'The live picture is unavailable. Check the connection, then try again.',
      tone: 'unavailable',
      canRetry: true,
      technical,
    };
  }

  if (hasSnapshot && (state.projection === 'stale' || state.connection !== 'connected' || (state.status === 'stale' && state.projection !== 'snapshot'))) {
    return {
      label: mode === 'expert' ? 'Transport reconnecting' : 'Showing the last known picture',
      detail: mode === 'expert'
        ? 'The displayed projection is stale; new state is not confirmed.'
        : 'Reconnecting. New changes are not confirmed yet.',
      tone: 'stale',
      canRetry: true,
      technical,
    };
  }

  if (state.connection === 'connecting' || state.projection === 'synchronizing') {
    return {
      label: mode === 'expert' ? 'Transport connecting' : 'Connecting to GAGOS…',
      detail: mode === 'expert' ? 'Reading the local snapshot.' : 'Checking the local operational picture.',
      tone: 'checking',
      canRetry: false,
      technical,
    };
  }

  if (state.connection === 'connected' && state.projection === 'snapshot') {
    return {
      label: mode === 'expert' ? 'Transport connected' : 'Connection open',
      detail: mode === 'expert'
        ? 'Transport is open, but continuity is not yet confirmed.'
        : 'Checking that the live picture has no gap.',
      tone: 'checking',
      canRetry: false,
      technical,
    };
  }

  return {
    label: mode === 'expert' ? 'Operational state unavailable' : 'GAGOS is offline',
    detail: mode === 'expert' ? 'No confirmed operational snapshot is available.' : 'Start the local service, then try again.',
    tone: 'offline',
    canRetry: true,
    technical,
  };
}
