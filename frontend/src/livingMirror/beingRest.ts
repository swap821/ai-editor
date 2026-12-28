import { useSyncExternalStore } from 'react';
import { BESIDE_QUERY } from './besideWork';

/** Frontend plan Phase B: the screens on which the face is the being alone,
 *  at rest (livingMirror.being.css) and working (livingMirror.working.css),
 *  both under the same query: every screen 768 x 521 or more, laptops short
 *  or tall and tablets. Until 2026-12-08 it began at 1200 x 700, so the
 *  operator's 1264 x 625 window kept the old column. Phones and screens under
 *  521 tall keep their own layout. */
export const BEING_REST_QUERY = '(min-width: 768px) and (min-height: 521px)';

function viewport(query: string) {
  const media = () => typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia(query)
    : null;
  return {
    read: () => media()?.matches === true,
    subscribe(onChange: () => void): () => void {
      const list = media();
      if (!list || typeof list.addEventListener !== 'function') return () => {};
      list.addEventListener('change', onChange);
      return () => list.removeEventListener('change', onChange);
    },
  };
}

const rest = viewport(BEING_REST_QUERY);
const beside = viewport(BESIDE_QUERY);

/** Whether the screen is wide enough for the being-only face at rest. */
export function readBeingRestViewport(): boolean {
  return rest.read();
}

/** The same, kept current as the window changes. */
export function useBeingRestViewport(): boolean {
  return useSyncExternalStore(rest.subscribe, rest.read, () => false);
}

/** Whether open work has room beside the conversation. */
export function useBesideViewport(): boolean {
  return useSyncExternalStore(beside.subscribe, beside.read, () => false);
}
