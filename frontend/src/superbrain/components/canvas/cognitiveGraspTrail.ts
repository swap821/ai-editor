import { getKnownTrails, type TrailRow } from '@/lib/aiosAdapter';

export type { TrailRow };

/**
 * The glints are no longer lore: each cycle recalls a REAL trail from the
 * GAGOS pheromone map (the trail for a given absolute slot is a function
 * of the slot and the known trails, so every sub-component reading the same
 * trails agrees without shared state). The
 * absorb moment publishes a RECALL — a label-anchored cortical burst that
 * lights the matching anatomical region — never 'knowledge-acquired', which
 * is reserved for genuine trail reinforcement reported by the adapter.
 */
export function trailForSlot(slot: number): TrailRow | null {
  const trails = getKnownTrails();
  if (trails.length === 0) return null;
  return trails[slot % trails.length];
}
