// The transcript on demand (frontend plan Phase B, poster phase 3): "It
// listens, thinks, and speaks back as the being." At rest on a wide screen the
// reply is the being's body speech, and the transcript stands beside it
// (livingMirror.being.css). Product-only, like GagosConversation.
//
// Until 2026-12-27 it waited closed for a press on "Transcript". So the answers beyond
// the 360 characters the body can say, GAGOS's questions and every button under an
// answer were there and unseen. It opens with the first words now and stays as it is
// left; before any word the being is still the whole face.

const KEPT = 'gagos-transcript';

/** How the person left the transcript: 'open' or 'closed', or null before any choice. */
export function readTranscriptChoice() {
  try {
    const kept = window.localStorage.getItem(KEPT);
    return kept === 'open' || kept === 'closed' ? kept : null;
  } catch { return null; }
}

export function keepTranscriptChoice(choice) {
  try { window.localStorage.setItem(KEPT, choice); } catch { /* storage blocked */ }
}

/**
 * Whether the transcript is shown: as the person left it, or, before any choice, once
 * something was said. Closed, it still opens for what wants something from them and is
 * new since: a receipt (a result and its actions), or questions of GAGOS's.
 *
 * @param {{ choice: 'open' | 'closed' | null, said: boolean, wants?: unknown[], closedOver?: unknown[] }} state
 */
export function transcriptIsShown({ choice, said, wants = [], closedOver = [] }) {
  if (choice ? choice === 'open' : said) return true;
  return wants.some((one) => Boolean(one) && !closedOver.includes(one));
}

/**
 * GAGOS's newest questions, or null: the list itself, so that "the same ones" can be told.
 *
 * @template Q
 * @param {ReadonlyArray<{ questions?: Q[] }>} messages
 * @returns {Q[] | null}
 */
export function latestQuestions(messages) {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const { questions } = messages[i];
    if (questions?.length) return questions;
  }
  return null;
}

/**
 * The latest finished reply with words: what the reply voice reads while the
 * transcript is closed. A reply still streaming is not finished.
 *
 * @template {{ role: string, text?: string, streaming?: boolean }} M
 * @param {ReadonlyArray<M>} messages
 * @returns {M | null}
 */
export function latestFinishedReply(messages) {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const message = messages[i];
    if (message.role === 'gagos' && !message.streaming && message.text) return message;
  }
  return null;
}
