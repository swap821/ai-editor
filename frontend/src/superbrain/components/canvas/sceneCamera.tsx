/**
 * The camera: idle drift with burst and push response, and organism framing.
 *
 * Moved verbatim out of SuperbrainScene.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. SuperbrainScene.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import * as THREE from 'three';
import { useFrame, useThree } from '@react-three/fiber';
import { brainDriftX } from './BrainModel';
import { type MutableRefObject, useEffect, useMemo, useRef, useState } from 'react';
import { useReducedMotion } from '@/lib/reducedMotion';
import { useTabStore } from '@/lib/tabStore';
import { getPresenceDestination } from '@/lib/presenceProjection';
import { deriveOrganismCameraFrame, type WorkPane } from '@/lib/organismCameraFrame';
import type { BurstRef, CameraPushRef, IdleControllerRef } from './SuperbrainScene';

/** ±2° pitch sine while idle. */
const IDLE_PITCH_AMPLITUDE = THREE.MathUtils.degToRad(2);

/** Pitch sway angular frequency (rad/s) — one full sway ≈ 25 s. */
const IDLE_PITCH_FREQ = 0.25;

export function CameraDrift({
  activity,
  burst,
  push,
  idleRef,
}: {
  activity: number;
  burst: BurstRef;
  push: CameraPushRef;
  idleRef: IdleControllerRef;
}) {
  useFrame((state, delta) => {
    const time = state.clock.elapsedTime;
    const cycle = (time % 20) / 20;
    const focus = THREE.MathUtils.smoothstep(cycle, 0.38, 0.64) * (1 - THREE.MathUtils.smoothstep(cycle, 0.7, 0.9));

    // Slow orbital component (60s full orbit) — feel of circling the
    // intelligence. Idle attract-mode adds extra yaw (~0.02 rad/s, eased in
    // by the idle blend) INTO this same orbit angle — multiplied into the
    // existing math, never replacing it.
    const orbitAngle = time * 0.015 + idleRef.current.yaw;
    const orbitRadius = 0.35;

    // Cognition bursts ripple into a tiny high-frequency camera shake.
    // Applied AFTER damping — the 1.8λ low-pass would otherwise swallow it.
    const shake = burst.current.intensity;
    const shakeX = Math.sin(time * 43.7) * shake * 0.018;
    const shakeY = Math.cos(time * 38.3) * shake * 0.014;

    const targetX = state.pointer.x * 0.25
      + Math.sin(time * 0.12) * 0.12
      + focus * 0.22
      + Math.sin(orbitAngle) * orbitRadius;
    const targetY = -0.6
      + state.pointer.y * 0.15
      + Math.cos(time * 0.1) * 0.06
      + Math.cos(orbitAngle) * orbitRadius * 0.3;
    // Perpetual dolly wave (~0.04 Hz): the camera breathes along the travel
    // axis, so the voyage never reads as a tripod lockoff. The directive push
    // impulse (decayed by the scene root over ~2s) dollies in by up to 0.45 —
    // issuing a command feels like the engine surging.
    const dollyWave = Math.sin(time * Math.PI * 2 * 0.04) * 0.12;
    const targetZ = 9.6 - focus * 0.55 - activity * 0.14 // tall-being hero framing: pulled back to fit the full vertical CNS (brain crown → cauda-equina spray)
      + dollyWave
      - push.current.value * 0.45;

    state.camera.position.x = THREE.MathUtils.damp(state.camera.position.x, targetX, 1.8, delta) + shakeX;
    state.camera.position.y = THREE.MathUtils.damp(state.camera.position.y, targetY, 1.8, delta) + shakeY;
    state.camera.position.z = THREE.MathUtils.damp(state.camera.position.z, targetZ, 1.8, delta);
    // The lookAt leads the brain's lateral drift slightly — pursuit framing,
    // the camera chasing a mind in motion rather than panning a tripod.
    state.camera.lookAt(brainDriftX(time) * 0.35, -1.6, -1.2);

    // Idle attract-mode pitch: a ±2° sine composed AFTER the lookAt as a
    // pure local-X rotation, scaled by the idle blend — zero effect until
    // 30 s of no input, eased back out within ~0.6 s of any input.
    const idlePitch = Math.sin(time * IDLE_PITCH_FREQ) * IDLE_PITCH_AMPLITUDE * idleRef.current.blend;
    if (idlePitch !== 0) state.camera.rotateX(idlePitch);
  });

  return null;
}

/** Seen from its front the being fits between the words and the work; from behind its roots
 *  would reach into both. So it turns its front to you when work opens there, once, the short
 *  way round, and then holds still while you read. Whoever turns it by hand keeps it so. */
const TURN_S = { least: 0.7, halfTurn: 1.6 };
const HAND_RAD = 0.03; // more than this between two pictures was not us

