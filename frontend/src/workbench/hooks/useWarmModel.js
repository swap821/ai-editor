import { useCallback, useRef } from 'react';
import { AIOS_BASE, FETCH_CREDENTIALS, authHeaders } from '../../superbrain/lib/aiosHttp';

/** Ollama drops an idle model after five minutes. */
const AGAIN_AFTER_MS = 4 * 60_000;
/** Claude and GPT answer without the laptop's model; "auto" may choose it. */
const answersOnTheLaptop = (modelId) => modelId === undefined || modelId === 'auto';
/** Refused: he is signed out, and signs in now. Not every key asks again. */
const REFUSED_AGAIN_AFTER_MS = 5_000;

/**
 * Loading the local model takes about 18 s, nearly all of the wait for a first
 * answer. The first click or key in the chat box starts it, so most of that
 * passes while the message is typed. Focus alone does not: the face focuses the
 * box itself when it opens, and the model fills 3 GB of a small laptop. So does a
 * chat with Claude or GPT not load it: on 28 December it made his first word from GPT
 * take 34 s instead of 11 to 17. Nothing depends on it: when it fails, the chat loads
 * the model itself, as before.
 */
export function useWarmModel({ enabled, modelId }) {
  const askedAtRef = useRef(-Infinity);

  return useCallback(() => {
    if (!enabled || !answersOnTheLaptop(modelId) || Date.now() - askedAtRef.current < AGAIN_AFTER_MS) return;
    askedAtRef.current = Date.now();
    void fetch(`${AIOS_BASE}/api/v1/chat/warm`, {
      method: 'POST',
      credentials: FETCH_CREDENTIALS,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: '{}',
    }).then((answer) => {
      if (!answer.ok) askedAtRef.current = Date.now() - AGAIN_AFTER_MS + REFUSED_AGAIN_AFTER_MS;
    }).catch(() => {});
  }, [enabled, modelId]);
}
