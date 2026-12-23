/** One generation-fenced owner for snapshot + canonical stream. */
import { useMirrorStore } from './mirrorStore';
import { dispatchLivingMirrorEvent } from './livingMirrorRegistry';
import { humanizeRedactionMarkers } from './aiosAdapter';
import { isRecord, stringList } from '../../livingMirror/contracts';
import { API_BASE } from '../../config';

const SNAPSHOT_URL = `${API_BASE}/api/v1/mirror/snapshot`;
const RENEW_MS = 30_000;

let source: EventSource | null = null;
let controller: AbortController | null = null;
let timer: ReturnType<typeof setTimeout> | null = null;
let running = false;
let generation = 0;
let startPromise: Promise<void> | null = null;
let retryDelay = 1000;

const record = (raw: string): Record<string, unknown> | null => {
  try { const value: unknown = JSON.parse(raw); return isRecord(value) ? value : null; } catch { return null; }
};
const validSnapshot = (data: unknown): data is Record<string, unknown> => isRecord(data)
  && data.status === 'online' && ['measured', 'stale'].includes(String(data.state))
  && typeof data.last_event_id === 'number' && Number.isSafeInteger(data.last_event_id) && data.last_event_id >= 0
  && ['active_workers', 'active_missions', 'active_castes'].every((key) => stringList(data[key]))
  && typeof data.phase === 'string';

function cancelTransport() {
  controller?.abort(); controller = null;
  source?.close(); source = null;
  if (timer !== null) clearTimeout(timer);
  timer = null;
}

function reconnect(reason: string, immediate = false) {
  if (!running) return;
  generation += 1;
  cancelTransport();
  useMirrorStore.getState().markStale(reason);
  useMirrorStore.getState().setConnection('connecting');
  const delay = immediate ? 0 : retryDelay;
  retryDelay = Math.min(retryDelay * 2, 30000);
  timer = setTimeout(() => { timer = null; startPromise = connect(generation); }, delay);
}

/** Reads again what no event brings, beside the live stream. Until 2026-12-23 the
 *  healthy stream itself was ended for it, and the picture went stale every 30 s. */
async function renewMeasures(owns: () => boolean): Promise<void> {
  let data: unknown = null;
  try {
    const response = await fetch(SNAPSHOT_URL, { credentials: 'include', signal: controller?.signal });
    if (response.ok) data = await response.json();
  } catch { /* the reconnect below says what is wrong */ }
  if (!owns()) return;
  if (!validSnapshot(data)) { reconnect('Refreshing the last-known snapshot.', true); return; }
  useMirrorStore.getState().setMeasures(data);
  timer = setTimeout(() => void renewMeasures(owns), RENEW_MS);
}

async function connect(epoch: number): Promise<void> {
  const active = () => running && generation === epoch;
  const request = new AbortController();
  controller = request;
  useMirrorStore.getState().setConnection('connecting');
  if (!useMirrorStore.getState().snapshotReceivedAt) useMirrorStore.setState({ projection: 'synchronizing' });
  let watermark: number | null = null;
  try {
    const response = await fetch(SNAPSHOT_URL, { credentials: 'include', signal: request.signal });
    if (!active()) return;
    if (!response.ok) throw new Error(response.status === 401 ? 'Connect your operator session to inspect operational state.' : `Snapshot unavailable (HTTP ${response.status}).`);
    const data: unknown = await response.json();
    if (!active()) return;
    if (!validSnapshot(data)) throw new Error('Snapshot schema is incomplete; operational state remains unavailable.');
    useMirrorStore.getState().setSnapshot(data);
    watermark = data.last_event_id as number;
  } catch (error) {
    if (!active()) return;
    useMirrorStore.getState().markStale(error instanceof Error ? error.message : 'Snapshot unavailable.');
  }
  if (!active()) return;
  const stream = new EventSource(`${API_BASE}/api/v1/mirror/stream${watermark === null ? '' : `?last_event_id=${watermark}`}`, { withCredentials: true });
  source = stream;
  let streamSynchronized = false;
  let barrierCursor: number | null = null;
  const owns = () => active() && source === stream;
  stream.onopen = () => {
    if (!owns()) return;
    retryDelay = 1000;
    useMirrorStore.getState().setConnection('connected');
    useMirrorStore.getState().setAnnouncement('Event transport connected. Replaying changes before declaring the picture current.');
    // The projection stays snapshot/stale until the server proves the
    // replay-to-live handoff with a named sync_complete frame.
    timer = setTimeout(() => reconnect('Refreshing the last-known snapshot.', true), RENEW_MS);
  };
  stream.onerror = () => { if (owns()) reconnect('Event connection interrupted; displayed records are last-known.'); };
  stream.addEventListener('snapshot_required', (event) => {
    if (!owns()) return;
    const data = record((event as MessageEvent<string>).data ?? '');
    useMirrorStore.getState().setSnapshotRequired(typeof data?.reason === 'string' ? data.reason : undefined);
    reconnect('A fresh snapshot is required before continuity can be assessed.', true);
  });
  stream.addEventListener('sync_complete', (event) => {
    if (!owns()) return;
    const data = record((event as MessageEvent<string>).data ?? '');
    const cursor = data && typeof data.cursor === 'number' && Number.isSafeInteger(data.cursor) && data.cursor >= 0
      ? data.cursor : null;
    if (cursor === null || !useMirrorStore.getState().confirmFresh(cursor)) {
      useMirrorStore.getState().setSnapshotRequired('sync_incomplete');
      reconnect('The backend could not prove a contiguous replay-to-live handoff.', true);
      return;
    }
    barrierCursor = cursor;
    streamSynchronized = true;
    if (timer !== null) clearTimeout(timer);
    timer = setTimeout(() => void renewMeasures(owns), RENEW_MS);
    useMirrorStore.getState().setAnnouncement('Live mirror synchronized.');
  });
  stream.onmessage = (event) => {
    if (!owns()) return;
    const canonical = record(event.data);
    if (!canonical || typeof canonical.eventType !== 'string' || !canonical.eventType.trim() || !isRecord(canonical.payload)) {
      useMirrorStore.getState().setAnnouncement('Malformed mirror event ignored.'); return;
    }
    if (!/^\d+$/.test(event.lastEventId) || !Number.isSafeInteger(Number(event.lastEventId))) {
      useMirrorStore.getState().setAnnouncement('Mirror event missing a durable cursor; event ignored.'); return;
    }
    const id = Number(event.lastEventId);
    const currentCursor = useMirrorStore.getState().lastEventId;
    if (currentCursor !== null && id > currentCursor + 1) {
      useMirrorStore.getState().setSnapshotRequired('live_gap');
      reconnect('A durable cursor gap appeared on the live channel.', true);
      return;
    }
    const payload = Object.fromEntries(Object.entries(canonical.payload).map(([key, value]) => [key, typeof value === 'string' ? humanizeRedactionMarkers(value) : value]));
    // Before the barrier events restore durable state silently. Only events
    // admitted after sync_complete may produce present-tense reactions.
    dispatchLivingMirrorEvent({ id, eventType: canonical.eventType.trim(), canonical, payload, replay: !streamSynchronized || (barrierCursor !== null && id <= barrierCursor) });
  };
}

export function startMirrorClient(): Promise<void> {
  if (running) return startPromise ?? Promise.resolve();
  running = true; generation += 1;
  startPromise = connect(generation);
  return startPromise;
}

export function stopMirrorClient(): void {
  running = false; generation += 1; startPromise = null; retryDelay = 1000;
  cancelTransport();
  useMirrorStore.getState().markStale();
  useMirrorStore.getState().setConnection('disconnected');
}
