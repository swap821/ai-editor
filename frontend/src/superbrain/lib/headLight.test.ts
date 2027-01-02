import { describe, expect, it } from 'vitest';
import { HeadLight, type HeadAttention } from './headLight';

/** *seconds* of pictures, and what each showed. */
function run(light: HeadLight, attention: HeadAttention, seconds: number, { from = 0, still = false } = {}) {
  const seen: { x: number; bright: number }[] = [];
  for (let t = 0; t < seconds; t += 1 / 60) {
    light.tick(1 / 60, from + t, attention, still);
    seen.push({ x: light.wave.x, bright: light.wave.y });
  }
  return seen;
}

describe("the lamp on the being's head", () => {
  it('stands above left at rest, and strays so little that only a glint creeps', () => {
    const light = new HeadLight();
    for (let t = 0; t < 40; t += 1) {
      light.tick(1, t, 'rest', false);
      const [x, y, z, bright] = light.lamp.toArray();
      expect(x).toBeLessThan(-0.35); expect(y).toBeGreaterThan(0.35); expect(z).toBeGreaterThan(0.3);
      expect(Math.hypot(x, y, z)).toBeCloseTo(1, 5);
      expect(bright).toBe(1);
    }
  });

  it('goes to your words while you write, and to the open room during work, by and by', () => {
    const light = new HeadLight();
    light.tick(1 / 60, 0, 'works', false);
    expect(light.lamp.x).toBeLessThan(-0.4);
    run(light, 'works', 4);
    expect(light.lamp.x).toBeGreaterThan(0.5);
    run(light, 'listens', 4);
    expect(light.lamp.x).toBeLessThan(-0.7);
    expect(light.lamp.y).toBeLessThan(0.4);
  });

  it('gives way while it thinks: then the light comes from inside', () => {
    const light = new HeadLight();
    run(light, 'thinks', 4);
    expect(light.lamp.w).toBeCloseTo(0.65, 2);
    run(light, 'speaks', 4);
    expect(light.lamp.w).toBeGreaterThan(1.1);
  });
});

describe('the waves over the head', () => {
  it('take in what you sent from the back to the front, then run from the front to the back', () => {
    const light = new HeadLight();
    const seen = run(light, 'thinks', 5);
    const turn = seen.findIndex(({ x }, i) => i > 0 && x < seen[i - 1].x);
    expect(seen[0].x).toBeLessThan(-0.5);
    expect(seen[turn - 1].x).toBeGreaterThan(0.6);
    expect(turn / 60).toBeGreaterThan(1); expect(turn / 60).toBeLessThan(2);
    const later = seen.slice(turn, turn + 60).map(({ x }) => x);
    expect(later.every((x, i) => i === 0 || x < later[i - 1])).toBe(true);
    expect(seen[60].bright).toBeGreaterThan(1.5);
  });

  it('go out when it no longer thinks, and begin anew with the next question', () => {
    const light = new HeadLight();
    run(light, 'thinks', 3);
    run(light, 'speaks', 3);
    expect(light.wave.y).toBe(0);
    expect(run(light, 'thinks', 0.1)[0].x).toBeLessThan(-0.5);
  });

  it('do not run with less motion: the lamp is at its place at once', () => {
    const light = new HeadLight();
    light.tick(1 / 60, 7, 'works', true);
    const there = light.lamp.toArray();
    expect(there[0]).toBeGreaterThan(0.7);
    light.tick(1 / 60, 19, 'works', true);
    expect(light.lamp.toArray()).toEqual(there);
    expect(run(light, 'thinks', 1, { still: true }).every(({ bright }) => bright === 0)).toBe(true);
  });
});
