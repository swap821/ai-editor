/* eslint-disable -- Moved verbatim from SuperbrainScene.tsx, whose whole file has never been
   linted (its first line disables it), so this keeps that as it was. Its eight findings
   (unused names, hook dependencies, mixed exports) are separate work. */
/**
 * The brain itself: its model, casing shaders and the voyage drift it shares with the camera.
 *
 * Moved verbatim out of SuperbrainScene.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. SuperbrainScene.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import { readBeingMode } from '@/lib/beingMode';
import type { CognitiveMode } from '@/lib/cognitiveMode';
import type { WorkPane } from '@/lib/organismCameraFrame';
import type { CognitionUniforms } from './cognitionUniforms';
import { type QualityTier, useQualityTier } from '@/components/QualityTierProvider';
import { bodyHoldForProjection, type PhysicalBodyProjection } from '@/lib/bodyPosture';
import { Suspense, type MutableRefObject, useEffect, useMemo, useRef } from 'react';
import { deriveBrainAttentionPosture, type WorkPlaneAttentionTarget } from '@/lib/brainAttentionPosture';
import * as THREE from 'three';
import { useBodyWorldFrame } from '@/lib/useBodyWorldFrame';
import { useTabStore } from '@/lib/tabStore';
import { useFrame, useThree } from '@react-three/fiber';
import { deriveLivingOrchestration } from '@/lib/livingOrchestrator';
import { deriveBrainPresenceLayout } from '@/lib/livingWorkspaceLayout';
import { useBrainScene } from '@/lib/brainScene';
import { useReducedMotion } from '@/lib/reducedMotion';
import { applyRegionVertexColors } from './brainRegionColors';
import { makeBrainMaterial } from '@/lib/brainMaterial';
import { deriveCursorAttention } from '@/lib/cursorAttention';
import { deriveVoyageDrift } from '@/lib/voyageDrift';
import { setBrainDockScale } from '@/lib/spineFusionBus';
import OrganSurface from './OrganSurface';
import BrainPointField from './BrainPointField';
import { BrainOccluder } from './BrainOccluder';
import NeuralAura from './NeuralAura';
import { SubsystemErrorBoundary } from './SubsystemErrorBoundary';
import CorticalSignals from '../../core/AttentionField';
import NodeLattice from './NodeLattice';
import MemoryHalo from './MemoryHalo';
import MaterializationLayer from './MaterializationLayer';
import { AutoOrbitMark, ErrorScarMark, SupervisedMark, WonderMark } from './sceneMarks';
import RegionPins from './RegionPins';
import type { BrainSurface, BurstRef } from './SuperbrainScene';

export const publishCognition = (e: any) => {};

/** Anatomical region pins (RESEARCH/MEMORY/TOOLS/SIGNALS callouts bound to
 *  the same live channels as the intake rows). RegionPins renders drei <Html>
 *  (2D DOM floating chips) — under the operator's PURE-3D home law that is not
 *  allowed in the experience, so the pins are off here. Flip to true only if
 *  RegionPins is ever reworked into pure 3D (sprites/meshes, no <Html>). */
const SHOW_REGION_PINS = false;

/** THE ORGANISM NOTICES YOU: a damped 1-2 degree attentive lean toward the
 *  operator's pointer — presence, not control (the voyage motion always
 *  dominates). Additive micro-motion, operator's call: flip to false to
 *  remove without a trace. */
const CURSOR_ATTENTION = true;

/** Substrate: 'mesh' (default, the working being) or 'points' (?being=points). */
export const BEING_MODE = readBeingMode();

export const BRAIN_SCALE = 3.02;

/* -------------------------------------------------------------------------- */
/*  Travel convention: the brain voyages toward -Z (into deep knowledge        */
/*  space), so the knowledge field flows past it toward +Z. The brain's slow   */
/*  lateral drift is shared between BrainModel (position + bank) and           */
/*  CameraDrift (lookAt pursuit) so the framing follows the voyage.            */
/* -------------------------------------------------------------------------- */

export function brainDriftX(time: number): number {
  return Math.sin(time * 0.16) * 0.24 + Math.cos(time * 0.09) * 0.1;
}

