import { describe, it, expect } from 'vitest';
import {
  deriveOrganismCameraFrame,
  LANDSCAPE_ASPECT,
  PORTRAIT_ASPECT,
} from './organismCameraFrame';

describe('deriveOrganismCameraFrame', () => {
  it('does not reserve space twice when work has its own measured pane', () => {
    for (const aspect of [460 / 689, 320 / 60, 320 / 146, 245 / 377]) {
      const frames = [0, 1, 3, 12].map(activeSurfaceCount => deriveOrganismCameraFrame({ aspect, activeSurfaceCount, workPane: true }));
      expect(frames.every(frame => frame.fov === frames[0].fov && frame.targetY === -0.75)).toBe(true);
      const horizontal = 2 * Math.atan(Math.tan(frames[0].fov * Math.PI / 360) * aspect) * 180 / Math.PI;
      expect(horizontal).toBeGreaterThanOrEqual(29.999);
      expect(frames[0].fov).toBeGreaterThanOrEqual(24);
    }
  });
  it('wide desktop = the exact current framing (no regression)', () => {
    const f = deriveOrganismCameraFrame({ aspect: 1.78, activeSurfaceCount: 0 });
    expect(f.fov).toBe(26);
    expect(f.targetY).toBe(-0.5);
  });

  it('at/above the landscape threshold it is fully the desktop frame', () => {
    const f = deriveOrganismCameraFrame({ aspect: LANDSCAPE_ASPECT, activeSurfaceCount: 0 });
    expect(f).toEqual({ fov: 26, targetY: -0.5 });
  });

  it('portrait narrows fov (enlarge the being) + raises the look out of the void', () => {
    const f = deriveOrganismCameraFrame({ aspect: 0.46, activeSurfaceCount: 0 }); // tall phone
    expect(f.fov).toBeLessThan(26); // narrower → being fills more
    expect(f.targetY).toBeGreaterThan(-0.5); // raised (less negative → climbs up)
  });

  it('clamps to the portrait anchor below the portrait threshold', () => {
    const f = deriveOrganismCameraFrame({ aspect: PORTRAIT_ASPECT - 0.3, activeSurfaceCount: 0 });
    expect(f.fov).toBeCloseTo(22, 3);
    expect(f.targetY).toBeCloseTo(-0.4, 3);
  });

  it('monotonic: narrower aspect → smaller fov + higher target', () => {
    const wide = deriveOrganismCameraFrame({ aspect: 1.78, activeSurfaceCount: 0 });
    const mid = deriveOrganismCameraFrame({ aspect: 1.0, activeSurfaceCount: 0 });
    const tall = deriveOrganismCameraFrame({ aspect: 0.5, activeSurfaceCount: 0 });
    expect(mid.fov).toBeLessThan(wide.fov);
    expect(tall.fov).toBeLessThan(mid.fov);
    expect(mid.targetY).toBeGreaterThan(wide.targetY);
    expect(tall.targetY).toBeGreaterThan(mid.targetY);
  });

  it('orchestration widens fov to fit seated surfaces (capped at ~3)', () => {
    const none = deriveOrganismCameraFrame({ aspect: 1.78, activeSurfaceCount: 0 });
    const three = deriveOrganismCameraFrame({ aspect: 1.78, activeSurfaceCount: 3 });
    const many = deriveOrganismCameraFrame({ aspect: 1.78, activeSurfaceCount: 9 });
    expect(three.fov).toBeGreaterThan(none.fov);
    expect(many.fov).toBe(three.fov); // capped
  });

  it('phone Focus fits horizontal roots as well as height without changing ordinary framing', () => {
    for (const aspect of [366 / 487.25, 296 / 211.25, 366 / 384]) {
      const frame = deriveOrganismCameraFrame({ aspect, activeSurfaceCount: 0, phoneFocus: true });
      const horizontal = 2 * Math.atan(Math.tan(frame.fov * Math.PI / 360) * aspect) * 180 / Math.PI;
      expect(horizontal).toBeGreaterThanOrEqual(29.999); // three-decimal lens rounding
      expect(frame.fov).toBeGreaterThanOrEqual(26);
      expect(frame.targetY).toBe(-0.5);
    }
  });

  it('holds the being closer between the words and open work, and nowhere else', () => {
    const narrow = { aspect: 388 / 730, activeSurfaceCount: 0 };
    const across = (fov: number) => 2 * Math.atan(Math.tan(fov * Math.PI / 360) * narrow.aspect) * 180 / Math.PI;
    expect(across(deriveOrganismCameraFrame({ ...narrow, workPane: 'beside' }).fov)).toBeCloseTo(20, 2);
    expect(across(deriveOrganismCameraFrame({ ...narrow, workPane: true }).fov)).toBeCloseTo(30, 2);
    // Where the pane is wide enough, its height decides, as everywhere.
    expect(deriveOrganismCameraFrame({ aspect: 1.6, activeSurfaceCount: 0, workPane: 'beside' }))
      .toEqual(deriveOrganismCameraFrame({ aspect: 1.6, activeSurfaceCount: 0, workPane: true }));
  });
});
