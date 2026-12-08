// The transcript on demand (frontend plan Phase B, poster phase 3): "It
// listens, thinks, and speaks back as the being." At rest on a wide screen the
// reply is the being's body speech and the transcript is summoned from the
// intake (livingMirror.being.css). Product-only, like GagosConversation.

/**
 * Whether the transcript is shown: the person opened it, or a receipt (a
 * result and its actions) arrived that they have not closed it over.
 *
 * @param {{ open: boolean, receipt: unknown, closedReceipt: unknown }} state
 */
export function transcriptIsShown({ open, receipt, closedReceipt }) {
  return open || Boolean(receipt && receipt !== closedReceipt);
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
