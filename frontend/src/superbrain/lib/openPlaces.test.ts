import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { HUBS } from '../components/canvas/nodeLatticeData';
import { OpenPlaces, type Mind } from './openPlaces';

const at = (key: string) => HUBS.findIndex((hub) => hub.key === key);
const mind = (more: Partial<Mind> = {}): Mind => ({ awake: true, thinking: false, checking: false, ...more });
const run = (places: OpenPlaces, from: number, seconds: number, now: Mind) => {
  for (let t = 0; t < seconds; t += 1 / 60) places.tick(1 / 60, from + t, now, false);
};
const wide = (places: OpenPlaces) => HUBS.map(({ key }, i) => (places.open[i] > 0.1 ? key : '')).filter(Boolean);

describe('where the head opens', () => {
  it('is closed at rest, and opens in front while it thinks', () => {
    const places = new OpenPlaces();
    run(places, 0, 2, mind());
    expect(wide(places)).toEqual([]);
    expect(places.anyOpen).toBe(false);
    run(places, 2, 2, mind({ thinking: true }));
    expect(wide(places)).toEqual(['CAUSAL']);
    expect(places.anyOpen).toBe(true);
    run(places, 4, 4, mind());
    expect(places.open.every((width) => width === 0)).toBe(true);
    expect(places.anyOpen).toBe(false);
  });

  it('opens at the top while it checks', () => {
    const places = new OpenPlaces();
    run(places, 0, 2, mind({ checking: true }));
    expect(wide(places)).toEqual(['LATTICE']);
  });

  it('opens by and by, and with less motion at once', () => {
    const places = new OpenPlaces();
    places.tick(1 / 60, 0, mind({ thinking: true }), false);
    const first = places.open[at('CAUSAL')];
    expect(first).toBeGreaterThan(0);
    expect(first).toBeLessThan(0.03);
    places.tick(1 / 60, 0, mind({ thinking: true }), true);
    expect(places.open[at('CAUSAL')]).toBeGreaterThan(0.15);
  });

  it('opens where a real step of work belongs, and closes again', () => {
    const places = new OpenPlaces();
    places.worksAt({ type: 'agent-dispatch', detail: 'tool engaged: read_file' }, 10);
    run(places, 10, 1, mind());
    expect(wide(places)).toEqual(['ARCHIVE']);
    run(places, 11, 5, mind());
    expect(wide(places)).toEqual([]);
  });

  it('does not open for what concerns the whole body or nothing in it', () => {
    const places = new OpenPlaces();
    places.worksAt({ type: 'burst' }, 0);
    places.worksAt({ type: 'telemetry' }, 0);
    run(places, 0, 1, mind());
    expect(wide(places)).toEqual([]);
  });

  it('closes when you stop it or it waits for you, and does not catch up later', () => {
    const places = new OpenPlaces();
    places.worksAt({ type: 'agent-dispatch', detail: 'tool engaged: read_file' }, 0);
    run(places, 0, 1, mind({ awake: false, thinking: true, checking: true }));
    expect(wide(places)).toEqual([]);
    run(places, 1, 0.5, mind());
    expect(wide(places)).toEqual([]);
  });

  it('follows the head and the eye, over the network there and as wide as the head is large', () => {
    const places = new OpenPlaces();
    places.tick(1, 0, mind({ thinking: true }), true);
    const head = new THREE.Object3D();
    head.position.set(1, 2, 3); head.scale.setScalar(2); head.updateMatrixWorld();
    const camera = new THREE.PerspectiveCamera();
    camera.position.z = 10; camera.updateMatrixWorld();
    places.follow(head, camera);
    const pos = HUBS[at('CAUSAL')].inside;
    const [x, y, z, width] = places.uOpen.value[at('CAUSAL')].toArray();
    expect([x, y, z]).toEqual([expect.closeTo(1 + 2 * pos.x), expect.closeTo(2 + 2 * pos.y), expect.closeTo(3 + 2 * pos.z - 10)]);
    expect(width).toBeCloseTo(2 * places.open[at('CAUSAL')]);
    expect(places.uOpen.value[at('SIGNAL')].w).toBe(0);
  });

  it('runs the way the folds run there, as the eye sees them', () => {
    const places = new OpenPlaces(), head = new THREE.Object3D(), camera = new THREE.PerspectiveCamera();
    const { along } = HUBS[at('CAUSAL')], seen = places.uAlong.value[at('CAUSAL')];
    head.rotation.y = -Math.PI / 2; head.updateMatrixWorld(); camera.updateMatrixWorld();
    places.follow(head, camera); // from its side: the front is at the left, and back is right
    expect(seen.length()).toBeCloseTo(1);
    expect(seen.y / seen.x).toBeCloseTo(along.y / -along.z);
    // Looked at straight along the folds they have no direction. The opening keeps its own.
    const before = seen.clone();
    head.rotation.set(0, 0, 0); head.quaternion.setFromUnitVectors(along, new THREE.Vector3(0, 0, -1)); head.updateMatrixWorld();
    places.follow(head, camera);
    expect(seen.distanceTo(before)).toBeLessThan(1e-6);
  });
});
