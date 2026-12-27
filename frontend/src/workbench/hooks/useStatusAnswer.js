import { useCallback, useRef } from 'react';
import { fetchGagosBrief } from '../../superbrain/lib/aiosAdapter';
import { publishCognition } from '../../superbrain/lib/cognitionBus';
import { isStatusQuestion, proofsOf, statusAnswer } from '../statusQuestion';

/** "Done?" within this long of a turn asks about that turn, not about GAGOS. */
const TALKING_MS = 30 * 60_000;

/**
 * "Update?" asks how GAGOS is doing. GAGOS keeps that in its own records, so
 * the answer is read, not generated: no turn, no model, no waiting.
 *
 * The function given back answers such a question and returns a promise; for
 * anything else it returns null at once, and the caller starts a turn.
 */
export function useStatusAnswer({ mountedRef, setDraft, pushMessage }) {
  const talkedAtRef = useRef(-Infinity);
  const askingRef = useRef(false);

  return useCallback((text) => {
    if (askingRef.current) return Promise.resolve();
    const now = Date.now();
    if (!isStatusQuestion(text, now - talkedAtRef.current < TALKING_MS)) {
      talkedAtRef.current = now;
      return null;
    }
    const say = (intensity, data) => publishCognition({ type: 'voice-speaking', source: 'gagos', intensity, data });
    askingRef.current = true;
    setDraft('');
    pushMessage('user', text);
    say(1, { phase: 'question', text });
    return fetchGagosBrief(null).then((brief) => {
      if (!mountedRef.current) return;
      const answer = statusAnswer(brief, text);
      const asked = brief?.questions ?? [];
      const proofs = answer.startsWith('Yesterday:') ? proofsOf(brief.yesterday) : [];
      pushMessage('gagos', answer, { questions: asked, proofs });
      const aloud = [answer.replace(/^- /gm, ''), ...asked.map(({ text: question }) => question)];
      say(0.82, { phase: 'reply', reply: aloud.join('\n') });
      say(0.6, { phase: 'reply-complete' });
    }).finally(() => {
      askingRef.current = false;
    });
  }, [mountedRef, setDraft, pushMessage]);
}
