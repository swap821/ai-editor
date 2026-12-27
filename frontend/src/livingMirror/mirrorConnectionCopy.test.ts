import { describe, expect, it } from 'vitest';
import { getMirrorConnectionCopy } from './mirrorConnectionCopy';

const base = {
  status: 'offline' as const,
  connection: 'disconnected' as const,
  projection: 'unknown' as const,
  snapshotReceivedAt: null,
  lastEventId: null,
};

describe('mirror connection copy', () => {
  it('uses plain recovery language before any operational snapshot exists', () => {
    expect(getMirrorConnectionCopy(base, 'beginner')).toMatchObject({
      label: 'GAGOS is offline',
      detail: 'Start the local service, then try again.',
      tone: 'offline',
      canRetry: true,
    });
  });

  it('describes an interrupted connection as last-known state, not current truth', () => {
    expect(getMirrorConnectionCopy({
      ...base,
      status: 'stale',
      connection: 'connecting',
      projection: 'stale',
      snapshotReceivedAt: '2026-09-21T12:00:00.000Z',
      lastEventId: 18,
    }, 'beginner')).toMatchObject({
      label: 'Showing the last known picture',
      detail: 'Reconnecting. New changes are not confirmed yet.',
      tone: 'stale',
      canRetry: true,
    });
  });

  it('does not call a transport connection a synchronized projection', () => {
    expect(getMirrorConnectionCopy({
      ...base,
      status: 'stale',
      connection: 'connected',
      projection: 'snapshot',
      snapshotReceivedAt: '2026-09-21T12:00:00.000Z',
      lastEventId: 18,
    }, 'beginner')).toMatchObject({
      label: 'Connection open',
      detail: 'Checking that the live picture has no gap.',
      tone: 'checking',
      canRetry: false,
    });
  });

  it('only says the picture is current for a fresh projection', () => {
    expect(getMirrorConnectionCopy({
      ...base,
      status: 'online',
      connection: 'connected',
      projection: 'fresh',
      snapshotReceivedAt: '2026-09-21T12:00:00.000Z',
      lastEventId: 19,
    }, 'beginner')).toMatchObject({
      label: 'Live picture is current',
      detail: 'Connected and up to date.',
      tone: 'ready',
      canRetry: false,
    });
  });

  it('keeps unavailable mirror access distinct from a confirmed live picture', () => {
    expect(getMirrorConnectionCopy({
      ...base,
      connection: 'connecting',
      projection: 'unavailable',
      lastAnnouncement: 'Snapshot unavailable (HTTP 401).',
    }, 'beginner')).toMatchObject({
      label: 'Operational picture unavailable',
      detail: 'The live picture is unavailable. Check the connection, then try again.',
      tone: 'unavailable',
      canRetry: true,
    });
  });

  it('says not signed in only for a measured signed-out session', () => {
    const unavailable = { ...base, connection: 'connecting' as const, projection: 'unavailable' as const };
    const signedOut = { sessionActive: false, measured: 'measured' as const };
    expect(getMirrorConnectionCopy(unavailable, 'beginner', signedOut)).toMatchObject({
      label: 'Not signed in',
      detail: 'GAGOS is running, but this browser is not signed in. Sign in to see the live picture.',
      tone: 'unavailable',
      canRetry: false,
    });
    expect(getMirrorConnectionCopy(unavailable, 'expert', signedOut).detail)
      .toBe('The backend answered: this browser has no operator session. The operational picture needs one.');
  });

  it('keeps an unmeasured or signed-in session neutral', () => {
    const unavailable = { ...base, connection: 'connecting' as const, projection: 'unavailable' as const };
    expect(getMirrorConnectionCopy(unavailable, 'beginner', { sessionActive: false, measured: 'unknown' }).label)
      .toBe('Operational picture unavailable');
    expect(getMirrorConnectionCopy(unavailable, 'beginner', { sessionActive: true, measured: 'measured' }).label)
      .toBe('Operational picture unavailable');
  });

  it('still says the picture is current for a fresh projection whatever the session', () => {
    expect(getMirrorConnectionCopy(
      { ...base, status: 'online', connection: 'connected', projection: 'fresh' },
      'beginner',
      { sessionActive: false, measured: 'measured' },
    ).label).toBe('Live picture is current');
  });

  it('does not let an old access error override a freshly confirmed projection', () => {
    expect(getMirrorConnectionCopy({
      ...base,
      status: 'online',
      connection: 'connected',
      projection: 'fresh',
      snapshotReceivedAt: '2026-09-21T12:00:00.000Z',
      lastEventId: 19,
      lastAnnouncement: 'Snapshot unavailable (HTTP 401).',
    }, 'beginner')).toMatchObject({
      label: 'Live picture is current',
      tone: 'ready',
      canRetry: false,
    });
  });

  it('keeps the technical evidence visible in Expert mode', () => {
    const copy = getMirrorConnectionCopy({
      ...base,
      status: 'stale',
      connection: 'connected',
      projection: 'snapshot',
      snapshotReceivedAt: '2026-09-21T12:00:00.000Z',
      lastEventId: 18,
    }, 'expert');

    expect(copy.label).toBe('Transport connected');
    expect(copy.detail).toContain('continuity is not yet confirmed');
    expect(copy.technical).toContain('cursor 18');
  });
});
