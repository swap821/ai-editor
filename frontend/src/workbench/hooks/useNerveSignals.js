import { useEffect, useRef } from 'react';
import { clearImpulses, IMPULSES, sendImpulse, SPINE_MS } from '../../superbrain/lib/nerveImpulse';
import { isPhrase, wordsFinished } from '../nerveOfWords';

/** Words that come in one piece leave one after the other. */
const WORDS_APART_MS = 90;
/** Only one phrase at a time runs down the spine. */
const PHRASES_APART_MS = 460;
const SEND_MS = 150;
/** Pixels in a millisecond, for a word on your line and for a phrase on its way up to the words. */
const WORD_SPEED = 1.7;
const PHRASE_SPEED = 2.2;
/** How the line bends up to the words (livingMirror.words.css). */
const BEND_PX = 18;

const the = (messages, role) => {
  for (let i = messages.length - 1; i >= 0; i -= 1) if (messages[i].role === role) return messages[i];
  return null;
};

/** The page's part of the nerve, when it is drawn: under a waiting job or in a small window it is not. */
function measure(nerve) {
  const box = nerve?.getBoundingClientRect();
  if (!box?.width || document.hidden) return null;
  const send = nerve.parentElement.querySelector('.gagos-send')?.getBoundingClientRect();
  return { box, send: send ? send.left + send.width / 2 - box.left : box.width - 22 };
}

let pen;
/** Where you are writing, from the line's left end: in the row the caret stands in. */
function caretAt(input, box) {
  const style = getComputedStyle(input);
  pen ??= document.createElement('canvas').getContext('2d');
  pen.font = style.font;
  pen.letterSpacing = style.letterSpacing;
  const wide = (text) => pen.measureText(text).width;
  const edge = parseFloat(style.paddingLeft) || 0;
  const room = input.clientWidth - 2 * edge;
  const row = input.value.slice(0, input.selectionEnd ?? undefined).split('\n').pop();
  let written = wide(row);
  if (written > room && style.whiteSpace === 'pre-wrap') {
    written = 0;
    for (const word of row.match(/\S+\s*|\s+/gu) ?? []) {
      if (written + wide(word.trimEnd()) > room) written = 0;
      written += wide(word);
    }
  }
  const inside = Math.min(input.clientWidth, Math.max(0, edge + written - input.scrollLeft));
  return input.getBoundingClientRect().left - box.left + inside;
}

/** One light on the page's part of the nerve: dark until it is its turn, gone when it has arrived. */
function shine(nerve, kind, steps, timing, way) {
  const light = document.createElement('i');
  light.className = `gagos-nerve__light gagos-nerve__light--${kind}`;
  if (way) light.style.offsetPath = `path("${way}")`;
  nerve.append(light);
  const gone = () => light.remove();
  const [from, to] = steps;
  light.animate([{ ...from, opacity: 0 }, { opacity: 1, offset: 0.06 }, { ...to, opacity: 1 }], { fill: 'both', ...timing }).finished.then(gone, gone);
}

/**
 * The conversation as light. Each word you finish runs along your line to Send and from
 * there through the live nerve into the being; what you send does the same, larger. Each
 * phrase GAGOS says comes out of the being, through the nerve, along the line and up to
 * its words. Every light has such a cause: none is played, none is repeated.
 *
 * @param {{
 *   nerveRef: {current: HTMLElement | null}, inputRef: {current: HTMLTextAreaElement | null},
 *   draft: string, messages: ReadonlyArray<{id: unknown, role: string, text?: string, streaming?: boolean}>,
 *   atTheWords: boolean, still: boolean, stopped: boolean,
 * }} conversation `still`: motion is paused, so only the ends of the nerve light up
 */
