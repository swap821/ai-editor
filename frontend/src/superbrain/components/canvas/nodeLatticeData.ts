/**
 * NodeLattice's data: the anatomical hubs, the routing of events to them, and the lattice geometry built from real trails.
 *
 * Moved verbatim out of NodeLattice.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. NodeLattice.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import * as THREE from 'three';
import type { QualityTier } from '@/components/QualityTierProvider';
import type { FactEdge, TrailRow } from '@/lib/aiosAdapter';
import { createSeededRandom } from '@/lib/seededRandom';

export const TAU = Math.PI * 2;

// Existing60Hz response, evaluated in measured local milliseconds. Shared by
// event admission and paints so an unpainted interval cannot hide a new cue.
export function decayRegionalLight(value: number, elapsedMs: number): number {
  return value * Math.pow(0.93, Math.max(0, elapsedMs) * 0.06);
}

/* ---------------------------------------------------------------------------
 * Brain-group-local bounds of /models/brain.glb (root scale 0.01) — IDENTICAL
 * to the constants in SuperbrainScene. Nodes live in this same space (the
 * lattice mounts as a child of the BrainModel group, so the group's
 * BRAIN_SCALE/rotation/drift carry it for free — like CorticalSignals).
 * ------------------------------------------------------------------------- */
const BRAIN_MIN = new THREE.Vector3(-0.379, -0.222, -0.439);

const BRAIN_MAX = new THREE.Vector3(0.382, 0.633, 0.553);

export const BRAIN_CENTER = new THREE.Vector3().addVectors(BRAIN_MIN, BRAIN_MAX).multiplyScalar(0.5);

/** Risk R1 (clipping through the non-box mesh): keep placement 15% inward of
 *  the bounding box for Phase 1. A three-mesh-bvh inside-test is a later phase
 *  IF the operator sees leaks — the inward margin is the cheap honest first move. */
const INWARD = 0.85;

/* ---------------------------------------------------------------------------
 * THE HUBS — 4 REAL anatomical anchors (verbatim from SuperbrainScene's
 * WAVE_REGION_ANCHORS, ANTERIOR_SIGN=+1) + 1 AUTHORED central bus node.
 * Colors are the brain's own baked region palette, so the lattice reads as the
 * same organism. (Research correction #1: there is NO 5th data anchor — the
 * ROUTER node is a deliberately authored interior position, NOT a real anchor.)
 * ------------------------------------------------------------------------- */
export interface Hub {
  key: string;
  /** brain-group-local position */
  pos: THREE.Vector3;
  /** Where its network lies and the head opens over it: a little inside, folds all round. */
  inside: THREE.Vector3;
  /** The way the folds run there: its network and the opening over it are long that way. */
  along: THREE.Vector3;
  color: string;
  /** the work this lobe owns (waveLabelForTool routing), for P2 wiring */
  routes: string;
  authored?: boolean;
}

const hub = (key: string, pos: THREE.Vector3, along: [number, number, number], color: string, routes: string, authored = false): Hub =>
  ({ key, pos, inside: pos.clone().lerp(BRAIN_CENTER, 0.34), along: new THREE.Vector3(...along).normalize(), color, routes, authored });

export const HUBS: Hub[] = [
  hub('CAUSAL', new THREE.Vector3(0.0, 0.26, 0.48), [0, 0.35, -1], '#ff3b28', 'plan/skill/recall/memory'), // frontal
  hub('ARCHIVE', new THREE.Vector3(0.34, 0.16, 0.11), [0, 0.45, -1], '#36f07a', 'read/search/list/web/fetch'), // temporal
  hub('LATTICE', new THREE.Vector3(0.0, 0.61, 0.11), [0.3, -0.25, -1], '#19d4f0', 'create/edit/write/exec/verify'), // parietal crown
  hub('SIGNAL', new THREE.Vector3(0.05, 0.31, -0.38), [0, 1, 0.45], '#9b3bff', 'signal/route/security'), // occipital
  // AUTHORED (not a data anchor): the central compute/router bus the four lobes feed.
  hub('ROUTER', BRAIN_CENTER.clone(), [0, 0.5, -1], '#6a35ff', 'router/provider/security spine', true),
];

/* ---------------------------------------------------------------------------
 * TUNABLES — the operator's dials. Every visual knob lives here so the look
 * can be retuned without hunting through shader strings. The brightness levers
 * below (NODE_GAIN / *_CARRIER_GAIN / SIGNAL_GAIN) are also live-tunable at
 * runtime via window.__NODELATTICE (dev-only) — dial in the real browser, then
 * report the values to bake here as the new defaults.
 * ------------------------------------------------------------------------- */
