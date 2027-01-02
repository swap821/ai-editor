import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import {
  buildLatticeData,
  decayRegionalLight,
  HUBS,
  hubIndexForEvent,
  hubKeyForTool,
  randomUnit,
} from './nodeLatticeData';
import { BACKBONE_VERTEX, NODE_FRAGMENT, NODE_VERTEX, WIRE_FRAGMENT } from './nodeLatticeShaders';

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
      expect(hub!.pos.toArray()).toEqual(HUBS[hubIndex].inside.toArray());
      for (const satellite of satellites) {
        expect(data.edges.filter((edge) => edge.a === hub!.pos && edge.b === satellite.pos))
          .toHaveLength(1);
        expect(satellite.igniteDelay).toBeGreaterThanOrEqual(0);
        expect(satellite.igniteDelay).toBeLessThanOrEqual(1);
      }
    }
  });

  // Seen through an opening, and only there. Held at the wall of the head, half of the front
  // network stood in one flat row like candles; on a real laptop everything it had learned was
  // long faded, and its points were too small to see.
  const learned = (strength: number) => Array.from({ length: 200 }, (_, i) => ({
    skill_id: i + 1, goal_pattern: `a job ${i}`, status: 'candidate', quarantined: false, success_count: 1,
    reuse_success_count: 0, failure_count: 0, reuse_failure_count: 0, strength, freshness: 0,
  }));

  it('fills the hollow behind an opening, long the way the folds run there', () => {
    const { nodes } = buildLatticeData('high', { trails: learned(0) });
    HUBS.forEach(({ inside, along }, hub) => {
      const offs = nodes.filter((node) => node.hub === hub).map((node) => node.pos.clone().sub(inside));
      const spread = (way: THREE.Vector3) => Math.sqrt(offs.reduce((sum, off) => sum + off.dot(way) ** 2, 0) / offs.length);
      const across = new THREE.Vector3(1, 0, 0).cross(along).normalize();
      expect(offs.length).toBeGreaterThan(15);
      expect(spread(along)).toBeGreaterThan(1.3 * spread(across));
      for (const axis of ['x', 'y', 'z'] as const) {
        expect(new Set(offs.map((off) => off[axis].toFixed(5))).size).toBe(offs.length);
      }
    });
  });

  it('shows even what it has almost forgotten, and the strong larger', () => {
    const radius = (strength: number) => buildLatticeData('high', { trails: learned(strength) }).nodes[0].radius;
    expect(radius(0)).toBeGreaterThan(0.025);
    expect(radius(1) / radius(0)).toBeCloseTo(1.4 / 0.6);
  });

  // Equally bright from front to back it looked pasted across the opening.
  it('lets points and strands sink into the dark with their depth', () => {
    for (const vertex of [BACKBONE_VERTEX, NODE_VERTEX]) expect(vertex).toMatch(/vNear = openNear\(/);
    for (const fragment of [WIRE_FRAGMENT, NODE_FRAGMENT]) expect(fragment).toMatch(/\* \(0\.\d+ \+ 1\.\d+ \* vNear/);
  });
});
