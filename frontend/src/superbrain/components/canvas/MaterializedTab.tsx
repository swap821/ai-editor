import { useFrame, useThree } from '@react-three/fiber';
import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { approvePendingApproval, rejectPendingApproval } from '@/lib/aiosAdapter';
import { deriveMaterializedSurfacePose } from '@/lib/materializedSurfacePose';
import { deriveMaterializedSurfaceSkin } from '@/lib/materializedSurfaceSkin';
import { useSurfaceDial } from '@/lib/surfaceDialBus';
import { useDomWorkPlane } from '@/lib/useDomWorkPlane';
import { deriveOrganMaterialState } from '@/lib/organMaterialState';
import { formatMaterializedTextPreview } from '@/lib/materializedTextPreview';
import { REST_OUTCOME_IMPRINT, type OutcomeImprintSnapshot } from '@/lib/outcomeImprint';
import { deriveSurfaceShapeGrammar } from '@/lib/surfaceShapeGrammar';
import type { MaterializedTabRecord } from '@/lib/tabStore';
import { REST_TURN_METABOLISM, type TurnMetabolismSnapshot } from '@/lib/turnMetabolism';
import { deriveVertebraConductorRoots } from '@/lib/vertebraConductorRoots';
import { BODY_POSTURES, postureColor01, POSTURE_DIAL, type BodyPosture } from '@/lib/bodyPosture';
import { toSurfaceTheme } from './materializedTab/theme';
import {
  APPROVAL_PREVIEW_CHARS,
  APPROVAL_PREVIEW_LINES,
  BASE_TUBE_RADIUS,
  CONDUCTOR_RADIAL_SEGMENTS,
  CONDUCTOR_SEGMENTS,
  CONTENT_PREVIEW_CHARS,
  CONTENT_PREVIEW_LINES,
  POINTS,
  SURFACE_DIMENSIONS,
  UMBILICAL_RADIAL_SEGMENTS,
  UMBILICAL_SEGMENTS,
} from './materializedTabConstants';
import {
  getApprovalBody,
  getSurfaceFooter,
  getSurfaceHeader,
  makeAnatomicalSurfaceShape,
} from './materializedTabShape';
import { runMaterializedTabFrame } from './materializedTabFrame';
import { MaterializedTabSurface } from './MaterializedTabSurface';


const ANSWER_LOST = 'Your answer may not have arrived. Look in the conversation.';

