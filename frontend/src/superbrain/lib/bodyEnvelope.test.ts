import { describe, expect, it } from 'vitest';
import { bodyColumnBounds } from './bodyEnvelope';

describe('the body envelope for waiting work', () => {
  // A head (y 0..1, x -0.5..0.5), a cord (x 0, y -2..0) and a wide root fan
  // on the ground (y -2.6, x -3..3).
  const field = [
    -0.5, 0, 0, 0.5, 1, 0.2,
    0, -1, 0, 0, -2, 0,
    -3, -2.6, -1, 3, -2.6, 1,
  ];

  it('takes its width from the head and the cord, its height from the whole field', () => {
    const box = bodyColumnBounds(field, -2);
    expect([box.min.x, box.max.x]).toEqual([-0.5, 0.5]);
    expect([box.min.y, box.max.y]).toEqual([-2.6, 1]);
    expect([box.min.z, box.max.z]).toEqual([0, 0.2]);
  });

  it('is the plain box around every point without a fused cord', () => {
    const box = bodyColumnBounds(field, null);
    expect([box.min.x, box.max.x, box.min.z, box.max.z]).toEqual([-3, 3, -1, 1]);
  });

  it('falls back to the plain box when nothing stands above the floor', () => {
    const box = bodyColumnBounds(field, 5);
    expect([box.min.x, box.max.x]).toEqual([-3, 3]);
  });
});
