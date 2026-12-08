import { useSyncExternalStore } from 'react';

/** Frontend plan Phase B: the screens on which the face at rest is the being
 *  alone (livingMirror.being.css uses the same query). Below it, working
 *  postures and phones keep their own layouts until their phase. */
export const BEING_REST_QUERY = '(min-width: 1200px) and (min-height: 700px)';

function media(): MediaQueryList | null {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia(BEING_REST_QUERY)
    : null;
}

function subscribe(onChange: () => void): () => void {
  const list = media();
  if (!list || typeof list.addEventListener !== 'function') return () => {};
  list.addEventListener('change', onChange);
  return () => list.removeEventListener('change', onChange);
}

/** Whether the screen is wide enough for the being-only face at rest. */
export function readBeingRestViewport(): boolean {
  return media()?.matches === true;
}

/** The same, kept current as the window changes. */
export function useBeingRestViewport(): boolean {
  return useSyncExternalStore(subscribe, readBeingRestViewport, () => false);
}
