import { useEffect } from 'react';
import { subscribeSovereignStatus } from '../../superbrain/lib/sovereignIdentity';

const KEPT = 'gagos.conversation.v1';
const CUT_OFF = '(The page was loaded again before this answer was complete.)';

/** @typedef {import('./useWorkMaterialization').ConversationMessage} ConversationMessage */

/** What this tab's page said before it was loaded again.
 *  @returns {ConversationMessage[]} */
export function readConversation() {
  try {
    return JSON.parse(window.sessionStorage.getItem(KEPT) ?? '[]')
      .filter((m) => Number.isSafeInteger(m?.id) && typeof m.role === 'string' && typeof m.text === 'string')
      .map((m) => ({
        ...m,
        // What waited for the next words, or for the rest of an answer, waits no more.
        ...(m.asksAboutJob ? { asksAboutJob: false } : {}),
        ...(m.streaming ? { streaming: false, text: `${m.text}\n\n${CUT_OFF}` } : {}),
      }));
  } catch {
    return [];
  }
}

/**
 * The conversation, still there when the page is loaded again: by the operator, after a crash, or
 * by itself for a newer face (`useNewerFace.js`). Until 2026-12-27 each of them took it away. The
 * browser keeps it for this tab only, as it keeps the draft, and whoever signs out takes it along.
 *
 * @param {ConversationMessage[]} messages
 * @param {import('react').Dispatch<import('react').SetStateAction<ConversationMessage[]>>} setMessages
 */
export function useKeptConversation(messages, setMessages) {
  useEffect(() => {
    try {
      if (messages.length > 0) window.sessionStorage.setItem(KEPT, JSON.stringify(messages));
      else window.sessionStorage.removeItem(KEPT);
    } catch {
      // Storage blocked or full: this conversation is simply not kept.
    }
  }, [messages]);
  useEffect(() => subscribeSovereignStatus((status) => {
    if ('accessSuspended' in status && status.accessSuspended) setMessages([]);
  }), [setMessages]);
}
