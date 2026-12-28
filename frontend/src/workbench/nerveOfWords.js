// What makes a light run on the nerve between you and GAGOS (superbrain/lib/nerveImpulse):
// your finished words, and its finished phrases. Nothing else does.

const words = (text) => (text.match(/\S+(?=\s)/gu) ?? []).length;

/**
 * How many words you have just finished: a word is finished when a space follows it, or
 * when it came in one piece (dictated, pasted, chosen). Never by deleting, and at most
 * three at once, however much is pasted.
 *
 * @param {string} before
 * @param {string} after
 */
export function wordsFinished(before, after) {
  const inOnePiece = after.length - before.length > 1 ? ' ' : '';
  return Math.max(0, Math.min(3, words(after + inOnePiece) - words(before)));
}

/** Whether what was said since the last light is a phrase: it closes one, or is five words long.
 * @param {string} said */
export const isPhrase = (said) => /[.,;:!?…](?=\s)|\n/u.test(said) || words(said) >= 5;
