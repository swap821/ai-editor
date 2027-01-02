// frontend/src/superbrain/lib/pointFieldSampler.test.ts
import { describe, it, expect } from 'vitest';
import * as THREE from 'three';
import { samplePointField, type PointFieldSource } from './pointFieldSampler';

function coloredBox(): THREE.Object3D {
  const geo = new THREE.BoxGeometry(2, 2, 2, 4, 4, 4);
  const n = geo.getAttribute('position').count;
  const colors = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) { colors[i * 3] = 0.5; colors[i * 3 + 1] = 0.25; colors[i * 3 + 2] = 0.9; }
  geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial());
  const root = new THREE.Group();
  root.add(mesh);
  return root;
}

describe('samplePointField', () => {
  const sources: PointFieldSource[] = [{ object: coloredBox(), share: 1, axisMin: -1, axisMax: 1 }];

  it('produces every attribute array at the requested count', () => {
    const d = samplePointField(sources, 5000, 0xa11ce);
    expect(d.count).toBe(5000);
    expect(d.positions).toHaveLength(5000 * 3);
    expect(d.colors).toHaveLength(5000 * 3);
    expect(d.normals).toHaveLength(5000 * 3);
    expect(d.sizes).toHaveLength(5000);
    expect(d.phases).toHaveLength(5000);
    expect(d.speeds).toHaveLength(5000);
    expect(d.scatter).toHaveLength(5000 * 3);
    expect(d.births).toHaveLength(5000);
    expect(d.bands).toHaveLength(5000);
  });

  it('reads the baked region color (the COLOR_0 trap)', () => {
    const d = samplePointField(sources, 1000, 1);
    // not all-zero — color attribute was honored
    const sum = d.colors.reduce((a, b) => a + b, 0);
    expect(sum).toBeGreaterThan(0);
    expect(d.colors[0]).toBeCloseTo(0.5, 1);
    expect(d.colors[2]).toBeCloseTo(0.9, 1);
  });

  it('is deterministic for a fixed seed', () => {
    const a = samplePointField(sources, 800, 42);
    const b = samplePointField(sources, 800, 42);
    expect(Array.from(a.positions)).toEqual(Array.from(b.positions));
    const c = samplePointField(sources, 800, 43);
    expect(Array.from(a.positions)).not.toEqual(Array.from(c.positions));
  });

  it('bakes attributes into expected ranges', () => {
    const d = samplePointField(sources, 2000, 7);
    for (let i = 0; i < d.count; i++) {
      expect(d.sizes[i]).toBeGreaterThanOrEqual(0.6);
      expect(d.sizes[i]).toBeLessThanOrEqual(1.4);
      expect(d.speeds[i]).toBeGreaterThanOrEqual(0.6);
      expect(d.speeds[i]).toBeLessThanOrEqual(1.4);
      expect(d.phases[i]).toBeGreaterThanOrEqual(0);
      expect(d.phases[i]).toBeLessThanOrEqual(Math.PI * 2 + 1e-6);
      expect(d.births[i]).toBeGreaterThanOrEqual(0);
      expect(d.births[i]).toBeLessThanOrEqual(1);
      expect(d.bands[i]).toBeGreaterThanOrEqual(0);
      expect(d.bands[i]).toBeLessThanOrEqual(1);
    }
  });

  describe('with painted folds', () => {
    /** A square before the eye: a ridge on its left half, a furrow on its right. */
    const square = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial());
    const colors = new Float32Array(4 * 3).fill(0.5);
    square.geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    const folds = { size: 2, data: new Uint8ClampedArray([255, 255, 0, 255, 0, 255, 0, 255, 255, 255, 0, 255, 0, 255, 0, 255]) };
    const sample = (picture: typeof folds | null) => samplePointField(
      [{ object: square, share: 1, axisMin: -1, axisMax: 1, folds: picture }], 4000, 5);
    const sides = (d: ReturnType<typeof sample>) => {
      const at = Array.from({ length: d.count }, (_, i) => i);
      return { ridge: at.filter((i) => d.positions[i * 3] < 0), furrow: at.filter((i) => d.positions[i * 3] >= 0) };
    };

    it('lays most dots on the ridges, and some in the furrows', () => {
      const { ridge, furrow } = sides(sample(folds));
      expect(furrow.length).toBeGreaterThan(100);
      expect(ridge.length).toBeGreaterThan(furrow.length * 8);
    });

    it('raises a ridge, sinks a furrow and keeps its light low, in the same hue', () => {
      const d = sample(folds);
      const { ridge, furrow } = sides(d);
      expect(d.positions[ridge[0] * 3 + 2]).toBeCloseTo(0.38 * 0.03, 5);
      expect(d.positions[furrow[0] * 3 + 2]).toBeCloseTo(-0.62 * 0.03, 5);
      expect(d.colors[ridge[0] * 3] / d.colors[furrow[0] * 3]).toBeCloseTo(5, 3);
      expect(d.colors[furrow[0] * 3]).toBeCloseTo(d.colors[furrow[0] * 3 + 2], 6);
    });

    it('without the picture the surface is as it was', () => {
      const { ridge, furrow } = sides(sample(null));
      expect(ridge.length / furrow.length).toBeCloseTo(1, 0);
    });
  });
});
