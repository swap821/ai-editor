/**
 * The cognition uniforms every brain material shares, and their factory.
 *
 * Moved verbatim out of SuperbrainScene.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. SuperbrainScene.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import * as THREE from 'three';

/* -------------------------------------------------------------------------- */
/*  Shared sentience uniforms                                                  */
/*                                                                             */
/*  ONE module-scope object whose {value} leaves are referenced by the cortex  */
/*  shader, the two NeuralAura shells and the CorticalSignals fireflies. The   */
/*  scene root writes each leaf once per frame, so breath / waves / burst are  */
/*  phase-locked across every layer — the organism moves as one body.          */
/* -------------------------------------------------------------------------- */

export interface CognitionUniforms {
  uTime: { value: number };
  /** Layered asymmetric breath, 0..1 (0.1 Hz systole + slower swells). */
  uBreath: { value: number };
  uRimGain: { value: number };
  uSssScale: { value: number };
  uCoreGain: { value: number };
  uBurst: { value: number };
  /** View-space direction toward the virtual backlight BEHIND the brain. */
  uBackLightDir: { value: THREE.Vector3 };
  uModeTint: { value: THREE.Color };
  uWaveOrigins: { value: THREE.Vector3[] };
  uWaveTimes: { value: number[] };
  /** 0..1 — the approval hold. The supervised mind is waiting for its
   *  operator: breath freezes, the organism turns amber, wires dim. */
  uHold: { value: number };
  /** Coalescence/awakening: 1 = arriving (field streaming in), 0 = settled. */
  uArrival: { value: number };
  /** Single-shot ignition pulse during coalescence, 0..1. */
  uIgnite: { value: number };
  /** First-speak attentive notice, 0..1 (drives cortex brighten + nerve light). */
  uAwaken: { value: number };
  /** Spectral-v1 posture HUE (damped) — the whole body's current state color. */
  uPosture: { value: THREE.Color };
  /** Posture blend strength 0..0.8 over the regional palette (0 = byte-identical canon). */
  uPostureTint: { value: number };
  /** Damped signal-flow rate (rest 0.16 → stream 1.0) — drives spine/nerve speed. */
  uFlow: { value: number };
  /** Posture blend MODE 0..1: 0 = multiply (preserve palette), 1 = commit to the hue (poster). */
  uPostureCommit: { value: number };
}

export const createCognitionUniforms = (): CognitionUniforms => ({
  uTime: { value: 0 },
  uBreath: { value: 0.5 },
  uRimGain: { value: 1.4 },
  uSssScale: { value: 0.9 },
  uCoreGain: { value: 0.18 },
  uBurst: { value: 0 },
  uBackLightDir: { value: new THREE.Vector3(0, 0.1, -1).normalize() },
  uModeTint: { value: new THREE.Color('#10164a') },
  uWaveOrigins: {
    value: [new THREE.Vector3(0, 10, 0), new THREE.Vector3(0, 10, 0), new THREE.Vector3(0, 10, 0)],
  },
  // Dormant slots sit far in the past; the GLSL clamps ages so this is safe.
  uWaveTimes: { value: [-10, -10, -10] },
  uHold: { value: 0 },
  // Default to the SETTLED state: any path that never animates (reduced-motion,
  // tests, SSR) reads as canon REST — the opening is purely additive.
  uArrival: { value: 0 },
  uIgnite: { value: 0 },
  uAwaken: { value: 0 },
  // Posture (spectral-v1): rest violet, tint 0 (canon), rest flow. Damped each frame.
  uPosture: { value: new THREE.Color(150 / 255, 120 / 255, 255 / 255) },
  uPostureTint: { value: 0 },
  uFlow: { value: 0.16 },
  uPostureCommit: { value: 0 },
});
