import { createContext } from 'react';

/** Screens on which open work stands beside the conversation instead of taking its place
 *  (livingMirror.beside.css): your words at the left, the being in the middle, the work at
 *  the right. A narrower window shows one of them at a time. */
export const BESIDE_QUERY = '(min-width: 1024px) and (min-height: 521px)';

/** Work that is read or written in long lines. The being steps aside for it. */
const WIDE = new Set(['files', 'file', 'terminal', 'governance', 'deliberation', 'stigmergy', 'ecosystem']);

/** How wide the work at the right stands. A result GAGOS made is text or code: wide. */
export function roomWidth(kind: string | undefined): 'wide' | 'calm' {
  return kind === undefined || WIDE.has(kind) ? 'wide' : 'calm';
}

/** Whether work is open beside the conversation right now. */
export const WorkBesideContext = createContext(false);