export function useNerveSignals({ nerveRef, inputRef, draft, messages, atTheWords, still, stopped }) {
  const draftRef = useRef(draft);
  const sentRef = useRef(the(messages, 'user')?.id);
  const voiceRef = useRef({ id: undefined, said: '', at: -Infinity });

  useEffect(() => {
    const words = wordsFinished(draftRef.current, draft);
    draftRef.current = draft;
    if (!words) return;
    const nerve = nerveRef.current;
    const line = still ? null : measure(nerve);
    const from = line && inputRef.current ? caretAt(inputRef.current, line.box) : 0;
    const duration = line ? Math.min(260, Math.max(90, (line.send - from) / WORD_SPEED)) : 0;
    for (let word = 0; word < words; word += 1) {
      const delay = word * WORDS_APART_MS;
      if (line) shine(nerve, 'word', [{ translate: `${from}px` }, { translate: `${line.send}px` }], { delay, duration, easing: 'ease-in' });
      sendImpulse('word', performance.now() + delay + duration);
    }
  }, [draft, inputRef, nerveRef, still]);

  // The light under your caret: where the next word will leave from.
  useEffect(() => {
    const follow = () => {
      const input = inputRef.current;
      if (!input || document.activeElement !== input) return;
      const line = measure(nerveRef.current);
      if (line) nerveRef.current.style.setProperty('--caret', `${caretAt(input, line.box)}px`);
    };
    follow();
    document.addEventListener('selectionchange', follow);
    return () => document.removeEventListener('selectionchange', follow);
  }, [atTheWords, draft, inputRef, nerveRef]);

  const sent = the(messages, 'user')?.id;
  useEffect(() => {
    if (sent === sentRef.current) return;
    sentRef.current = sent;
    if (sent === undefined) return;
    const line = still ? null : measure(nerveRef.current);
    if (line) shine(nerveRef.current, 'send', [{ translate: '0px' }, { translate: `${line.send}px` }], { duration: SEND_MS, easing: 'ease-in' });
    sendImpulse('send', performance.now() + (line ? SEND_MS : 0));
  }, [nerveRef, sent, still]);

  const answer = messages[messages.length - 1];
  useEffect(() => {
    const voice = voiceRef.current;
    if (answer?.role !== 'gagos' || !atTheWords) return;
    if (answer.id !== voice.id) {
      if (!answer.streaming) return; // it was there before, or the page itself wrote it
      voice.id = answer.id;
      voice.said = '';
    }
    const text = answer.text ?? '';
    if (!text.startsWith(voice.said)) return; // the answer was replaced by a note about it
    const said = text.slice(voice.said.length);
    const now = performance.now();
    if (answer.streaming ? !isPhrase(said) || now < voice.at + PHRASES_APART_MS : !said.trim()) return;
    voice.said = text;
    voice.at = Math.max(now, voice.at + PHRASES_APART_MS);
    const leaves = voice.at + SPINE_MS;
    sendImpulse('voice', leaves);

    const nerve = nerveRef.current;
    const line = still ? null : measure(nerve);
    const nodes = nerve?.closest('.gagos-chat')?.querySelectorAll('.gagos-msg--gagos .gagos-msg__node');
    const node = nodes?.[nodes.length - 1];
    if (!line || !node) return;
    const foot = line.box.height;
    const at = node.getBoundingClientRect();
    const up = Math.min(foot - BEND_PX, at.top + at.height / 2 - line.box.top);
    const duration = (line.send + foot - up) / PHRASE_SPEED;
    const delay = leaves + IMPULSES.voice.travelMs - now;
    shine(nerve, 'voice', [{ offsetDistance: '0%' }, { offsetDistance: '100%' }], { delay, duration, easing: 'ease-out' },
      `M ${line.send} ${foot} H ${BEND_PX} Q 0 ${foot} 0 ${foot - BEND_PX} V ${up}`);
    node.animate([{ scale: 1 }, { scale: 1.9, offset: 0.3 }, { scale: 1 }], { delay: delay + duration * 0.8, duration: 420, easing: 'ease-out' });
  }, [answer, atTheWords, nerveRef, still]);

  useEffect(() => {
    if (!stopped) return;
    clearImpulses();
    nerveRef.current?.replaceChildren();
  }, [nerveRef, stopped]);
}
