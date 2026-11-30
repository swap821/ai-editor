/**
 * SuperbrainReactiveEffects — product-only 3D reactions to the GAGOS agent loop.
 *
 * This component is injected into <WorkspaceCanvas> from SuperbrainApp.jsx, so it
 * shares the same R3F context as the being but lives outside the ported lab files.
 * It adds:
 *   - cloud_route  → jagged lightning arc up the spine
 *   - semantic verification  → aurora bloom around the cortex
 *   - semantic worker posture → bounded motes at vertebra seats
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { subscribeSwarmHUD } from '../superbrain/lib/swarmHUDStore';
import { subscribeCognition } from '../superbrain/lib/cognitionBus';
import { getKnownTrails } from '../superbrain/lib/aiosAdapter';
import {
  copyBodyGroupWorldMatrix,
  fuseSpinePoint,
  getBrainDockScale,
  getCortexAnchor,
} from '../superbrain/lib/spineFusionBus';
import { SEGMENT_ANCHORS } from '../superbrain/lib/spineAnatomy';
import { deriveAnatomicalConductor } from '../superbrain/lib/anatomicalConductor';
import { deriveLivingOrchestration } from '../superbrain/lib/livingOrchestrator';
import { useTabStore } from '../superbrain/lib/tabStore';
import { useQualityTier } from '../superbrain/components/QualityTierProvider';
import { getAuroraState, setAuroraIntensity, subscribeAurora } from './verifyAuroraBridge';
import { getSpineFlashState, subscribeSpineFlash } from './spineFlashBridge';
import { useBeingPresentation } from '../livingMirror/being/useBeingPresentation';
import { deriveSemanticEffectTransition, pruneExpiredWorkerMotes } from '../livingMirror/being/semanticEffects';
import { derivePhysicalSnapshot } from '../livingMirror/being/physicalSnapshot';
import { derivePhysicalMaterialization } from '../livingMirror/being/physicalMaterialization';
import { useReducedMotion } from '../superbrain/lib/reducedMotion';
import { updateLineGeometryPoints } from './lineGeometry';
import { createComposerFrameDrawCallSampler, recordFrontendSceneDiagnostic } from '../livingMirror/observability/frontendMetrics';
import { CORTEX_COMPOSER_INTAKE_LOCAL, deriveCortexAttentionPaths } from './cortexAttentionPaths';
import {
  copyBodyGroupPoseMatrix,
  createCortexEffectFrame,
  copyCortexEffectFrame,
} from './bodyEffectsFrame';
import { reconcileWorkerSeats } from './workerSeatRegistry';
import {
  providerColor,
  providerThickness,
  jaggedArc,
  seatForIndex,
  MAX_LIGHTNINGS,
  MAX_MOTES,
  MAX_TERMINAL_WORKER_EXPIRIES,
  SPINE_FLASH_DURATION_S,
  CONDUCTOR_COLORS,
  CORTEX_POSTURE_COLORS,
  MEMORY_LAYER_COLORS,
  VERIFICATION_FIELD_COLORS,
  anchorWorldPosition,
  FLASH_POINT_COUNT,
  sampleWorldPositionInto,
  beadPointsForProgressInto,
} from './superbrainReactiveHelpers';
import { SuperbrainReactiveScene } from './SuperbrainReactiveScene';

/**
 * @param {{ presentationOverride?: import('../livingMirror/being/semanticKernel').BeingPresentation | null,
 *   physicalOverride?: import('../livingMirror/being/physicalSnapshot').PhysicalSnapshot | null,
 *   tabSnapshotOverride?: import('../superbrain/lib/tabStore').TabSnapshot | null,
 *   inputAttentionActive?: boolean }} [props]
 */
