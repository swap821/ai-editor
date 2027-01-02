'use client';

import { useEffect, useMemo, useRef } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import { getWeather, hesitationFlinch, installWeather, tensionOf } from '@/lib/phaseWeather';
import { subscribeCognition } from '@/lib/cognitionBus';
import * as THREE from 'three';
import { useBeingPoints } from '@/lib/useBeingPoints';
import { createPointFieldMaterial, HEAD_COVER, POINT_SPRITE_LUMINOUS_AREA } from '@/lib/pointFieldMaterial';
import { pointPresenceHeight, pointViewportScale } from '@/lib/pointViewportScale';
import { lifecycleTargets } from '@/lib/pointFieldLifecycle';
import { bodyHoldForProjection, deriveBodyPosture, lifecyclePhaseForPhysicalProjection, type PhysicalBodyProjection } from '@/lib/bodyPosture';
import { getOrganismPhase } from '@/lib/organismPhaseBus';
import { getConversationPhase, conversationToOrganismPhase } from '@/lib/conversationPhaseBus';
import { bodyLight, readBody, sendArrivesAt, writesNow } from '@/lib/nerveImpulse';
import { HeadLight } from '@/lib/headLight';
import { INTAKE_RING_OUTER } from '@/lib/spinePointField';
import { CORD_Z } from '@/lib/spineAnatomyData';
import { setSpineFusion, setCortexAnchor, getCortexAnchor, getBrainDockScale, setCortexShape, clearCortexShape } from '@/lib/spineFusionBus';
import { getTabStoreSnapshot } from '@/lib/tabStore';
import { easeOutBack, easeOutExpo, easeOutQuint, flashBell, clamp01 } from '@/lib/motionEasing';
import { ATTENTION_BRIGHTEN, deriveCursorAttention } from '@/lib/cursorAttention';
import { useReducedMotion } from '@/lib/reducedMotion';
import type { CognitionUniforms } from './SuperbrainScene';

/** Conservative head footprint in CSS pixels, using the achieved camera and
 * ancestor dock transform. Eight corners, one reused vector, no DOM/per-point
 * frame work. Invalid/near-plane projection retains the existing light budget. */
function projectedCortexArea(points: THREE.Points, bounds: THREE.Box3, camera: THREE.Camera,
  width: number, height: number, corner: THREE.Vector3): number | null {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null;
  points.updateWorldMatrix(true, false);
  camera.updateWorldMatrix(true, false);
  let left = Infinity, right = -Infinity, bottom = Infinity, top = -Infinity;
  for (let index = 0; index < 8; index++) {
    corner.set(index & 1 ? bounds.max.x : bounds.min.x,
      index & 2 ? bounds.max.y : bounds.min.y, index & 4 ? bounds.max.z : bounds.min.z)
      .applyMatrix4(points.matrixWorld).applyMatrix4(camera.matrixWorldInverse);
    if (!Number.isFinite(corner.z) || corner.z >= 0) return null;
    corner.applyMatrix4(camera.projectionMatrix);
    if (!Number.isFinite(corner.x) || !Number.isFinite(corner.y) || corner.z < -1 || corner.z > 1) return null;
    left = Math.min(left, corner.x); right = Math.max(right, corner.x);
    bottom = Math.min(bottom, corner.y); top = Math.max(top, corner.y);
  }
  const area = (right - left) * width * (top - bottom) * height / 4;
  return Number.isFinite(area) && area > 0 ? area : null;
}

/**
 * The being's flesh as ONE additive point cloud (poster substrate).
 *   'brain' — sampled from the GLB clone; if `spineCount>0` the spine/roots are
 *             FUSED into the SAME geometry, with the cord-top welded to the brain's
 *             real brainstem vertices (computed centroid). One object, mounted in
 *             the brain's group → the join is perfect by construction and stays
 *             aligned from every orbit angle, permanently.
 *   'spine' — standalone cord (legacy / unused in the fused path).
 */