/** d/dt of brainDriftX — the ship banks into the turn (negative direction). */
function brainDriftVelocityX(time: number): number {
  return Math.cos(time * 0.16) * 0.0384 - Math.sin(time * 0.09) * 0.009;
}

/** Scales the drift velocity (|max| ~0.0474) to a ~0.03 rad bank amplitude. */
const BANK_GAIN = 0.633;

/** Constant forward lean — nose pitched into the voyage. */
const FORWARD_LEAN = 0.05;

/* -------------------------------------------------------------------------- */
/*  Cortex shader — color is LIGHT, not paint                                  */
/*                                                                             */
/*  The baked region vertex colors survive as an emission mask over a          */
/*  near-black base. Layers (luminance ladder): dark base 0.08 -> core glow    */
/*  ~0.18 (sub-bloom) -> SSS ~0.3 (sub-bloom) -> fresnel rim 1.2-1.6 (thin     */
/*  silhouette bloom only) -> filaments ~2.2 / wavefronts (hairline + front,   */
/*  the only hot pixels).                                                      */
/* -------------------------------------------------------------------------- */

const FLOW_NOISE_GLSL = /* glsl */ `
  float sbHash(vec3 p) {
    p = fract(p * 0.3183099 + vec3(0.71, 0.113, 0.419));
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
  }
  float sbNoise(vec3 p) {
    vec3 i = floor(p);
    vec3 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float n000 = sbHash(i);
    float n100 = sbHash(i + vec3(1.0, 0.0, 0.0));
    float n010 = sbHash(i + vec3(0.0, 1.0, 0.0));
    float n110 = sbHash(i + vec3(1.0, 1.0, 0.0));
    float n001 = sbHash(i + vec3(0.0, 0.0, 1.0));
    float n101 = sbHash(i + vec3(1.0, 0.0, 1.0));
    float n011 = sbHash(i + vec3(0.0, 1.0, 1.0));
    float n111 = sbHash(i + vec3(1.0, 1.0, 1.0));
    return mix(
      mix(mix(n000, n100, f.x), mix(n010, n110, f.x), f.y),
      mix(mix(n001, n101, f.x), mix(n011, n111, f.x), f.y),
      f.z
    );
  }
  float sbFbm(vec3 p) {
    return sbNoise(p) * 0.667 + sbNoise(p * 2.13 + vec3(31.7, 11.3, 71.9)) * 0.333;
  }
  float brainFold(vec3 p) {
    vec3 warp = vec3(sbNoise(p * 0.8), sbNoise(p * 0.8 + 13.0), sbNoise(p * 0.8 + 27.0)) * 1.5;
    float n = sbNoise(p * 1.5 + warp); 
    return 1.0 - abs(n * 2.0 - 1.0); 
  }
  vec3 voronoi(vec3 p) {
    vec3 i = floor(p); vec3 f = fract(p);
    vec2 res = vec2(8.0, 8.0);
    for(int x=-1; x<=1; x++) for(int y=-1; y<=1; y++) for(int z=-1; z<=1; z++) {
        vec3 b = vec3(float(x), float(y), float(z));
        vec3 r = b + vec3(sbHash(i + b)) - f;
        float d = length(r);
        if(d < res.x) { res.y = res.x; res.x = d; }
        else if(d < res.y) { res.y = d; }
    }
    return vec3(res, 0.0);
  }
`;

const CASING_VERTEX_SHADER = /* glsl */ `
  varying vec3 vNormalV;
  varying vec3 vViewDirV;

  void main() {
    vNormalV = normalize(normalMatrix * normal);
    vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
    vViewDirV = -mvPosition.xyz;
    gl_Position = projectionMatrix * mvPosition;
  }
`;

