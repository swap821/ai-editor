import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getKnownTrails } from '@/lib/aiosAdapter';
import { trailForSlot, type TrailRow } from './cognitiveGraspTrail';

vi.mock('@/lib/aiosAdapter', () => ({
  getKnownTrails: vi.fn(),
}));

const mockedGetKnownTrails = vi.mocked(getKnownTrails);

describe('trailForSlot', () => {
  beforeEach(() => {
    mockedGetKnownTrails.mockReset();
  });

  it('returns no trail for an empty list', () => {
    mockedGetKnownTrails.mockReturnValue([]);

    expect(trailForSlot(0)).toBeNull();
  });

  it('returns the trail at a slot inside the list', () => {
    const trails = [{}, {}] as TrailRow[];
    mockedGetKnownTrails.mockReturnValue(trails);

    expect(trailForSlot(1)).toBe(trails[1]);
  });

  it('wraps a slot around the list', () => {
    const trails = [{}, {}] as TrailRow[];
    mockedGetKnownTrails.mockReturnValue(trails);

    expect(trailForSlot(3)).toBe(trails[1]);
  });

  it('returns the same row for the same slot and trails', () => {
    const trails = [{}, {}] as TrailRow[];
    mockedGetKnownTrails.mockReturnValue(trails);

    expect(trailForSlot(1)).toBe(trailForSlot(1));
  });
});
