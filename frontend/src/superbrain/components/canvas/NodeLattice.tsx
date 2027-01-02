'use client';

/* -------------------------------------------------------------------------- */
/*  NodeLattice — the supercomputer NEUROLOGY inside the brain shape           */
/*                                                                            */
/*  Operator's vision: the cherished brain GLB *silhouette stays*; the         */
/*  INTERIOR becomes a living lattice of glowing, colorful COMPUTE NODES wired */
/*  together (a real topology), with signals firing node→node in the SAME     */
/*  fiber-optic packet language as the external NervousSystem bus. It is       */
/*  DATA-TRUE: the hubs are the four REAL anatomical work-anchors the engine   */
/*  already routes tools to (waveLabelForTool: CAUSAL/ARCHIVE/LATTICE/SIGNAL), */
/*  plus one clearly-authored central ROUTER/SECURITY bus node.                */
/*                                                                            */
/*  Build is PHASED (see .aios/state/NODE_BRAIN_RESEARCH.md). THIS is PHASE 1: */
/*  the STATIC lattice — prove the shape, glow, and distinct-from-tissue read  */
/*  in the operator's browser BEFORE deeper data wiring. P2 binds cognition-   */
/*  bus events to per-node firing (the activation path is live here); P3       */
/*  renders live skill-trail nodes; P4 adds the real backend graph-traversal   */
/*  capability. Nothing here publishes or mutates the bus — it is (and stays)  */
/*  a pure consumer of the shared SCENE_UNIFORMS.                              */
/*                                                                            */
/*  THREE draw calls only: 1 InstancedMesh (nodes) + 1 merged TubeGeometry     */
/*  (intra-region edges) + 1 merged TubeGeometry (the cross-region backbone    */
/*  bus). Energy-not-matter identity throughout: near-black carrier + additive */
/*  + depthWrite:false, exactly like the cortex filaments, NeuralAura and the  */
/*  fiber-optic bus — so it ADDS light to the cortex rather than occluding it. */
/*                                                                            */
/*  The DATA-TRUE topology is a PURE function (buildLatticeData) so it can be  */
/*  unit-tested independent of WebGL; the component only turns that data into  */
/*  THREE objects. FIDELITY: additive, his GLB/textures untouched, the canon   */
/*  cortex silhouette is preserved. Mounted by SuperbrainScene's BrainModel    */
/*  ONLY when `NODE_BRAIN === true`; flip that const off to restore the canon  */
/*  organ path byte-for-byte. Final call: HIS eyes.                            */
/*                                                                            */
/*  THE LAW (opening-motion + a11y):                                          */
/*   • uArrival drives a 3-beat COALESCENCE — nodes ignite ROUTER→outward,     */
/*     edges wipe in along their cables, first packets fire as breath settles. */
/*   • uReducedMotion freezes packet travel + snaps coalescence to assembled   */
/*     (still a lit, wired graph — just no motion).                           */
/*   • uBreath/uHold/uBurst ride for free from SCENE_UNIFORMS.                 */
/* -------------------------------------------------------------------------- */

import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';
import { openPlaces } from '../../lib/openPlaces';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { createSeededRandom } from '@/lib/seededRandom';
import { subscribeCognition } from '@/lib/cognitionBus';
import { fetchFactGraph, getKnownTrails, subscribeTelemetry } from '@/lib/aiosAdapter';
import type { TrailRow } from '@/lib/aiosAdapter';
import type { CognitionUniforms } from './SuperbrainScene';
import type { QualityTier } from '@/components/QualityTierProvider';
import { lifecyclePhaseForPhysicalProjection, type PhysicalBodyProjection } from '@/lib/bodyPosture';
import { BACKBONE_VERTEX, NODE_FRAGMENT, NODE_VERTEX, WIRE_FRAGMENT } from './nodeLatticeShaders';
import {
  BACKBONE_CARRIER_GAIN,
  BACKBONE_TUBE_RADIUS,
  EDGE_CARRIER_GAIN,
  EDGE_TUBE_RADIUS,
  HUBS,
  LOBE_RADIUS,
  NODE_GAIN,
  NODE_REGION_AREA_BUDGET,
  NODE_RENDER_SCALE,
  SIGNAL_GAIN,
  TAU,
  buildLatticeData,
  decayRegionalLight,
  hubIndexForEvent,
  looksAlike,
  randomUnit,
} from './nodeLatticeData';
import type { RealLatticeData } from './nodeLatticeData';
export type { Hub, LatticeData, LatticeEdge, LatticeNode, RealLatticeData } from './nodeLatticeData';