export default function SuperbrainReactiveEffects({ presentationOverride = null, physicalOverride = null, tabSnapshotOverride = null, inputAttentionActive = false } = {}) {
  const liveBeing = useBeingPresentation();
  // The override is a development/test inspection seam only. Production uses
  // the live presentation projection; the gallery never mutates a store or
  // claims that a fixture represents backend truth.
  const being = presentationOverride ?? liveBeing;
  const physical = useMemo(
    () => physicalOverride ?? derivePhysicalSnapshot(being),
    [being, physicalOverride],
  );
  const { tier } = useQualityTier();
  const storedTabSnapshot = useTabStore();
  // Deterministic, render-only fixtures let the dev gallery exercise a whole
  // body-to-seat posture without writing the live tab or mirror stores.
  const { tabs, focusId, attention, panels = [] } = tabSnapshotOverride ?? storedTabSnapshot;
  const orchestration = useMemo(
    () => deriveLivingOrchestration({ tabs, focusId, attention }),
    [tabs, focusId, attention],
  );
  // A permission decision is the being's current point of attention even when
  // the underlying work tab remains the keyboard/workspace focus. Keep those
  // identities separate: the body may turn toward the held approval surface
  // without stealing focus from the work the operator is reviewing.
  const heldApprovalSeat = physical.membrane.state === 'held'
    ? tabs.find((tab) => tab.kind === 'approval'
      && tab.lifecycle !== 'retracting'
      && Number.isInteger(tab.seatIndex)
      && tab.seatIndex >= 0
      && tab.seatIndex < SEGMENT_ANCHORS.length)?.seatIndex ?? null
    : null;
  // A live decision without a free seat is still held, but must not borrow
  // the selected result's physical anchor for its visual attention path.
  const unseatedApproval = physical.membrane.state === 'held' && tabs.some((tab) =>
    tab.kind === 'approval' && tab.lifecycle !== 'retracting' && tab.seatIndex === null);
  const attentionOrchestration = useMemo(
    () => heldApprovalSeat === null
      ? orchestration
      : { ...orchestration, activeSeatIndex: heldApprovalSeat },
    [heldApprovalSeat, orchestration],
  );
  const conductor = useMemo(
    () => deriveAnatomicalConductor({ tabs, orchestration: attentionOrchestration }),
    [tabs, attentionOrchestration],
  );
  const conductorPathPoints = useMemo(
    () => unseatedApproval ? [] : conductor.conductingSeatIndexes.map((seatIndex) => anchorWorldPosition(seatIndex)),
    [conductor.conductingSeatIndexes, unseatedApproval],
  );
  const conductorSeatSignals = useMemo(
    () => conductor.vertebrae.filter((signal) => signal.role !== 'idle'),
    [conductor.vertebrae],
  );
  const physicalSurfaces = useMemo(
    () => derivePhysicalMaterialization({ tabs, conductor, focusId }),
    [tabs, conductor, focusId],
  );
  const physicalSurfaceBySeat = useMemo(
    () => new Map(
      physicalSurfaces
        .filter((surface) => typeof surface.seatIndex === 'number')
        .map((surface) => [surface.seatIndex, surface]),
    ),
    [physicalSurfaces],
  );
  const actionPresentationStopped = physical.membrane.state === 'stopped';
  const coherenceSemantics = physical.coherencePhysics;
  const reducedMotion = useReducedMotion();
  const [lightnings, setLightnings] = useState([]);
  const [motes, setMotes] = useState({});
  const [stigmergyTrails, setStigmergyTrails] = useState(() => [...(getKnownTrails() || [])]);
  const motesRef = useRef({});
  const [aurora, setAurora] = useState(getAuroraState);
  const [spineFlash, setSpineFlash] = useState(getSpineFlashState);
  const lastCloudIndices = useRef(new Set());
  const moteNodesRef = useRef({});
  const branchLineNodesRef = useRef({});
  const branchScratchRef = useRef({});
  const moteAnglesRef = useRef({});
  // Keep a product-owned mutable animation snapshot. The bridge state is
  // replaced on event boundaries; the frame loop must not spread a new object
  // on every tick just to decay intensity.
  const auroraAnimationRef = useRef({ ...getAuroraState() });
  const auroraMeshRef = useRef(null);
  const auroraMaterialRef = useRef(null);
  const spineFlashAnimationRef = useRef(getSpineFlashState());
  const spineFlashElapsedRef = useRef(0);
  const spineFlashLineRef = useRef(null);
  const spineFlashBeadRef = useRef(null);
  const spineFlashScratchRef = useRef(null);
  const sceneDiagnosticElapsedRef = useRef(0);
  const rendererInfoRef = useRef(null);
  const composerDrawCallSamplerRef = useRef(null);
  if (spineFlashScratchRef.current === null) {
    spineFlashScratchRef.current = {
      points: Array.from({ length: FLASH_POINT_COUNT }, () => new THREE.Vector3()),
      start: new THREE.Vector3(),
      end: new THREE.Vector3(),
      sample: new THREE.Vector3(),
    };
  }
  const previousBeingRef = useRef(null);
  const terminalWorkerExpiryRef = useRef(new Map());
  const semanticPulseRef = useRef(0);
  const semanticPulseMeshRef = useRef(null);
  const semanticPulseMaterialRef = useRef(null);
  const actionPresentationStoppedRef = useRef(actionPresentationStopped);
  const reducedMotionRef = useRef(reducedMotion);
  const coherenceSemanticsRef = useRef(coherenceSemantics);

  useEffect(() => () => {
    composerDrawCallSamplerRef.current?.dispose();
    composerDrawCallSamplerRef.current = null;
    rendererInfoRef.current = null;
  }, []);

  useEffect(() => {
    actionPresentationStoppedRef.current = actionPresentationStopped;
  }, [actionPresentationStopped]);

  useEffect(() => {
    reducedMotionRef.current = reducedMotion;
  }, [reducedMotion]);

  useEffect(() => {
    coherenceSemanticsRef.current = coherenceSemantics;
  }, [coherenceSemantics]);

  // The presentation kernel is the source for semantic organism cues in this
  // product-owned R3F seam. Raw buses remain available to evidence-specific
  // projections, but posture transitions do not branch on event strings here.
  useEffect(() => {
    const transition = deriveSemanticEffectTransition(previousBeingRef.current, being);
    previousBeingRef.current = being;
    if (!actionPresentationStopped && !reducedMotion && transition.actionPulse) semanticPulseRef.current = Math.max(semanticPulseRef.current, 0.72);
    if (!actionPresentationStopped && !reducedMotion && transition.enteredSignals.includes('verification-pass')) setAuroraIntensity(1, 'pass');
    if (!actionPresentationStopped && !reducedMotion && transition.enteredSignals.includes('verification-fail')) setAuroraIntensity(1, 'fail');
  }, [actionPresentationStopped, being, reducedMotion]);

  useEffect(() => {
    if (!actionPresentationStopped) return;
    // Stop is a presentation boundary: remove transient action effects and
    // freeze their local bridges while preserving workers and evidence trails.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the stop boundary must synchronously clear an already-mounted transient.
    setLightnings([]);
    setAuroraIntensity(0, 'caution');
    setSpineFlash({ intensity: 0, progress: 1 });
    spineFlashAnimationRef.current = { intensity: 0, progress: 1 };
    spineFlashElapsedRef.current = SPINE_FLASH_DURATION_S;
    semanticPulseRef.current = 0;
  }, [actionPresentationStopped]);

  useEffect(() => {
    if (!reducedMotion) return;
    // Reduced motion keeps the measured state and DOM explanation, but drops
    // product-owned travel, bloom, and pulse effects. The underlying canvas
    // receives the same preference through its existing shared store; this
    // seam must not reintroduce motion around it.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- clear already-mounted transient effects at the preference boundary.
    setLightnings([]);
    setAuroraIntensity(0, 'caution');
    setSpineFlash({ intensity: 0, progress: 1 });
    spineFlashAnimationRef.current = { intensity: 0, progress: 1 };
    spineFlashElapsedRef.current = SPINE_FLASH_DURATION_S;
    semanticPulseRef.current = 0;
  }, [reducedMotion]);

  useEffect(() => {
    // Sync local React state with the product-only aurora bridge so the
    // sphere mounts/unmounts and animates correctly.
    const unsub = subscribeAurora((next) => {
      auroraAnimationRef.current.intensity = next.intensity;
      auroraAnimationRef.current.verdict = next.verdict;
      setAurora(next);
    });
    return unsub;
  }, []);

  useEffect(() => {
    // Sync local React state with the product-only spine-flash bridge.
    const unsub = subscribeSpineFlash((next) => {
      spineFlashAnimationRef.current = next;
      if (reducedMotionRef.current) {
        setSpineFlash({ intensity: 0, progress: 1 });
        spineFlashAnimationRef.current = { intensity: 0, progress: 1 };
        spineFlashElapsedRef.current = SPINE_FLASH_DURATION_S;
        return;
      }
      if (next.intensity > 0) spineFlashElapsedRef.current = 0;
      setSpineFlash(next);
    });
    return unsub;
  }, []);

  useEffect(() => {
    // Cloud-route lightning.
    const unsubSwarm = subscribeSwarmHUD((state) => {
      const current = new Set(state.cloudIndices);
      if (actionPresentationStoppedRef.current || reducedMotionRef.current) {
        lastCloudIndices.current = current;
        return;
      }
      const added = [...current].filter((i) => !lastCloudIndices.current.has(i));
      if (added.length > 0) {
        setLightnings((prev) => {
          const next = [...prev];
          for (const idx of added) {
            const seat = seatForIndex(idx);
            const raw = SEGMENT_ANCHORS[seat];
            const fused = new THREE.Vector3(...fuseSpinePoint([raw.x, raw.y, raw.z]));
            const dockScale = getBrainDockScale();
            const start = fused.clone().multiplyScalar(dockScale);
            const end = start.clone().add(new THREE.Vector3(0.35, 0.55, 0.25));
            next.push({
              id: `${Date.now()}-${idx}`,
              points: jaggedArc(start, end),
              color: providerColor(state.provider ?? 'default'),
              thickness: providerThickness(state.provider ?? 'default'),
              born: performance.now(),
            });
          }
          return next.slice(-MAX_LIGHTNINGS);
        });
      }
      lastCloudIndices.current = current;
    });

    // Verify-pass aurora and Stigmergy trails/scars updates.
    // getKnownTrails might return the same array reference so we spread.
    const unsubCognition = subscribeCognition((event) => {
      if (event.type === 'telemetry') {
        setStigmergyTrails([...(getKnownTrails() || [])]);
      }
    });

    return () => {
      unsubSwarm();
      unsubCognition();
    };
  }, []);

  // Temporary worker motes are keyed by admitted identity so roster changes do
  // not transfer a worker's seat, orbit, or pooled scene nodes to another.
  // Terminal states get a short visual reabsorption window.
  useEffect(() => {
    const branches = physical.branches;
    const now = performance.now();
    setMotes((prev) => {
      const next = Object.create(null);
      const assignments = reconcileWorkerSeats(
        Object.entries(prev).map(([workerId, mote]) => ({ workerId, seat: mote.seat })),
        branches.map((branch) => branch.workerId),
        MAX_MOTES,
      );
      const seatByWorkerId = new Map(assignments.map(({ workerId, seat }) => [workerId, seat]));
      branches.slice(0, MAX_MOTES).forEach((branch) => {
        const { visual: visualState, terminal } = branch;
        const { workerId } = branch;
        const key = workerId;
        const existing = prev[key];
        if (!terminal) terminalWorkerExpiryRef.current.delete(key);
        const rememberedTerminalAt = terminalWorkerExpiryRef.current.get(key) ?? null;
        const terminalAt = existing?.terminalAt ?? rememberedTerminalAt ?? (terminal ? now : null);
        if (terminal && terminalAt !== null && !terminalWorkerExpiryRef.current.has(key)) {
          terminalWorkerExpiryRef.current.set(key, terminalAt);
          while (terminalWorkerExpiryRef.current.size > MAX_TERMINAL_WORKER_EXPIRIES) {
            const oldestWorkerId = terminalWorkerExpiryRef.current.keys().next().value;
            terminalWorkerExpiryRef.current.delete(oldestWorkerId);
          }
        }
        if (terminalAt !== null && now - terminalAt >= 1600) return;
        const seat = seatByWorkerId.get(key);
        if (seat === undefined) return;
        const raw = SEGMENT_ANCHORS[seat];
        const fused = existing?.origin ?? new THREE.Vector3(...fuseSpinePoint([raw.x, raw.y, raw.z]));
        const angle = existing?.angle ?? Math.random() * Math.PI * 2;
        next[key] = {
          seat,
          origin: fused,
          angle,
          speed: existing?.speed ?? 0.5 + Math.random() * 0.4,
          radius: existing?.radius ?? 0.18 + Math.random() * 0.06,
          visualState,
          terminalAt,
        };
        moteAnglesRef.current[key] = angle;
      });
      for (const key of Object.keys(moteAnglesRef.current)) {
        if (!next[key]) delete moteAnglesRef.current[key];
      }
      return Object.fromEntries(Object.entries(next).slice(0, MAX_MOTES));
    });
  }, [physical]);

  // Expire transient effects on a coarse timer. Their visual movement is
  // handled by refs below; React only reconciles lifecycle changes, never each
  // rendered frame.
  useEffect(() => {
    if (lightnings.length === 0) return undefined;
    const timer = window.setInterval(() => {
      const now = performance.now();
      setLightnings((prev) => {
        const next = prev.filter((lightning) => now - lightning.born < 900);
        return next.length === prev.length ? prev : next;
      });
    }, 100);
    return () => window.clearInterval(timer);
  }, [lightnings.length]);

  // Terminal workers must reabsorb even when the mirror goes quiet after the
  // return/dissolve event. This coarse lifecycle timer never drives motion;
  // it only removes expired React entities from the bounded visual pool.
  const hasTerminalWorkerMotes = Object.values(motes).some((mote) => mote.terminalAt !== null);
  useEffect(() => {
    if (!hasTerminalWorkerMotes) return undefined;
    const timer = window.setInterval(() => {
      const now = performance.now();
      setMotes((prev) => pruneExpiredWorkerMotes(prev, now));
    }, 250);
    return () => window.clearInterval(timer);
  }, [hasTerminalWorkerMotes]);

  const coherenceOpacity = coherenceSemantics.opacity;
  const cortexPostureOpacity = Math.min(
    0.11,
    (0.028 + physical.cortex.activity * 0.045 + physical.cortex.convergence * 0.025) * coherenceOpacity,
  );
  const conductorHeld = conductor.hold
    || physical.membrane.state === 'held'
    || physical.membrane.state === 'refused'
    || physical.conductor.posture === 'held';
  const conductorStopped = actionPresentationStopped || physical.conductor.posture === 'stopped';
  const conductorLineOpacity = coherenceOpacity * (conductorStopped ? 0.18 : conductorHeld ? 0.4 : 0.58);
  const conductorLineWidth = tier === 'high' ? 1.8 : tier === 'medium' ? 1.35 : 1;

  useFrame((state, delta) => {
    const info = state?.gl?.info ?? null;
    if (info !== rendererInfoRef.current) {
      composerDrawCallSamplerRef.current?.dispose();
      rendererInfoRef.current = info ?? null;
      composerDrawCallSamplerRef.current = createComposerFrameDrawCallSampler(info);
    }
    if (actionPresentationStopped || reducedMotionRef.current) {
      semanticPulseRef.current = 0;
      if (semanticPulseMaterialRef.current) {
        semanticPulseMaterialRef.current.opacity = actionPresentationStopped ? 0 : cortexPostureOpacity;
      }
      return;
    }
    const coherence = coherenceSemanticsRef.current;
    // Decay transient effects through refs and native scene objects. React
    // state changes only when a real cognition event arrives, not per frame.
    const currentAurora = auroraAnimationRef.current;
    if (currentAurora.intensity > 0) {
      const intensity = Math.max(0, currentAurora.intensity - delta * 0.9);
      currentAurora.intensity = intensity;
      if (auroraMeshRef.current) auroraMeshRef.current.scale.setScalar(0.22 + intensity * 0.18);
      if (auroraMaterialRef.current) auroraMaterialRef.current.opacity = intensity * 0.14 * coherence.opacity;
    }

    const flash = spineFlashAnimationRef.current;
    if (flash.intensity > 0 || flash.progress < 1) {
      // Older/incomplete projections may retain a historical flash, but it
      // must conduct more slowly and at lower opacity than fresh truth.
      spineFlashElapsedRef.current += delta * Math.max(0.12, coherence.motionScale);
      const progress = Math.min(1, spineFlashElapsedRef.current / SPINE_FLASH_DURATION_S);
      const intensity = Math.max(0, 1 - spineFlashElapsedRef.current / (SPINE_FLASH_DURATION_S * 0.85));
      spineFlashAnimationRef.current.intensity = intensity;
      spineFlashAnimationRef.current.progress = progress;
      if (spineFlashLineRef.current) {
        const scratch = spineFlashScratchRef.current;
        beadPointsForProgressInto(
          progress,
          scratch.points,
          scratch.start,
          scratch.end,
          getBrainDockScale(),
        );
        updateLineGeometryPoints(spineFlashLineRef.current.geometry, scratch.points);
        spineFlashLineRef.current.material.opacity = intensity * 0.85 * coherence.opacity;
      }
      if (spineFlashBeadRef.current) {
        const scratch = spineFlashScratchRef.current;
        sampleWorldPositionInto(
          progress * (SEGMENT_ANCHORS.length - 1),
          scratch.sample,
          scratch.start,
          scratch.end,
          getBrainDockScale(),
        );
        spineFlashBeadRef.current.position.copy(scratch.sample);
        spineFlashBeadRef.current.material.opacity = intensity * 0.45 * coherence.opacity;
      }
    }

    // Orbit motes by mutating pooled mesh nodes. No React state update occurs
    // in this frame path, and the bounded pool cannot grow with event history.
    for (const [workerId, m] of Object.entries(motesRef.current)) {
      const node = moteNodesRef.current[workerId];
      if (!node) continue;
      const motionScale = (m.visualState === 'held' ? 0 : m.visualState === 'conduct' ? 1 : 0.42)
        * coherence.motionScale;
      const angle = (moteAnglesRef.current[workerId] ?? m.angle) + m.speed * delta * motionScale;
      moteAnglesRef.current[workerId] = angle;
      const scale = getBrainDockScale();
      const radiusScale = m.visualState === 'bud' ? 0.32 : m.visualState === 'branch' ? 0.68 : 1;
      node.position.set(
        (m.origin.x + Math.cos(angle) * m.radius * radiusScale) * scale,
        m.origin.y * scale,
        (m.origin.z + Math.sin(angle) * m.radius * radiusScale) * scale,
      );
      const visualScale = m.visualState === 'held' ? 0.82 : m.visualState === 'conduct' ? 1.2 : 1;
      node.scale.setScalar(visualScale);

      const branchLine = branchLineNodesRef.current[workerId];
      if (branchLine?.geometry) {
        const scratch = branchScratchRef.current[workerId] ?? {
          points: [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()],
        };
        branchScratchRef.current[workerId] = scratch;
        scratch.points[0].copy(m.origin).multiplyScalar(scale);
        scratch.points[2].copy(node.position);
        scratch.points[1].lerpVectors(scratch.points[0], scratch.points[2], 0.5);
        updateLineGeometryPoints(branchLine.geometry, scratch.points);
        branchLine.material.opacity = (m.visualState === 'dissolved' ? 0.14 : m.visualState === 'held' ? 0.4 : 0.58) * coherence.opacity;
      }
    }
    semanticPulseRef.current = Math.max(0, semanticPulseRef.current - delta * 0.8);
    if (semanticPulseMeshRef.current) {
      semanticPulseMeshRef.current.scale.setScalar(0.24 + semanticPulseRef.current * 0.2);
    }
    if (semanticPulseMaterialRef.current) {
      semanticPulseMaterialRef.current.opacity = Math.min(
        0.14,
        cortexPostureOpacity + semanticPulseRef.current * 0.12 * coherence.opacity,
      );
    }
  });

  // EffectComposer takes render priority 1 and performs multiple WebGL draws.
  // Sample at priority 2 so this frame's aggregate is captured after its final
  // pass; renderer.info is reset once here, not once per internal pass.
  useFrame((state, delta) => {
    const drawCalls = composerDrawCallSamplerRef.current?.capture() ?? null;
    sceneDiagnosticElapsedRef.current += delta;
    if (sceneDiagnosticElapsedRef.current < 1) return;

    let sceneObjects = 0;
    state?.scene?.traverse?.(() => {
      sceneObjects += 1;
    });
    const info = state?.gl?.info;
    const workerMoteCount = Object.keys(motesRef.current).length;
    const lightningCount = lightnings.length;
    const materializationSurfaceCount = physicalSurfaces.length;
    const workerBranchCount = physical.branches.length;
    recordFrontendSceneDiagnostic({
      sceneObjects,
      drawCalls,
      geometries: info?.memory?.geometries ?? null,
      textures: info?.memory?.textures ?? null,
      transientPoolSize: workerMoteCount + lightningCount + (spineFlash.intensity > 0.01 ? 1 : 0) + (aurora.intensity > 0.01 ? 1 : 0),
      workerBranchCount,
      workerMoteCount,
      materializationSurfaceCount,
      lightningCount,
    });
    sceneDiagnosticElapsedRef.current = 0;
  }, 2);

  // Keep a ref in sync so useFrame can guard against empty-object churn.
  useEffect(() => {
    motesRef.current = motes;
  }, [motes]);

  const bodyEffectsGroupRef = useRef(null);
  const bodyGroupWorldMatrixRef = useRef(new THREE.Matrix4());
  const bodyEffectsPoseMatrixRef = useRef(new THREE.Matrix4());
  // Follow pose without inflating authored cue radii. Cortex attachments below
  // separately resolve the mounted point field's complete scale and dock.
  useFrame(() => {
    const group = bodyEffectsGroupRef.current;
    if (!group || !copyBodyGroupWorldMatrix(bodyGroupWorldMatrixRef.current)) return;
    copyBodyGroupPoseMatrix(bodyGroupWorldMatrixRef.current, bodyEffectsPoseMatrixRef.current);
    group.matrix.copy(bodyEffectsPoseMatrixRef.current);
    group.matrixWorldNeedsUpdate = true;
  });

  const [cx, cy, cz] = getCortexAnchor();
  const brainDockScale = getBrainDockScale();
  const cortex = useMemo(() => new THREE.Vector3(cx, cy, cz).multiplyScalar(brainDockScale), [cx, cy, cz, brainDockScale]);
  const cortexCueGroupsRef = useRef([]);
  const cortexEffectFrameRef = useRef(null);
  if (cortexEffectFrameRef.current === null) cortexEffectFrameRef.current = createCortexEffectFrame();
  const syncCortexAttachment = useMemo(() => () => {
    const frame = cortexEffectFrameRef.current;
    const ready = copyCortexEffectFrame(frame, cortex);
    for (const group of cortexCueGroupsRef.current) if (group) group.position.copy(frame.offset);
    return ready ? frame : null;
    // The authored origin is a semantic-render snapshot. Live anatomy is read
    // from its existing owner each frame, without React state or a new clock.
  }, [cortex]);
  useFrame(() => { syncCortexAttachment(); });
  const membraneRef = useRef(null);
  const membraneParentRotationRef = useRef(new THREE.Quaternion());
  const membraneViewRotationRef = useRef(new THREE.Quaternion());
  useFrame(({ camera }) => {
    const boundary = membraneRef.current;
    if (!boundary?.parent || !camera) return;
    // Keep the boundary on its live anatomical anchor, but do not let a
    // horizontal/edge-on ring erase its static meaning. No easing or clock:
    // this is readable orientation, including reduced motion and first paint.
    boundary.parent.getWorldQuaternion(membraneParentRotationRef.current);
    camera.getWorldQuaternion(membraneViewRotationRef.current);
    boundary.quaternion.copy(membraneParentRotationRef.current).invert().multiply(membraneViewRotationRef.current);
  });
  const cortexOriginX = cx * brainDockScale;
  const cortexOriginY = cy * brainDockScale;
  const cortexOriginZ = cz * brainDockScale;
  const cortexPostureColor = CORTEX_POSTURE_COLORS[physical.cortex.posture];
  const heldForApproval = physical.membrane.state === 'held';
  const cortexCurrentColor = heldForApproval ? CONDUCTOR_COLORS.held : cortexPostureColor;
  const attentionOnInput = inputAttentionActive && !heldForApproval;
  const focusedPanel = panels.find((panel) => panel.open && panel.id === focusId);
  // A readable-only History has no spatial target. Do not imply a connection
  // to another result by falling back to that result's conductor anchor.
  const focusSeatIndex = unseatedApproval ? null : heldApprovalSeat ?? (focusedPanel
    ? focusedPanel.seatIndex
    : conductor.activeSeatIndex);
  const cortexCurrentPaths = useMemo(() => {
    if (physical.cortex.posture === 'stopped') return [];
    const pathCount = attentionOnInput ? 1 : tier === 'high' ? 3 : tier === 'medium' ? 2 : 1;
    const target = attentionOnInput
      ? CORTEX_COMPOSER_INTAKE_LOCAL.map((value) => value * brainDockScale)
      : Number.isInteger(focusSeatIndex)
        ? anchorWorldPosition(focusSeatIndex).toArray()
        : null;
    return deriveCortexAttentionPaths({
      origin: [cortexOriginX, cortexOriginY, cortexOriginZ],
      target,
      activity: physical.cortex.activity,
      convergence: physical.cortex.convergence,
      count: pathCount,
      contactTarget: attentionOnInput,
    }).map((path) => path.map((point) => new THREE.Vector3(...point)));
  }, [attentionOnInput, brainDockScale, cortexOriginX, cortexOriginY, cortexOriginZ, focusSeatIndex, physical.cortex.activity, physical.cortex.convergence, physical.cortex.posture, tier]);
  const councilDissent = physical.signals.includes('council-dissent');
  const councilDissentPaths = useMemo(() => {
    if (!councilDissent || physical.cortex.posture === 'stopped') return [];
    const pathCount = tier === 'high' ? 3 : tier === 'medium' ? 2 : 1;
    const axes = [
      [0.84, 0.2, 0.34],
      [-0.58, 0.46, 0.32],
      [0.12, -0.58, 0.52],
    ];
    const cortexOrigin = new THREE.Vector3(cortex.x, cortex.y, cortex.z);
    return axes.slice(0, pathCount).map((axis, index) => {
      const origin = cortexOrigin.clone().add(new THREE.Vector3(axis[0] * 0.12, axis[1] * 0.12, axis[2] * 0.12));
      const nucleus = cortexOrigin.clone().add(new THREE.Vector3(axis[0] * (0.28 + index * 0.025), axis[1] * (0.28 + index * 0.025), axis[2] * (0.28 + index * 0.025)));
      const returnPath = cortexOrigin.clone().add(new THREE.Vector3(axis[0] * 0.17, axis[1] * 0.17, axis[2] * 0.17));
      return [origin, nucleus, returnPath];
    });
  }, [cortex.x, cortex.y, cortex.z, councilDissent, physical.cortex.posture, tier]);
  const auroraScale = 0.22 + aurora.intensity * 0.18;
  const memoryFieldColor = MEMORY_LAYER_COLORS[physical.memory.layer];
  const memoryFieldScale = physical.memory.layer === 'promoted'
    ? 1.08
    : physical.memory.layer === 'reflex'
      ? 0.9
      : 0.78;
  const memoryFieldPosition = [cortex.x - 0.16, cortex.y - 0.06, cortex.z + 0.035];
  
  const VERDICT_COLORS = {
    pass: '#2fffa1',
    fail: '#ff2f2f',
    caution: '#ffb454',
  };
  const auroraColor = VERDICT_COLORS[aurora.verdict] || VERDICT_COLORS.pass;
  const verificationState = physical.verification.state;
  const verificationFieldColor = VERIFICATION_FIELD_COLORS[verificationState] ?? '#ffb454';
  const verificationFieldScale = verificationState === 'pass' ? 1.05 : verificationState === 'fail' ? 0.78 : verificationState === 'unverified' ? 0.82 : 0.9;
  const verificationFieldOpacity = verificationState === 'pass' ? 0.4 : verificationState === 'fail' ? 0.32 : verificationState === 'unverified' ? 0.16 : 0.26;
  const membraneColors = {
    held: '#ffb454',
    refused: '#ff8c69',
    stopped: '#ff5f6d',
  };
  const membraneColor = membraneColors[physical.membrane.state] ?? '#ffb454';
  const membraneOpacity = physical.membrane.state === 'stopped' ? 0.46 : 0.34;

  return (
    <SuperbrainReactiveScene
      actionPresentationStopped={actionPresentationStopped}
      attentionOnInput={attentionOnInput}
      aurora={aurora}
      auroraColor={auroraColor}
      auroraMaterialRef={auroraMaterialRef}
      auroraMeshRef={auroraMeshRef}
      auroraScale={auroraScale}
      bodyEffectsGroupRef={bodyEffectsGroupRef}
      branchLineNodesRef={branchLineNodesRef}
      coherenceOpacity={coherenceOpacity}
      conductor={conductor}
      conductorHeld={conductorHeld}
      conductorLineOpacity={conductorLineOpacity}
      conductorLineWidth={conductorLineWidth}
      conductorPathPoints={conductorPathPoints}
      conductorSeatSignals={conductorSeatSignals}
      conductorStopped={conductorStopped}
      cortex={cortex}
      cortexCueGroupsRef={cortexCueGroupsRef}
      cortexCurrentColor={cortexCurrentColor}
      cortexCurrentPaths={cortexCurrentPaths}
      cortexPostureColor={cortexPostureColor}
      cortexPostureOpacity={cortexPostureOpacity}
      councilDissentPaths={councilDissentPaths}
      focusSeatIndex={focusSeatIndex}
      heldApprovalSeat={heldApprovalSeat}
      lightnings={lightnings}
      membraneColor={membraneColor}
      membraneOpacity={membraneOpacity}
      membraneRef={membraneRef}
      memoryFieldColor={memoryFieldColor}
      memoryFieldPosition={memoryFieldPosition}
      memoryFieldScale={memoryFieldScale}
      moteNodesRef={moteNodesRef}
      motes={motes}
      physical={physical}
      physicalSurfaceBySeat={physicalSurfaceBySeat}
      reducedMotion={reducedMotion}
      semanticPulseMaterialRef={semanticPulseMaterialRef}
      semanticPulseMeshRef={semanticPulseMeshRef}
      spineFlash={spineFlash}
      spineFlashBeadRef={spineFlashBeadRef}
      spineFlashLineRef={spineFlashLineRef}
      stigmergyTrails={stigmergyTrails}
      syncCortexAttachment={syncCortexAttachment}
      tier={tier}
      verificationFieldColor={verificationFieldColor}
      verificationFieldOpacity={verificationFieldOpacity}
      verificationFieldScale={verificationFieldScale}
      verificationState={verificationState}
    />
  );
}
