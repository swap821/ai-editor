// organismCameraFrame (Step-1 framing): make the camera frame the BEING instead of
// leaving it lost in a black void on portrait/mobile. The live points camera is a
// static PerspectiveCamera (fov 26) + OrbitControls (target [0,-0.5,0]); it used
// the same framing at every aspect, so a tall phone frame left the organism small
// + low with a giant dead zone.
//
// This pure contract returns an aspect-responsive frame; the points framing
// controller damps the camera FOV + the OrbitControls target height toward it
// (the two levers that don't fight OrbitControls — it owns distance). Narrower fov
// on portrait ENLARGES the being to fill the tall frame; a raised target lifts it
// out of the void. Geometry/framing only — sacred palette untouched.
//
// SAFETY: at a wide desktop aspect the frame is the current look exactly
// (fov 26 / targetY -0.5) — only portrait reframes.

/** 'beside': the being stands between the conversation and open work. */
export type WorkPane = boolean | 'beside';

export interface CameraFrameInput {
  /** viewport width / height. >1 landscape, <1 portrait. */
  aspect: number;
  /** materialized work surfaces in play (orchestration widens fov to fit them). */
  activeSurfaceCount: number;
  /** Phone Focus has a measured control-free pane, not a whole-screen zoom. */
  phoneFocus?: boolean;
  /** A measured active body pane, separate from its operational reader. */
  workPane?: WorkPane;
}

export interface OrganismCameraFrame {
  /** Vertical FOV: portrait zoom except in the measured phone Focus pane. */
  fov: number;
  /** OrbitControls target height — RAISED on portrait so the organism climbs up. */
  targetY: number;
}

/** Wide-desktop anchor = the exact current points framing (no regression). */
const LANDSCAPE: OrganismCameraFrame = { fov: 26, targetY: -0.5 };
/** Tall-portrait anchor: narrower fov (bigger being) + slightly raised target.
 *  Balanced so the crown keeps headroom and more of the CNS stays in-frame than a
 *  harder zoom; the operator fine-tunes per-device via the window.__CAMFRAME dial. */
const PORTRAIT: OrganismCameraFrame = { fov: 22, targetY: -0.4 };

export const LANDSCAPE_ASPECT = 1.5;
export const PORTRAIT_ASPECT = 0.62;
/** Max fov widening when surfaces are seated (so they aren't cropped). */
const ORCHESTRATE_FOV_GAIN = 5;
/** Side/rear roots also need width. Preserve at least this horizontal lens in
 * the measured phone Focus pane; a taller pane must not imply a tighter crop. */
const PHONE_FOCUS_HORIZONTAL_FOV = 30;
/** Between the words and open work the pane is narrow and high, and nobody turns the being
 * there. It may fill three quarters of the width; with the lens above it filled less than half. */
const BESIDE_HORIZONTAL_FOV = 20;
/** Full-size cord/crown envelope including side/rear poses, not the old
 * shrunken orchestration silhouette. Retain head/root breathing headroom. */
const WORK_PANE: OrganismCameraFrame = { fov: 24, targetY: -0.75 };

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const round3 = (v: number) => Math.round(v * 1000) / 1000;

export function deriveOrganismCameraFrame({ aspect, activeSurfaceCount, phoneFocus = false, workPane = false }: CameraFrameInput): OrganismCameraFrame {
  // 1 at landscape, 0 at portrait.
  const wide = clamp((aspect - PORTRAIT_ASPECT) / (LANDSCAPE_ASPECT - PORTRAIT_ASPECT), 0, 1);
  // Fit both axes, not just vertical height. The authored vertical lens alone
  // clips the fused roots at actual side/rear orbit angles in a tall Focus pane.
  const focusAspect = Number.isFinite(aspect) && aspect > 0 ? aspect : LANDSCAPE_ASPECT;
  const across = workPane === 'beside' ? BESIDE_HORIZONTAL_FOV : PHONE_FOCUS_HORIZONTAL_FOV;
  const horizontalFloor = 2 * Math.atan(Math.tan(across * Math.PI / 360) / focusAspect) * 180 / Math.PI;
  const fovBase = workPane ? Math.max(WORK_PANE.fov, horizontalFloor)
    : phoneFocus ? Math.max(LANDSCAPE.fov, horizontalFloor) : lerp(PORTRAIT.fov, LANDSCAPE.fov, wide);
  // Center the full fused cord as well as the cortex. The old poster target
  // sits above its middle and clips the roots once the phone stops shrinking.
  const targetY = workPane ? WORK_PANE.targetY : phoneFocus ? LANDSCAPE.targetY : lerp(PORTRAIT.targetY, LANDSCAPE.targetY, wide);
  // Orchestration: widen fov a touch so seated surfaces around the being aren't
  // cropped (capped at ~3 surfaces of effect).
  // The measured camera window frames anatomy only: its selected work
  // reader has a separate DOM allocation. A tab-count lens bonus here reserves
  // that space twice and makes the being shrink again with each retained tab.
  const orchestrateFov = workPane ? 0 : (Math.min(activeSurfaceCount, 3) / 3) * ORCHESTRATE_FOV_GAIN;
  return {
    fov: round3(fovBase + orchestrateFov),
    targetY: round3(targetY),
  };
}
