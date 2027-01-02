// frontend/src/superbrain/lib/beingPoints.ts
//
// The being's flesh: up to 256,000 points of its head and cord, made from its
// model. Plain arrays go in and plain arrays come out, so a worker can do it
// beside the page (useBeingPoints.ts). On the page it took 0.2 seconds a time, and
// nothing else moved meanwhile (measured 2026-12-28).
import * as THREE from 'three';
import { bodyColumnBounds } from './bodyEnvelope';
import type { FoldPicture } from './cortexFolds';
import { samplePointField, type PointFieldData } from './pointFieldSampler';
import { SEGMENT_BOTTOM_Y } from './spineAnatomyData';
import { BODY_AXIS_MAX, BODY_AXIS_MIN, buildSpinePoints } from './spinePointField';

type Place = [number, number, number];
interface Bounds { min: Place; max: Place }

/** One surface of the model, as plain arrays. */
interface Surface {
  matrix: number[];
  index: Uint32Array | null;
  position: Float32Array;
  normal: Float32Array | null;
  color: Float32Array | null;
  uv: Float32Array | null;
}

export interface BeingWanted {
  /** 'brain' is head and cord in one; 'spine' is the cord alone. */
  kind: 'brain' | 'spine';
  /** The model in its region colours; the cord alone needs none. */
  source?: THREE.Object3D;
  count: number;
  /** Points of the cord that is welded to the head; 0 for a head alone. */
  spineCount: number;
  /** From the cord's own size to the head's. */
  spineScale: number;
}

export interface BeingOrder extends Omit<BeingWanted, 'source'> {
  surfaces: Surface[];
  /** The painted folds; the worker brings them. Without them the head is smooth. */
  folds?: FoldPicture | null;
}

export interface BeingPoints extends PointFieldData {
  /** How many of the points are the head's; they come first. */
  headCount: number;
  /** 1 for the head, 0 for the cord: the head's overlapping light must not dim the cord. */
  cortexMask: Uint8Array;
  /** Where returning energy lands: the middle of the upper head. */
  cortexAnchor: Place | null;
  cortexBounds: Bounds | null;
  cortexSpriteArea: number;
  /** Head and cord without the roots on the ground (bodyEnvelope.ts). */
  bodyBounds: Bounds;
  /** Around every point: three would measure it in the first picture. */
  sphere: { center: Place; radius: number };
  /** Where the cord was moved to meet the head. */
  weld: Place | null;
}

const HEAD_SEED = 0x50494e54;
const CORD_SEED = 0x5350494e;

function plain(attribute: THREE.BufferAttribute | THREE.InterleavedBufferAttribute | undefined, size = 3): Float32Array | null {
  if (!attribute) return null;
  const values = new Float32Array(attribute.count * size);
  for (let i = 0; i < attribute.count; i++) {
    values[i * size] = attribute.getX(i);
    values[i * size + 1] = attribute.getY(i);
    if (size > 2) values[i * size + 2] = attribute.getZ(i);
  }
  return values;
}

/** What a worker needs to know: *wanted*, with the model's surfaces as plain arrays. */
export function orderFor({ source, ...wanted }: BeingWanted): BeingOrder {
  const surfaces: Surface[] = [];
  const seen = new Set<THREE.BufferGeometry>(); // clones share their surface
  source?.updateMatrixWorld(true);
  source?.traverse((object) => {
    if (!(object instanceof THREE.Mesh) || seen.has(object.geometry)) return;
    seen.add(object.geometry);
    const { index, attributes } = object.geometry as THREE.BufferGeometry;
    surfaces.push({
      matrix: object.matrixWorld.toArray(),
      index: index && Uint32Array.from(index.array),
      position: plain(attributes.position)!,
      normal: plain(attributes.normal),
      color: plain(attributes.color),
      uv: plain(attributes.uv, 2),
    });
  });
  return { ...wanted, surfaces };
}

function modelOf(surfaces: Surface[]): THREE.Object3D {
  const model = new THREE.Group();
  for (const { matrix, index, ...arrays } of surfaces) {
    const shape = new THREE.BufferGeometry();
    if (index) shape.setIndex(new THREE.BufferAttribute(index, 1));
    for (const [name, values] of Object.entries(arrays)) {
      if (values) shape.setAttribute(name, new THREE.BufferAttribute(values, name === 'uv' ? 2 : 3));
    }
    const mesh = new THREE.Mesh(shape);
    mesh.matrixAutoUpdate = false;
    mesh.matrix.fromArray(matrix);
    model.add(mesh);
  }
  return model;
}

/** Concatenate two point-field datasets into one (brain first, then spine). */
function mergeData(a: PointFieldData, b: PointFieldData): PointFieldData {
  const joined = (x: Float32Array, y: Float32Array) => {
    const all = new Float32Array(x.length + y.length);
    all.set(x, 0);
    all.set(y, x.length);
    return all;
  };
  return {
    positions: joined(a.positions, b.positions),
    colors: joined(a.colors, b.colors),
    normals: joined(a.normals, b.normals),
    sizes: joined(a.sizes, b.sizes),
    phases: joined(a.phases, b.phases),
    speeds: joined(a.speeds, b.speeds),
    scatter: joined(a.scatter, b.scatter),
    births: joined(a.births, b.births),
    bands: joined(a.bands, b.bands),
    count: a.count + b.count,
  };
}

