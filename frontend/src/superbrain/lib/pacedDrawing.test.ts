import { expect, it, vi } from 'vitest';
import { paceDrawing } from './pacedDrawing';

/** One second on a screen of *hz*, each frame up to a millisecond early or late. */
function second(hz: number, running = true) {
  const composer = { render: vi.fn((_delta?: number) => {}) };
  const { render } = composer;
  let at = 0;
  const undo = paceDrawing(composer, () => running, () => at);
  for (let n = 0; n < hz; n++) {
    at = (n * 1000) / hz + (n % 3) - 1;
    composer.render(1 / hz);
  }
  return { composer, render, undo };
}

it.each([[60, 60], [120, 60], [144, 72], [240, 60]])('a %i Hz screen is given %i pictures a second', (hz, pictures) => {
  const { render } = second(hz);
  expect(render.mock.calls.length).toBeGreaterThanOrEqual(pictures - 4);
  expect(render.mock.calls.length).toBeLessThanOrEqual(pictures + 1);
  // The time of a picture that was left out goes along with the next one.
  const told = render.mock.calls.reduce((sum, [delta]) => sum + (delta ?? 0), 0);
  expect(told).toBeGreaterThan(1 - 4 / hz);
});

it('draws every picture that is asked for when no other frame follows by itself', () => {
  expect(second(120, false).render).toHaveBeenCalledTimes(120);
});

it('gives the composer back as it was', () => {
  const { composer, render, undo } = second(120);
  undo();
  expect(composer.render).toBe(render);
});