/** A near-black teal carrier for the backbone (packets are cyan regardless). */
const BACKBONE_TINT = new THREE.Color('#0a3a44');

export default function NodeLattice({
  uniforms,
  tier = 'high',
  reducedMotion = false,
  physical,
}: {
  uniforms: CognitionUniforms;
  tier?: QualityTier;
  /** a11y: when true, packets freeze and coalescence is assembled (no travel). */
  reducedMotion?: boolean;
  /** Existing admitted body projection; absent in the standalone lab. */
  physical?: PhysicalBodyProjection;
}) {
  const cognitionAllowed = !physical || lifecyclePhaseForPhysicalProjection(physical) === 'working';
  // One shared lever the frame loop writes; both wire materials + the node
  // material read it. Snapping it (vs. a per-material literal) keeps the three
  // draw calls in lock-step and lets reduced-motion be honored live.
  const reducedMotionUniform = useRef({ value: reducedMotion ? 1 : 0 });
  // Quiet product states keep the lit graph, not travelling compute packets.
  reducedMotionUniform.current.value = reducedMotion || !cognitionAllowed ? 1 : 0;

  // ── REAL-DATA self-fetch ──────────────────────────────────────────────────
  // Mount once: try knowledge-graph, fall back to trails. If both are empty,
  // `real` stays undefined → synthetic fallback in buildLatticeData.
  // Re-fetch on every `telemetry` cognition event (debounced: only one
  // in-flight fetch at a time via the fetchingRef guard).
  const [real, setReal] = useState<RealLatticeData | undefined>(undefined);
  const fetchingRef = useRef(false);

  const doFetch = () => {
    if (fetchingRef.current) return;
    fetchingRef.current = true;
    void (async () => {
      try {
        const [graphEdges, trails] = await Promise.all([
          fetchFactGraph('project', 2),
          Promise.resolve(getKnownTrails() as TrailRow[]),
        ]);
        // Only set real if we have actual data — keeps synthetic alive offline.
        if (graphEdges.length > 0 || trails.length > 0) {
          // The same answer every 20 s must not build it anew: that put out the
          // lights that were on.
          const next = { graphEdges, trails };
          setReal((shown) => (shown && looksAlike(shown, next) ? shown : next));
        }
      } finally {
        fetchingRef.current = false;
      }
    })();
  };

  // Initial fetch on mount.
  useEffect(() => {
    doFetch();
  }, []);

  // Re-fetch on telemetry events (trails may have grown since mount).
  useEffect(() => {
    return subscribeTelemetry(() => {
      doFetch();
    });
  }, []);
  // ─────────────────────────────────────────────────────────────────────────

  const built = useMemo(() => {
    const { nodes, edges } = buildLatticeData(tier, real);
    // Allocate once per topology rebuild, never in the frame loop. A common
    // regional scale preserves relative sizes while bounding even160 trails
    // admitted to one hub. This is a geometric budget, not a bloom/pixel bound.
    const nodeAreaByHub = HUBS.map(() => 0);
    for (const node of nodes) nodeAreaByHub[node.hub] += node.radius * node.radius;
    const nodeScaleByHub = nodeAreaByHub.map(area => Math.min(NODE_RENDER_SCALE,
      area > 0 ? Math.sqrt(NODE_REGION_AREA_BUDGET * LOBE_RADIUS * LOBE_RADIUS / area) : 1));

    /* ---- 1. NODES → InstancedMesh ---- */
    const nodeGeo = new THREE.IcosahedronGeometry(1, 1); // unit; per-instance scale = radius
    const nodeMat = new THREE.ShaderMaterial({
      vertexShader: NODE_VERTEX,
      fragmentShader: NODE_FRAGMENT,
      uniforms: {
        uBurst: uniforms.uBurst,
        uHold: uniforms.uHold,
        uOpen: openPlaces.uOpen, uAlong: openPlaces.uAlong,
        uArrival: uniforms.uArrival,
        uNodeGain: { value: NODE_GAIN }, // idle-brightness lever (keep idle below knee)
      },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      // Inside a solid head: seen only where the head opens (openPlaces).
      depthTest: true,
      toneMapped: false,
    });
    const nodeMesh = new THREE.InstancedMesh(nodeGeo, nodeMat, nodes.length);
    const dummy = new THREE.Object3D();
    const colorArray = new Float32Array(nodes.length * 3);
    nodes.forEach((n, i) => {
      dummy.position.copy(n.pos);
      dummy.scale.setScalar(n.radius * nodeScaleByHub[n.hub]);
      dummy.updateMatrix();
      nodeMesh.setMatrixAt(i, dummy.matrix);
      colorArray[i * 3] = n.color.r;
      colorArray[i * 3 + 1] = n.color.g;
      colorArray[i * 3 + 2] = n.color.b;
    });
    nodeMesh.instanceColor = new THREE.InstancedBufferAttribute(colorArray, 3);
    nodeMesh.instanceMatrix.needsUpdate = true;
    nodeMesh.frustumCulled = false;
    nodeMesh.renderOrder = 4;

    // P2 — per-node firing: a 0..1 activation per instance, bumped when this
    // node's hub runs its kind of real work, decayed each frame. Dynamic
    // instanced attribute the node shader reads as aActivation.
    const activationArr = new Float32Array(nodes.length);
    const activationTimes = new Float64Array(nodes.length);
    const activationAttr = new THREE.InstancedBufferAttribute(activationArr, 1);
    activationAttr.setUsage(THREE.DynamicDrawUsage);
    nodeGeo.setAttribute('aActivation', activationAttr);

    // COALESCENCE: static per-instance ignite delay (router→out). Baked once.
    const igniteArr = new Float32Array(nodes.map((n) => n.igniteDelay));
    nodeGeo.setAttribute('aIgniteDelay', new THREE.InstancedBufferAttribute(igniteArr, 1));

    const hubOfInstance = new Int8Array(nodes.map((n) => n.hub));

    /* ---- 2. EDGES → merged thin tubes (legible "wired graph") ---- */
    // 1px LineSegments were near-invisible (esp. additive over a busy scene);
    // thin tubes read as actual connections. Same WIRE shader + tube-uv vertex
    // as the backbone, so packets travel identically. One merged draw call.
    const edgeTubes: THREE.BufferGeometry[] = [];
    edges.forEach((e) => {
      const g = new THREE.TubeGeometry(new THREE.LineCurve3(e.a.clone(), e.b.clone()), 1, EDGE_TUBE_RADIUS, 5, false);
      const vc = g.attributes.position.count;
      const cArr = new Float32Array(vc * 3);
      const pArr = new Float32Array(vc);
      const sArr = new Float32Array(vc);
      for (let i = 0; i < vc; i++) {
        cArr[i * 3] = e.color.r;
        cArr[i * 3 + 1] = e.color.g;
        cArr[i * 3 + 2] = e.color.b;
        pArr[i] = e.phase;
        sArr[i] = e.speed;
      }
      g.setAttribute('aWireColor', new THREE.BufferAttribute(cArr, 3));
      g.setAttribute('aPhase', new THREE.BufferAttribute(pArr, 1));
      g.setAttribute('aSpeed', new THREE.BufferAttribute(sArr, 1));
      edgeTubes.push(g);
    });
    // Trails without a neighbour give no edge, and nothing cannot be merged.
    const edgeGeo = edgeTubes.length > 0 ? mergeGeometries(edgeTubes) : new THREE.BufferGeometry();
    edgeTubes.forEach((g) => g.dispose());
    const edgeMat = new THREE.ShaderMaterial({
      vertexShader: BACKBONE_VERTEX,
      fragmentShader: WIRE_FRAGMENT,
      uniforms: {
        uTime: uniforms.uTime,
        uBurst: uniforms.uBurst,
        uHold: uniforms.uHold,
        uOpen: openPlaces.uOpen, uAlong: openPlaces.uAlong,
        uArrival: uniforms.uArrival,
        uReducedMotion: reducedMotionUniform.current,
        uSignalGain: { value: SIGNAL_GAIN },
        uCarrierGain: { value: EDGE_CARRIER_GAIN }, // wires always-visible = the graph reads (dial down if too web-like)
      },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: true,
    });
    const edgeMesh = new THREE.Mesh(edgeGeo, edgeMat);
    edgeMesh.frustumCulled = false;
    edgeMesh.renderOrder = 4;

    /* ---- 3. BACKBONE → merged tubes (center ROUTER → each anatomical hub) ---- */
    const bbRandom = createSeededRandom(0x4242424e); // "BBBN" — own deterministic stream
    const router = HUBS[HUBS.length - 1];
    const tubeGeoms: THREE.BufferGeometry[] = [];
    for (let i = 0; i < HUBS.length - 1; i++) {
      const hub = HUBS[i];
      const mid = new THREE.Vector3().lerpVectors(router.inside, hub.inside, 0.5);
      // Slight bow so the four buses don't read as flat spokes.
      mid.addScaledVector(randomUnit(bbRandom), 0.03);
      const curve = new THREE.CatmullRomCurve3([router.inside.clone(), mid, hub.inside.clone()]);
      const g = new THREE.TubeGeometry(curve, 32, BACKBONE_TUBE_RADIUS, 6, false);
      const vc = g.attributes.position.count;
      const cArr = new Float32Array(vc * 3);
      const pArr = new Float32Array(vc);
      const sArr = new Float32Array(vc);
      const phase = bbRandom() * TAU;
      const speed = 0.4 + bbRandom() * 0.8; // backbone pulses slower (major bus)
      for (let v = 0; v < vc; v++) {
        cArr[v * 3] = BACKBONE_TINT.r;
        cArr[v * 3 + 1] = BACKBONE_TINT.g;
        cArr[v * 3 + 2] = BACKBONE_TINT.b;
        pArr[v] = phase;
        sArr[v] = speed;
      }
      g.setAttribute('aWireColor', new THREE.BufferAttribute(cArr, 3));
      g.setAttribute('aPhase', new THREE.BufferAttribute(pArr, 1));
      g.setAttribute('aSpeed', new THREE.BufferAttribute(sArr, 1));
      tubeGeoms.push(g);
    }
    const backboneGeo = mergeGeometries(tubeGeoms);
    tubeGeoms.forEach((g) => g.dispose());
    const backboneMat = new THREE.ShaderMaterial({
      vertexShader: BACKBONE_VERTEX,
      fragmentShader: WIRE_FRAGMENT,
      uniforms: {
        uTime: uniforms.uTime,
        uBurst: uniforms.uBurst,
        uHold: uniforms.uHold,
        uOpen: openPlaces.uOpen, uAlong: openPlaces.uAlong,
        uArrival: uniforms.uArrival,
        uReducedMotion: reducedMotionUniform.current,
        uSignalGain: { value: SIGNAL_GAIN },
        uCarrierGain: { value: BACKBONE_CARRIER_GAIN }, // the major bus: wire slightly brighter than the edges
      },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: true,
    });
    const backboneMesh = new THREE.Mesh(backboneGeo, backboneMat);
    backboneMesh.frustumCulled = false;
    backboneMesh.renderOrder = 4;

    return {
      nodeMesh, nodeGeo, nodeMat, edgeMesh, edgeGeo, edgeMat, backboneMesh, backboneGeo, backboneMat,
      activationArr, activationTimes, activationAttr, hubOfInstance,
    };
  }, [uniforms, tier, real]);

  // P2 — live firing: bump the activation of the hub a real cognition event maps
  // to (DATA-TRUE; same tool->lobe routing the cortex uses), then decay it each
  // frame. The lattice stays a pure SUBSCRIBER. useFrame is a no-op while idle.
  const firingRef = useRef(false);
  useEffect(() => {
    const { activationArr, activationTimes, activationAttr, hubOfInstance } = built;
    if (!cognitionAllowed) {
      // Retire previously admitted light as well as late legacy events. Keep
      // the same topology/material/instance identity through hold and release.
      activationArr.fill(0);
      firingRef.current = false;
      activationAttr.needsUpdate = true;
      return;
    }
    return subscribeCognition((event) => {
      const target = hubIndexForEvent(event);
      if (target === null) return;
      const amount = target === -1 ? 0.6 : 1.0;
      const admittedAt = performance.now();
      for (let i = 0; i < activationArr.length; i++) {
        if (target === -1 || hubOfInstance[i] === target) {
          const remaining = decayRegionalLight(activationArr[i], admittedAt - activationTimes[i]);
          activationArr[i] = Math.max(remaining, amount);
          activationTimes[i] = admittedAt;
        }
      }
      firingRef.current = true;
    });
  }, [built, cognitionAllowed]);

  // Dev-only live tuning dial — mirrors window.__POINTFIELD for the point-field.
  // Tune the lattice vividness live in the operator's real-GPU browser, then
  // report values to bake as the new TUNABLES defaults. Friendly keys map onto
  // the three materials' brightness uniforms:
  //   window.__NODELATTICE.nodeGain        = 1.6   // node sphere brightness (NODE_GAIN)
  //   window.__NODELATTICE.edgeCarrier     = 5     // lobe-wire always-on glow (EDGE_CARRIER_GAIN)
  //   window.__NODELATTICE.backboneCarrier = 5.5   // major-bus wire glow (BACKBONE_CARRIER_GAIN)
  //   window.__NODELATTICE.signalGain      = 4     // travelling-packet peak luma (SIGNAL_GAIN)
  // Skipped in production. Honest caveat: pushing brightness too far re-invites
  // the additive white-haze the crisp pass just killed — dial up gently.
  useEffect(() => {
    if (typeof window === 'undefined' || process.env.NODE_ENV === 'production') return;
    const { nodeMat, edgeMat, backboneMat } = built;
    const dial: Record<string, { get: () => number; set: (v: number) => void }> = {
      nodeGain: {
        get: () => nodeMat.uniforms.uNodeGain.value,
        set: (v) => { nodeMat.uniforms.uNodeGain.value = v; },
      },
      edgeCarrier: {
        get: () => edgeMat.uniforms.uCarrierGain.value,
        set: (v) => { edgeMat.uniforms.uCarrierGain.value = v; },
      },
      backboneCarrier: {
        get: () => backboneMat.uniforms.uCarrierGain.value,
        set: (v) => { backboneMat.uniforms.uCarrierGain.value = v; },
      },
      signalGain: {
        // both wire materials share one SIGNAL_GAIN — keep the dial in lock-step.
        get: () => edgeMat.uniforms.uSignalGain.value,
        set: (v) => {
          edgeMat.uniforms.uSignalGain.value = v;
          backboneMat.uniforms.uSignalGain.value = v;
        },
      },
    };
    const w = window as unknown as { __NODELATTICE?: unknown };
    w.__NODELATTICE = new Proxy(
      {},
      {
        get: (_t, key: string) => dial[key]?.get(),
        set: (_t, key: string, value: number) => {
          dial[key]?.set(value);
          return true;
        },
        ownKeys: () => Object.keys(dial),
        getOwnPropertyDescriptor: () => ({ enumerable: true, configurable: true }),
      },
    );
    return () => {
      delete w.__NODELATTICE;
    };
  }, [built]);

  useFrame(() => {
    if (!firingRef.current) return;
    const { activationArr, activationTimes, activationAttr } = built;
    // Preserve the existing60Hz response in elapsed seconds: a30Hz phone
    // must not hold a regional light twice as long, nor120Hz extinguish it
    // twice as fast. Use the measured local admission clock, not the entire
    // renderer delta: its first paint may follow a long interval BEFORE the
    // event arrived. No server timestamp or shader/ambient clock is involved.
    const now = performance.now();
    let maxAct = 0;
    for (let i = 0; i < activationArr.length; i++) {
      const a = decayRegionalLight(activationArr[i], now - activationTimes[i]);
      activationArr[i] = a;
      activationTimes[i] = now;
      if (a > maxAct) maxAct = a;
    }
    if (maxAct < 0.003) {
      activationArr.fill(0);
      firingRef.current = false;
    }
    activationAttr.needsUpdate = true;
  });

  useEffect(() => {
    return () => {
      built.nodeGeo.dispose();
      built.nodeMat.dispose();
      built.edgeGeo.dispose();
      built.edgeMat.dispose();
      built.backboneGeo.dispose();
      built.backboneMat.dispose();
    };
  }, [built]);

  // A closed head costs nothing for what it hides.
  const inside = useRef<THREE.Group>(null);
  useFrame(() => { if (inside.current) inside.current.visible = openPlaces.anyOpen; });

  return (
    <group ref={inside}>
      <primitive object={built.nodeMesh} />
      <primitive object={built.edgeMesh} />
      <primitive object={built.backboneMesh} />
    </group>
  );
}