export default function MaterializedTab({
  tab,
  reducedMotion,
  breathRef,
  focused = true,
  metabolism = REST_TURN_METABOLISM,
  outcome = REST_OUTCOME_IMPRINT,
  waitingIndex = 0,
  wholeBodyClearance = false,
  posture = BODY_POSTURES.rest,
  workspaceCount = 1,
  paintedWaitingCount,
}: {
  tab: MaterializedTabRecord;
  reducedMotion: boolean;
  breathRef?: { value: number };
  focused?: boolean;
  metabolism?: TurnMetabolismSnapshot;
  outcome?: OutcomeImprintSnapshot;
  waitingIndex?: number;
  /** No attended work: reserve the full body, not the focused reader's head-only budget. */
  wholeBodyClearance?: boolean;
  posture?: BodyPosture;
  workspaceCount?: number;
  /** Placement occupancy, including still-painted retirement, not admitted work. */
  paintedWaitingCount?: number;
}) {
  const camera = useThree((state) => state.camera);
  const viewportWidth = useThree((state) => state.size.width);
  const viewportHeight = useThree((state) => state.size.height);
  const domWorkPlane = useDomWorkPlane(tab);
  const surfaceRef = useRef<THREE.Group>(null);
  // Operator's live surface-anatomy dial (window.__SURFACE). Default-off → the
  // points being keeps its clean-dark-glass look until he turns a knob on :5173.
  const surfaceDial = useSurfaceDial();
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [approvalProblem, setApprovalProblem] = useState('');
  const [revealedCount, setRevealedCount] = useState(0);
  const revealedCountRef = useRef(0);
  const revealTabIdRef = useRef<string | null>(null);
  const orientationRef = useRef<THREE.Group>(null);
  const slabRef = useRef<THREE.Group>(null);
  const tubeRef = useRef<THREE.Mesh>(null);
  const conductorCoreRefs = useRef<THREE.Mesh[]>([]);
  const conductorRefs = useRef<THREE.Mesh[]>([]);
  const rootNodeRef = useRef<THREE.Mesh>(null);
  const gripNodeRefs = useRef<THREE.Mesh[]>([]);
  const conductorBeadRefs = useRef<THREE.Mesh[]>([]);
  const conductorPunctaRefs = useRef<THREE.Mesh[]>([]);
  const bodyRef = useRef<THREE.Mesh>(null);
  const frameRef = useRef<THREE.LineSegments>(null);
  const edgeDustRef = useRef<THREE.ShaderMaterial>(null);
  const labelRef = useRef<THREE.Object3D>(null);
  const beadRefs = useRef<THREE.Mesh[]>([]);
  const socketRef = useRef<THREE.Mesh>(null); // vertebra seat glow (focus-driven)
  // HUD nerve: the active curve (origin -> camera-anchored tab) + last rebuild position,
  // so the umbilical + its beads follow the tab as the view orbits (rebuilt sparsely).
  const curveRef = useRef<THREE.CatmullRomCurve3 | null>(null);
  const lastHudLocalRef = useRef<THREE.Vector3 | null>(null);
  const lastHudOriginRef = useRef<THREE.Vector3 | null>(null);
  // Imperative HUD tubes have a separate owner from memoized fallback geometry.
  // React can replace the mesh prop without disposing this last installed tube.
  const hudTubeGeometryRef = useRef<THREE.TubeGeometry | null>(null);

  const dimensions = SURFACE_DIMENSIONS[tab.kind];
  const metabolismColor = useMemo(() => new THREE.Color(metabolism.tint), [metabolism.tint]);
  const outcomeColor = useMemo(() => new THREE.Color(outcome.tint), [outcome.tint]);
  // Posture (spectral-v1): the surface tissue settles into the body's current hue,
  // blended OVER the canon palette as the TERMINAL step (after metabolism/outcome
  // transients). The luminous code <Text> stays canon for legibility.
  const postureColor = useMemo(() => {
    const [r, g, b] = postureColor01(posture.color);
    return new THREE.Color(r, g, b);
  }, [posture.color]);
  const bodyPostureTint = Math.min(
    0.8,
    posture.tint * POSTURE_DIAL.surfaceScale * (tab.kind === 'input' ? POSTURE_DIAL.inputBoost : 1),
  );
  // Points being (poster phase 4): the umbilical is a THIN glowing nerve FIBER
  // (the poster's delicate fiber-optic look), NOT a fat opaque pipe — the bright
  // traveling bead/packet carries the "fed by nerves" read, not tube bulk.
  const tubeRadius =
    tab.kind === 'input' ? BASE_TUBE_RADIUS * 0.8 : BASE_TUBE_RADIUS * (POINTS ? 0.4 : 0.52);
  // Points: the FOCUSED/attended tab faces the camera so the code you're reading
  // stays legible from any orbit angle. In ORCHESTRATION (2+ tabs) EVERY work tab is
  // a camera-anchored HUD element (center focus / corners), all facing the camera.
  // The APPROVAL gate is ALWAYS a camera-anchored HUD element (centre-front, facing the
  // operator) — the supervised decision must command the frame regardless of how many
  // work tabs are up. An unattended result also uses the waiting HUD fit even
  // when it is the only one; a rotating world card can otherwise cross the
  // resting anatomy or the product's control boundary after Conversation.
  const isHudTab =
    POINTS && (tab.kind === 'approval' || (tab.kind !== 'input' && ((workspaceCount ?? 1) >= 2 || !focused)));
  const facesCamera = tab.kind === 'input' || (POINTS && focused) || isHudTab;
  const isFocused = tab.kind === 'input' || focused;
  const pose = useMemo(
    () =>
      deriveMaterializedSurfacePose({
        kind: tab.kind,
        focused: isFocused,
        targetLocal: tab.targetLocal,
        waitingIndex,
        viewportWidth,
        viewportHeight,
        points: POINTS,
        workCount: workspaceCount,
      }),
    [isFocused, tab.kind, tab.targetLocal, viewportHeight, viewportWidth, waitingIndex, workspaceCount],
  );
  const skin = useMemo(
    () =>
      deriveMaterializedSurfaceSkin({
        kind: tab.kind,
        focused: isFocused,
        waitingIndex,
        metabolism,
        outcome,
      }),
    [isFocused, metabolism, outcome, tab.kind, waitingIndex],
  );
  const conductor = useMemo(
    () =>
      deriveVertebraConductorRoots({
        kind: tab.kind,
        lifecycle: tab.lifecycle,
        focused: isFocused,
        waitingIndex,
        originLocal: tab.originLocal,
        targetLocal: pose.targetLocal,
        surfaceWidth: dimensions.width,
        surfaceHeight: dimensions.height,
        metabolism,
        outcome,
      }),
    [
      dimensions.height,
      dimensions.width,
      isFocused,
      metabolism,
      outcome,
      pose.targetLocal,
      tab.lifecycle,
      tab.kind,
      tab.originLocal,
      waitingIndex,
    ],
  );
  const organMaterial = useMemo(
    () =>
      deriveOrganMaterialState({
        kind: tab.kind,
        lifecycle: tab.lifecycle,
        focused: isFocused,
        waitingIndex,
        metabolism,
        outcome,
        actuator: conductor.actuator,
      }),
    [conductor.actuator, isFocused, metabolism, outcome, tab.kind, tab.lifecycle, waitingIndex],
  );
  const shapeGrammar = useMemo(
    () =>
      deriveSurfaceShapeGrammar({
        kind: tab.kind,
        lifecycle: tab.lifecycle,
        focused: isFocused,
        waitingIndex,
        role: organMaterial.role,
        originLocal: tab.originLocal,
        targetLocal: pose.targetLocal,
        dimensions,
        rootGripCount: conductor.gripNodes.length,
        actuator: conductor.actuator,
      }),
    [
      conductor.actuator,
      conductor.gripNodes.length,
      dimensions,
      isFocused,
      organMaterial.role,
      pose.targetLocal,
      tab.kind,
      tab.lifecycle,
      tab.originLocal,
      waitingIndex,
    ],
  );
  const theme = useMemo(() => toSurfaceTheme(organMaterial), [organMaterial]);
  const rootCoreColor = useMemo(() => new THREE.Color('#010308'), []);
  const conductorTint = useMemo(() => new THREE.Color(conductor.actuator.tint), [conductor.actuator.tint]);
  const conductorSecondaryTint = useMemo(
    () => new THREE.Color(conductor.actuator.secondaryTint),
    [conductor.actuator.secondaryTint],
  );

  const curve = useMemo(() => {
    const origin = new THREE.Vector3(...tab.originLocal);
    const target = new THREE.Vector3(...pose.targetLocal);
    const delta = target.clone().sub(origin);

    if (tab.kind === 'input') {
      const midA = origin.clone().add(delta.clone().multiplyScalar(0.34)).add(new THREE.Vector3(0, 0.08, 0.03));
      const midB = origin.clone().add(delta.clone().multiplyScalar(0.76)).add(new THREE.Vector3(0.02, 0.04, 0.02));
      return new THREE.CatmullRomCurve3([origin, midA, midB, target]);
    }

    const midA = origin.clone().add(delta.clone().multiplyScalar(0.3)).add(new THREE.Vector3(0.05, 0.01, 0.02));
    const midB = origin.clone().add(delta.clone().multiplyScalar(0.78)).add(new THREE.Vector3(0.02, 0.01, 0.01));
    return new THREE.CatmullRomCurve3([origin, midA, midB, target]);
  }, [pose.targetLocal, tab.kind, tab.originLocal]);

  const tubeGeometry = useMemo(
    () => new THREE.TubeGeometry(curve, UMBILICAL_SEGMENTS, tubeRadius, UMBILICAL_RADIAL_SEGMENTS, false),
    [curve, tubeRadius],
  );
  const conductorCurves = useMemo(
    () =>
      conductor.roots.map(
        (root) =>
          new THREE.CatmullRomCurve3([
            new THREE.Vector3(...root.start),
            new THREE.Vector3(...root.midA),
            new THREE.Vector3(...root.midB),
            new THREE.Vector3(...root.end),
          ]),
      ),
    [conductor.roots],
  );
  const conductorGeometries = useMemo(
    () =>
      conductorCurves.map(
        (rootCurve, index) =>
          new THREE.TubeGeometry(
            rootCurve,
            CONDUCTOR_SEGMENTS,
            conductor.roots[index]?.radius ?? 0.003,
            CONDUCTOR_RADIAL_SEGMENTS,
            false,
          ),
      ),
    [conductor.roots, conductorCurves],
  );
  const slabShape = useMemo(
    () => makeAnatomicalSurfaceShape(dimensions.width, dimensions.height, dimensions.radius, shapeGrammar),
    [dimensions.height, dimensions.radius, dimensions.width, shapeGrammar],
  );
  const slabShapeGeometry = useMemo(() => new THREE.ShapeGeometry(slabShape, 24), [slabShape]);
  const slabBodyGeometry = useMemo(
    () => new THREE.ExtrudeGeometry(slabShape, { depth: dimensions.thickness, bevelEnabled: false, steps: 1 }),
    [dimensions.thickness, slabShape],
  );
  const slabFrameGeometry = useMemo(() => new THREE.EdgesGeometry(slabShapeGeometry), [slabShapeGeometry]);

  useEffect(() => {
    return () => {
      tubeGeometry.dispose();
      conductorGeometries.forEach((geometry) => geometry.dispose());
      slabBodyGeometry.dispose();
      slabShapeGeometry.dispose();
      slabFrameGeometry.dispose();
    };
  }, [conductorGeometries, slabBodyGeometry, slabFrameGeometry, slabShapeGeometry, tubeGeometry]);

  useEffect(() => () => {
    hudTubeGeometryRef.current?.dispose();
    hudTubeGeometryRef.current = null;
  }, []);

  useEffect(() => {
    if (tab.kind !== 'approval') {
      setApprovalBusy(false);
    }
  }, [tab.kind, tab.approval?.requestRef]);

  useFrame((state) => runMaterializedTabFrame(state, {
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
  }));

  const interactive = tab.lifecycle === 'live' && !domWorkPlane;
  const headerLabel = getSurfaceHeader(tab);
  const footerLabel = getSurfaceFooter(tab);
  const code = tab.content?.code ?? '';
  // C-Slice1: the being is still WRITING this surface (code empty/partial) — show a
  // "writing…" cue instead of a blank slab until the code lands and reveals.
  const streaming = (tab.content?.streaming ?? false) && code.trim().length === 0;
  // PREVIEW (#2): the RESULT of running this work — a compact verdict + the first
  // line of captured output, shown on the focused slab.
  const verifyVerdict = tab.content?.verifyVerdict;
  const verifyOutput = tab.content?.verifyOutput ?? '';
  const inputText = tab.input?.text?.trim() ?? '';
  const approvalText = getApprovalBody(tab.approval);
  const buttonDisabled = !interactive || approvalBusy;
  const inputDisplay = inputText ? `${inputText}|` : '|';
  const contentPreview = useMemo(
    () => formatMaterializedTextPreview(code, { maxLines: CONTENT_PREVIEW_LINES, maxCharsPerLine: CONTENT_PREVIEW_CHARS }),
    [code],
  );
  // PREVIEW (richer): the run/verify OUTPUT, multi-line, for the right-half pane.
  const verifyOutputPreview = useMemo(
    () => formatMaterializedTextPreview(verifyOutput, { maxLines: 7, maxCharsPerLine: 30 }),
    [verifyOutput],
  );
  const hasOutputPane = !!verifyVerdict && verifyOutputPreview.lines.length > 0;
  const approvalPreview = useMemo(
    () =>
      formatMaterializedTextPreview(approvalText, {
        maxLines: APPROVAL_PREVIEW_LINES,
        maxCharsPerLine: APPROVAL_PREVIEW_CHARS,
      }),
    [approvalText],
  );
  const contentOverflowLabel =
    tab.content?.completion ? footerLabel
      : contentPreview.hiddenLines > 0 ? `+${contentPreview.hiddenLines} more lines` : footerLabel;
  const approvalOverflowLabel =
    approvalPreview.hiddenLines > 0 ? `+${approvalPreview.hiddenLines} more lines` : footerLabel;

  // Keep revealedCountRef in sync so the reveal effect can read current count
  // without depending on the state value (which would cause re-fires).
  useEffect(() => { revealedCountRef.current = revealedCount; }, [revealedCount]);

  // Work-streaming (demoplan "Showing Work"): the content code reveals LINE BY LINE
  // as the being writes it, with a cursor on the active line. Reduced motion shows
  // it whole. On a new surface (different tab.id) the reveal starts from line 1;
  // when the SAME surface grows (streaming chunks), we continue from the current
  // revealed position — no per-chunk snap-back to line 1.
  useEffect(() => {
    const total = contentPreview.lines.length;
    if (tab.kind !== 'content' || total === 0) {
      setRevealedCount(0);
      revealTabIdRef.current = null;
      return undefined;
    }
    if (reducedMotion) {
      setRevealedCount(total);
      revealTabIdRef.current = tab.id;
      return undefined;
    }
    // New surface (different tab.id) → start from top.
    // Same surface that grew (streaming) → continue from where we are.
    const isNewSurface = revealTabIdRef.current !== tab.id;
    let n = isNewSurface
      ? 1
      : Math.min(Math.max(revealedCountRef.current, 1), total);
    revealTabIdRef.current = tab.id;
    setRevealedCount(n);
    if (n >= total) return undefined;
    const id = window.setInterval(() => {
      n += 1;
      setRevealedCount(n);
      if (n >= total) window.clearInterval(id);
    }, 90);
    return () => window.clearInterval(id);
  }, [contentPreview.lines.length, tab.id, tab.kind, reducedMotion]);

  const settle = async (answer: () => Promise<boolean>) => {
    if (buttonDisabled) return;
    setApprovalBusy(true);
    setApprovalProblem('');
    let arrived = false;
    try {
      arrived = await answer();
    } catch {
      // Said below: silence would read as if the answer had arrived.
    } finally {
      setApprovalBusy(false);
    }
    if (!arrived) setApprovalProblem(ANSWER_LOST);
  };

  const handleApprove = () =>
    settle(async () => {
      const result = await approvePendingApproval();
      return result.ok || result.paused;
    });

  const handleReject = () => settle(async () => (await rejectPendingApproval()).confirmed);

  return (
    <MaterializedTabSurface
      approvalBusy={approvalBusy}
      approvalOverflowLabel={approvalProblem || approvalOverflowLabel}
      approvalPreview={approvalPreview}
      beadRefs={beadRefs}
      bodyRef={bodyRef}
      buttonDisabled={buttonDisabled}
      conductor={conductor}
      conductorBeadRefs={conductorBeadRefs}
      conductorCoreRefs={conductorCoreRefs}
      conductorGeometries={conductorGeometries}
      conductorPunctaRefs={conductorPunctaRefs}
      conductorRefs={conductorRefs}
      contentOverflowLabel={contentOverflowLabel}
      contentPreview={contentPreview}
      dimensions={dimensions}
      domWorkPlane={domWorkPlane}
      edgeDustRef={edgeDustRef}
      focused={focused}
      footerLabel={footerLabel}
      frameRef={frameRef}
      gripNodeRefs={gripNodeRefs}
      handleApprove={handleApprove}
      handleReject={handleReject}
      hasOutputPane={hasOutputPane}
      headerLabel={headerLabel}
      inputDisplay={inputDisplay}
      interactive={interactive}
      isFocused={isFocused}
      labelRef={labelRef}
      metabolism={metabolism}
      metabolismColor={metabolismColor}
      organMaterial={organMaterial}
      orientationRef={orientationRef}
      outcome={outcome}
      pose={pose}
      reducedMotion={reducedMotion}
      revealedCount={revealedCount}
      rootNodeRef={rootNodeRef}
      shapeGrammar={shapeGrammar}
      skin={skin}
      slabBodyGeometry={slabBodyGeometry}
      slabFrameGeometry={slabFrameGeometry}
      slabRef={slabRef}
      slabShape={slabShape}
      slabShapeGeometry={slabShapeGeometry}
      socketRef={socketRef}
      streaming={streaming}
      surfaceDial={surfaceDial}
      surfaceRef={surfaceRef}
      tab={tab}
      theme={theme}
      tubeGeometry={tubeGeometry}
      tubeRef={tubeRef}
      verifyOutputPreview={verifyOutputPreview}
      verifyVerdict={verifyVerdict}
      waitingIndex={waitingIndex}
    />
  );
}
