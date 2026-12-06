import { describe, expect, it } from 'vitest';
import {
  buildLatticeData,
  decayRegionalLight,
  HUBS,
  hubIndexForEvent,
  hubKeyForTool,
  randomUnit,
} from './nodeLatticeData';

describe('node lattice data', () => {
  it('decays light over elapsed time and clamps negative elapsed time', () => {
    expect(decayRegionalLight(2, -10)).toBe(2);
    expect(decayRegionalLight(2, 0)).toBe(2);
    expect(decayRegionalLight(2, 100)).toBeCloseTo(2 * 0.93 ** 6);
  });

  it('routes tool names case-insensitively with the first matching category winning', () => {
    expect(hubKeyForTool('PLAN and search')).toBe('CAUSAL');
    expect(hubKeyForTool('SEARCH and write')).toBe('ARCHIVE');
    expect(hubKeyForTool('Build')).toBe('LATTICE');
    expect(hubKeyForTool('unknown')).toBe('SIGNAL');
  });

  it('routes bus events to hub indices, all hubs, or nowhere', () => {
    const indexOf = (key: string) => HUBS.findIndex((hub) => hub.key === key);

    expect(hubIndexForEvent({ type: 'route' })).toBe(indexOf('ROUTER'));
    expect(hubIndexForEvent({ type: 'burst' })).toBe(-1);
    expect(hubIndexForEvent({ type: 'agent-dispatch', detail: 'tool engaged: search' }))
      .toBe(indexOf('ARCHIVE'));
    expect(hubIndexForEvent({ type: 'agent-dispatch', detail: 'caste online' }))
      .toBe(indexOf('CAUSAL'));
    expect(hubIndexForEvent({ type: 'agent-dispatch' })).toBe(indexOf('SIGNAL'));
    expect(hubIndexForEvent({ type: 'telemetry' })).toBeNull();
  });

  it('constructs a unit direction from two supplied random values', () => {
    const values = [0.5, 0.25];
    let next = 0;
    const direction = randomUnit(() => values[next++]);

    expect(next).toBe(2);
    expect(direction.x).toBeCloseTo(0);
    expect(direction.y).toBeCloseTo(1);
    expect(direction.z).toBeCloseTo(0);
    expect(direction.length()).toBeCloseTo(1);
  });

  it('builds deterministic low-tier spokes within each hub', () => {
    const data = buildLatticeData('low');
    const again = buildLatticeData('low');

    expect(data.nodes).toHaveLength(HUBS.length * 4);
    expect(data.edges).toHaveLength(HUBS.length * 3);
    expect(data.nodes.map((node) => node.pos.toArray()))
      .toEqual(again.nodes.map((node) => node.pos.toArray()));

    for (let hubIndex = 0; hubIndex < HUBS.length; hubIndex++) {
      const hub = data.nodes.find((node) => node.hub === hubIndex && node.isHub);
      const satellites = data.nodes.filter((node) => node.hub === hubIndex && !node.isHub);

      expect(hub).toBeDefined();
      expect(satellites).toHaveLength(3);
      expect(hub!.pos.toArray()).toEqual(HUBS[hubIndex].pos.toArray());
      for (const satellite of satellites) {
        expect(data.edges.filter((edge) => edge.a === hub!.pos && edge.b === satellite.pos))
          .toHaveLength(1);
        expect(satellite.igniteDelay).toBeGreaterThanOrEqual(0);
        expect(satellite.igniteDelay).toBeLessThanOrEqual(1);
      }
    }
  });
});
