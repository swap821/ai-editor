/**
 * MaterializedTab's constants, its shared scratch vectors, the surface dimensions and clamp01.
 *
 * Moved verbatim out of MaterializedTab.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. MaterializedTab.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import { readBeingMode } from '@/lib/beingMode';
import * as THREE from 'three';
import type { MaterializedTabKind } from '@/lib/tabStore';
import { SURFACE_SHAPE_DIMENSIONS } from '@/lib/surfaceShapeGrammar';

// In the point-field being the spine is welded into the brain cloud at
// spineScale (1/BRAIN_SCALE ≈ 0.33); surface ANCHORS are fused (correct
// position), but the slab geometry is authored for the old mesh-spine scale, so
// counter-scale the slab body/content to match the fused being. Mesh = 1.
export const POINTS = readBeingMode() === 'points';

export const POINTS_SLAB_SCALE = POINTS ? 0.66 : 1;

// MULTI-FILE CASCADE (#wow): per-seat bloom delay so several panels materialize 1→2→3
// (focus leads) instead of popping together. Capped at 6 seats → cascade ≤ ~660ms.
export const CASCADE_STAGGER_MS = 110;

export const RETRACT_DURATION_MS = 380;

export const BASE_TUBE_RADIUS = 0.012;

export const UMBILICAL_SEGMENTS = 32;

export const UMBILICAL_RADIAL_SEGMENTS = 10;

// ORCHESTRATION HUD (2+ tabs): tabs are anchored relative to the CAMERA so they hold
// fixed SCREEN positions (center focus / corners) regardless of the being's rotation
// or the slow orbit. pose.targetLocal x/y are reinterpreted as screen right/up offsets.
export const HUD_DIST = 6.0;

 // distance in front of the camera
export const HUD_SPREAD_X = 1.15;

export const HUD_SPREAD_Y = 1.0;

export const HUD_BOW = -0.16;

 // a gentle downward SAG so the nerve HANGS like a root/cable (catenary) from its vertebra to the waiting tab, rather than arcing UP toward the brain like a wire (#6 root curvature)
export const HUD_REBUILD_EPS = 0.015;

 // rebuild the nerve geometry only when the tab moved this much (slow orbit -> rare)
export const _camFwd = new THREE.Vector3();

export const _camRight = new THREE.Vector3();

export const _camUp = new THREE.Vector3();

export const _hudPos = new THREE.Vector3();

export const _hudCenterWorld = new THREE.Vector3();

export const _hudOrigin = new THREE.Vector3();

export const _hudMid = new THREE.Vector3();

export const _hudPanelRim = new THREE.Vector3();

export const _hudUpPoint = new THREE.Vector3();

export const _hudPanelUp = new THREE.Vector3();

export const _hudEndpoint = new THREE.Vector3();

export const _hudParentScale = new THREE.Vector3();

export const _cortexBounds = new THREE.Box3();

export const _bodyShapeWorld = new THREE.Matrix4();

export const _cortexScreen = new THREE.Box2();

export const _cortexCorner = new THREE.Vector3();

export const _cortexPixel = new THREE.Vector2();

export const _hudClearStrip = new THREE.Vector4();

export const BEAD_COUNT = 4;

export const CONDUCTOR_BEAD_COUNT = 4;

export const CONDUCTOR_PUNCTA_PER_ROOT = 6;

export const CONDUCTOR_SEGMENTS = 22;

export const CONDUCTOR_RADIAL_SEGMENTS = 7;

export const CONTENT_PREVIEW_LINES = 16;

export const CONTENT_PREVIEW_CHARS = 44;

export const APPROVAL_PREVIEW_LINES = 12;

export const APPROVAL_PREVIEW_CHARS = 56;

export const TAU = Math.PI * 2;

// Three's raycaster otherwise still descends through invisible groups. A
// delegated or fully dissolved surface must not leave a ghost hit target.
export const passSurfaceRaycast = () => undefined;

export const skipDelegatedSurfaceRaycast = () => false;

export const SURFACE_DIMENSIONS: Record<
  MaterializedTabKind,
  {
    width: number;
    height: number;
    radius: number;
    thickness: number;
    htmlWidth: number;
    htmlHeight: number;
    tilt: [number, number, number];
  }
> = {
  content: {
    ...SURFACE_SHAPE_DIMENSIONS.content,
    htmlWidth: 0,
    htmlHeight: 0,
    tilt: [0.02, 0.34, 0.02],
  },
  input: {
    ...SURFACE_SHAPE_DIMENSIONS.input,
    htmlWidth: 760,
    htmlHeight: 176,
    tilt: [0.05, 0, 0],
  },
  approval: {
    ...SURFACE_SHAPE_DIMENSIONS.approval,
    htmlWidth: 0,
    htmlHeight: 0,
    tilt: [0.03, 0.26, 0.02],
  },
};

export type SurfaceDimensions = (typeof SURFACE_DIMENSIONS)[MaterializedTabKind];

export function clamp01(value: number): number {
  return THREE.MathUtils.clamp(value, 0, 1);
}