/** Centroid of the extreme-Y slice of a point set (lowest if `lowest`, else highest). */
function extremeCentroid(pos: Float32Array, n: number, lowest: boolean, frac: number): Place {
  let minY = Infinity, maxY = -Infinity;
  for (let i = 0; i < n; i++) { const y = pos[i * 3 + 1]; if (y < minY) minY = y; if (y > maxY) maxY = y; }
  const cut = lowest ? minY + (maxY - minY) * frac : maxY - (maxY - minY) * frac;
  let sx = 0, sy = 0, sz = 0, c = 0;
  for (let i = 0; i < n; i++) {
    const y = pos[i * 3 + 1];
    if (lowest ? y <= cut : y >= cut) { sx += pos[i * 3]; sy += y; sz += pos[i * 3 + 2]; c++; }
  }
  c = c || 1;
  return [sx / c, sy / c, sz / c];
}

/** The shader's breath and shimmer move a point a little beyond its place. */
function withBreath(box: THREE.Box3): Bounds {
  const radius = Math.max(box.min.length(), box.max.length());
  box.expandByScalar(radius * 0.014 + 0.006);
  return { min: box.min.toArray(), max: box.max.toArray() };
}

/** Every point of the being. Pure: the same order gives the same points. */
export function computeBeingPoints({ kind, count, spineCount, spineScale: s, surfaces, folds }: BeingOrder): BeingPoints {
  let data: PointFieldData;
  let cortexAnchor: Place | null = null;
  let cortexBounds: Bounds | null = null;
  let cortexSpriteArea = 0;
  let weld: Place | null = null;
  // Where the cord ends and the root fan begins, in this field's space.
  let columnFloorY: number | null = null;
  if (kind === 'spine') {
    data = buildSpinePoints(count, CORD_SEED);
  } else {
    // aBand spans the FULL body axis so the flow band sweeps brain↔roots together.
    const brain = samplePointField(
      [{ object: modelOf(surfaces), share: 1, axisMin: BODY_AXIS_MIN, axisMax: BODY_AXIS_MAX, folds }], count, HEAD_SEED);
    // Biased to the top half, so returning energy lands in the glowing head and
    // not in the lower brainstem.
    cortexAnchor = extremeCentroid(brain.positions, brain.count, false, 0.55);
    for (const size of brain.sizes) cortexSpriteArea += size * size;
    cortexBounds = withBreath(new THREE.Box3().setFromArray(brain.positions));
    data = brain;
    if (spineCount > 0) {
      // FUSE the spine into the brain cloud — the cord grows from the brain's
      // REAL brainstem vertices, so the join is exact and orbit-proof by design.
      const spine = buildSpinePoints(spineCount, CORD_SEED);
      const anchor = extremeCentroid(brain.positions, brain.count, true, 0.04); // brain brainstem
      const cordTop = extremeCentroid(spine.positions, spine.count, false, 0.04); // spine cord-top
      // scale the scene-space spine to brain-local proportions, then translate so
      // its cord-top lands exactly on the brain's brainstem centroid.
      weld = [anchor[0] - cordTop[0] * s, anchor[1] - cordTop[1] * s, anchor[2] - cordTop[2] * s];
      const [tx, ty, tz] = weld;
      columnFloorY = SEGMENT_BOTTOM_Y * s + ty;
      const sp = spine.positions;
      for (let i = 0; i < spine.count; i++) {
        sp[i * 3] = sp[i * 3] * s + tx;
        sp[i * 3 + 1] = sp[i * 3 + 1] * s + ty;
        sp[i * 3 + 2] = sp[i * 3 + 2] * s + tz;
        spine.sizes[i] *= 0.7; // spine dots a touch finer than the brain's
      }
      data = mergeData(brain, spine);
    }
  }
  const cortexMask = new Uint8Array(data.count);
  if (kind === 'brain') cortexMask.fill(1, 0, count);
  const all = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(data.positions, 3));
  all.computeBoundingSphere();
  return {
    ...data, headCount: kind === 'brain' ? count : 0, cortexMask, cortexAnchor, cortexBounds, cortexSpriteArea, weld,
    bodyBounds: withBreath(bodyColumnBounds(data.positions, columnFloorY)),
    sphere: { center: all.boundingSphere!.center.toArray(), radius: all.boundingSphere!.radius },
  };
}

/** The memory behind *points*: a worker hands it over instead of copying 18 MB. */
export function buffersOf(points: BeingPoints): ArrayBuffer[] {
  return Object.values(points).filter((value) => ArrayBuffer.isView(value)).map((array) => array.buffer as ArrayBuffer);
}
