/**
 * SuperbrainReactiveEffects's plain helpers: geometry, timing and the constants the scene reads.
 *
 * Moved verbatim out of SuperbrainReactiveEffects.jsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound and GAGOS can work on its
 * own face. Product only, like SuperbrainReactiveEffects.jsx: not mirrored to the lab.
 */
import * as THREE from 'three';
import { fuseSpinePoint, getSpineFusion, getBrainDockScale } from '../superbrain/lib/spineFusionBus';
import { SEGMENT_ANCHORS } from '../superbrain/lib/spineAnatomy';

const CLOUD_COLORS = {
  bedrock: new THREE.Color('#f5c542'),
  gemini: new THREE.Color('#4aa8ff'),
  default: new THREE.Color('#ffffff'),
};

export function providerColor(provider) {
  return CLOUD_COLORS[provider] ?? CLOUD_COLORS.default;
}





const CLOUD_THICKNESS = {
  bedrock: 4,
  gemini: 3,
  default: 2,
};

export function providerThickness(provider) {
  return CLOUD_THICKNESS[provider] ?? CLOUD_THICKNESS.default;
}

export function jaggedArc(start, end, segments = 9) {
  const points = [start.clone()];
  for (let i = 1; i < segments; i++) {
    const t = i / segments;
    const p = new THREE.Vector3().lerpVectors(start, end, t);
    // jitter perpendicular to the arc
    p.x += (Math.random() - 0.5) * 0.12 * (1 - Math.abs(t - 0.5) * 2);
    p.z += (Math.random() - 0.5) * 0.12 * (1 - Math.abs(t - 0.5) * 2);
    points.push(p);
  }
  points.push(end.clone());
  return points;
}

export function seatForIndex(index) {
  return index % SEGMENT_ANCHORS.length;
}

const BEAD_HALF_ANCHORS = 2;
export const MAX_LIGHTNINGS = 4;
export const MAX_MOTES = 8;
export const MAX_TERMINAL_WORKER_EXPIRIES = 256;
export const SPINE_FLASH_DURATION_S = 1.6;

export const CONDUCTOR_COLORS = {
  active: '#8dffd1',
  waiting: '#6f9dff',
  held: '#ffb06e',
  reabsorbing: '#a9fff3',
};

export const CORTEX_POSTURE_COLORS = {
  rest: '#7bf5fb',
  arrive: '#b06eff',
  attention: '#7bf5fb',
  conduct: '#54f0a0',
  verify: '#54f0a0',
  unverified: '#9e78f5',
  recover: '#ffb454',
  stopped: '#ff5f6d',
};

export const MEMORY_LAYER_COLORS = {
  recalled: '#6f9dff',
  promoted: '#a9fff3',
  reflex: '#54f0a0',
};

export const VERIFICATION_FIELD_COLORS = {
  pending: '#ffb454',
  pass: '#2fffa1',
  fail: '#ff5f6d',
  unverified: '#9e78f5',
};

export function anchorWorldPosition(i) {
  const clamped = Math.min(SEGMENT_ANCHORS.length - 1, Math.max(0, i));
  const raw = SEGMENT_ANCHORS[clamped];
  const fused = new THREE.Vector3(...fuseSpinePoint([raw.x, raw.y, raw.z]));
  return fused.multiplyScalar(getBrainDockScale());
}

export function sampleWorldPosition(t) {
  const i0 = Math.floor(t);
  const frac = t - i0;
  const a = anchorWorldPosition(i0);
  const b = anchorWorldPosition(i0 + 1);
  return a.clone().lerp(b, frac);
}

// Keep the initial Drei <Line> geometry at the same bounded size as the
// ref-mutated frame-loop scratch pool. A shorter initial point list causes
// BufferGeometry.setFromPoints to warn and reallocate when the flash reaches
// the middle of the spine, even though the visual effect is capped.
export const FLASH_POINT_COUNT = BEAD_HALF_ANCHORS * 4 + 1;

export function beadPointsForProgress(progress) {
  const n = SEGMENT_ANCHORS.length;
  const center = progress * (n - 1);
  const start = Math.max(0, center - BEAD_HALF_ANCHORS);
  const end = Math.min(n - 1, center + BEAD_HALF_ANCHORS);
  const points = [];
  for (let s = 0; s < FLASH_POINT_COUNT; s += 1) {
    const t = start + (end - start) * (s / (FLASH_POINT_COUNT - 1));
    points.push(sampleWorldPosition(t));
  }
  return points;
}

// The travelling spine bead is the one product-owned effect that can touch
// the frame loop continuously. Keep its hot path on a fixed scratch pool so a
// long cloud-route flash does not create short-lived Vector3/array garbage on
// every frame. The existing allocating helpers remain for initial JSX props
// and event-time construction, where they are not frame-bound.
function anchorWorldPositionInto(index, target, dockScale) {
  const clamped = Math.min(SEGMENT_ANCHORS.length - 1, Math.max(0, index));
  const raw = SEGMENT_ANCHORS[clamped];
  const fusion = getSpineFusion();
  if (fusion.ready) {
    target.set(
      raw.x * fusion.spineScale + fusion.weld[0],
      raw.y * fusion.spineScale + fusion.weld[1],
      raw.z * fusion.spineScale + fusion.weld[2],
    );
  } else {
    target.set(raw.x, raw.y, raw.z);
  }
  return target.multiplyScalar(dockScale);
}

export function sampleWorldPositionInto(t, target, start, end, dockScale) {
  const i0 = Math.floor(t);
  const frac = t - i0;
  anchorWorldPositionInto(i0, start, dockScale);
  anchorWorldPositionInto(i0 + 1, end, dockScale);
  return target.lerpVectors(start, end, frac);
}

export function beadPointsForProgressInto(progress, points, start, end, dockScale) {
  const n = SEGMENT_ANCHORS.length;
  const center = progress * (n - 1);
  const from = Math.max(0, center - BEAD_HALF_ANCHORS);
  const to = Math.min(n - 1, center + BEAD_HALF_ANCHORS);
  for (let s = 0; s < points.length; s += 1) {
    const t = from + (to - from) * (s / (points.length - 1));
    sampleWorldPositionInto(t, points[s], start, end, dockScale);
  }
  return points;
}

export function getStableRandom(seed) {
  let t = (seed + 0x6d2b79f5) >>> 0;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
