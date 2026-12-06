import { CASCADE_STAGGER_MS, CONDUCTOR_PUNCTA_PER_ROOT, POINTS, POINTS_SLAB_SCALE, RETRACT_DURATION_MS, TAU, clamp01, passSurfaceRaycast, skipDelegatedSurfaceRaycast } from './materializedTabConstants';
import { POINTS_REABSORPTION_MS, POINTS_SLAB_RETRACT_MS } from '@/lib/reabsorptionTiming';
import { finishMaterializedTabRetraction, setMaterializedTabLifecycle } from '@/lib/tabStore';
import type { MaterializedTabRecord } from '@/lib/tabStore';
import { MATERIALIZATION_REACH_MS, MATERIALIZATION_UNFURL_MS } from '@/lib/materializationTiming';
import { easeInCubic, easeOutBack, easeOutExpo, flashBell, layerProgress } from '@/lib/motionEasing';
import * as THREE from 'three';
import { orientMaterializedTab } from './materializedTabOrientation';
import type { RefObject } from 'react';
import type { Camera } from '@react-three/fiber';
import type { VertebraConductorRoots } from '@/lib/vertebraConductorRoots';
import type { TurnMetabolismSnapshot } from '@/lib/turnMetabolism';
import type { OrganMaterialState } from '@/lib/organMaterialState';
import type { OutcomeImprintSnapshot } from '@/lib/outcomeImprint';
import type { MaterializedSurfacePose } from '@/lib/materializedSurfacePose';
import type { MaterializedSurfaceSkin } from '@/lib/materializedSurfaceSkin';
import type { SurfaceTheme } from '@/components/canvas/materializedTab/theme';
import type { RootState } from '@react-three/fiber';

export interface RunMaterializedTabFrameInputs {
  beadRefs: RefObject<THREE.Mesh[]>;
  bodyPostureTint: number;
  bodyRef: RefObject<THREE.Mesh | null>;
  breathRef: { value: number; } | undefined;
  camera: Camera;
  conductor: VertebraConductorRoots;
  conductorBeadRefs: RefObject<THREE.Mesh[]>;
  conductorCoreRefs: RefObject<THREE.Mesh[]>;
  conductorCurves: THREE.CatmullRomCurve3[];
  conductorPunctaRefs: RefObject<THREE.Mesh[]>;
  conductorRefs: RefObject<THREE.Mesh[]>;
  conductorSecondaryTint: THREE.Color;
  conductorTint: THREE.Color;
  curve: THREE.CatmullRomCurve3;
  curveRef: RefObject<THREE.CatmullRomCurve3 | null>;
  dimensions: { width: number; height: number; radius: number; thickness: number; htmlWidth: number; htmlHeight: number; tilt: [number, number, number]; };
  domWorkPlane: boolean;
  edgeDustRef: RefObject<THREE.ShaderMaterial | null>;
  facesCamera: boolean;
  focused: boolean;
  frameRef: RefObject<THREE.LineSegments | null>;
  gripNodeRefs: RefObject<THREE.Mesh[]>;
  hudTubeGeometryRef: RefObject<THREE.TubeGeometry | null>;
  isFocused: boolean;
  isHudTab: boolean;
  labelRef: RefObject<THREE.Object3D | null>;
  lastHudLocalRef: RefObject<THREE.Vector3 | null>;
  lastHudOriginRef: RefObject<THREE.Vector3 | null>;
  metabolism: TurnMetabolismSnapshot;
  metabolismColor: THREE.Color;
  organMaterial: OrganMaterialState;
  orientationRef: RefObject<THREE.Group | null>;
  outcome: OutcomeImprintSnapshot;
  outcomeColor: THREE.Color;
  paintedWaitingCount: number | undefined;
  pose: MaterializedSurfacePose;
  postureColor: THREE.Color;
  reducedMotion: boolean;
  rootCoreColor: THREE.Color;
  rootNodeRef: RefObject<THREE.Mesh | null>;
  skin: MaterializedSurfaceSkin;
  slabRef: RefObject<THREE.Group | null>;
  socketRef: RefObject<THREE.Mesh | null>;
  surfaceRef: RefObject<THREE.Group | null>;
  tab: MaterializedTabRecord;
  theme: SurfaceTheme;
  tubeGeometry: THREE.TubeGeometry;
  tubeRadius: number;
  tubeRef: RefObject<THREE.Mesh | null>;
  viewportWidth: number;
  waitingIndex: number;
  wholeBodyClearance: boolean;
  workspaceCount: number;
}