export default function BrainPointField({
  source,
  uniforms,
  count = 60000,
  kind = 'brain',
  baseSize = 2.0, // RTX-tuned crisp: smaller points resolve the dense cortex (folds + node lattice show; no white haze)
  spineScale = 1,
  spineCount = 0,
  physical,
  pointerAttentionActive = true,
  intakeAttentionActive = false,
}: {
  /** processed brain clone (region-colored) — required for kind='brain'. */
  source?: THREE.Object3D;
  uniforms: CognitionUniforms;
  count?: number;
  kind?: 'brain' | 'spine';
  /** base point size in CSS px. */
  baseSize?: number;
  /** spine scene→brain-local scale (≈ 1/BRAIN_SCALE) when fusing the spine in. */
  spineScale?: number;
  /** if >0 and kind='brain', fuse a spine cloud into the SAME geometry (rigid join). */
  spineCount?: number;
  /** Product-derived truth posture; raw buses remain only a standalone-preview fallback. */
  physical?: PhysicalBodyProjection;
  /** Local presentation focus gate from the body's existing attention owner. */
  pointerAttentionActive?: boolean;
  /** Eligible local input from the existing body's permission/Stop-gated
   * attention owner. Engagement is not backend work or a new task state. */
  intakeAttentionActive?: boolean;
}) {
  const materialRef = useRef<THREE.ShaderMaterial>(null);
  const pointsRef = useRef<THREE.Points>(null);
  const projectionCorner = useMemo(() => new THREE.Vector3(), []);
  // HESITATION (B3): the bus event arrives off the render clock, so it is
  // flagged pending and stamped with clock time on the next frame.
  const hesitationPendingRef = useRef(false);
  const hesitationOnsetRef = useRef(-999);
  const noticeOnsetRef = useRef(-1); // clock (s) when the being last BEGAN noticing (wake catch)
  const noticeWasOffRef = useRef(true); // rising-edge detector for the notice onset
  const workOnsetRef = useRef(-1); // clock (s) when work last began (orchestration-onset cascade)
  const workWasOffRef = useRef(true);
  const reabsorbOnsetRef = useRef(-1); // clock (s) when reabsorbing last BEGAN (one-shot inhale gesture)
  const reabsorbWasOffRef = useRef(true); // rising-edge detector for the reabsorb onset
  const errorOnsetRef = useRef(-1); // clock (s) of the last error onset (one-shot wince throbs)
  const errorWasOnRef = useRef(false); // rising-edge detector for error
  const approvalReleaseRef = useRef(-1); // clock (s) the operator last RELEASED an approval hold (burst)
  const approvalWasHeldRef = useRef(false); // falling-edge detector for approval_hold
  const light = useMemo(bodyLight, []); // your words and its phrases, in the body
  const headLight = useMemo(() => new HeadLight(), []); // the lamp on its head, and the waves over it
  const gl = useThree((s) => s.gl);
  const getRootState = useThree((s) => s.get);

  // Made beside the page, and kept: a scene that starts over finds them again.
  const being = useBeingPoints({ kind, source, count, spineCount, spineScale });
  const { cortexSpriteArea, headCount } = being;
  const { geometry, cortexBounds, bodyBounds } = useMemo(() => {
    // Publish the brain-head centroid (cloud-local) so reabsorbing motes land in
    // the visible cortex (× the live brain dock scale), not a hardcoded point.
    if (being.cortexAnchor) setCortexAnchor(being.cortexAnchor);
    // Publish the EXACT weld so work slabs can anchor onto the visible spine.
    if (being.weld) setSpineFusion(spineScale, being.weld);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(being.positions, 3));
    g.setAttribute('aColor', new THREE.BufferAttribute(being.colors, 3));
    g.setAttribute('aNormal', new THREE.BufferAttribute(being.normals, 3));
    g.setAttribute('aSize', new THREE.BufferAttribute(being.sizes, 1));
    g.setAttribute('aPhase', new THREE.BufferAttribute(being.phases, 1));
    g.setAttribute('aSpeed', new THREE.BufferAttribute(being.speeds, 1));
    g.setAttribute('aScatter', new THREE.BufferAttribute(being.scatter, 3));
    g.setAttribute('aBirth', new THREE.BufferAttribute(being.births, 1));
    g.setAttribute('aBand', new THREE.BufferAttribute(being.bands, 1));
    g.setAttribute('aRelief', new THREE.BufferAttribute(being.reliefs, 4, true));
    g.setAttribute('aThread', new THREE.BufferAttribute(being.threads, 4, true));
    // The fused cord must not be dimmed by the head's overlapping sprites.
    g.setAttribute('aCortex', new THREE.BufferAttribute(being.cortexMask, 1));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(...being.sphere.center), being.sphere.radius);
    const box = ({ min, max }: { min: [number, number, number]; max: [number, number, number] }) => (
      new THREE.Box3(new THREE.Vector3(...min), new THREE.Vector3(...max)));
    // Waiting work is placed beside the head and cord, not beside the root
    // fan on the ground (bodyEnvelope.ts).
    return { geometry: g, cortexBounds: being.cortexBounds && box(being.cortexBounds), bodyBounds: box(being.bodyBounds) };
  }, [being, spineScale]);

  useEffect(() => {
    const points = pointsRef.current;
    if (!points || !cortexBounds) return;
    setCortexShape(points, cortexBounds, bodyBounds);
    return () => clearCortexShape(points);
  }, [geometry, cortexBounds, bodyBounds]);

  const material = useMemo(
    () => {
      const m = createPointFieldMaterial({
        uTime: uniforms.uTime,
        uPostureColor: uniforms.uPosture,
        uPostureTint: uniforms.uPostureTint,
        uBreath: uniforms.uBreath, // phase-lock: points breathe on the shared organism clock
      });
      m.uniforms.uSize.value = baseSize;
      return m;
    },
    [uniforms, baseSize],
  );

  // Where the root stands, for the rings of light around it. Not part of the material's
  // making: new points must not make the being arrive a second time.
  useEffect(() => {
    const [x, , z] = being.weld ?? [0, 0, 0];
    material.uniforms.uGround.value.set(x, CORD_Z * spineScale + z, INTAKE_RING_OUTER * spineScale);
  }, [material, being, spineScale]);

  // Keep the on-screen point size DPR-correct: write the renderer's pixel ratio
  // into uPixelRatio (the vertex multiplies by it). Re-applied on resize/DPR change.
  const setDpr = () => {
    material.uniforms.uPixelRatio.value = gl.getPixelRatio();
  };
  useEffect(() => {
    setDpr();
    installWeather(); // B2: bind the emotional weather to the cognition bus (idempotent)
    // B3: the honest pause — a hesitation event arms the held-breath beat.
    const unsubHesitation = subscribeCognition((event) => {
      if (event.type === 'hesitation') hesitationPendingRef.current = true;
    });
    window.addEventListener('resize', setDpr);
    return () => {
      unsubHesitation();
      window.removeEventListener('resize', setDpr);
      geometry.dispose();
      material.dispose();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [geometry, material, gl]);

  // Honor reduced-motion: freeze the breathe/flow gains (the lit field stays
  // fully visible — we never blank it; large translations are the trigger).
  // REACTIVE: flips live when the operator toggles OS reduced-motion (the
  // useFrame closure below re-reads `reduce` on the re-render).
  const reduce = useReducedMotion();

  // Dev-only live tuning dials: e.g. window.__POINTFIELD.uSize = 4,
  // window.__POINTFIELD.uGlowMul = 1.4, window.__POINTFIELD.uAttenK = 0.1.
  useEffect(() => {
    if (kind !== 'brain') return; // one dial owner (the brain material)
    if (typeof window === 'undefined' || process.env.NODE_ENV === 'production') return;
    (window as unknown as { __POINTFIELD?: unknown }).__POINTFIELD = new Proxy(
      {},
      {
        get: (_t, key: string) => material.uniforms[key]?.value,
        set: (_t, key: string, value: number) => {
          if (material.uniforms[key]) material.uniforms[key].value = value;
          return true;
        },
      },
    );
    // Proof hook for the reabsorption money-shot: the published cortex anchor
    // (cloud-local) × the live dock scale = the group-local point motes return to.
    (window as unknown as { __getCortexAnchor?: () => unknown }).__getCortexAnchor = () => ({
      anchor: getCortexAnchor(),
      dock: getBrainDockScale(),
      target: getCortexAnchor().map((v) => v * getBrainDockScale()),
    });
  }, [material, kind]);

  // Projection depends on ancestors animated later in the default frame queue.
  // Allocate only at the actual draw boundary, after BrainModel/AmbientFloat have
  // installed this frame's pose. Retain the existing frame/lifecycle/render owner.
  const allocateCortexLight: THREE.Points['onBeforeRender'] = (_renderer, _scene, camera) => {
    const u = material.uniforms;
    u.uCortexProjectionEnergy.value = 1;
    if (!physical || kind !== 'brain' || !pointsRef.current || !cortexBounds || cortexSpriteArea <= 0) return;
    const { size: viewport } = getRootState(); // CSS canvas size, not a post-FX buffer size
    const area = projectedCortexArea(pointsRef.current, cortexBounds, camera,
      viewport.width, viewport.height, projectionCorner);
    // Head-only allocation leaves the fused spine, point size, hues, geometry, posture
    // gains and lab look intact.
    const size = u.uSize.value * u.uViewportScale.value;
    const dpr = u.uPixelRatio.value;
    const spriteArea = Math.max(cortexSpriteArea * size * size, headCount / (dpr * dpr))
      * POINT_SPRITE_LUMINOUS_AREA;
    const existingLight = u.uProjectionEnergy.value;
    if (area !== null && Number.isFinite(spriteArea) && spriteArea > 0 && existingLight > 0) {
      u.uCortexProjectionEnergy.value = Math.min(3, HEAD_COVER * area / (spriteArea * existingLight));
    }
  };

  useFrame((state, delta) => {
    // uTime is the shared leaf (advanced by the scene); keep uPixelRatio fresh.
    setDpr();
    const u = material.uniforms;
    const presenceHeight = pointPresenceHeight(state.camera, state.size.height);
    u.uViewportScale.value = pointViewportScale(presenceHeight);
    // Legible puncta and accumulated light need different budgets. The168px
    // size reference keeps tiny dots readable, but cannot restore almost the
    // full cloud's radiance inside a150px product pane. Preserve all anatomy
    // and hue; budget light against the normal576px presence region instead.
    // The existing official projection identifies product use; standalone
    // authoring retains its previous size-squared light allocation.
    const energyScale = physical && Number.isFinite(presenceHeight) && presenceHeight > 0
      ? Math.min(1, presenceHeight / 576) : u.uViewportScale.value;
    u.uProjectionEnergy.value = energyScale * energyScale;
    // Drive breathe / flow / arrival-inrush / reabsorption from the live organism
    // phase (the lifecycle gesture engine). All motion runs in the vertex shader;
    // here we only damp a few scalar uniforms via ref (zero per-point CPU).
    // A live chat turn drives the gesture targets (faster flow while streaming),
    // with priority over the idle organism phase.
    const organismPhase = getOrganismPhase();
    const convPhase = getConversationPhase();
    const phase = physical
      ? lifecyclePhaseForPhysicalProjection(physical)
      : conversationToOrganismPhase(convPhase) ?? organismPhase;
    const t = lifecycleTargets(phase);
    // A pure CHAT reply streams with conversation phase 'streaming' (work-intent
    // turns deliberately set conversation to 'idle' so the lifecycle drives the
    // body — see GagosChrome). So 'streaming' here means the being is SPEAKING
    // BACK, not working a tab.
    // An admitted human hold/Stop outranks a legacy reply signal that has not
    // cleared yet. Otherwise it can reheat the cortex and start a notice/reply
    // wave while the rest of the measured body has correctly gone quiet.
    const bodyAttentionAllowed = !bodyHoldForProjection(physical, false)
      && physical?.phase !== 'stopped' && physical?.cortex.posture !== 'stopped';
    // The legacy channel distinguishes speech from admitted work, but cannot
    // overrule product replay-waiting, stale, refusal, verification or settled
    // posture. Without a product projection the lab retains its existing bus.
    const replyStreaming = convPhase === 'streaming' && bodyAttentionAllowed
      && (!physical || phase === 'working');
    // Orchestrating/working: the brain cloud fades so the inner memory-node lattice
    // shows through (operator's reveal-while-working idea), but only while work is open
    // beside it: at rest and in a conversation the being is what there is to look at.
    const workOpen = getTabStoreSnapshot().tabs.some(
      (tb) => tb.kind !== 'input' && tb.lifecycle !== 'retracting',
    );
    // Gate this on the REAL lifecycle phase only — NEVER on a conversation reply.
    // Previously a chat reply mapped 'streaming'->'working' and wrongly dimmed the being
    // mid-speech, the opposite of the poster law (the cortex BRIGHTENS as it speaks, it
    // never fades).
    const realWork = physical
      ? physical.cortex.posture === 'conduct' && !replyStreaming
      : organismPhase === 'working' || organismPhase === 'conducting' || organismPhase === 'materializing';
    // WORK-ONSET CASCADE (#wow): entering work is a SEQUENCE, not a simultaneous
    // cross-dissolve — the spine articulates its vertebrae FIRST (fast), the nerves
    // begin carrying state ~150ms behind, and the body dims LAST (~250ms behind, slow)
    // to reveal the lattice as a deliberate fade. Track the work onset so each uniform
    // is gated/delayed off one clock.
    if (realWork && workWasOffRef.current) workOnsetRef.current = state.clock.elapsedTime;
    workWasOffRef.current = !realWork;
    const sinceWork = workOnsetRef.current >= 0 ? state.clock.elapsedTime - workOnsetRef.current : 999;
    const bodyDimReady = reduce || sinceWork > 0.25;
    const bodyTarget = kind === 'brain' && realWork && workOpen && bodyDimReady ? 0.28 : 1.0;
    // ARRIVAL bridge (poster phase 1): the scene's cinematic uArrival is INVERTED
    // from the point material's (scene: 1=mid-arrival/scattered, 0=settled; point
    // material: 0=scattered inrush origin, 1=condensed). Bridge them so the cloud
    // explodes-then-condenses in LOCKSTEP with the star funnel on load, and stays
    // condensed at rest. min() lets the lifecycle's own arrival stay authoritative
    // when it's lower (e.g. booting=0 keeps it scattered pre-ignition).
    const arrivalTarget = Math.min(t.arrival, 1 - uniforms.uArrival.value);
    if (reduce) {
      // reduced motion: snap to the settled state (no inrush/dissolve translation).
      u.uGrow.value = t.grow;
      u.uArrival.value = arrivalTarget;
      u.uReabsorb.value = t.reabsorb;
      u.uFlowSpeed.value = 0.05 + t.flow * 0.2;
      u.uBodyOpacity.value = bodyTarget;
    } else {
      u.uGrow.value = THREE.MathUtils.damp(u.uGrow.value, t.grow, 2, delta);
      u.uArrival.value = THREE.MathUtils.damp(u.uArrival.value, arrivalTarget, 1.6, delta);
      u.uReabsorb.value = THREE.MathUtils.damp(u.uReabsorb.value, t.reabsorb, 1.6, delta);
      u.uFlowSpeed.value = THREE.MathUtils.damp(u.uFlowSpeed.value, 0.05 + t.flow * 0.2, 3, delta);
      u.uBodyOpacity.value = THREE.MathUtils.damp(u.uBodyOpacity.value, bodyTarget, 2, delta); // slower = a deliberate reveal, not a flicker
    }
    // dev preview/tuning (remote): window.__ARRIVAL_PREVIEW = <0..1> holds the point
    // material's arrival so the staged wake cascade (roots→cortex) can be previewed/tuned
    // without catching the brief on-load coalescence. (0 = dark/scattered, 1 = full.)
    if (kind === 'brain' && typeof window !== 'undefined') {
      const ap = (window as { __ARRIVAL_PREVIEW?: number }).__ARRIVAL_PREVIEW;
      if (typeof ap === 'number') u.uArrival.value = ap;
    }
    // ARRIVAL ignition flash — direct passthrough of the scene's single-shot
    // ignition pulse (no damp, so the flash's timing/shape is preserved).
    if (u.uIgnite) u.uIgnite.value = uniforms.uIgnite.value;
    // AWAKENING (poster phase 3): the cortex HEATS while the being notices /
    // converses. Scoped to the NON-dimmed engaged phases (attentive=thinking,
    // intake) so it never fights the working-phase memory-node reveal (which
    // dims the cloud). Luminance only — the fragment weights it to the cortex.
    if (u.uAwaken) {
      // Cortex HEATS while the being notices (thinking = attentive/intake) AND
      // while it SPEAKS BACK (reply streaming) — the poster's "cortex brightens as
      // it speaks". Luminance only (the fragment weights it to the head/cortex).
      const phaseAwaken =
        phase === 'attentive' || phase === 'intake' ? 1 : replyStreaming ? 0.9 : 0;
      // THE BEING NOTICES YOU (poster phase 3): the cortex also warms toward the
      // pointer — a gentle floor (≤0.32) that the conversational heat above always
      // dominates. We feed the RAW pointer and let uAwaken's own damp smooth it
      // (so no extra ref); the lean direction lives in the scene (cursorAttention).
      const humanAttentionAllowed = kind === 'brain' && bodyAttentionAllowed;
      const attn = deriveCursorAttention({
        pointerX: state.pointer.x,
        pointerY: state.pointer.y,
        active: humanAttentionAllowed && pointerAttentionActive,
        reducedMotion: reduce,
      });
      // Keyboard/touch/voice input has no pointer direction. Its existing
      // eligible attention relay shares the gentle human-notice floor, not the
      // operational phase or travelling wake/reply pulse. Blur/hold/Stop release
      // it through the same envelope; retained draft text is not engagement.
      const attentionFloor = Math.max(attn.brighten,
        humanAttentionAllowed && intakeAttentionActive ? ATTENTION_BRIGHTEN : 0);
      const awakenTarget = Math.max(phaseAwaken, attentionFloor);
      // WAKE CATCH (#wow signature 2): the instant the being NOTICES (phaseAwaken
      // rises 0->1), drive uAwaken through an authored overshoot-catch — easeOutBack
      // ramps it 0 -> ~1.15x -> the held target over the ~340ms notice window, a
      // "pop to awareness" instead of a characterless damp swell — then it holds /
      // damps at the target. The pointer floor (attn.brighten) always shows through.
      const noticing = phaseAwaken > 0.5;
      if (noticing && noticeWasOffRef.current) {
        // What you sent is still on the nerve: the body answers when it arrives.
        const arrives = reduce ? null : sendArrivesAt();
        const wait = arrives === null ? 0 : Math.max(0, arrives - performance.now()) / 1000;
        noticeOnsetRef.current = state.clock.elapsedTime + wait;
      }
      noticeWasOffRef.current = !noticing;
      const sinceNotice = state.clock.elapsedTime - noticeOnsetRef.current;
      if (!reduce && noticing && noticeOnsetRef.current >= 0 && sinceNotice < 0.34) {
        u.uAwaken.value = Math.max(attentionFloor, awakenTarget * easeOutBack(clamp01(sinceNotice / 0.34), 2.2));
      } else {
        u.uAwaken.value = reduce
          ? awakenTarget
          : THREE.MathUtils.damp(u.uAwaken.value, awakenTarget, 4, delta);
      }
      // WAKE WAVE (#wow signature 2): on the SAME notice rising edge, a luminance pulse
      // RUSHES up the body (roots→cortex) and dissolves into the head — "the being comes
      // alive", handing into the cortex heat above. easeOutExpo = a fast rush that
      // decelerates. Idle/after = 1 (band dissolved → invisible). Reduced motion: no
      // travelling pulse (the cortex heat already conveys the wake).
      if (u.uWakeWave) {
        const WAKE_DUR = 0.5;
        const inWave = !reduce && noticing && noticeOnsetRef.current >= 0 && sinceNotice < WAKE_DUR;
        let wake = reduce ? 1 : inWave ? easeOutExpo(clamp01(sinceNotice / WAKE_DUR)) : 1;
        if (kind === 'brain' && typeof window !== 'undefined') {
          const wp = (window as { __WAKE_PREVIEW?: number }).__WAKE_PREVIEW;
          if (typeof wp === 'number') wake = wp;
        }
        u.uWakeWave.value = wake;
      }
    }

    // THE HEAD'S LIGHT stands where its attention is. Stopped or held, it stays as it is.
    if (bodyAttentionAllowed) {
      const thinks = convPhase === 'thinking' || physical?.phase === 'planning';
      headLight.tick(delta, state.clock.elapsedTime, thinks ? 'thinks' : replyStreaming ? 'speaks'
        : intakeAttentionActive && writesNow() ? 'listens' : workOpen ? 'works' : 'rest', reduce);
      u.uLamp.value.copy(headLight.lamp);
      u.uWave.value.copy(headLight.wave);
    }

    // WORDS IN THE BODY (nerveImpulse): yours fall into the root, its phrases leave
    // through the spine. uReplyRise is the gate: it opens fast for the first phrase, and
    // a stop or a waiting decision closes it. Reduced motion: nothing travels (the
    // uAwaken cortex-heat above still conveys "speaking").
    readBody(performance.now(), light);
    u.uVoiceAt.value = reduce ? -1 : light.voiceAt;
    if (reduce) u.uDrops.value.set(0, 0, 0, 0);
    else u.uDrops.value.fromArray(light.drops);
    if (u.uReplyRise) {
      const riseTarget = replyStreaming ? 1 : 0;
      u.uReplyRise.value = reduce
        ? 0
        : THREE.MathUtils.damp(u.uReplyRise.value, riseTarget, riseTarget ? 9 : 3, delta);
    }
    // ORCHESTRATION (poster phase 5): the spine/roots pulse with metabolic state
    // while the being works/conducts/materializes ("nerves carry the state").
    if (u.uStatePulse) {
      // CASCADE: ~150ms BEHIND the vertebrae articulation — the nerves carry state
      // down the now-revealed vertebrae, not at the same instant as the spine reveal.
      const stateTarget =
        (phase === 'working' || phase === 'conducting' || phase === 'materializing') &&
        (reduce || sinceWork > 0.15)
          ? 1
          : 0;
      u.uStatePulse.value = reduce
        ? stateTarget
        : THREE.MathUtils.damp(u.uStatePulse.value, stateTarget, 3, delta);
    }
    // VERTEBRAE REVEAL (poster phase 5): while orchestrating, the cord shows its
    // distinct vertebral segments (addressable seats). Same gate as the state-pulse;
    // eases in/out so the spine "extends and reveals vertebrae" rather than snapping.
    if (u.uVertebrae) {
      const vertTarget =
        phase === 'working' || phase === 'conducting' || phase === 'materializing' ? 1 : 0;
      // CASCADE: the spine ARTICULATES FIRST — fast damp (5) so the vertebrae snap
      // into definition ahead of the state-pulse + body-dim that follow behind it.
      u.uVertebrae.value = reduce
        ? vertTarget
        : THREE.MathUtils.damp(u.uVertebrae.value, vertTarget, 5, delta);
    }
    // EMOTIONAL WEATHER (B2): the mind's live confidence becomes field tension —
    // calm laminar drift when sure, fine-grained shimmer when unsure. Motion
    // only (amplitude/rate of the existing per-point shimmer); hue untouched.
    // Reduced-motion pins it calm; stale weather self-fades (tensionOf).
    if (u.uTension) {
      const tensionTarget = reduce ? 0 : tensionOf(getWeather(), Date.now());
      u.uTension.value = THREE.MathUtils.damp(u.uTension.value, tensionTarget, 1.6, delta);
    }
    // Retained work normally tucks the cauda. When the human returns to the
    // composer, its existing eligible-attention owner welcomes input through
    // the SAME material envelope; blur restores the work posture. Never infer
    // engagement from retained draft text, or alter phase/verification/flow.
    if (u.uSprayHide) {
      const sprayTarget = workOpen && !intakeAttentionActive ? 1 : 0;
      u.uSprayHide.value = reduce
        ? sprayTarget
        : THREE.MathUtils.damp(u.uSprayHide.value, sprayTarget, 2.6, delta);
    }
    // REABSORPTION (#wow signature 3): a finished tab's energy returns UP the spine as
    // a TRAVELLING band that decelerates into the cortex (easeOutQuint), then the cortex
    // INHALES (a rise-then-settle bell) as it lands — one staged inward gesture, not a
    // static glow lobe. Latched one-shot on the rising edge of 'reabsorbing' so the
    // gesture plays out fully even if the brief beat flips back. Reduced motion: cortex
    // luminance crossfade only — no travelling band (vestibular-safe).
    if (u.uReabsorbGlow && u.uReabsorbRise) {
      // Returning older work is independent of the current task's hue/lifecycle.
      // Reuse canonical posture precedence: a return cannot overrule a human
      // boundary, uncertain outcome or failure, including an in-flight inhale.
      const posture = physical ? deriveBodyPosture({ phase, physical }).key : null;
      const returnAllowed = !physical || posture === 'rest' || posture === 'think'
        || posture === 'stream' || posture === 'complete';
      const reabsorbing = returnAllowed && (physical ? physical.motion === 'reabsorb' : phase === 'reabsorbing');
      if (!returnAllowed) reabsorbOnsetRef.current = -1;
      if (reabsorbing && reabsorbWasOffRef.current) reabsorbOnsetRef.current = state.clock.elapsedTime;
      reabsorbWasOffRef.current = !reabsorbing;
      let sinceReabsorb =
        reabsorbOnsetRef.current >= 0 ? state.clock.elapsedTime - reabsorbOnsetRef.current : 999;
      // dev preview/tuning (remote): window.__REABSORB_PREVIEW = <seconds> scrubs the
      // gesture clock so the inhale can be previewed/tuned without a real reabsorb beat.
      if (kind === 'brain' && typeof window !== 'undefined') {
        const pv = (window as { __REABSORB_PREVIEW?: number }).__REABSORB_PREVIEW;
        if (typeof pv === 'number') sinceReabsorb = pv;
      }
      if (reduce) {
        u.uReabsorbRise.value = 0;
        u.uReabsorbGlow.value = THREE.MathUtils.damp(u.uReabsorbGlow.value, reabsorbing ? 1 : 0, 3, delta);
      } else {
        const RISE_DUR = 0.82; // the band's climb up the spine (visible transit, then dissolves into the head)
        // climb roots→cortex, decelerating, then hold at 1 (the band has dissolved into
        // the head by then, so holding is invisible — no snap when the next gesture resets).
        u.uReabsorbRise.value = easeOutQuint(clamp01(sinceReabsorb / RISE_DUR));
        // the INHALE: rises as the band lands (~0.7s), settles back to rest by ~1.3s.
        u.uReabsorbGlow.value = flashBell(clamp01(sinceReabsorb / 1.3), 0.55);
      }
    }
    // ERROR FLINCH + APPROVAL RELEASE (#wow signature 5 beats): transient whole-body
    // luminance perturbations. ERROR onset → 2-3 decaying THROBS (the cloud winces,
    // agitated). The operator APPROVING (leaving approval_hold) → a single bright BURST
    // of release + a brief flow surge. Luminance only — the red(error)/green(approved)
    // hue rides the posture tint. Reduced motion: one soft crossfade pulse, no throbbing.
    if (u.uFlinch) {
      const tnow = state.clock.elapsedTime;
      const isError = phase === 'error_repair';
      const isApproval = phase === 'approval_hold';
      if (isError && !errorWasOnRef.current) errorOnsetRef.current = tnow;
      errorWasOnRef.current = isError;
      if (!isApproval && approvalWasHeldRef.current) approvalReleaseRef.current = tnow;
      approvalWasHeldRef.current = isApproval;
      const sinceError = errorOnsetRef.current >= 0 ? tnow - errorOnsetRef.current : 999;
      const sinceApproval = approvalReleaseRef.current >= 0 ? tnow - approvalReleaseRef.current : 999;
      // HESITATION (B3): stamp the pending bus event onto the render clock,
      // then let the held-breath envelope ride the same flinch channel — one
      // slow dim swell, deliberately unlike the error wince or release burst.
      if (hesitationPendingRef.current) {
        hesitationOnsetRef.current = tnow;
        hesitationPendingRef.current = false;
      }
      const sinceHesitation = hesitationOnsetRef.current >= 0 ? tnow - hesitationOnsetRef.current : 999;
      let flinch = hesitationFlinch(sinceHesitation, reduce);
      let flowSurge = 0;
      if (reduce) {
        if (sinceError < 0.6) flinch = Math.max(flinch, (1 - sinceError / 0.6) * 0.4);
        if (sinceApproval < 0.6) flinch = Math.max(flinch, (1 - sinceApproval / 0.6) * 0.4);
      } else {
        if (sinceError < 0.7) {
          flinch = Math.max(flinch, Math.exp(-sinceError * 4.5) * Math.abs(Math.sin(sinceError * 22)) * 0.55);
        }
        if (sinceApproval < 0.5) {
          const a = easeOutExpo(clamp01(1 - sinceApproval / 0.5));
          flinch = Math.max(flinch, a * 0.5);
          flowSurge = a;
        }
      }
      u.uFlinch.value = flinch;
      if (flowSurge > 0 && u.uFlowSpeed) u.uFlowSpeed.value += flowSurge * 0.4; // brief flow overshoot on release
    }
  });

  return (
    <points ref={pointsRef} geometry={geometry} frustumCulled={false} renderOrder={3}
      onBeforeRender={allocateCortexLight}>
      <primitive object={material} ref={materialRef} attach="material" />
    </points>
  );
}
