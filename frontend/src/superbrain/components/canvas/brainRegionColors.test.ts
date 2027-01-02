import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import {
  TAU,
  applyRegionVertexColors,
  pureRegionColor,
  randomWaveOrigin,
  waveLabelForTool,
  waveOriginForLabel,
} from './brainRegionColors';

// Brain-group-local bounds, mirrored from the module (they are not exported).
const MIN = { x: -0.379, y: -0.222, z: -0.439 };
const MAX = { x: 0.382, y: 0.633, z: 0.553 };
const CENTER = {
  x: (MIN.x + MAX.x) / 2,
  y: (MIN.y + MAX.y) / 2,
  z: (MIN.z + MAX.z) / 2,
};
const HALF = {
  x: (MAX.x - MIN.x) / 2,
  y: (MAX.y - MIN.y) / 2,
  z: (MAX.z - MIN.z) / 2,
};

/** A deterministic stand-in for the injected random source. */
function sequence(values: number[]): () => number {
  let index = 0;
  return () => {
    const value = values[index % values.length] ?? 0;
    index += 1;
    return value;
  };
}

/** Distance from the brain centre, measured in half-extents. */
function normalisedRadius(p: THREE.Vector3): number {
  return Math.hypot(
    (p.x - CENTER.x) / HALF.x,
    (p.y - CENTER.y) / HALF.y,
    (p.z - CENTER.z) / HALF.z,
  );
}

describe('brainRegionColors', () => {
  it('exposes TAU as a full turn', () => {
    expect(TAU).toBeCloseTo(Math.PI * 2, 12);
  });

  it('routes each tool kind to the lobe that owns that work', () => {
    expect(waveLabelForTool('plan_next_step')).toBe('CAUSAL');
    expect(waveLabelForTool('Search_Files')).toBe('ARCHIVE');
    expect(waveLabelForTool('edit_file')).toBe('LATTICE');
    expect(waveLabelForTool('mystery_tool')).toBe('SIGNAL');
  });

  it('pins a matched label to its anchor and jitters within 0.05 either way', () => {
    const neutral = waveOriginForLabel('SIGNAL', () => 0.5);
    expect(neutral.x).toBeCloseTo(0.05, 9);
    expect(neutral.y).toBeCloseTo(0.31, 9);
    expect(neutral.z).toBeCloseTo(-0.38, 9);

    const causal = waveOriginForLabel('graph-delta', () => 0.5);
    expect(causal.x).toBeCloseTo(0, 9);
    expect(causal.y).toBeCloseTo(0.26, 9);
    expect(causal.z).toBeCloseTo(0.48, 9);

    const lowDraw = waveOriginForLabel('SIGNAL', () => 0);
    expect(lowDraw.x).toBeCloseTo(0, 9);
    expect(lowDraw.y).toBeCloseTo(0.26, 9);
    expect(lowDraw.z).toBeCloseTo(-0.43, 9);
  });

  it('places unlabelled waves on the 0.92-scaled brain ellipsoid', () => {
    const origins = [
      randomWaveOrigin(sequence([0.1, 0.37, 0.62, 0.9])),
      randomWaveOrigin(sequence([0.0, 0.5, 0.99])),
    ];
    for (const origin of origins) {
      expect(normalisedRadius(origin)).toBeCloseTo(0.92, 9);
    }
    expect(waveOriginForLabel(undefined, sequence([0.1, 0.37]))).toEqual(
      randomWaveOrigin(sequence([0.1, 0.37])),
    );
  });

  it('bakes color and objectPos attributes in group-local space', () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute(
      'position',
      new THREE.Float32BufferAttribute([0, 0, 0, 0.2, 0.1, 0.0, -0.1, 0.3, 0.2], 3),
    );
    const mesh = new THREE.Mesh(geometry);
    mesh.position.set(0.1, 0.2, 0.3);
    const root = new THREE.Group();
    root.add(mesh);

    applyRegionVertexColors(root);

    const colors = geometry.getAttribute('color');
    const objectPos = geometry.getAttribute('objectPos');
    expect(colors.count).toBe(3);
    expect(objectPos.getX(1)).toBeCloseTo(0.3, 6);
    expect(objectPos.getY(1)).toBeCloseTo(0.3, 6);
    expect(objectPos.getZ(2)).toBeCloseTo(0.5, 6);

    for (let i = 0; i < colors.count; i++) {
      for (const channel of [colors.getX(i), colors.getY(i), colors.getZ(i)]) {
        expect(channel).toBeGreaterThanOrEqual(0);
        expect(channel).toBeLessThanOrEqual(1);
      }
    }
  });

  it("gives each dot one region's own colour; from afar they are the colour of the skin there", () => {
    const places: [number, number, number][] = [[0, 0.6, 0.1], [0, 0.3, 0.5], [0.3, 0.35, 0.25], [0.3, 0.3, 0.05], [0.1, 0.35, -0.3], [0.1, -0.1, -0.2]];
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(places.flat(), 3));
    const root = new THREE.Group();
    root.add(new THREE.Mesh(geometry));
    applyRegionVertexColors(root);
    const skin = geometry.getAttribute('color');
    const dot = new THREE.Color(), hsl = { h: 0, s: 0, l: 0 }, many = 4000;
    places.forEach((place, i) => {
      const sum = [0, 0, 0], worn = new Set<string>();
      for (let n = 0; n < many; n++) {
        pureRegionColor(new THREE.Vector3(...place), (n + 0.5) / many, dot);
        dot.toArray().forEach((value, channel) => { sum[channel] += value / many; });
        worn.add(dot.getHexString());
        // Never a grey mix: the palette's own strength.
        expect(dot.getHSL(hsl, THREE.SRGBColorSpace).s).toBeGreaterThan(0.75);
      }
      expect(worn.size).toBeLessThanOrEqual(5);
      // The skin is also darker in its hollows, all channels alike.
      const hollow = skin.getX(i) / sum[0];
      expect(hollow).toBeGreaterThan(0.5);
      expect(skin.getY(i) / sum[1] / hollow).toBeCloseTo(1, 1);
      expect(skin.getZ(i) / sum[2] / hollow).toBeCloseTo(1, 1);
    });
  });

  it('overwrites GLB-authored vertex colours instead of keeping them', () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute(
      'position',
      new THREE.Float32BufferAttribute([0, 0, 0, 0.2, 0.1, 0.0, -0.1, 0.3, 0.2], 3),
    );
    geometry.setAttribute(
      'color',
      new THREE.Float32BufferAttribute(new Array(9).fill(0), 3),
    );
    const root = new THREE.Group();
    root.add(new THREE.Mesh(geometry));

    applyRegionVertexColors(root);

    const colors = geometry.getAttribute('color');
    for (let i = 0; i < colors.count; i++) {
      const brightness = colors.getX(i) + colors.getY(i) + colors.getZ(i);
      expect(brightness).toBeGreaterThan(0);
    }
  });
});
