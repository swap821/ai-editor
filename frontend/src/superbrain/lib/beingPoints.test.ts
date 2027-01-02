import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { buffersOf, computeBeingPoints, orderFor } from './beingPoints';
import { samplePointField } from './pointFieldSampler';
import { BODY_AXIS_MAX, BODY_AXIS_MIN, buildSpinePoints } from './spinePointField';

/** Like the being's own model: one mesh, small under a scaled parent, its attributes interleaved. */
function model(): THREE.Object3D {
  const ball = new THREE.SphereGeometry(40, 24, 16);
  const [at, facing] = [ball.getAttribute('position'), ball.getAttribute('normal')];
  const mixed = new Float32Array(at.count * 6);
  const colors = new Float32Array(at.count * 3);
  for (let i = 0; i < at.count; i++) {
    mixed.set([at.getX(i), at.getY(i), at.getZ(i), facing.getX(i), facing.getY(i), facing.getZ(i)], i * 6);
    colors.set([(i % 7) / 7, (i % 5) / 5, (i % 3) / 3], i * 3);
  }
  const buffer = new THREE.InterleavedBuffer(mixed, 6);
  const shape = new THREE.BufferGeometry();
  shape.setIndex(ball.getIndex());
  shape.setAttribute('position', new THREE.InterleavedBufferAttribute(buffer, 3, 0));
  shape.setAttribute('normal', new THREE.InterleavedBufferAttribute(buffer, 3, 3));
  shape.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  shape.setAttribute('uv', ball.getAttribute('uv'));
  const root = new THREE.Group();
  root.scale.setScalar(0.009999999776482582);
  const mesh = new THREE.Mesh(shape, new THREE.MeshBasicMaterial());
  mesh.position.set(1, 20, 5);
  root.add(mesh);
  return root;
}
const wanted = { kind: 'brain' as const, count: 900, spineCount: 300, spineScale: 1 / 3.02 };
const HEAD_SEED = 0x50494e54;
const CORD_SEED = 0x5350494e;

describe('the points of the being', () => {
  it('are exactly those of the model itself, though only plain arrays are handed on', () => {
    const points = computeBeingPoints(structuredClone(orderFor({ ...wanted, source: model() })));
    const head = samplePointField([{ object: model(), share: 1, axisMin: BODY_AXIS_MIN, axisMax: BODY_AXIS_MAX }], 900, HEAD_SEED);
    expect(points.count).toBe(1200);
    expect(points.headCount).toBe(900);
    for (const part of ['positions', 'colors', 'normals', 'scatter'] as const) {
      expect(points[part].subarray(0, 2700)).toEqual(head[part]);
    }
    for (const part of ['sizes', 'phases', 'speeds', 'births', 'bands'] as const) {
      expect(points[part].subarray(0, 900)).toEqual(head[part]);
    }
  });

  it('carry the cord welded to the lowest part of the head', () => {
    const points = computeBeingPoints(orderFor({ ...wanted, source: model() }));
    const cord = buildSpinePoints(300, CORD_SEED);
    const [x, y, z] = points.weld!;
    for (const i of [0, 150, 299]) {
      const at = Array.from(points.positions.subarray((900 + i) * 3, (901 + i) * 3));
      const raw = Array.from(cord.positions.subarray(i * 3, (i + 1) * 3));
      [x, y, z].forEach((move, axis) => expect(at[axis]).toBeCloseTo(raw[axis] / 3.02 + move, 5));
      expect(points.sizes[900 + i]).toBeCloseTo(cord.sizes[i] * 0.7, 6);
    }
    expect(points.colors.subarray(2700)).toEqual(cord.colors);
    expect(Array.from(points.cortexMask)).toEqual([...Array(900).fill(1), ...Array(300).fill(0)]);
  });

  it('bring their own sphere, so the first picture need not measure them', () => {
    const points = computeBeingPoints(orderFor({ ...wanted, source: model() }));
    const measured = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(points.positions, 3));
    measured.computeBoundingSphere();
    expect(points.sphere).toEqual({ center: measured.boundingSphere!.center.toArray(), radius: measured.boundingSphere!.radius });
  });

  it('wear the painted folds when they come with the order', () => {
    const folded = (height: number) => computeBeingPoints(structuredClone({ ...orderFor({ ...wanted, source: model() }),
      folds: { size: 1, data: new Uint8ClampedArray([height, 255, 0, 255]) } }));
    const top = (points: ReturnType<typeof computeBeingPoints>) => points.cortexBounds!.max[1];
    expect(top(folded(255)) - top(folded(0))).toBeCloseTo(0.03, 2);
  });

  it('can stand alone as a cord, without a model', () => {
    const points = computeBeingPoints(orderFor({ kind: 'spine', count: 50, spineCount: 0, spineScale: 1 }));
    expect(points.positions).toEqual(buildSpinePoints(50, CORD_SEED).positions);
    expect(points.cortexBounds).toBeNull();
    expect(points.weld).toBeNull();
    expect(Math.max(...points.cortexMask)).toBe(0);
  });

  it('are handed over, not copied: every array once', () => {
    const points = computeBeingPoints(orderFor({ ...wanted, source: model() }));
    const buffers = buffersOf(points);
    expect(new Set(buffers).size).toBe(10);
    expect(buffers.reduce((sum, buffer) => sum + buffer.byteLength, 0)).toBe(1200 * (17 * 4 + 1));
  });
});
