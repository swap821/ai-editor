import { useEffect, useLayoutEffect, type RefObject } from 'react';
import { readWorkPlaneContact } from './being/workPlaneContact';

// Frontend plan Phase M, "born in 3D, read in a plane": the readable work
// plane is not a panel that pops in and vanishes. It forms out of the point
// where the work nerve touches it, and on Close it folds back into that point
// before it goes, so the tether's existing return carries it home.
// Blueprint motion table: first surface formation 250-450ms (nerve, rim and
// readable content on one timeline); reabsorption 200-400ms.

/** The formation's length; livingMirror.css's lm-plane-form uses the same. */
export const WORK_PLANE_FORM_MS = 400;
/** The fold's length, before Close takes effect. */
export const WORK_PLANE_FOLD_MS = 240;
/** Beside the conversation the work has no plane that could fold: it goes back along its nerve. */
export const WORK_BESIDE_LEAVE_MS = 160;

type Point = { x: number; y: number };
type Size = { width: number; height: number };

/** The plane folds back into its contact: first to a line through it, then to
 *  the point itself, turning to the nerve's light as it goes (the formation
 *  in reverse). Without a known contact it folds to its left edge, a third of
 *  the way down, where the nerve usually lands. `light` is the palette's cyan
 *  as the stylesheet resolves it; without it the plane keeps its colour. */
export function foldKeyframes(contact: Point | null, size: Size, light = ''): Keyframe[] {
  const x = contact ? Math.min(Math.max(contact.x, 0), size.width) : 0;
  const y = contact ? Math.min(Math.max(contact.y, 0), size.height) : Math.round(size.height / 3);
  const line = `inset(${Math.max(0, y - 2)}px 0px ${Math.max(0, size.height - y - 2)}px 0px round 2px)`;
  const point = `inset(${Math.max(0, y - 2)}px ${Math.max(0, size.width - x - 2)}px ${Math.max(0, size.height - y - 2)}px ${Math.max(0, x - 2)}px round 2px)`;
  const glow = light ? { backgroundColor: light } : {};
  return [
    { clipPath: 'inset(0px 0px 0px 0px round 14px)', opacity: 1 },
    { clipPath: line, opacity: 1, offset: 0.55, ...glow },
    { clipPath: point, opacity: 0, ...glow },
  ];
}

/** Start the fold, or return null where it must not run (motion reduced or
 *  paused, no plane, no Web Animations): then Close acts at once. */
export function foldWorkPlane(plane: HTMLElement | null, contact: Point | null, reduced: boolean): Animation | null {
  if (reduced || !plane || typeof plane.animate !== 'function') return null;
  const rect = plane.getBoundingClientRect();
  if (!(rect.width > 0 && rect.height > 0)) return null;
  if (plane.closest('[data-work="beside"]')) {
    return plane.animate([{ opacity: 1, translate: '0px 0px' }, { opacity: 0, translate: '-8px 0px' }],
      { duration: WORK_BESIDE_LEAVE_MS, easing: 'ease-in', fill: 'forwards' });
  }
  const light = window.getComputedStyle(plane).getPropertyValue('--lm-cyan').trim();
  return plane.animate(foldKeyframes(contact, rect, light), {
    duration: WORK_PLANE_FOLD_MS, easing: 'cubic-bezier(.4, 0, .7, .2)', fill: 'forwards',
  });
}

const opened = new Set<string>();

/** The first time, work unfolds from its nerve. A room you opened before is simply there:
 *  `data-room-known` on the shell (livingMirror.beside.css). */
export function useKnownRoom(shell: RefObject<HTMLElement | null>, workspaceId: string | null): void {
  useLayoutEffect(() => {
    const element = shell.current;
    if (!element || !workspaceId) return undefined;
    element.toggleAttribute('data-room-known', opened.has(workspaceId));
    opened.add(workspaceId);
    return () => element.removeAttribute('data-room-known');
  }, [shell, workspaceId]);
}

/** While a plane reads `workspaceId`, give its formation the tether's contact:
 *  `--lm-contact-x` / `--lm-contact-y` on the shell (an ancestor no layout
 *  observer watches). Followed through the formation only, written when it
 *  moves (the tether's first frames can still hold an earlier rect), then
 *  left alone: no per-frame writes while the plane is open. */
export function useWorkPlaneFormation(shell: RefObject<HTMLElement | null>, workspaceId: string | null): void {
  useEffect(() => {
    const element = shell.current;
    if (!element || !workspaceId || typeof window === 'undefined' || !window.requestAnimationFrame) return undefined;
    let frame = 0;
    let last = '';
    const started = performance.now();
    const follow = () => {
      const contact = readWorkPlaneContact(workspaceId);
      const key = contact ? `${contact.x}|${contact.y}` : '';
      if (contact && key !== last) {
        last = key;
        element.style.setProperty('--lm-contact-x', `${contact.x}px`);
        element.style.setProperty('--lm-contact-y', `${contact.y}px`);
      }
      if (performance.now() - started < WORK_PLANE_FORM_MS) frame = window.requestAnimationFrame(follow);
    };
    follow();
    return () => {
      window.cancelAnimationFrame(frame);
      element.style.removeProperty('--lm-contact-x');
      element.style.removeProperty('--lm-contact-y');
    };
  }, [shell, workspaceId]);
}