export function runMaterializedTabFrame(state: RootState, {
  beadRefs,
  bodyPostureTint,
  bodyRef,
  breathRef,
  camera,
  conductor,
  conductorBeadRefs,
  conductorCoreRefs,
  conductorCurves,
  conductorPunctaRefs,
  conductorRefs,
  conductorSecondaryTint,
  conductorTint,
  curve,
  curveRef,
  dimensions,
  domWorkPlane,
  edgeDustRef,
  facesCamera,
  focused,
  frameRef,
  gripNodeRefs,
  hudTubeGeometryRef,
  isFocused,
  isHudTab,
  labelRef,
  lastHudLocalRef,
  lastHudOriginRef,
  metabolism,
  metabolismColor,
  organMaterial,
  orientationRef,
  outcome,
  outcomeColor,
  paintedWaitingCount,
  pose,
  postureColor,
  reducedMotion,
  rootCoreColor,
  rootNodeRef,
  skin,
  slabRef,
  socketRef,
  surfaceRef,
  tab,
  theme,
  tubeGeometry,
  tubeRadius,
  tubeRef,
  viewportWidth,
  waitingIndex,
  wholeBodyClearance,
  workspaceCount,
}: RunMaterializedTabFrameInputs) {
  const now = performance.now();
  // The sibling return may outlive the dissolved work. Keep its record, not
  // an opaque sliver or invisible hit targets. Reopen restores this same
  // surface on its next frame; the measured DOM reader still owns visibility.
  const returnOnly = POINTS && tab.kind !== 'input' && tab.lifecycle === 'retracting'
    && now - tab.phaseStartedAt >= POINTS_SLAB_RETRACT_MS;
  if (surfaceRef.current) {
    const hidden = domWorkPlane || returnOnly;
    surfaceRef.current.visible = !hidden;
    surfaceRef.current.raycast = hidden ? skipDelegatedSurfaceRaycast : passSurfaceRaycast;
  }
  const phaseRate =
    metabolism.phase === 'error'
      ? 7.2
      : metabolism.phase === 'working'
        ? 4.4
        : metabolism.phase === 'thinking'
          ? 2.8
          : metabolism.phase === 'approval'
            ? 1.2
            : 1.8;
  const phaseWave = reducedMotion ? 0.42 : 0.78 + 0.22 * (0.5 + 0.5 * Math.sin(state.clock.elapsedTime * phaseRate));
  const surfaceExcitation = metabolism.surfaceExcitation * (isFocused ? 1 : 0.35) * phaseWave;
  const rootExcitation = metabolism.rootExcitation * (isFocused ? 1 : 0.34) * phaseWave;
  const imprintWave =
    reducedMotion || outcome.kind === 'none'
      ? 0.72
      : 0.7 +
        0.3 *
          (0.5 +
            0.5 *
              Math.sin(state.clock.elapsedTime * (outcome.kind === 'scar' ? 6.2 : outcome.kind === 'verified' ? 2.4 : 1.6)));
  const imprintFocus = tab.kind === 'input' ? 0 : isFocused ? 1 : 0.28;
  const outcomeSurfaceExcitation = outcome.surfaceGlow * imprintFocus * imprintWave;
  const outcomeRootExcitation = outcome.rootGlow * imprintFocus * imprintWave;
  const bodyMetabolismMix = organMaterial.role === 'scar' ? 0.06 : 0.2;
  const bodyOutcomeMix = organMaterial.role === 'scar' ? 0.045 : 0.14;
  const actuator = conductor.actuator;
  const actuatorPulse =
    reducedMotion || actuator.role === 'resting'
      ? 0.78
      : 0.68 + 0.32 * (0.5 + 0.5 * Math.sin(state.clock.elapsedTime * actuator.pulseRate + actuator.tension * 2.1));
  const actuatorTintMix = clamp01(
    0.34 + actuator.tension * 0.28 + rootExcitation * 0.22 + outcomeRootExcitation * 0.32,
  );

  if (reducedMotion) {
    if (tab.lifecycle === 'retracting') {
      finishMaterializedTabRetraction(tab.id, tab.retractionToken);
      return;
    }
    if (tab.lifecycle !== 'live') {
      setMaterializedTabLifecycle(tab.id, 'live', now);
    }
  }

  let reachProgress = 1;
  let slabProgress = 1;
  let liveProgress = 1;

  if (!reducedMotion) {
    const elapsed = now - tab.phaseStartedAt;
    // MULTI-FILE CASCADE (#wow): stagger the REACH by seat order so panels bloom
    // 1→2→3 — the FOCUS leads (order 0), waiting tabs follow ~110ms apart. Sequencing
    // the reach is enough: each panel then unfurls normally as its reach lands, so the
    // blooms ripple in order without dragging the unfurl. Single panels (order 0) are
    // unchanged.
    const cascadeOrder = isFocused ? 0 : Math.min((waitingIndex ?? 0) + 1, 6);
    const reachElapsed = Math.max(0, elapsed - cascadeOrder * CASCADE_STAGGER_MS);
    if (tab.lifecycle === 'reaching') {
      reachProgress = clamp01(reachElapsed / MATERIALIZATION_REACH_MS);
      slabProgress = 0;
      liveProgress = 0;
      if (reachProgress >= 1) {
        setMaterializedTabLifecycle(tab.id, 'unfurling', now);
      }
    } else if (tab.lifecycle === 'unfurling') {
      reachProgress = 1;
      slabProgress = clamp01(elapsed / MATERIALIZATION_UNFURL_MS);
      liveProgress = slabProgress;
      if (slabProgress >= 1) {
        setMaterializedTabLifecycle(tab.id, 'live', now);
      }
    } else if (tab.lifecycle === 'retracting') {
      // Points being: a slower retract so the slab visibly dissolves while the
      // reabsorption motes stream up the spine (poster phase 7).
      const retractDuration = POINTS ? POINTS_SLAB_RETRACT_MS : RETRACT_DURATION_MS;
      const retractProgress = clamp01(elapsed / retractDuration);
      reachProgress = 1 - retractProgress;
      slabProgress = 1 - retractProgress;
      liveProgress = 1 - retractProgress;
      // Work return particles are siblings owned by the same tab record.
      // Keep that record until their existing trip finishes; the slab still
      // dissolves on its original timeline, and primary Close is immediate.
      // Input has no return particles in MaterializationLayer; retain its
      // prior lifetime. Reduced motion already retires above without travel.
      const retirementDuration = POINTS && tab.kind !== 'input' ? POINTS_REABSORPTION_MS : retractDuration;
      if (elapsed >= retirementDuration) {
        finishMaterializedTabRetraction(tab.id, tab.retractionToken);
        return;
      }
    }
  }

  if (edgeDustRef.current) {
    edgeDustRef.current.uniforms.uGain.value = clamp01(slabProgress);
    // R3F may copy uniform descriptors, so update the mounted material.
    edgeDustRef.current.uniforms.uBreath.value = reducedMotion ? 0.5 : breathRef?.value ?? 0.5;
  }

  const nerveReveal = Math.max(easeOutExpo(reachProgress), 0.03);
  if (tubeRef.current) {
    const geometry = tubeRef.current.geometry;
    const drawCount = geometry.getIndex()?.count ?? geometry.getAttribute('position').count;
    // BLOOM (#wow): the nerve LUNGES from the vertebra and DECELERATES into the
    // anchor (ease-out), instead of extending at a constant linear rate — so the
    // fiber reaches, lands, and the panel blooms FROM that contact.
    geometry.setDrawRange(0, Math.max(2, Math.floor(drawCount * nerveReveal)));
    const mat = tubeRef.current.material as THREE.MeshStandardMaterial;
    mat.color.copy(theme.reach).lerp(theme.live, liveProgress).lerp(metabolismColor, surfaceExcitation * 0.28);
    mat.emissive.copy(theme.reach).lerp(theme.live, liveProgress).lerp(metabolismColor, surfaceExcitation * 0.44);
    // Points being: brighten the umbilical so it reads as a bright cord (poster).
    const workspaceFeed = tab.kind === 'input' ? 1 : POINTS ? 0.72 : 0.38;
    mat.color.lerp(outcomeColor, outcomeSurfaceExcitation * 0.26);
    mat.emissive.lerp(outcomeColor, outcomeSurfaceExcitation * 0.36);
    mat.color.lerp(postureColor, bodyPostureTint);
    mat.emissive.lerp(postureColor, bodyPostureTint);
    mat.emissiveIntensity =
      (tab.kind === 'input' ? 1.1 : 0.64 + liveProgress * 0.38) *
      pose.tubeOpacity *
      workspaceFeed *
      (1 + surfaceExcitation * 0.62 + outcomeSurfaceExcitation * 0.42);
    mat.opacity = Math.min(
      0.98,
      (0.3 + Math.max(reachProgress, slabProgress) * 0.64) *
        pose.tubeOpacity *
        workspaceFeed *
        (1 + surfaceExcitation * 0.28 + outcomeSurfaceExcitation * 0.22),
    );
  }

  conductorRefs.current.forEach((mesh, index) => {
    if (!mesh) return;
    const root = conductor.roots[index];
    if (!root) return;
    const geometry = mesh.geometry;
    const drawCount = geometry.getIndex()?.count ?? geometry.getAttribute('position').count;
    geometry.setDrawRange(0, Math.max(2, Math.floor(drawCount * Math.max(reachProgress, 0.03))));
    const mat = mesh.material as THREE.MeshBasicMaterial;
    mat.color
      .copy(theme.reach)
      .lerp(conductorSecondaryTint, root.textureMix)
      .lerp(conductorTint, actuatorTintMix)
      .lerp(metabolismColor, rootExcitation * 0.28);
    mat.color.lerp(outcomeColor, outcomeRootExcitation * 0.72);
    mat.opacity = Math.min(
      0.48,
      root.opacity *
        pose.tubeOpacity *
        organMaterial.tissue.rootGripGain *
        (0.24 + Math.max(reachProgress, slabProgress) * 0.76) *
        (0.86 + actuatorPulse * 0.24 + rootExcitation * 0.45 + outcomeRootExcitation * 0.42),
    );
  });

  conductorCoreRefs.current.forEach((mesh, index) => {
    if (!mesh) return;
    const root = conductor.roots[index];
    if (!root) return;
    const geometry = mesh.geometry;
    const drawCount = geometry.getIndex()?.count ?? geometry.getAttribute('position').count;
    geometry.setDrawRange(0, Math.max(2, Math.floor(drawCount * Math.max(reachProgress, 0.03))));
    const mat = mesh.material as THREE.MeshStandardMaterial;
    mat.color.copy(rootCoreColor).lerp(conductorTint, 0.08 + root.textureMix * 0.18);
    mat.emissive.copy(conductorSecondaryTint).lerp(conductorTint, 0.62);
    mat.emissiveIntensity =
      Math.min(0.72, 0.1 + root.tension * 0.24 + rootExcitation * 0.32 + outcomeRootExcitation * 0.28) *
      organMaterial.tissue.rootGripGain *
      pose.tubeOpacity *
      (0.74 + actuatorPulse * 0.26);
    mat.opacity = Math.min(
      0.36,
      root.opacity *
        pose.tubeOpacity *
        (0.44 + Math.max(reachProgress, slabProgress) * 0.42) *
        (0.8 + root.stiffness * 0.22),
    );
  });

  if (rootNodeRef.current) {
    const mat = rootNodeRef.current.material as THREE.MeshBasicMaterial;
    mat.color.copy(conductorTint).lerp(conductorSecondaryTint, 0.16);
    mat.opacity = Math.min(
      0.52,
      conductor.nodeOpacity * pose.tubeOpacity * organMaterial.tissue.rootGripGain * (0.74 + actuatorPulse * 0.32),
    );
    rootNodeRef.current.scale.setScalar(0.76 + actuator.tension * 0.36 + actuatorPulse * 0.1);
  }

  gripNodeRefs.current.forEach((node, index) => {
    if (!node) return;
    const root = conductor.roots[index];
    if (!root) return;
    const mat = node.material as THREE.MeshBasicMaterial;
    mat.color.copy(conductorTint).lerp(conductorSecondaryTint, root.textureMix * 0.38);
    mat.opacity = Math.min(
      0.58,
      conductor.nodeOpacity * pose.tubeOpacity * organMaterial.tissue.rootGripGain * 0.86 * (0.72 + actuatorPulse * 0.36),
    );
    node.scale.setScalar(root.clampScale * (0.84 + actuatorPulse * 0.08));
  });

  const slabT =
    tab.lifecycle === 'reaching' || tab.lifecycle === 'retracting'
      ? clamp01(Math.max(reachProgress, 0.04))
      : 1;

  // orientationRef carries the slab POSITION *and* the optional camera-facing, so
  // the tab rotates IN PLACE at the umbilical endpoint. (Facing the camera by
  // rotating a group parked at the origin swung the offset slab OFF the nerve —
  // the visible gap.) No scale on this node = no shear; slabRef does scale only.
  // The umbilical ends at the same point, so the nerve stays plugged in as the
  // tab turns to face you.
  let backgroundFitScale = 1;
  backgroundFitScale = orientMaterializedTab({
    camera,
    curve,
    curveRef,
    dimensions,
    facesCamera,
    focused,
    hudTubeGeometryRef,
    isFocused,
    isHudTab,
    lastHudLocalRef,
    lastHudOriginRef,
    nerveReveal,
    orientationRef,
    paintedWaitingCount,
    pose,
    reducedMotion,
    slabT,
    socketRef,
    state,
    tab,
    tubeGeometry,
    tubeRadius,
    tubeRef,
    viewportWidth,
    waitingIndex,
    wholeBodyClearance,
    workspaceCount,
  }, backgroundFitScale);

  if (slabRef.current) {
    const s = pose.scale * POINTS_SLAB_SCALE * backgroundFitScale;
    if (tab.lifecycle === 'retracting') {
      // DISMISS / SETTLE (#wow signature 5): the being DRINKS the panel back — a quick
      // anticipation PUFF, then Y folds shut FIRST on an accelerating ease-IN (the
      // membrane closing), x/z trailing a beat behind, so the slab collapses to a
      // horizontal sliver that's sucked up the cord (handing into the reabsorption
      // inhale). Asymmetric ease-IN, not the old symmetric smoothstep. (slabProgress 1→0.)
      const rp = clamp01(1 - slabProgress); // retract progress 0→1
      const puff = 1 + 0.05 * flashBell(clamp01(rp / 0.14), 0.5); // brief inhale before the pull
      const yShut = 1 - easeInCubic(clamp01(rp / 0.74)); // Y collapses first (gone by ~0.74)
      const xzShut = 1 - easeInCubic(clamp01((rp - 0.16) / 0.84)); // x/z trail a beat behind
      slabRef.current.scale.set(
        (0.74 + xzShut * 0.26) * s * puff,
        Math.max(0.01, yShut) * s * puff,
        (0.7 + xzShut * 0.3) * s * puff,
      );
    } else {
      // BLOOM (#wow): the screen POWERS ON — Y unfurls FIRST with an easeOutBack
      // overshoot-catch (a membrane opening that settles to 1.0), x/z trail a beat
      // behind on an ease-out. Replaces the symmetric smoothstep cross-dissolve.
      const yBloom = easeOutBack(slabProgress, 1.1); // ~1.04 catch, settles to exactly 1
      const xzBloom = layerProgress(slabProgress, 0.12);
      slabRef.current.scale.set(
        (0.74 + xzBloom * 0.26) * s,
        Math.max(0.06, yBloom) * s, // born from a thin sliver, not a point
        (0.7 + xzBloom * 0.3) * s,
      );
    }
  }

  if (bodyRef.current) {
    const mat = bodyRef.current.material as THREE.MeshStandardMaterial;
    mat.opacity =
      (skin.bodyBaseOpacity + slabProgress * (skin.bodyLiveOpacity - skin.bodyBaseOpacity)) *
      pose.opacity *
      organMaterial.tissue.bodyOpacityScale;
    mat.roughness = organMaterial.tissue.roughness;
    mat.metalness = organMaterial.tissue.metalness;
    if (tab.kind === 'approval') {
      mat.emissive.copy(theme.frame).lerp(metabolismColor, surfaceExcitation * 0.18);
      mat.emissive.lerp(outcomeColor, outcomeSurfaceExcitation * (organMaterial.role === 'scar' ? 0.04 : 0.12));
      mat.emissive.lerp(postureColor, bodyPostureTint);
      mat.emissiveIntensity =
        skin.emissiveIntensity *
        (0.55 + slabProgress * 0.45) *
        pose.opacity *
        organMaterial.tissue.emissiveGain *
        (1 + surfaceExcitation * 0.14 + outcomeSurfaceExcitation * 0.12);
    } else {
      if (tab.kind === 'input') {
        mat.emissive.copy(theme.reach).lerp(theme.live, liveProgress * 0.9).lerp(metabolismColor, surfaceExcitation * 0.18);
      } else {
        mat.emissive.copy(theme.frame).lerp(metabolismColor, surfaceExcitation * bodyMetabolismMix);
      }
      mat.emissive.lerp(outcomeColor, outcomeSurfaceExcitation * bodyOutcomeMix);
      mat.emissive.lerp(postureColor, bodyPostureTint);
      mat.emissiveIntensity =
        skin.emissiveIntensity *
        (0.55 + slabProgress * 0.45) *
        pose.opacity *
        organMaterial.tissue.emissiveGain *
        (1 + surfaceExcitation * 0.14 + outcomeSurfaceExcitation * 0.12);
    }
    // Points being: read as DARK near-black GLASS (not a heavy teal fill). The
    // APPROVAL gate gets a MORE SOLID backing — it's the decision surface, the diff
    // must read crisply without the willow/cauda bleeding through it.
    if (POINTS) {
      mat.opacity *= tab.kind === 'approval' ? 0.9 : 0.42;
      mat.emissiveIntensity *= 0.22;
      mat.roughness = 0.12;
      mat.metalness = 0.3;
    }
  }

  if (frameRef.current) {
    const mat = frameRef.current.material as THREE.LineBasicMaterial;
    mat.color.copy(theme.frame).lerp(metabolismColor, surfaceExcitation * 0.22);
    mat.color.lerp(outcomeColor, outcomeSurfaceExcitation * 0.42);
    mat.opacity =
      (skin.frameBaseOpacity + slabProgress * (skin.frameLiveOpacity - skin.frameBaseOpacity)) *
      organMaterial.tissue.frameOpacityScale *
      pose.opacity *
      (1 + surfaceExcitation * 0.42 + outcomeSurfaceExcitation * 0.46);
    // Points being: a softened membrane RIM that carries state (polish #2/#4 +
    // #6). Not a uniform neon frame — the focused/active surface holds a brighter
    // rim than the waiting ones (hierarchy: the dominant work surface reads), and
    // the rim warms from cyan toward the live work/outcome tint so the EDGE
    // conducts state too, not just the beads.
    if (POINTS) {
      mat.color.set('#7bf5fb')
        .lerp(metabolismColor, surfaceExcitation * 0.34)
        .lerp(outcomeColor, outcomeSurfaceExcitation * 0.4);
      const rimCeil = isFocused ? 0.7 : 0.44;
      mat.opacity = Math.min(rimCeil, mat.opacity * 2.1 + 0.2);
      // DISMISS flick (#wow 5): the rim FLARES as the being starts to drink the panel
      // back (first ~20% of the retract), then fades with the collapse.
      if (tab.lifecycle === 'retracting') {
        const rp = clamp01(1 - slabProgress);
        mat.opacity = Math.min(0.95, mat.opacity + flashBell(clamp01(rp / 0.2), 0.4) * 0.5);
      }
    }
  }

  // Vertebra seating (#5): the seat that holds the ACTIVE tab glows brighter,
  // breathes, and swells — "the active vertebra pulls its surface forward" —
  // while waiting vertebrae stay dim, so the trace spine -> vertebra -> surface
  // reads. The seat carries the tab's live metabolism/outcome colour.
  if (socketRef.current) {
    const mat = socketRef.current.material as THREE.MeshBasicMaterial;
    mat.color.copy(metabolismColor).lerp(outcomeColor, outcomeSurfaceExcitation * 0.5);
    const breathe = reducedMotion ? 0.5 : 0.5 + 0.5 * Math.sin(state.clock.elapsedTime * 2.1);
    const base = isFocused ? 0.95 : 0.4;
    // BLOOM (#wow): a one-shot socket FLASH on the reach->unfurl handoff — the
    // vertebra REACTS to the nerve's contact and the panel blooms from it (a
    // 0->1->0 bell over ~180ms at the instant unfurling begins).
    const socketFlash =
      reducedMotion || tab.lifecycle !== 'unfurling'
        ? 0
        : flashBell(clamp01((now - tab.phaseStartedAt) / 180), 0.32);
    mat.opacity = Math.min(
      1,
      base * pose.opacity * (0.7 + slabProgress * 0.3) * (1 + surfaceExcitation * 0.3) *
        (isFocused ? 0.86 + 0.14 * breathe : 1) *
        (1 + socketFlash * 0.9),
    );
    socketRef.current.scale.setScalar(
      (isFocused ? 1.15 + breathe * 0.12 : 0.68) * (0.9 + slabProgress * 0.2) * (1 + socketFlash * 0.32),
    );
  }

  if (labelRef.current) {
    labelRef.current.scale.setScalar(0.96 + slabProgress * 0.04);
  }

  // WORKING (poster phase 6): "live state flows through the nerves" — the
  // umbilical beads RACE faster while the being works (surfaceExcitation is the
  // metabolic working signal), accentuated on the single points-mode cord.
  const beadFlowSpeed = 0.28 + surfaceExcitation * (POINTS ? 0.7 : 0.4);
  const beadTravel = (state.clock.elapsedTime * beadFlowSpeed) % 1;
  beadRefs.current.forEach((bead, index) => {
    if (!bead) return;
    const tRaw = (beadTravel + index * 0.19) % 1;
    // REABSORPTION coherence (#wow signature 3): while RETRACTING, the umbilical beads
    // flow back UP toward the spine (slab→spine) so the cord's visible energy AGREES
    // with the brain's inhale band climbing the spine, instead of contradicting it.
    const t = clamp01(tab.lifecycle === 'retracting' ? 1 - tRaw : tRaw);
    const pathT = clamp01(0.08 + t * 0.84 * Math.max(reachProgress, 0.24));
    bead.position.copy((curveRef.current ?? curve).getPointAt(pathT));
    // Beads read as a visible pulse train conducting work down the nerve (#6) —
    // larger so the state they carry (colour + speed) is legible, not decorative.
    bead.scale.setScalar(tab.kind === 'input' ? 0.42 + liveProgress * 0.54 : 0.4 + liveProgress * 0.46);
    const mat = bead.material as THREE.MeshBasicMaterial;
    mat.color.copy(theme.reach).lerp(theme.live, liveProgress).lerp(metabolismColor, surfaceExcitation * 0.45);
    mat.color.lerp(outcomeColor, outcomeSurfaceExcitation * 0.42);
    mat.opacity = Math.min(
      0.96,
      (0.24 + liveProgress * 0.68) *
        pose.tubeOpacity *
        (tab.kind === 'input' ? 1 : POINTS ? 0.7 : 0.46) *
        (1 + surfaceExcitation * 0.5 + outcomeSurfaceExcitation * 0.42),
    );
  });

  conductorBeadRefs.current.forEach((bead, index) => {
    if (!bead || conductorCurves.length === 0) return;
    const rootIndex = index % conductorCurves.length;
    const root = conductor.roots[rootIndex];
    const rootCurve = conductorCurves[rootIndex];
    if (!root || !rootCurve) return;
    const t = reducedMotion ? 0.86 : (state.clock.elapsedTime * Math.max(root.beadSpeed, 0.03) + root.beadOffset) % 1;
    const flowT =
      root.flow === 'return'
        ? 1 - t
        : root.flow === 'bidirectional'
          ? 0.5 + 0.46 * Math.sin(t * TAU + root.beadOffset * TAU)
          : t;
    const pathT = clamp01(0.08 + clamp01(flowT) * 0.84 * Math.max(reachProgress, 0.25));
    bead.position.copy(rootCurve.getPointAt(pathT));
    bead.scale.setScalar((0.3 + root.tension * 0.16 + liveProgress * (isFocused ? 0.5 : 0.22)) * (0.88 + actuatorPulse * 0.16));
    const mat = bead.material as THREE.MeshBasicMaterial;
    mat.color
      .copy(theme.reach)
      .lerp(conductorSecondaryTint, root.textureMix * 0.8)
      .lerp(conductorTint, 0.54 + root.tension * 0.28)
      .lerp(metabolismColor, rootExcitation * 0.32);
    mat.color.lerp(outcomeColor, outcomeRootExcitation * 0.76);
    mat.opacity = Math.min(
      0.62,
      root.opacity *
        pose.tubeOpacity *
        organMaterial.tissue.rootGripGain *
        (0.42 + liveProgress * 0.36) *
        (0.86 + actuatorPulse * 0.28 + rootExcitation * 0.55 + outcomeRootExcitation * 0.5),
    );
  });

  conductorPunctaRefs.current.forEach((punctum, index) => {
    if (!punctum || conductorCurves.length === 0) return;
    const rootIndex = Math.floor(index / CONDUCTOR_PUNCTA_PER_ROOT);
    const punctaIndex = index % CONDUCTOR_PUNCTA_PER_ROOT;
    const root = conductor.roots[rootIndex];
    const rootCurve = conductorCurves[rootIndex];
    if (!root || !rootCurve) return;

    const base = (punctaIndex + 1) / (CONDUCTOR_PUNCTA_PER_ROOT + 1);
    const drift =
      reducedMotion || root.role === 'holding'
        ? 0
        : Math.sin(state.clock.elapsedTime * (root.beadSpeed * 2.3 + 0.18) + root.beadOffset * TAU + punctaIndex) * 0.045;
    const direction = root.flow === 'return' ? -1 : 1;
    const pathT = clamp01(0.08 + clamp01(base + drift * direction) * 0.84 * Math.max(reachProgress, 0.25));
    punctum.position.copy(rootCurve.getPointAt(pathT));
    punctum.scale.setScalar(
      (0.36 + root.textureMix * 0.58 + root.tension * 0.28) *
        (0.78 + actuatorPulse * 0.26) *
        (root.role === 'sensing' ? 0.72 : 1),
    );
    const mat = punctum.material as THREE.MeshBasicMaterial;
    mat.color
      .copy(theme.reach)
      .lerp(conductorSecondaryTint, root.textureMix)
      .lerp(conductorTint, 0.46 + root.tension * 0.26)
      .lerp(metabolismColor, rootExcitation * 0.24)
      .lerp(outcomeColor, outcomeRootExcitation * 0.62);
    mat.opacity = Math.min(
      root.role === 'sensing' ? 0.32 : 0.58,
      root.opacity *
        pose.tubeOpacity *
        organMaterial.tissue.rootGripGain *
        (0.64 + actuatorPulse * 0.34) *
        (0.82 + root.tension * 0.22 + rootExcitation * 0.4 + outcomeRootExcitation * 0.38),
    );
  });
}