const CASING_FRAGMENT_SHADER = /* glsl */ `
  uniform float uTime;
  uniform float uHold;
  varying vec3 vNormalV;
  varying vec3 vViewDirV;

  void main() {
    vec3 N = normalize(vNormalV);
    vec3 V = normalize(vViewDirV);
    
    // Sharp fresnel edge
    float fres = pow(1.0 - clamp(dot(N, V), 0.0, 1.0), 3.0);
    
    // Vibrant neon rim glow
    vec3 glowColor = mix(vec3(0.0, 0.8, 1.0), vec3(1.0, 0.62, 0.22), uHold); // cyan -> hold amber
    
    // Iridescence (magenta/purple shift on the edges)
    vec3 irid = 0.5 + 0.5 * cos(6.28318 * (fres * 1.5 + uTime * 0.1 + vec3(0.0, 0.33, 0.67)));
    
    vec3 emission = mix(glowColor, irid, 0.5) * fres * 3.0; // Intense glow
    // Interleaved-gradient-noise dither breaks 8-bit banding on the faint cyan
    // fresnel ramp; amplitude +/-1/255, sub-perceptual.
    float ign = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
    emission += (ign - 0.5) / 255.0;

    float alpha = fres * 0.4;
    
    gl_FragColor = vec4(emission, alpha);
  }
`;

