/** Frontend plan Phase M: where the work nerve touches the readable plane, in
 *  the plane's own CSS px. The tether (WorkspaceConnectionProjection)
 *  publishes it when it paints a new path; the plane forms out of that point
 *  and folds back into it (workPlaneMotion.ts). One reused module value: no
 *  DOM write, React update or allocation from the frame loop. Presentation
 *  only; it carries no work state. */
const current = { id: '', x: 0, y: 0, known: false };

export function publishWorkPlaneContact(id: string, x: number, y: number): void {
  if (!id || !Number.isFinite(x) || !Number.isFinite(y)) return;
  current.id = id;
  current.x = Math.round(x);
  current.y = Math.round(y);
  current.known = true;
}

/** The contact on the plane that reads `id`, or null if the tether has not
 *  painted one for it. */
export function readWorkPlaneContact(id: string | null | undefined): { x: number; y: number } | null {
  return id && current.known && current.id === id ? { x: current.x, y: current.y } : null;
}

export function clearWorkPlaneContact(): void {
  current.id = '';
  current.known = false;
}
