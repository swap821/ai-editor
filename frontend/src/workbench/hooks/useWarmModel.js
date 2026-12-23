import { useCallback, useRef } from 'react';
import { AIOS_BASE, FETCH_CREDENTIALS, authHeaders } from '../../superbrain/lib/aiosHttp';

/** Ollama drops an idle model after five minutes. */
const AGAIN_AFTER_MS = 4 * 60_000;

/**
 * Loading the local model takes about 18 s, nearly all of the wait for a first
 * answer. Clicking into the chat box starts it, so most of that passes while
 * the message is typed. Nothing depends on it: when it fails, the chat loads
 * the model itself, as before.
 */
export function useWarmModel({ enabled }) {
  const askedAtRef = useRef(-Infinity);

  return useCallback(() => {
    if (!enabled || Date.now() - askedAtRef.current < AGAIN_AFTER_MS) return;
    askedAtRef.current = Date.now();
    void fetch(`${AIOS_BASE}/api/v1/chat/warm`, {
      method: 'POST',
      credentials: FETCH_CREDENTIALS,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: '{}',
    }).catch(() => {});
  }, [enabled]);
}