/** Tier budget — conservative for a 16GB box (matches NODE_BRAIN_RESEARCH).
 *  Total NODE_COUNT = (HUBS.length) + (HUBS.length × satellites). */
export const SATELLITES_PER_HUB: Record<QualityTier, number> = { high: 24, medium: 16, low: 3 };

/** EDGE topology density: k-nearest INTRA-cluster links per satellite
 *  (cross-region links are backbone-only — R2). 0 = spokes only. */
export const EDGE_K: Record<QualityTier, number> = { high: 3, medium: 2, low: 0 };

/** NODE_SIZE — energy-sphere radii (brain-group-local units). */
const HUB_RADIUS = 0.036; // hardly larger than the others: a thick knot in an opening looks like a pupil

const SAT_RADIUS = 0.03;

/** EDGE_MAX_DIST proxy: satellite scatter radius around each hub. Clusters stay
 *  distinct (R2); intra-cluster k-NN only ever links within this sphere. */
export const LOBE_RADIUS = 0.11;

/** Presentation-only radius cap: fine nodes should reveal the cortex, not
 *  merge into filled lobes. Dense real-data regions share the same summed
 *  node-disc area budget; topology and strength-derived radii stay intact. */
export const NODE_RENDER_SCALE = 0.17;

export const NODE_REGION_AREA_BUDGET = 0.2;

/** GLOW levers (idle brightness; firing/burst push past the bloom knee). */
export const NODE_GAIN = 2.4;

 // node brightness: seen through an opening in the solid head, so crisp
                       // stars under the bloom knee, not a cloud of light
export const EDGE_CARRIER_GAIN = 3.6;

 // lobe-wire always-visible, fainter than the nodes it joins
export const BACKBONE_CARRIER_GAIN = 3.0;

 // major bus slightly brighter than lobe edges
export const SIGNAL_GAIN = 1.4;

 // packet peak luma just over 1: a glint, not a flash
/** FLOW_SPEED — packet travel multipliers (per-edge speed jitter on top). */
export const EDGE_TUBE_RADIUS = 0.002;

export const BACKBONE_TUBE_RADIUS = 0.003;

/** Map a tool name to the hub whose lobe owns that kind of work — MIRRORS
 *  SuperbrainScene.waveLabelForTool so the lattice and the cortex agree on
 *  which region a given tool lights. */
export function hubKeyForTool(tool: string): string {
  const t = tool.toLowerCase();
  if (/plan|orchestr|skill|recall|memory|lesson/.test(t)) return 'CAUSAL';
  if (/read|search|list|web|fetch|grep|inspect/.test(t)) return 'ARCHIVE';
  if (/create|edit|write|exec|verify|run|build/.test(t)) return 'LATTICE';
  return 'SIGNAL';
}

/** Which hub a REAL cognition-bus event should fire: a HUBS index, -1 for ALL
 *  hubs (a whole-organism pulse), or null for events the lattice ignores.
 *  DATA-TRUE — keyed off the real bus events + the engine's own tool->lobe
 *  routing (see WORKING_BRAIN_CANON_RESEARCH §1.2). The lattice is a pure
 *  SUBSCRIBER: it never publishes and never adds bus types. */
