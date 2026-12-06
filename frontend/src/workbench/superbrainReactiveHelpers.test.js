import { describe, expect, it, vi } from 'vitest';
import { Vector3 } from 'three';
import {
  getStableRandom,
  jaggedArc,
  providerColor,
  providerThickness,
} from './superbrainReactiveHelpers';

describe('provider styling', () => {
  it('selects the provider color and thickness, with defaults for unknown providers', () => {
    expect(providerColor('bedrock').getHexString()).toBe('f5c542');
    expect(providerColor('gemini').getHexString()).toBe('4aa8ff');
    expect(providerColor('other').getHexString()).toBe('ffffff');
    expect(providerThickness('bedrock')).toBe(4);
    expect(providerThickness('gemini')).toBe(3);
    expect(providerThickness('other')).toBe(2);
  });
});

describe('jaggedArc', () => {
  it('clones the endpoints and interpolates intermediate points when jitter is zero', () => {
    const random = vi.spyOn(Math, 'random').mockReturnValue(0.5);
    try {
      const start = new Vector3(0, 2, 4);
      const end = new Vector3(4, 6, 8);
      const points = jaggedArc(start, end, 2);

      expect(points).toHaveLength(3);
      expect(points[0].toArray()).toEqual([0, 2, 4]);
      expect(points[1].toArray()).toEqual([2, 4, 6]);
      expect(points[2].toArray()).toEqual([4, 6, 8]);
      expect(points[0]).not.toBe(start);
      expect(points[2]).not.toBe(end);
      expect(random).toHaveBeenCalledTimes(2);
    } finally {
      random.mockRestore();
    }
  });
});

describe('getStableRandom', () => {
  it('returns a repeatable value in the unit interval for each seed', () => {
    const first = getStableRandom(42);

    expect(getStableRandom(42)).toBe(first);
    expect(first).toBeGreaterThanOrEqual(0);
    expect(first).toBeLessThan(1);
    expect(getStableRandom(43)).not.toBe(first);
  });
});
