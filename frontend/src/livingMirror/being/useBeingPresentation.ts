import { useCallback, useMemo, useRef, useSyncExternalStore } from 'react';
import { shallow } from 'zustand/shallow';
import { useShallow } from 'zustand/react/shallow';
import { useMirrorStore } from '../../superbrain/lib/mirrorStore';
import { getTabStoreSnapshot, subscribeTabStore } from '../../superbrain/lib/tabStore';
import {
  getConversationPhase,
  subscribeConversationPhase,
  type ConversationPhase,
} from '../../superbrain/lib/conversationPhaseBus';
import {
  beingPresentationFromStores,
  PRESENTATION_MIRROR_FIELDS,
  PRESENTATION_TAB_FIELDS,
  type PresentationTabs,
} from './presentationFromStores';
import { useEmergencyStopPresentation } from '../emergencyStopPresentation';
import { applyEmergencyStopPresentation } from './emergencyStopOverlay';

function pick<T extends object, K extends keyof T>(source: T, keys: readonly K[]): Pick<T, K> {
  return Object.fromEntries(keys.map((key) => [key, source[key]])) as Pick<T, K>;
}

/** The tab fields the presentation reads, re-delivered only when one of them
 *  changes: the tab store replaces its whole snapshot on every write. */
function usePresentationTabs(): PresentationTabs {
  const last = useRef<PresentationTabs | null>(null);
  const read = useCallback((): PresentationTabs => {
    const next = pick(getTabStoreSnapshot(), PRESENTATION_TAB_FIELDS);
    if (last.current !== null && shallow(last.current, next)) return last.current;
    last.current = next;
    return next;
  }, []);
  return useSyncExternalStore(subscribeTabStore, read, read);
}

export function useBeingPresentation() {
  // Only the fields the presentation reads (2026-12-01, frontend plan F4). The
  // whole-store subscription re-rendered the face's root on every write, even
  // one that changed nothing it shows.
  const mirror = useMirrorStore(useShallow((state) => pick(state, PRESENTATION_MIRROR_FIELDS)));
  const tabs = usePresentationTabs();
  // Conversation phases are module-level because the R3F scene reads them in
  // frame loops. Subscribe here only to make DOM semantics update on events.
  const conversationPhase = useSyncExternalStore(
    subscribeConversationPhase,
    getConversationPhase,
    () => 'idle' as ConversationPhase,
  );
  const emergencyStop = useEmergencyStopPresentation();
  return useMemo(
    () => applyEmergencyStopPresentation(
      beingPresentationFromStores(mirror, tabs, conversationPhase),
      emergencyStop,
    ),
    [conversationPhase, emergencyStop, mirror, tabs],
  );
}