export function hubIndexForEvent(event: { type: string; label?: string; detail?: string }): number | null {
  const idx = (key: string) => HUBS.findIndex((h) => h.key === key);
  const label = event.label ?? '';
  const detail = event.detail ?? '';
  switch (event.type) {
    case 'route':
      return idx('ROUTER');
    case 'directive':
    case 'synthesis':
    case 'burst':
      return -1; // whole-organism pulse
    case 'agent-dispatch': {
      const m = detail.match(/tool engaged: (.+)/);
      if (m) return idx(hubKeyForTool(m[1]));
      if (/caste online/i.test(detail) || /INTENT|TRAIL WEAKENED/i.test(label)) return idx('CAUSAL');
      return idx('SIGNAL');
    }
    case 'knowledge-acquired': {
      if (/VERIFICATION/i.test(label)) return idx('LATTICE');
      if (/SKILL MASTERED|CAPABILITY EARNED|AUTONOMOUS/i.test(label) || /trail #/i.test(detail)) return idx('CAUSAL');
      if (/SIGNAL|TITAN/i.test(label)) return idx('SIGNAL');
      if (/ARCHIVE|MYTHOS|MEMORY/i.test(label)) return idx('ARCHIVE');
      if (/CAUSAL|GRAPH|DELTA/i.test(label)) return idx('CAUSAL');
      if (/SEMANTIC|LATTICE/i.test(label)) return idx('LATTICE');
      return idx('ARCHIVE'); // generic knowledge intake -> the archive lobe
    }
    default:
      return null; // approval-required/-resolved (uHold handles), telemetry, voice-speaking
  }
}

/* ---------------------------------------------------------------------------
 * PURE DATA MODEL (no THREE rendering) — unit-testable. The component below
 * turns this into InstancedMesh / merged TubeGeometry edges + backbone.
 * ------------------------------------------------------------------------- */
export interface LatticeNode {
  pos: THREE.Vector3;
  color: THREE.Color;
  radius: number;
  /** index into HUBS this node belongs to */
  hub: number;
  isHub: boolean;
  /** 0..1 normalized distance from BRAIN_CENTER — the COALESCENCE ignite delay
   *  (ROUTER core lights first, the four lobes bloom outward). Baked once. */
  igniteDelay: number;
}

export interface LatticeEdge {
  /** endpoint position refs (shared with the owning nodes) */
  a: THREE.Vector3;
  b: THREE.Vector3;
  color: THREE.Color;
  phase: number;
  speed: number;
}

export interface LatticeData {
  nodes: LatticeNode[];
  edges: LatticeEdge[];
}

/** Uniform direction on the unit sphere from a seeded PRNG. */
export function randomUnit(rng: () => number): THREE.Vector3 {
  const u = rng() * 2 - 1;
  const t = rng() * TAU;
  const s = Math.sqrt(Math.max(0, 1 - u * u));
  return new THREE.Vector3(s * Math.cos(t), s * Math.sin(t), u);
}

/** Keep a point 15% inside the brain bounding box (R1). What would lie outside is mirrored
 *  back in: held at the wall, half a network would stand there in one flat row. */
function keepInside(p: THREE.Vector3): void {
  const lo = new THREE.Vector3().lerpVectors(BRAIN_CENTER, BRAIN_MIN, INWARD);
  const hi = new THREE.Vector3().lerpVectors(BRAIN_CENTER, BRAIN_MAX, INWARD);
  for (const axis of ['x', 'y', 'z'] as const) {
    if (p[axis] > hi[axis]) p[axis] = 2 * hi[axis] - p[axis];
    if (p[axis] < lo[axis]) p[axis] = 2 * lo[axis] - p[axis];
  }
}

/** Largest center→corner distance of the inward-clamped box. Normalizes the
 *  per-node ignite delay into 0..1 so coalescence is resolution-independent. */
const MAX_CENTER_DIST = (() => {
  const lo = new THREE.Vector3().lerpVectors(BRAIN_CENTER, BRAIN_MIN, INWARD);
  const hi = new THREE.Vector3().lerpVectors(BRAIN_CENTER, BRAIN_MAX, INWARD);
  return Math.max(BRAIN_CENTER.distanceTo(lo), BRAIN_CENTER.distanceTo(hi));
})();

/** Max real nodes before we cap (prevents InstancedMesh explosion on big graphs). */
const MAX_REAL_NODES = 160;

/** Deterministic integer hash of a string — used to assign entities to hubs
 *  and to seed per-entity positional jitter. Stable across reloads. */
function strHash(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h;
}

/** A place in *hub*'s network: anywhere in a ball that is drawn long the way the folds run. */
function placeIn({ inside, along }: Hub, random: () => number): THREE.Vector3 {
  const off = randomUnit(random).multiplyScalar(LOBE_RADIUS * Math.cbrt(random()));
  const place = inside.clone().add(off).addScaledVector(along, off.dot(along) * 0.9);
  keepInside(place);
  return place;
}

/** Real-data input for buildLatticeData. Both fields are optional; whichever
 *  is non-empty first wins (graph > trails > synthetic). */
export interface RealLatticeData {
  graphEdges?: FactEdge[];
  trails?: TrailRow[];
}

/** Whether two answers build the same lattice to the eye. A trail fades a little
 *  every hour; that alone is no reason to build it anew. */
export function looksAlike(a: RealLatticeData, b: RealLatticeData): boolean {
  const visible = ({ graphEdges = [], trails = [] }: RealLatticeData) => JSON.stringify([
    graphEdges.map((e) => [e.subject, e.predicate, e.object, e.depth]),
    trails.map((t) => [t.skill_id, t.goal_pattern, t.strength.toFixed(2), t.freshness.toFixed(2)]),
  ]);
  return visible(a) === visible(b);
}

/**
 * Build the DATA-TRUE lattice topology. Deterministic (seeded) so mounts and
 * screenshot baselines stay identical.
 *
 * Priority: real.graphEdges → real.trails → synthetic fallback.
 * Edges are STRICTLY intra-region (each lobe is a distinct cluster) in the
 * synthetic path; cross-region connection is the backbone only.
 */
export function buildLatticeData(tier: QualityTier, real?: RealLatticeData): LatticeData {
  // House rule: never unseeded randomness.
  const random = createSeededRandom(0x4e4f4445); // "NODE"

  const igniteDelayFor = (p: THREE.Vector3) =>
    THREE.MathUtils.clamp(BRAIN_CENTER.distanceTo(p) / MAX_CENTER_DIST, 0, 1);

  /* ================================================================
   * BRANCH A — knowledge-graph edges (subject → predicate → object)
   * ============================================================== */
  if (real?.graphEdges && real.graphEdges.length > 0) {
    // Collect unique entity strings (subjects + objects).
    const entitySet = new Set<string>();
    for (const e of real.graphEdges) {
      entitySet.add(e.subject);
      entitySet.add(e.object);
    }
    // Cap: prefer shallowest entities (depth 1 before depth 2, etc.).
    // We use a stable sort keyed on the min depth the entity appears at.
    const depthOf = new Map<string, number>();
    for (const e of real.graphEdges) {
      depthOf.set(e.subject, Math.min(depthOf.get(e.subject) ?? 99, e.depth));
      depthOf.set(e.object, Math.min(depthOf.get(e.object) ?? 99, e.depth));
    }
    let entities = Array.from(entitySet).sort(
      (a, b) => (depthOf.get(a) ?? 0) - (depthOf.get(b) ?? 0),
    );
    if (entities.length > MAX_REAL_NODES) entities = entities.slice(0, MAX_REAL_NODES);

    // Build one LatticeNode per entity.
    const posMap = new Map<string, THREE.Vector3>();
    const nodes: LatticeNode[] = [];
    for (const entity of entities) {
      const h = strHash(entity);
      const hi = h % HUBS.length;
      const hub = HUBS[hi];
      // Seeded offset inside LOBE_RADIUS so positions are stable across re-renders.
      const rng = createSeededRandom(h);
      const pos = placeIn(hub, rng);
      posMap.set(entity, pos);
      const depth = depthOf.get(entity) ?? 1;
      nodes.push({
        pos,
        color: new THREE.Color(hub.color),
        radius: SAT_RADIUS,
        hub: hi,
        isHub: false,
        igniteDelay: THREE.MathUtils.clamp(depth / 3, 0, 1),
      });
    }

    // Build one LatticeEdge per fact (subject→object pair in entity set).
    const edgeRng = createSeededRandom(0x46415445); // "FATE"
    const edges: LatticeEdge[] = [];
    const entityInSet = new Set(entities);
    for (const e of real.graphEdges) {
      if (!entityInSet.has(e.subject) || !entityInSet.has(e.object)) continue;
      const a = posMap.get(e.subject)!;
      const b = posMap.get(e.object)!;
      const hi = strHash(e.subject) % HUBS.length;
      const color = new THREE.Color(HUBS[hi].color).multiplyScalar(0.85);
      edges.push({ a, b, color, phase: edgeRng() * TAU, speed: 0.5 + edgeRng() * 1.5 });
    }
    return { nodes, edges };
  }

  /* ================================================================
   * BRANCH B — live skill-trail nodes (pheromone map)
   * ============================================================== */
  if (real?.trails && real.trails.length > 0) {
    // Cap: prefer strongest (highest strength) trails.
    let trails = [...real.trails].sort((a, b) => b.strength - a.strength);
    if (trails.length > MAX_REAL_NODES) trails = trails.slice(0, MAX_REAL_NODES);

    const nodes: LatticeNode[] = [];
    const posBySkill = new Map<number, THREE.Vector3>();
    for (const t of trails) {
      const hi = strHash(t.goal_pattern) % HUBS.length;
      const hub = HUBS[hi];
      const rng = createSeededRandom(strHash(String(t.skill_id)));
      const pos = placeIn(hub, rng);
      posBySkill.set(t.skill_id, pos);
      nodes.push({
        pos,
        color: new THREE.Color(hub.color),
        // Even what it has almost forgotten stays visible through an opening.
        radius: SAT_RADIUS * 1.6 * (0.6 + THREE.MathUtils.clamp(t.strength, 0, 1) * 0.8),
        hub: hi,
        isHub: false,
        igniteDelay: THREE.MathUtils.clamp(1 - t.freshness, 0, 1),
      });
    }

    // Edges: link trails that share the same hub to their 1-2 nearest same-hub peers.
    const edgeRng = createSeededRandom(0x54524c53); // "TRLS"
    const edges: LatticeEdge[] = [];
    const seen = new Set<string>();
    for (let i = 0; i < trails.length; i++) {
      const ti = trails[i];
      const hiI = strHash(ti.goal_pattern) % HUBS.length;
      const posI = posBySkill.get(ti.skill_id)!;
      // Find up to 2 nearest same-hub peers.
      const peers = trails
        .map((tj, j) => ({
          j,
          hi: strHash(tj.goal_pattern) % HUBS.length,
          d: posI.distanceTo(posBySkill.get(tj.skill_id)!),
        }))
        .filter((x) => x.j !== i && x.hi === hiI)
        .sort((a, b) => a.d - b.d)
        .slice(0, 2);
      for (const { j } of peers) {
        const key = i < j ? `${i}-${j}` : `${j}-${i}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const posJ = posBySkill.get(trails[j].skill_id)!;
        const color = new THREE.Color(HUBS[hiI].color).multiplyScalar(0.8);
        edges.push({ a: posI, b: posJ, color, phase: edgeRng() * TAU, speed: 0.4 + edgeRng() });
      }
    }
    return { nodes, edges };
  }

  /* ================================================================
   * BRANCH C — synthetic fallback (original implementation, unchanged)
   * ============================================================== */

  /* ---- nodes: 1 hub per anchor + tier-budgeted satellites per lobe ---- */
  const nodes: LatticeNode[] = [];
  HUBS.forEach((hub, hi) => {
    const pos = hub.inside.clone();
    nodes.push({
      pos,
      color: new THREE.Color(hub.color),
      radius: HUB_RADIUS,
      hub: hi,
      isHub: true,
      igniteDelay: igniteDelayFor(pos),
    });
  });
  const satN = SATELLITES_PER_HUB[tier];
  HUBS.forEach((hub, hi) => {
    const base = new THREE.Color(hub.color);
    for (let s = 0; s < satN; s++) {
      // Uniform-in-sphere scatter (cbrt for even volume density).
      const p = placeIn(hub, random);
      // Slight per-node value variation gives the cluster depth.
      const c = base.clone().multiplyScalar(0.7 + random() * 0.5);
      nodes.push({
        pos: p,
        color: c,
        radius: SAT_RADIUS * (0.8 + random() * 0.5),
        hub: hi,
        isHub: false,
        igniteDelay: igniteDelayFor(p),
      });
    }
  });

  /* ---- edges: hub→satellite spokes + k-nearest INTRA-cluster links ---- */
  const edges: LatticeEdge[] = [];
  const k = EDGE_K[tier];
  HUBS.forEach((hub, hi) => {
    const hubNode = nodes.find((n) => n.hub === hi && n.isHub)!;
    const cluster = nodes.filter((n) => n.hub === hi && !n.isHub);
    const hubColor = new THREE.Color(hub.color);
    const pushEdge = (a: THREE.Vector3, b: THREE.Vector3, color: THREE.Color) =>
      edges.push({ a, b, color, phase: random() * TAU, speed: 0.5 + random() * 1.5 });

    // Spokes: every satellite links to its hub, faintly: the links between them carry the picture.
    cluster.forEach((sat) => pushEdge(hubNode.pos, sat.pos, hubColor.clone().multiplyScalar(0.3)));

    // k-nearest links within the cluster (deduped, intra-region only).
    if (k > 0) {
      const seen = new Set<string>();
      cluster.forEach((sat, si) => {
        const near = cluster
          .map((o, oi) => ({ oi, d: sat.pos.distanceTo(o.pos) }))
          .filter((x) => x.oi !== si)
          .sort((a, b) => a.d - b.d)
          .slice(0, k);
        near.forEach(({ oi }) => {
          const key = si < oi ? `${si}-${oi}` : `${oi}-${si}`;
          if (seen.has(key)) return;
          seen.add(key);
          pushEdge(sat.pos, cluster[oi].pos, hubColor.clone().multiplyScalar(0.85));
        });
      });
    }
  });

  return { nodes, edges };
}