export function BrainModel({
  activity,
  mode,
  burst,
  uniforms,
  tier = 'high',
  surface = 'web',
  arrival,
  physical,
  workPaneRef,
  attentionTargetRef,
  inputAttentionActive = false,
}: {
  activity: number;
  mode: CognitiveMode;
  burst: BurstRef;
  uniforms: CognitionUniforms;
  tier?: QualityTier;
  surface?: BrainSurface;
  physical?: PhysicalBodyProjection;
  /** Private measured body/reader separation; never operational/authority state. */
  workPaneRef?: MutableRefObject<WorkPane>;
  attentionTargetRef?: MutableRefObject<WorkPlaneAttentionTarget | null>;
  inputAttentionActive?: boolean;
  /** Shared coalescence scalar (1 = arriving, 0 = settled) for the aura shells. */
  arrival: MutableRefObject<number>;
}) {
  const groupRef = useRef<THREE.Group>(null);
  useBodyWorldFrame(groupRef);
  const quality = useQualityTier();
  // Only the fused surface/spine point density adapts. Regional anatomy,
  // signals, materials and authored semantics still use the structural tier.
  const densityTier = quality.preference === 'auto' ? quality.autoProfile.densityTier : tier;
  const brainVisualRef = useRef<THREE.Group>(null);
  const dockYRef = useRef(0); // SOUL P1: eased rise so the brain crowns the top while orchestrating
  /** Damped pointer-attention lean (CURSOR_ATTENTION). */
  const attendRef = useRef({ x: 0, y: 0 });
  /** Live cursor-attention snapshot for the __getCursorAttention proof hook. */
  const cursorAttnRef = useRef({ leanYaw: 0, leanPitch: 0, brighten: 0, awaken: 0 });
  /** Live voyage-drift snapshot for the __getVoyageDrift proof hook. */
  const voyageRef = useRef({ offsetX: 0, offsetY: 0, roll: 0, gain: 1 });
  // Presentation-active time: a decision/pause cannot accumulate voyage travel
  // that jumps into the body when released. No task or authority clock here.
  const voyageTimeRef = useRef(0);
  const postureRef = useRef({ yaw: 0, pitch: 0, roll: 0, offsetX: 0, offsetY: 0, scaleBoost: 0 });
  const { tabs, focusId, attention, panels } = useTabStore();
  const { width: viewportWidth, height: viewportHeight } = useThree((state) => state.size);
  const orchestration = useMemo(
    () => deriveLivingOrchestration({ tabs, focusId, attention }),
    [tabs, focusId, attention],
  );
  const workspaceCount = orchestration.workspaceCount;
  const approvalHeld = tabs.some((t) => t.kind === 'approval' && t.lifecycle !== 'retracting');
  const bodyHeld = bodyHoldForProjection(physical, approvalHeld);
  const bodyStopped = physical?.phase === 'stopped' || physical?.cortex.posture === 'stopped';
  const postureTabs = useMemo(() => bodyStopped ? [] : bodyHeld
    ? tabs.filter(tab => tab.kind === 'approval' && tab.lifecycle !== 'retracting' && Number.isInteger(tab.seatIndex))
    : tabs, [bodyHeld, bodyStopped, tabs]);
  const intakeAttentionActive = inputAttentionActive && !bodyHeld && !bodyStopped;
  const focusedPanel = panels?.some(panel => panel.open && panel.id === focusId);
  const pointerAttentionActive = !inputAttentionActive && !bodyHeld && !bodyStopped && !focusedPanel && !orchestration.focusId;
  const brainPresence = useMemo(
    () =>
      deriveBrainPresenceLayout({
        workspaceCount,
        viewportWidth,
        viewportHeight,
        points: BEING_MODE === 'points',
        approvalHeld,
      }),
    [workspaceCount, viewportWidth, viewportHeight, approvalHeld],
  );
  // Plain manual loader (brainScene.ts), NOT drei's useGLTF — the latter hangs the
  // Suspense FOREVER under the strict CSP (its MeshoptDecoder WASM/blob-worker),
  // which left the whole being black. A direct GLTFLoader load of this uncompressed
  // GLB works; brainScene.ts wraps it in module-cached manual Suspense.
  const scene = useBrainScene();

  /** COMPUTER BRAIN (operator's truth: the being only WEARS a brain SHAPE — the
   *  interior is a NETWORK OF NODES, not organic flesh).
   *    NODE_BRAIN = true  → the cortex GLB becomes a quiet near-transparent
   *                         GLASS CRANIUM (no Voronoi web, no procedural bump,
   *                         no organic emission) and the luminous interior is
   *                         the <NodeLattice> node-network. The brain SILHOUETTE,
   *                         uArrival coalescence, uBreath pulse + uHold amber
   *                         all stay wired.
   *    NODE_BRAIN = false → restores the canon ORGAN-FLESH path BYTE-FOR-BYTE
   *                         (the entire Voronoi/bump/emission shader below runs
   *                         unchanged and the lattice does not mount). Fully
   *                         recoverable — no orphaned code, just this const.
   *  Final aesthetic call is the operator's browser. */
  const NODE_BRAIN = BEING_MODE === 'points';
  /** a11y: freeze packet travel + snap coalescence to assembled. REACTIVE — flips
   *  live when the operator toggles OS reduced-motion (was once-at-mount). */
  const reduceMotion = useReducedMotion();

  const brainAsset = useMemo(() => {
    const clone = scene.clone(true);
    const materials: THREE.Material[] = [];
    
    applyRegionVertexColors(clone);

      // The brain's living-flesh material — Voronoi neural-web + region/palette
      // vertex colours + luminance ladder + fresnel glow, pulsing on the shared
      // uTime/uHold/uArrival/uIgnite. Extracted to a shared factory so the
      // nervous system can wear the IDENTICAL material; cortex defaults
      // reproduce the canon brain byte-for-byte (cache key superbrain_v8_*_organ_cortex_oN).
      const mat = makeBrainMaterial({ tier, uniforms, nodeBrain: NODE_BRAIN });

      clone.traverse((object) => {
        if (object instanceof THREE.Mesh) {
          object.material = mat;
        }
      });

    return { object: clone, materials };
  }, [scene, uniforms, tier]);

  const neuralSkin = useMemo(() => {
    const clone = brainAsset.object.clone(true);
    const materials: THREE.ShaderMaterial[] = [];
    clone.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      const mat = new THREE.ShaderMaterial({
        uniforms: { uTime: uniforms.uTime, uHold: uniforms.uHold },
        vertexShader: CASING_VERTEX_SHADER,
        fragmentShader: CASING_FRAGMENT_SHADER,
        transparent: true,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      object.material = mat;
      materials.push(mat);
      object.renderOrder = 2;
    });
    return { object: clone, materials };
  }, [brainAsset, uniforms, CASING_VERTEX_SHADER, CASING_FRAGMENT_SHADER]);

  useEffect(() => {
    return () => {
      brainAsset.materials.forEach(m => m.dispose());
      neuralSkin.materials.forEach(m => m.dispose());
    };
  }, [brainAsset, neuralSkin]);

  // Proof hook (dev only): window.__getCursorAttention() → the live lean + cortex
  // brighten the being is applying toward the pointer this frame. Used to verify
  // the "being notices you" response live (move the cursor → values track it).
  useEffect(() => {
    if (process.env.NODE_ENV === 'production') return undefined;
    const host = window as typeof window & {
      __getCursorAttention?: () => typeof cursorAttnRef.current;
    };
    host.__getCursorAttention = () => cursorAttnRef.current;
    return () => {
      delete host.__getCursorAttention;
    };
  }, []);

  // Proof hook (dev only): window.__getVoyageDrift() → the live whole-body voyage
  // drift + bank the being is applying this frame (plus the dock settle-gain).
  // Sample twice over time → the values move → the being is voyaging, not pinned.
  useEffect(() => {
    if (process.env.NODE_ENV === 'production') return undefined;
    const host = window as typeof window & {
      __getVoyageDrift?: () => typeof voyageRef.current;
    };
    host.__getVoyageDrift = () => voyageRef.current;
    return () => {
      delete host.__getVoyageDrift;
    };
  }, []);

  useFrame((state, delta) => {
    const time = uniforms.uTime.value;
    const burstPow = burst.current.intensity;

    /* ── Brain group animation ── */
    if (groupRef.current) {
      const postureTarget = deriveBrainAttentionPosture({
        tabs: postureTabs,
        panels: bodyHeld || bodyStopped ? undefined : panels,
        inputAttentionActive: intakeAttentionActive,
        planeTarget: attentionTargetRef ? attentionTargetRef.current : undefined,
        focusId: bodyHeld ? postureTabs[0]?.id ?? null : focusId,
        attention: bodyHeld || bodyStopped ? null : orchestration.attention,
        nowMs: typeof performance !== 'undefined' ? performance.now() : Date.now(),
      });
      const postureMotionScale = reduceMotion ? (BEING_MODE === 'points' ? 0 : 0.42) : 1;
      const postureFollow = reduceMotion ? 7.5 : 4.2;
      const posture = postureRef.current;
      posture.yaw = THREE.MathUtils.damp(posture.yaw, postureTarget.yaw * postureMotionScale, postureFollow, delta);
      posture.pitch = THREE.MathUtils.damp(
        posture.pitch,
        postureTarget.pitch * postureMotionScale,
        postureFollow,
        delta,
      );
      posture.roll = THREE.MathUtils.damp(posture.roll, postureTarget.roll * postureMotionScale, postureFollow, delta);
      posture.offsetX = THREE.MathUtils.damp(
        posture.offsetX,
        postureTarget.offsetX * postureMotionScale,
        postureFollow,
        delta,
      );
      posture.offsetY = THREE.MathUtils.damp(
        posture.offsetY,
        postureTarget.offsetY * postureMotionScale,
        postureFollow,
        delta,
      );
      posture.scaleBoost = THREE.MathUtils.damp(
        posture.scaleBoost,
        postureTarget.scaleBoost * postureMotionScale,
        postureFollow,
        delta,
      );

      // Asymmetric systolic breath (shared uniform — the same rhythm every
      // shader layer breathes with) + burst expansion kick. Coalescence pulls
      // the cortex in from the scale floor (0.85, never 0) toward 1 as uArrival
      // -> 0; a fresh awakening lifts it a touch while attentive. Additive:
      // uArrival==0 && uAwaken==0 reproduces the exact canon scale.
      const arrivalScale = THREE.MathUtils.lerp(1, /*floor*/ 0.85, uniforms.uArrival.value);
      const scale = BRAIN_SCALE * (1 + uniforms.uBreath.value * 0.006) * arrivalScale * (1 + posture.scaleBoost)
        + activity * 0.05 + burstPow * 0.15 + uniforms.uAwaken.value * 0.04;
      const damped = THREE.MathUtils.damp(groupRef.current.scale.x, scale, 2.4, delta);
      groupRef.current.scale.setScalar(damped);

      if (BEING_MODE === 'points') {
        // ONE BODY: in points mode the brain holds a STATIC base rotation so the
        // spine — which shares the same group — stays rigidly joined. The gentle
        // shared drift comes from Float; life comes from the vertex-shader breathe.
        groupRef.current.rotation.set(FORWARD_LEAN, -0.78, 0);
        // THE BEING NOTICES YOU (poster phase 3): a damped attentive lean toward the
        // pointer, ADDED onto the static base. Because brain + spine are ONE group,
        // the WHOLE body turns as a rigid unit — the cord join is preserved (this is
        // a whole-body lean, never an independent brain bob, which is what the static
        // base guarded against). A fresh awakening leans a touch harder, then eases
        // back as uAwaken decays. Reduced-motion suppresses the lean inside the
        // contract (the cortex still warms via the brighten fold in BrainPointField).
        if (CURSOR_ATTENTION) {
          const attend = attendRef.current;
          attend.x = THREE.MathUtils.damp(attend.x, pointerAttentionActive ? state.pointer.x : 0, 1.6, delta);
          attend.y = THREE.MathUtils.damp(attend.y, pointerAttentionActive ? state.pointer.y : 0, 1.6, delta);
          const a = deriveCursorAttention({
            pointerX: attend.x,
            pointerY: attend.y,
            active: true,
            reducedMotion: reduceMotion,
          });
          const awakenLean = 1 + uniforms.uAwaken.value * 0.6;
          groupRef.current.rotation.y += a.leanYaw * awakenLean;
          groupRef.current.rotation.x += a.leanPitch * awakenLean;
          cursorAttnRef.current = { ...a, awaken: uniforms.uAwaken.value };
        }
        // Point-field and fused cord share the same admitted workspace aim.
        // A held approval outranks reader focus; do not rotate the cortex alone.
        groupRef.current.rotation.y += posture.yaw;
        groupRef.current.rotation.x += posture.pitch;
        // SOUL P1 (points orchestration): ease the WHOLE being UP while orchestrating
        // so the (shrinking) brain CROWNS the top with the spine descending into the
        // focus tab beneath it. mainBrainOffsetY is 0 at rest (position byte-identical
        // to before) and ~1.7-2.4 on 2+ tabs. This lifts the brain + FUSED spine
        // together, so the rigid cord join is preserved — a whole-group lift, never an
        // independent brain bob. Previously the brain only shrank in place (the
        // composition-breaker the poster-gap audit flagged).
        dockYRef.current = THREE.MathUtils.damp(dockYRef.current, workPaneRef?.current ? 0 : brainPresence.mainBrainOffsetY, 2.5, delta);
        // THE BRAIN NEVER STOPS VOYAGING (north star): a perpetual gentle whole-body
        // drift + bank carries the being through the deep-vast void. Because brain +
        // spine are ONE group, the cord weld stays rigid (whole-body voyage, never an
        // independent bob). It VOYAGES at rest and STEADIES as it docks to orchestrate
        // (so the spine stays plumb in the focus tab) — voyageGain fades the travel in
        // as dockY rises. Reduced-motion zeroes it inside the contract.
        // The existing selected reader owns attention too. Freeze only the
        // voyage clock at its current pose, so returning to Conversation resumes
        // calm travel without catching up elapsed reading time; breath stays live.
        if (!inputAttentionActive && !focusedPanel && !orchestration.focusId && !bodyHeld && !bodyStopped && !reduceMotion) voyageTimeRef.current += delta;
        const voyage = deriveVoyageDrift({ time: voyageTimeRef.current, reducedMotion: reduceMotion });
        const voyageGain = 1 - THREE.MathUtils.clamp(dockYRef.current / 1.6, 0, 0.85);
        groupRef.current.position.set(
          voyage.offsetX * voyageGain,
          0.12 + dockYRef.current + voyage.offsetY * voyageGain,
          -1.2,
        );
        groupRef.current.rotation.z = voyage.roll * voyageGain + posture.roll;
        voyageRef.current = { ...voyage, gain: Math.round(voyageGain * 10000) / 10000 };
      } else {
        // Hold a cinematic three-quarter silhouette instead of spinning into
        // unreadable rear angles. Restores the classic, recognizable brain shape.
        groupRef.current.rotation.y = -0.78
          + Math.sin(time * 0.11) * 0.22
          + Math.sin(time * 0.31) * 0.04
          + burstPow * 0.025
          + posture.yaw;
        // Constant forward lean: the mind is pitched INTO the voyage (-Z).
        groupRef.current.rotation.x = FORWARD_LEAN
          + Math.sin(time * 0.21) * 0.065 + Math.cos(time * 0.13) * 0.025
          + posture.pitch;
        // Bank into the turn like a ship — roll follows the NEGATIVE direction
        // of the lateral drift velocity, amplitude ~0.03 rad.
        groupRef.current.rotation.z = Math.sin(time * 0.17) * 0.045 + Math.cos(time * 0.11) * 0.02
          - brainDriftVelocityX(time) * BANK_GAIN
          + posture.roll;

        // A slow exploratory drift keeps the intelligence moving through space.
        groupRef.current.position.x = brainDriftX(time) + posture.offsetX;
        // SOUL P1: ease the being UP while orchestrating so the (shrinking) brain
        // crowns the top of frame with the spine descending beneath it.
        dockYRef.current = THREE.MathUtils.damp(dockYRef.current, brainPresence.mainBrainOffsetY, 2.5, delta);
        groupRef.current.position.y =
          0.12 + Math.cos(time * 0.2) * 0.14 + Math.sin(time * 0.14) * 0.07 + posture.offsetY + dockYRef.current;

        // THE ORGANISM NOTICES YOU: a damped attentive lean toward the
        // pointer, ADDED after the voyage math so it can only ever tilt the
        // gaze a degree or two — never steer the journey.
        if (CURSOR_ATTENTION) {
          const attend = attendRef.current;
          attend.x = THREE.MathUtils.damp(attend.x, state.pointer.x, 1.6, delta);
          attend.y = THREE.MathUtils.damp(attend.y, state.pointer.y, 1.6, delta);
          // A fresh awakening leans a touch harder toward the operator, then
          // eases back as the state-driven uAwaken decays — interruptible, never
          // a fixed keyframe. awakenLean == 1 at rest (canon lean preserved).
          const awakenLean = 1 + uniforms.uAwaken.value * 0.6;
          groupRef.current.rotation.y += attend.x * 0.035 * awakenLean;
          groupRef.current.rotation.x += -attend.y * 0.022 * awakenLean;
        }
      }
    }

    if (brainVisualRef.current) {
      // The measured body-only pane already yields space to its DOM reader.
      // Keep one full fused organism here; standalone choreography is
      // unchanged, as are the semantic posture, hold and all attachment owners.
      const scale = THREE.MathUtils.damp(brainVisualRef.current.scale.x, workPaneRef?.current ? 1 : brainPresence.mainBrainScale, 3.2, delta);
      brainVisualRef.current.scale.setScalar(scale);
      // SOUL P2: publish the eased dock scale so the work-tab nerves anchor on the
      // *visible* (shrunken) vertebrae (they render as a sibling of this scaled group).
      setBrainDockScale(scale);
    }

  });

  return (
    <group ref={groupRef} rotation={[0.04, -0.82, 0]} position={[0, -0.35, -1.2]}>
      <group ref={brainVisualRef}>
        {/* The base surface: canon emission shell, or the operator's painted
            flesh — the energy skin below breathes over BOTH. While the flesh
            textures stream in, the canon shell stands in (no blink). */}
        {BEING_MODE === 'mesh' && (surface === 'organ' ? (
          <Suspense fallback={<primitive object={brainAsset.object} />}>
            <OrganSurface />
          </Suspense>
        ) : (
          <primitive object={brainAsset.object} />
        ))}
        {BEING_MODE === 'mesh' && <primitive object={neuralSkin.object} scale={1.004} />}
        {BEING_MODE === 'points' && (
          <BrainOccluder source={brainAsset.object} arrival={uniforms.uArrival} physical={physical} />
        )}
        {BEING_MODE === 'points' && (
          /* ONE CLOUD: brain + spine are a single point geometry. The spine is
             FUSED in with its cord-top welded to the brain's real brainstem
             vertices (spineScale = 1/BRAIN_SCALE maps scene→brain-local). It rides
             the brain's exact transform → the join is perfect by construction and
             orbit-proof forever; no offsets to tune. */
          <BrainPointField
            kind="brain"
            source={brainAsset.object}
            uniforms={uniforms}
            physical={physical}
            pointerAttentionActive={pointerAttentionActive}
            intakeAttentionActive={intakeAttentionActive}
            count={densityTier === 'high' ? 200000 : densityTier === 'medium' ? 60000 : 40000}
            spineScale={1 / BRAIN_SCALE}
            spineCount={densityTier === 'high' ? 56000 : densityTier === 'medium' ? 18000 : 11000}
          />
        )}

        {/* Physical 3D Shiny UI Nodes connected directly to Brain Surface with constellation lines.
            Tier budget: low drops the aura shells entirely; medium keeps the
            membrane but drops the interior nucleus glow. */}
        {/* Mesh-era brain overlays — in points mode the point cloud IS the being,
            so these are gated off (they were overlapping/competing with it). */}
        {tier !== 'low' && BEING_MODE !== 'points' && (
          <NeuralAura
            activity={activity}
            mode={mode}
            source={brainAsset.object}
            uniforms={uniforms}
            shells={tier === 'high' ? 2 : 1}
            arrival={arrival}
          />
        )}
        {BEING_MODE !== 'points' && (
          <SubsystemErrorBoundary name="CorticalSignals">
            <CorticalSignals
              activity={activity}
              source={brainAsset.object}
              uniforms={uniforms}
              count={tier === 'high' ? 320 : tier === 'medium' ? 180 : 80}
            />
          </SubsystemErrorBoundary>
        )}
        {/* COMPUTER BRAIN INTERIOR: the node-network lattice (nodes + edges +
            backbone bus, 3 draw calls). Mounts ONLY under NODE_BRAIN; rides the
            group's scale/rotation/drift for free (brain-group-local coords). It
            consumes uArrival/uBreath/uHold/uBurst from the shared uniforms; flip
            NODE_BRAIN off to remove it and restore the canon organ cortex. */}
        {NODE_BRAIN && (
          <NodeLattice uniforms={uniforms} tier={tier} reducedMotion={reduceMotion} physical={physical} />
        )}
        {/* MEMORY HALO (B4): pending fact proposals orbit the cortex as
            narrative-green motes — the operator's touch ABSORBS (approves,
            through the backend's contradiction check) or RELEASES (rejects)
            each candidate memory. The queue is quarantined server-side; this
            halo is the only window through which a proposal becomes knowledge.
            Renders nothing while the queue is empty. */}
        {/* A text of these two that waits for its font must not take the being away. */}
        <Suspense fallback={null}><MemoryHalo reducedMotion={reduceMotion} /></Suspense>
      </group>
      <Suspense fallback={null}>
        <MaterializationLayer reducedMotion={reduceMotion} physical={physical} breathRef={uniforms.uBreath} />
      </Suspense>
      {/* Status FROM the body (poster #6): a calm green pulse at the brainstem —
          the "supervised / overseen mind" mark. Rides the voyage/orbit; reduced-
          motion holds it steady. Sacred green (#54f0a0 = supervised). */}
      {BEING_MODE === 'points' && <SupervisedMark reducedMotion={reduceMotion} />}
      {/* DORMANT WONDER (B6): the council's four seats sleep at the crown —
          barely-lit anatomy, an always-honest display of the caged wonder
          organs. Wakes ONCE, with the reserved four-hue chord, the day the
          operator opens the wonder phase. */}
      {BEING_MODE === 'points' && <WonderMark reducedMotion={reduceMotion} />}
      {/* Error returns as a restrained magenta SCAR on a vertebra (poster #6), not a
          red panel — shown only while the being is in an error beat. */}
      {BEING_MODE === 'points' && <ErrorScarMark reducedMotion={reduceMotion} />}
      {/* Auto signal: a gold mote orbiting an upper vertebra while the being works. */}
      {BEING_MODE === 'points' && <AutoOrbitMark reducedMotion={reduceMotion} />}
      {/* Anatomical callouts ride INSIDE the group: pinned to the lobes,
          breathing and banking with the organism. */}
      {SHOW_REGION_PINS && <RegionPins />}
    </group>
  );
}
