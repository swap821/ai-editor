import { BufferAttribute, CatmullRomCurve3,LineCurve3, TubeGeometry, Vector3 } from 'three';
import { describe, expect, it } from 'vitest';
import { retargetTubeGeometry } from './retargetTubeGeometry';

const TUBULAR = 4;
const RADIAL = 8;
const RING = RADIAL + 1;

const startTube = () =>
  new TubeGeometry(new LineCurve3(new Vector3(0, 0, 0), new Vector3(0, 1, 0)), TUBULAR, 0.1, RADIAL, false);

// A line along +X, away from the starting tube, so stale vertices cannot pass.
const targetPath = () => new LineCurve3(new Vector3(2, 3, 0), new Vector3(6, 3, 0));

describe('retargetTubeGeometry', () => {
  it('moves every ring onto the new path at the new radius with outward unit normals', () => {
    const geometry = startTube();
    retargetTubeGeometry(geometry, targetPath(), 0.5);

    const position = geometry.getAttribute('position');
    const normal = geometry.getAttribute('normal');
    expect(position.count).toBe((TUBULAR + 1) * RING);
    for (let vertex = 0; vertex < position.count; vertex++) {
      // The path is 4 long and split into 4 segments: one unit of X per ring.
      const x = 2 + Math.floor(vertex / RING);
      expect(position.getX(vertex)).toBeCloseTo(x, 5);
      expect(Math.hypot(position.getY(vertex) - 3, position.getZ(vertex))).toBeCloseTo(0.5, 5);
      expect(normal.getX(vertex)).toBeCloseTo(0, 5);
      expect(normal.getY(vertex)).toBeCloseTo((position.getY(vertex) - 3) / 0.5, 5);
      expect(normal.getZ(vertex)).toBeCloseTo(position.getZ(vertex) / 0.5, 5);
    }
  });

  it('rewrites the existing buffers, flags them for upload and records the new path and radius', () => {
    const geometry = startTube();
    const position = geometry.getAttribute('position');
    const normal = geometry.getAttribute('normal');
    const positionArray = position.array;
    const normalArray = normal.array;
    if (!(position instanceof BufferAttribute) || !(normal instanceof BufferAttribute)) {
      throw new Error('TubeGeometry must own non-interleaved buffers');
    }
    const positionVersion = position.version;
    const normalVersion = normal.version;
    const path = targetPath();

    retargetTubeGeometry(geometry, path, 0.25);

    expect(position.version).toBe(positionVersion + 1);
    expect(normal.version).toBe(normalVersion + 1);

    expect(geometry.getAttribute('position')).toBe(position);
    expect(geometry.getAttribute('normal')).toBe(normal);
    expect(position.array).toBe(positionArray);
    expect(normal.array).toBe(normalArray);
    expect(geometry.parameters.path).toBe(path);
    expect(geometry.parameters.radius).toBe(0.25);
    expect(geometry.tangents).toHaveLength(TUBULAR + 1);
    expect(geometry.tangents[0].x).toBeCloseTo(1, 5);
  });

  it('refreshes bounds that were already computed', () => {
    const geometry = startTube();
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();

    retargetTubeGeometry(geometry, targetPath(), 0.5);

    const box = geometry.boundingBox!;
    expect(box.min.x).toBeCloseTo(2, 5);
    expect(box.min.y).toBeCloseTo(2.5, 5);
    expect(box.min.z).toBeCloseTo(-0.5, 5);
    expect(box.max.x).toBeCloseTo(6, 5);
    expect(box.max.y).toBeCloseTo(3.5, 5);
    expect(box.max.z).toBeCloseTo(0.5, 5);
    expect(geometry.boundingSphere!.center.x).toBeCloseTo(4, 5);
    expect(geometry.boundingSphere!.center.y).toBeCloseTo(3, 5);
  });

  it('leaves bounds that were never requested uncomputed', () => {
    const geometry = startTube();

    retargetTubeGeometry(geometry, targetPath(), 0.5);

    expect(geometry.boundingBox).toBeNull();
    expect(geometry.boundingSphere).toBeNull();
  });

  it('closes the seam of a closed tube by repeating the first ring exactly', () => {
    const loop = (size: number) =>
      new CatmullRomCurve3(
        [new Vector3(size, 0, 0), new Vector3(0, size, 0.5), new Vector3(-size, 0, 0), new Vector3(0, -size, -0.5)],
        true,
      );
    const geometry = new TubeGeometry(loop(1), 12, 0.1, RADIAL, true);

    retargetTubeGeometry(geometry, loop(3), 0.2);

    const position = geometry.getAttribute('position');
    const values = Array.from(position.array);
    expect(values.slice(-RING * 3)).toEqual(values.slice(0, RING * 3));
    const start = loop(3).getPointAt(0);
    for (let vertex = 0; vertex < RING; vertex++) {
      expect(new Vector3().fromBufferAttribute(position, vertex).distanceTo(start)).toBeCloseTo(0.2, 5);
    }
  });
});
