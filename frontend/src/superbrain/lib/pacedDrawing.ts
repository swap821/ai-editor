/**
 * The scene is drawn at most sixty times a second.
 *
 * On a 120 Hz screen it was drawn 121 times, whether anything happened or not. That
 * alone held the operator's graphics card at 60 percent and 89 degrees, where it slows
 * itself down, and it left little of the card for the language model (2026-12-27).
 * The loop keeps the rhythm of the screen, so everything that measures or moves by it
 * goes on as before. Only the expensive part, the picture, is left out when the last
 * one is less than a sixtieth of a second old: the canvas keeps showing that one.
 *
 * Four milliseconds of grace: a 60 Hz screen must not lose every second picture
 * because a frame came a little early.
 */
export const PACE_MS = 1000 / 60 - 4;

interface Draws {
  render: (delta?: number) => void;
}

/**
 * Pace *composer* while *running* says that another frame follows by itself. Without
 * that (motion paused, drawn on demand) every picture asked for is drawn: the last one
 * stays on the screen. Returns what undoes it.
 */
export function paceDrawing(composer: Draws, running: () => boolean, now: () => number = () => performance.now()): () => void {
  const draw = composer.render;
  let drawnAt = -Infinity;
  let waited = 0;
  composer.render = (delta = 0) => {
    waited += delta;
    const at = now();
    if (running() && at - drawnAt < PACE_MS) return;
    drawnAt = at;
    const since = waited;
    waited = 0;
    draw.call(composer, since);
  };
  return () => { composer.render = draw; };
}
