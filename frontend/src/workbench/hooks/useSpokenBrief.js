import { useEffect, useRef } from 'react';
import { fetchGagosBrief } from '../../superbrain/lib/aiosAdapter';
import { subscribeSovereignStatus } from '../../superbrain/lib/sovereignIdentity';
import { askingLine, proofsOf, yesterdayLines } from '../statusQuestion';
import { speakAsGagos } from '../voiceSpeak';

/**
 * GAGOS speaks first: the brief since the operator last looked, shown in the
 * thread and spoken at the operator's first click or key. It comes with the sign-in,
 * whether that was there when the face opened or is given now: until 2026-12-27 it was
 * read once at the start, and whoever signed in after that was told nothing.
 *
 * Moved verbatim out of GagosChrome.jsx on 2026-12-01 (frontend plan F3).
 *
 * @param {(role: string, text: string, extra?: object) => void} pushMessage
 * @param {ReadonlyArray<{ text: string }>} [messages] what is on the page already
 */
export function useSpokenBrief(pushMessage, messages = []) {
const pushMessageRef = useRef(pushMessage);
const messagesRef = useRef(messages);
useEffect(() => {
  pushMessageRef.current = pushMessage;
  messagesRef.current = messages;
}, [pushMessage, messages]);
useEffect(() => {
  let alive = true;
  let spoken = '';
  let dropListeners = () => {};
  const sayBrief = () => {
    dropListeners();
    speakAsGagos(spoken);
  };
  const loadBrief = async () => {
    try {
      let seen = null;
      try { seen = window.localStorage.getItem('gagos-brief-seen'); } catch { seen = null; }
      const brief = await fetchGagosBrief(seen);
      if (!alive || !brief || brief.quiet) return;
      const greeting = new Date().getHours() < 12 ? 'Good morning. Yesterday:' : 'Yesterday:';
      const lines = yesterdayLines(brief.yesterday, greeting);
      if (brief.did.length > 0) lines.push('Since you last looked:', ...brief.did.map((item) => `- ${item}`));
      if (brief.waiting.length > 0) {
        lines.push('Waiting on you:', ...brief.waiting.map((item) => `- ${item}`));
      }
      if (brief.broke.length > 0) {
        lines.push('Broken:', ...brief.broke.map((item) => `- ${item}`));
      }
      const asked = brief.questions ?? [];
      lines.push(...askingLine(asked));
      // What waits is in every brief. After a reload the last one still stands there.
      if (messagesRef.current.some(({ text }) => lines.every((line) => text.includes(line)))) return;
      pushMessageRef.current('gagos', lines.join('\n'), { questions: asked, proofs: proofsOf(brief.yesterday), fromRecords: true });
      spoken = [...lines.map((line) => line.replace(/^- /, '')), ...asked.map(({ text }) => text)].join(' ');
      window.addEventListener('pointerdown', sayBrief);
      window.addEventListener('keydown', sayBrief);
      dropListeners = () => {
        window.removeEventListener('pointerdown', sayBrief);
        window.removeEventListener('keydown', sayBrief);
      };
      try { window.localStorage.setItem('gagos-brief-seen', brief.now); } catch { /* storage blocked */ }
    } catch {
      /* the brief is best-effort; never throw from the effect */
    }
  };
  let toldTo = null;
  const stopListening = subscribeSovereignStatus(({ measured, operatorId }) => {
    // A status that could not be measured is no news, neither of a sign-in nor of its end.
    if (measured !== 'measured' || operatorId === toldTo) return;
    toldTo = operatorId;
    if (operatorId) void loadBrief();
  });
  return () => { alive = false; stopListening(); dropListeners(); };
}, []);

}