function frontForWork() {
  let beside = false;
  let turn: { from: number; angle: number; passed: number; lasts: number } | null = null;
  return (camera: THREE.Camera, target: THREE.Vector3, pane: WorkPane | undefined, atOnce: boolean, delta: number) => {
    const x = camera.position.x - target.x, z = camera.position.z - target.z;
    const angle = Math.atan2(x, z);
    if (beside !== (pane === 'beside')) {
      beside = !beside;
      turn = beside ? { from: angle, angle, passed: 0, lasts: TURN_S.least + (TURN_S.halfTurn - TURN_S.least) * Math.abs(angle) / Math.PI } : null;
    }
    if (!turn) return;
    const moved = angle - turn.angle;
    if (Math.abs(Math.atan2(Math.sin(moved), Math.cos(moved))) > HAND_RAD) { turn = null; return; }
    turn.passed += delta;
    turn.angle = turn.from * (1 - THREE.MathUtils.smootherstep(atOnce ? 1 : turn.passed / turn.lasts, 0, 1));
    const away = Math.hypot(x, z);
    camera.position.x = target.x + Math.sin(turn.angle) * away;
    camera.position.z = target.z + Math.cos(turn.angle) * away;
    camera.lookAt(target);
    if (atOnce || turn.passed >= turn.lasts) turn = null;
  };
}

/** Points-mode camera framing (Step-1): damp the camera FOV + the OrbitControls
 *  target height toward the aspect-responsive frame so the organism FILLS portrait
 *  / mobile instead of floating small in a black void. Drives only fov + target.y
 *  (OrbitControls owns distance) so it never fights the controls. Desktop aspect →
 *  the current look unchanged (fov 26 / target -0.5). Dev dial:
 *  window.__CAMFRAME = { fov, targetY }; proof: window.__getOrganismCameraFrame(). */
export function OrganismFraming({
  controlsRef,
  phoneFocusRef,
  workPaneRef,
  motionHeld = false,
}: {
  controlsRef: MutableRefObject<{ target: THREE.Vector3; enabled?: boolean } | null>;
  phoneFocusRef?: MutableRefObject<boolean>;
  workPaneRef?: MutableRefObject<WorkPane>;
  motionHeld?: boolean;
}) {
  const camera = useThree((s) => s.camera);
  const size = useThree((s) => s.size);
  const reducedMotion = useReducedMotion();
  const suppressMotion = reducedMotion || motionHeld;
  const { tabs } = useTabStore();
  const workspaceCount = useMemo(
    () => tabs.filter((t) => t.kind !== 'input' && t.lifecycle !== 'retracting').length,
    [tabs],
  );
  const liveRef = useRef({ fov: 26, targetY: -0.5, aspect: 1.6 });
  const [turnToFront] = useState(frontForWork);

  useEffect(() => {
    if (typeof window === 'undefined' || process.env.NODE_ENV === 'production') return undefined;
    const host = window as typeof window & { __getOrganismCameraFrame?: () => typeof liveRef.current };
    host.__getOrganismCameraFrame = () => liveRef.current;
    return () => {
      delete host.__getOrganismCameraFrame;
    };
  }, []);

  useFrame((_s, delta) => {
    const view = (camera as THREE.PerspectiveCamera).view;
    // Preserve the pre-retarget lens path: layout chooses the fit immediately,
    // while PresenceViewport alone animates its screen-space projection.
    const destination = camera instanceof THREE.PerspectiveCamera ? getPresenceDestination(camera) : undefined;
    const aspect = destination ? destination.width / destination.height : view?.enabled ? view.fullWidth / view.fullHeight
      : size.height > 0 ? size.width / size.height : 1.6;
    const frame = deriveOrganismCameraFrame({ aspect, activeSurfaceCount: workspaceCount,
      phoneFocus: phoneFocusRef?.current, workPane: workPaneRef?.current });
    // Dev live-tuning dial for the operator's real device (overrides the derived frame).
    const dial =
      typeof window !== 'undefined'
        ? (window as unknown as { __CAMFRAME?: { fov?: number; targetY?: number } }).__CAMFRAME
        : undefined;
    const targetFov = typeof dial?.fov === 'number' ? dial.fov : frame.fov;
    const targetY = typeof dial?.targetY === 'number' ? dial.targetY : frame.targetY;
    const cam = camera as THREE.PerspectiveCamera;
    // Fitting is necessary; decorative lens/aim travel is not. In reduced or
    // physically held states, finish the fit on this paint even when delta=0.
    const nextFov = suppressMotion ? targetFov : THREE.MathUtils.damp(cam.fov, targetFov, 3, delta);
    if (Math.abs(nextFov - cam.fov) > (suppressMotion ? 0 : 0.001)) {
      cam.fov = nextFov;
      cam.updateProjectionMatrix();
    }
    const controls = controlsRef.current;
    if (controls) {
      controls.target.y = suppressMotion ? targetY : THREE.MathUtils.damp(controls.target.y, targetY, 3, delta);
      // Disabled OrbitControls block gestures AND Drei's update callback.
      // Keep this owner's damped framing target and camera aim in agreement
      // without advancing retained orbit/damping momentum during input.
      if (suppressMotion || controls.enabled === false) cam.lookAt(controls.target);
      turnToFront(cam, controls.target, workPaneRef?.current, suppressMotion, delta);
    }
    liveRef.current = {
      fov: Math.round(cam.fov * 1000) / 1000,
      targetY: Math.round((controls?.target.y ?? targetY) * 1000) / 1000,
      aspect: Math.round(aspect * 1000) / 1000,
    };
  });
  return null;
}
