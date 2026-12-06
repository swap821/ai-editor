import { describe, expect, it, vi } from 'vitest';
import {
  POINTS,
  POINTS_SLAB_SCALE,
  SURFACE_DIMENSIONS,
  clamp01,
  passSurfaceRaycast,
  skipDelegatedSurfaceRaycast,
} from './materializedTabConstants';

vi.mock('@/lib/beingMode', () => ({
  readBeingMode: () => 'points',
}));

vi.mock('@/lib/surfaceShapeGrammar', () => ({
  SURFACE_SHAPE_DIMENSIONS: {
    content: { width: 1, height: 2, radius: 3, thickness: 4 },
    input: { width: 5, height: 6, radius: 7, thickness: 8 },
    approval: { width: 9, height: 10, radius: 11, thickness: 12 },
  },
}));

describe('materializedTabConstants', () => {
  it('selects the reduced slab scale for points mode', () => {
    expect(POINTS).toBe(true);
    expect(POINTS_SLAB_SCALE).toBe(0.66);
  });

  it('combines each surface shape with its HTML dimensions and tilt', () => {
    expect(SURFACE_DIMENSIONS).toEqual({
      content: {
        width: 1,
        height: 2,
        radius: 3,
        thickness: 4,
        htmlWidth: 0,
        htmlHeight: 0,
        tilt: [0.02, 0.34, 0.02],
      },
      input: {
        width: 5,
        height: 6,
        radius: 7,
        thickness: 8,
        htmlWidth: 760,
        htmlHeight: 176,
        tilt: [0.05, 0, 0],
      },
      approval: {
        width: 9,
        height: 10,
        radius: 11,
        thickness: 12,
        htmlWidth: 0,
        htmlHeight: 0,
        tilt: [0.03, 0.26, 0.02],
      },
    });
  });

  it('clamps values to the inclusive zero-to-one interval', () => {
    expect(clamp01(-2)).toBe(0);
    expect(clamp01(0)).toBe(0);
    expect(clamp01(0.4)).toBe(0.4);
    expect(clamp01(1)).toBe(1);
    expect(clamp01(2)).toBe(1);
  });

  it('returns undefined from the pass-through raycast', () => {
    expect(passSurfaceRaycast()).toBeUndefined();
  });

  it('returns false from the delegated surface raycast', () => {
    expect(skipDelegatedSurfaceRaycast()).toBe(false);
  });
});
