import { useLayoutEffect, useRef } from 'react';

const GLIDE_MS = 640;
/** How far the line sinks on its way, like something that is carried. */
const SINK_PX = 14;

/**
 * Where your writing line stands: under the being, or at the foot of the words once a
 * conversation runs (livingMirror.words.css, `data-line="words"`). It glides there once,
 * with your first question, and back when you hide the conversation; then the nerve grows
 * from its corner up to the words. A conversation that was already there when the page
 * opened, and a page without motion, simply show it in its place.
 *
 * The attribute is set here and not in the JSX: a layout effect runs after React changed
 * the page, so this is the last moment at which the old place can still be measured.
 *
 * @param {{current: HTMLElement | null}} intakeRef
 * @param {boolean} atTheWords
 * @param {boolean} still motion is paused
 */
export function useLineAtTheWords(intakeRef, atTheWords, still) {
  const stoodRef = useRef(null);
  const glideRef = useRef(null);
  useLayoutEffect(() => {
    const line = intakeRef.current;
    const chat = line?.closest('.gagos-chat');
    if (!chat || stoodRef.current === atTheWords) return;
    const before = line.getBoundingClientRect();
    glideRef.current?.cancel();
    if (atTheWords) chat.dataset.line = 'words';
    else delete chat.dataset.line;
    const opened = stoodRef.current === null;
    stoodRef.current = atTheWords;
    if (opened || still || !line.animate) return;
    // Held at Send, the end the nerve hangs on; the line may become a little shorter.
    const after = line.getBoundingClientRect();
    const x = before.right - after.right;
    const y = before.bottom - after.bottom;
    if (Math.hypot(x, y) < 1) return;
    glideRef.current = line.animate([
      { translate: `${x}px ${y}px` },
      { translate: `${x / 2}px ${y / 2 + SINK_PX}px` },
      { translate: '0px 0px' },
    ], { duration: GLIDE_MS, easing: 'cubic-bezier(.16, 1, .3, 1)' });
    const nerve = line.querySelector('.gagos-nerve');
    if (atTheWords) nerve?.animate(
      [{ clipPath: 'inset(calc(100% - 26px) -20px -20px -20px)' }, { clipPath: 'inset(-20px)' }],
      { duration: 380, delay: GLIDE_MS * 0.6, easing: 'cubic-bezier(.16, 1, .3, 1)', fill: 'backwards' },
    );
  }, [atTheWords, intakeRef, still]);
}
