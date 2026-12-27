import { useEffect, useRef } from 'react';
import { useMirrorStore } from '../../superbrain/lib/mirrorStore';
import { REPLY_FILEPATH, getTabStoreSnapshot } from '../../superbrain/lib/tabStore';
import { getVoiceSpeakState } from '../voiceSpeak';

/** Untouched this long, nobody is in the middle of something on this page. */
const QUIET_MS = 60_000;
const LOOK_AGAIN_MS = 15_000;
const LOADED_FOR = 'gagos.loaded-for';
const loadAgain = () => window.location.reload();

/** The program files a page names. Their names hold a hash of what is in them.
 *  @param {Document} page */
const partsOf = (page) => [...page.querySelectorAll('script[type="module"][src], link[rel="stylesheet"][href]')]
  .map((part) => part.getAttribute('src') ?? part.getAttribute('href'));

/** The parts of the face that is served now, when this page does not run it; else ''. */
async function newerFace() {
  try {
    const answer = await fetch('/', { cache: 'no-store' });
    if (!answer.ok) return '';
    const served = partsOf(new DOMParser().parseFromString(await answer.text(), 'text/html'));
    // This page may have loaded more parts since, so it is only asked for those.
    const here = new Set(partsOf(document));
    return served.every((part) => here.has(part)) ? '' : served.join(' ');
  } catch {
    return '';
  }
}

/** Results and windows live in this page only. GAGOS's words are in the conversation too. */
function somethingIsOpen() {
  const { tabs, recoverableTabs = [], panels = [] } = getTabStoreSnapshot();
  return panels.some((panel) => panel.open)
    || [...tabs, ...recoverableTabs].some((tab) => tab.content && tab.content.filepath !== REPLY_FILEPATH)
    || document.querySelector('[role="dialog"], [role="alertdialog"], dialog[open]') !== null;
}

/**
 * GAGOS updates itself after the operator's merge, and its backend starts again. When the
 * connection is back, the page asks which face is served now, and loads itself anew if it is a
 * newer one: once nobody uses the page and nothing on it would be lost. Until then it stays the
 * whole face it was (`tools/daily_backend.py` keeps its parts).
 *
 * Nobody touches the page while they dictate, listen, or think about GAGOS's question on a
 * job, and a reload would cut each of them off.
 *
 * @param {{ busy: boolean, listening: boolean, messages: ReadonlyArray<{ asksAboutJob?: boolean }> }} now
 */
export function useNewerFace({ busy, listening, messages }, reload = loadAgain) {
  const underWay = busy || listening || messages.some(({ asksAboutJob }) => asksAboutJob);
  const underWayRef = useRef(underWay);
  useEffect(() => { underWayRef.current = underWay; }, [underWay]);
  const reloadRef = useRef(reload);
  useEffect(() => {
    let touchedAt = -Infinity;
    let timer = null;
    let open = true;
    const touched = () => { touchedAt = Date.now(); };
    const loadWhenQuiet = (face) => {
      if (underWayRef.current || getVoiceSpeakState().speaking
        || Date.now() - touchedAt < QUIET_MS || somethingIsOpen()) {
        timer = setTimeout(loadWhenQuiet, LOOK_AGAIN_MS, face);
        return;
      }
      try {
        // Once for each face: a page that comes back old must not load itself for ever.
        if (window.sessionStorage.getItem(LOADED_FOR) === face) return;
        window.sessionStorage.setItem(LOADED_FOR, face);
      } catch { return; }
      reloadRef.current();
    };
    const stopListening = useMirrorStore.subscribe((now, before) => {
      if (now.connection !== 'connected' || before.connection === 'connected') return;
      void newerFace().then((face) => {
        if (!open || !face) return;
        if (timer !== null) clearTimeout(timer);
        loadWhenQuiet(face);
      });
    });
    const uses = ['pointerdown', 'keydown', 'wheel'];
    for (const use of uses) window.addEventListener(use, touched, { passive: true });
    return () => {
      open = false;
      if (timer !== null) clearTimeout(timer);
      stopListening();
      for (const use of uses) window.removeEventListener(use, touched);
    };
  }, []);
}
