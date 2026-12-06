/**
 * The brain's region colours (vertex tint by lobe, value noise) and the wave
 * origins.
 *
 * Moved verbatim out of SuperbrainScene.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. SuperbrainScene.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import * as THREE from 'three';

export const TAU = Math.PI * 2;

/* -------------------------------------------------------------------------- */
/*  Anatomical region vertex colors                                            */
/*                                                                             */
/*  Baked once per unique geometry into a "color" buffer attribute in          */
/*  brain-group-local space. clone(true) SHARES geometry between the brain,    */
/*  wireframe, aura and signal layers, so every layer can read the same        */
/*  attribute for free. The same pass bakes "objectPos" (group-local           */
/*  position) so the shaders can evaluate filaments and thought-waves in a     */
/*  stable object space regardless of the GLB's node transforms.               */
/* -------------------------------------------------------------------------- */

/**
 * Anterior (frontal / red-orange) end of the long horizontal axis (local Z).
 * With the group's rotation.y ≈ -0.78, local +Z maps to screen-LEFT, which is
 * where the red frontal lobe sits. Flip to -1 to mirror the whole anatomical
 * mapping in one line.
 */
const ANTERIOR_SIGN = +1;

/* Measured brain-group-local bounds of /models/brain.glb (root scale 0.01). */
const BRAIN_MIN = new THREE.Vector3(-0.379, -0.222, -0.439);

const BRAIN_MAX = new THREE.Vector3(0.382, 0.633, 0.553);

const REGION_FRONTAL_CORE = new THREE.Color('#ff3b28');

 // deep red-orange
const REGION_FRONTAL_EDGE = new THREE.Color('#ff7a26');

 // burnt orange blend
const REGION_PARIETAL = new THREE.Color('#19d4f0');

     // electric cyan crown
const REGION_TEMPORAL = new THREE.Color('#36f07a');

     // mid vivid green
const REGION_TEMPORAL_LIME = new THREE.Color('#a8e62b');

 // lower-mid lime
const REGION_OCCIPITAL = new THREE.Color('#9b3bff');

    // rear deep violet
const REGION_OCCIPITAL_HOT = new THREE.Color('#e62bd4');

 // rear magenta
const REGION_CEREBELLUM = new THREE.Color('#6a35ff');

   // ventral/stem deep violet

/** Minimum blended-region luminance BEFORE cavity darkening (keeps the
 *  underside violet instead of dropping to black). */
const REGION_LUMINANCE_FLOOR = 0.12;

/** Sulci (vertices below the mean shell radius) darken toward this factor.
 *  Softened from 0.30: the emission-led material model already keeps the
 *  base near-black, so heavy baked AO would just kill the rim/SSS tints. */
const CAVITY_DARKEN = 0.52;

/* ---------- 3-octave value noise (organic region boundaries) ---------- */

function hash3(ix: number, iy: number, iz: number): number {
  let n = Math.imul(ix, 374761393) ^ Math.imul(iy, 668265263) ^ Math.imul(iz, 1274126177);
  n = Math.imul(n ^ (n >>> 13), 1274126177);
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
}

function valueNoise3(x: number, y: number, z: number): number {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const iz = Math.floor(z);
  const fx = x - ix;
  const fy = y - iy;
  const fz = z - iz;
  const sx = fx * fx * (3 - 2 * fx);
  const sy = fy * fy * (3 - 2 * fy);
  const sz = fz * fz * (3 - 2 * fz);

  const c000 = hash3(ix, iy, iz);
  const c100 = hash3(ix + 1, iy, iz);
  const c010 = hash3(ix, iy + 1, iz);
  const c110 = hash3(ix + 1, iy + 1, iz);
  const c001 = hash3(ix, iy, iz + 1);
  const c101 = hash3(ix + 1, iy, iz + 1);
  const c011 = hash3(ix, iy + 1, iz + 1);
  const c111 = hash3(ix + 1, iy + 1, iz + 1);

  const x00 = c000 + (c100 - c000) * sx;
  const x10 = c010 + (c110 - c010) * sx;
  const x01 = c001 + (c101 - c001) * sx;
  const x11 = c011 + (c111 - c011) * sx;
  const y0 = x00 + (x10 - x00) * sy;
  const y1 = x01 + (x11 - x01) * sy;
  return y0 + (y1 - y0) * sz;
}

/** 3 octaves, output roughly centered on 0 (range about -0.5..0.5). */
function fbm3(x: number, y: number, z: number): number {
  const n =
    valueNoise3(x, y, z) * 0.5 +
    valueNoise3(x * 2.03 + 17.1, y * 2.03 + 9.7, z * 2.03 + 31.4) * 0.25 +
    valueNoise3(x * 4.07 + 47.2, y * 4.07 + 71.3, z * 4.07 + 5.9) * 0.125;
  return n / 0.875 - 0.5;
}

const smoothstep = (edge0: number, edge1: number, v: number) => {
  const t = THREE.MathUtils.clamp((v - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
};

/**
 * Bakes anatomical region colors into a vertex "color" attribute for every
 * unique geometry under `root`, plus an "objectPos" attribute holding the
 * brain-group-local position. Positions are taken in clone-root space (the
 * clone is never added to the scene, so matrixWorld === group-local space).
 */
export function applyRegionVertexColors(root: THREE.Object3D) {
  root.updateMatrixWorld(true);

  const center = new THREE.Vector3().addVectors(BRAIN_MIN, BRAIN_MAX).multiplyScalar(0.5);
  const halfExtents = new THREE.Vector3().subVectors(BRAIN_MAX, BRAIN_MIN).multiplyScalar(0.5);
  const halfZ = halfExtents.z;
  const spanY = BRAIN_MAX.y - BRAIN_MIN.y;
  const v = new THREE.Vector3();
  const out = new THREE.Color();
  const frontal = new THREE.Color();
  const temporal = new THREE.Color();
  const occipital = new THREE.Color();

  // Unique geometries (clone(true) SHARES them across the brain / wireframe /
  // aura layers). GLB-authored color attributes are intentionally overwritten:
  // some assets ship near-black ventral vertex colors that previously survived
  // the bake and rendered the stem zone black.
  const seen = new Set<THREE.BufferGeometry>();
  const entries: { geometry: THREE.BufferGeometry; matrixWorld: THREE.Matrix4 }[] = [];
  root.traverse((object) => {
    if (!(object instanceof THREE.Mesh)) return;
    const geometry = object.geometry as THREE.BufferGeometry;
    if (seen.has(geometry)) return;
    seen.add(geometry);
    entries.push({ geometry, matrixWorld: object.matrixWorld });
  });

  /* Pass 1 — ellipsoid-normalized shell radius per vertex. The global mean is
     the "smooth hull" reference: gyri crest above it, sulci dip below it. */
  const shellRadii: Float32Array[] = [];
  let radiusSum = 0;
  let vertexCount = 0;
  for (const { geometry, matrixWorld } of entries) {
    const position = geometry.getAttribute('position');
    const radii = new Float32Array(position.count);
    for (let i = 0; i < position.count; i++) {
      v.fromBufferAttribute(position, i).applyMatrix4(matrixWorld);
      const rx = (v.x - center.x) / halfExtents.x;
      const ry = (v.y - center.y) / halfExtents.y;
      const rz = (v.z - center.z) / halfExtents.z;
      const radius = Math.sqrt(rx * rx + ry * ry + rz * rz);
      radii[i] = radius;
      radiusSum += radius;
    }
    vertexCount += position.count;
    shellRadii.push(radii);
  }
  const meanRadius = vertexCount > 0 ? radiusSum / vertexCount : 1;

  /* Pass 2 — region colors + cavity darkening (sulci dark, gyri bright). */
  entries.forEach(({ geometry, matrixWorld }, entryIndex) => {
    const position = geometry.getAttribute('position');
    const radii = shellRadii[entryIndex];
    const colors = new Float32Array(position.count * 3);
    const objectPositions = new Float32Array(position.count * 3);

    for (let i = 0; i < position.count; i++) {
      v.fromBufferAttribute(position, i).applyMatrix4(matrixWorld);

      // Group-local position — the shaders' stable object space.
      objectPositions[i * 3] = v.x;
      objectPositions[i * 3 + 1] = v.y;
      objectPositions[i * 3 + 2] = v.z;

      // Normalized anatomical coordinates.
      const az = (ANTERIOR_SIGN * (v.z - center.z)) / halfZ;        // -1 rear .. +1 front
      const h = (v.y - BRAIN_MIN.y) / spanY;                        // 0 bottom .. 1 top

      // Organic boundary wobble — two decorrelated fbm samples.
      const n1 = fbm3(v.x * 7.0, v.y * 7.0, v.z * 7.0);
      const n2 = fbm3(v.x * 5.0 + 93.7, v.y * 5.0 + 11.3, v.z * 5.0 + 57.9);
      const azn = az + n1 * 0.34;
      const hn = h + n2 * 0.22;

      // Region weights (smooth, overlapping — blended, never hard-edged).
      const lowRear = smoothstep(0.12, 0.55, -azn) * smoothstep(0.42, 0.12, hn);
      // Height-damped so red owns the frontal FACE while the cyan crown keeps
      // the dome (red never climbs over the top).
      const wFrontal = smoothstep(0.22, 0.62, azn) * (1 - smoothstep(0.55, 0.85, hn) * 0.8);
      // Ventral / stem coverage: anything near the underside leans deep violet
      // (damped under the frontal lobe so the front underside stays warm).
      const ventral = smoothstep(0.3, 0.04, hn) * (1 - wFrontal * 0.6);
      const wCerebellum = lowRear * 1.4 + ventral * 1.1;
      // Occipital boosted 1.6x so violet/magenta wins the rear quarter (the
      // judges measured the rear silhouette reading green otherwise).
      const wOccipital = smoothstep(0.0, 0.45, -azn) * (1 - lowRear * 0.85) * 1.6;
      // Crown: no occipital damp + 1.4x so the top reads icy cyan, not pink.
      // Rear-damped: the cyan crown is a top sliver — the rear-top belongs to
      // the occipital violet.
      const wParietal = smoothstep(0.46, 0.78, hn) * (1 - wFrontal * 0.45)
        * (1 - smoothstep(0.1, 0.5, -azn) * 0.7) * 1.7;
      // Temporal green confined to the mid-lateral zone.
      const wTemporal = Math.max(
        (1 - smoothstep(0.05, 0.45, Math.abs(azn))) * smoothstep(0.78, 0.3, hn),
        0.02, // tiny floor keeps the total weight nonzero
      );

      // Intra-region gradients.
      frontal.lerpColors(REGION_FRONTAL_EDGE, REGION_FRONTAL_CORE, smoothstep(0.1, 0.65, azn));
      temporal.lerpColors(REGION_TEMPORAL, REGION_TEMPORAL_LIME, smoothstep(0.45, 0.18, hn));
      // Magenta sits LOW-rear, violet at the top — reversed so the hot pink
      // no longer bleeds into the cyan crown.
      occipital.lerpColors(REGION_OCCIPITAL, REGION_OCCIPITAL_HOT, smoothstep(0.75, 0.25, hn));

      // Sharpen region dominance: a linear blend of complementary hues makes
      // mud (red + cyan = washed pink). The exponent pushes each vertex toward
      // its strongest region while the fbm wobble keeps boundaries organic.
      const pFrontal = Math.pow(wFrontal, 1.85);
      const pParietal = Math.pow(wParietal, 1.85);
      const pTemporal = Math.pow(wTemporal, 1.85);
      const pOccipital = Math.pow(wOccipital, 1.85);
      const pCerebellum = Math.pow(wCerebellum, 1.85);

      const total = pFrontal + pParietal + pTemporal + pOccipital + pCerebellum;
      out.setRGB(
        (frontal.r * pFrontal + REGION_PARIETAL.r * pParietal + temporal.r * pTemporal +
          occipital.r * pOccipital + REGION_CEREBELLUM.r * pCerebellum) / total,
        (frontal.g * pFrontal + REGION_PARIETAL.g * pParietal + temporal.g * pTemporal +
          occipital.g * pOccipital + REGION_CEREBELLUM.g * pCerebellum) / total,
        (frontal.b * pFrontal + REGION_PARIETAL.b * pParietal + temporal.b * pTemporal +
          occipital.b * pOccipital + REGION_CEREBELLUM.b * pCerebellum) / total,
      );

      // Luminance floor BEFORE cavity darkening — no near-black region blends.
      const lum = out.r * 0.2126 + out.g * 0.7152 + out.b * 0.0722;
      if (lum < REGION_LUMINANCE_FLOOR) {
        if (lum < 1e-4) out.copy(REGION_CEREBELLUM);
        else out.multiplyScalar(REGION_LUMINANCE_FLOOR / lum);
      }

      // AO-like cavity darkening: vertices that dip below the mean shell
      // radius (sulci) fall toward CAVITY_DARKEN; gyral crests stay bright.
      const depth = smoothstep(meanRadius * 1.06, meanRadius * 0.84, radii[i]);
      const ao = 1 - depth * (1 - CAVITY_DARKEN);

      colors[i * 3] = out.r * ao;
      colors[i * 3 + 1] = out.g * ao;
      colors[i * 3 + 2] = out.b * ao;
    }

    geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    geometry.setAttribute('objectPos', new THREE.BufferAttribute(objectPositions, 3));
  });
}

/* -------------------------------------------------------------------------- */
/*  Thought-wave scheduling (CPU side)                                         */
/*                                                                             */
/*  Waves fire at Poisson-ish 3–8 s intervals AND on cognitionBus burst /      */
/*  knowledge-acquired events. Labeled knowledge lands near its anatomical     */
/*  region, so the SAME shard always lights the SAME cortex zone — causality   */
/*  is what upgrades "animated" to "sentient".                                 */
/* -------------------------------------------------------------------------- */

const WAVE_CENTER = new THREE.Vector3().addVectors(BRAIN_MIN, BRAIN_MAX).multiplyScalar(0.5);

const WAVE_HALF = new THREE.Vector3().subVectors(BRAIN_MAX, BRAIN_MIN).multiplyScalar(0.5);

export const WAVE_REGION_ANCHORS: { pattern: RegExp; origin: THREE.Vector3 }[] = [
  // Signal-flavored intake lands occipital (rear violet), archives temporal,
  // causal/graph work frontal, lattices on the parietal crown.
  { pattern: /SIGNAL|TITAN/i, origin: new THREE.Vector3(0.05, 0.31, -0.38 * ANTERIOR_SIGN) },
  { pattern: /ARCHIVE|MYTHOS|MEMORY/i, origin: new THREE.Vector3(0.34, 0.16, 0.11 * ANTERIOR_SIGN) },
  { pattern: /CAUSAL|GRAPH|DELTA/i, origin: new THREE.Vector3(0, 0.26, 0.48 * ANTERIOR_SIGN) },
  { pattern: /SEMANTIC|LATTICE/i, origin: new THREE.Vector3(0, 0.61, 0.11) },
];

export function randomWaveOrigin(random: () => number): THREE.Vector3 {
  const theta = random() * TAU;
  const phi = Math.acos(2 * random() - 1);
  return new THREE.Vector3(
    WAVE_CENTER.x + Math.sin(phi) * Math.cos(theta) * WAVE_HALF.x * 0.92,
    WAVE_CENTER.y + Math.cos(phi) * WAVE_HALF.y * 0.92,
    WAVE_CENTER.z + Math.sin(phi) * Math.sin(theta) * WAVE_HALF.z * 0.92,
  );
}

/** THE LIVING TURN: a dispatched tool lights the lobe that owns that kind of
 *  work — the same anatomy the region pins and wave anchors agree on. */
export function waveLabelForTool(tool: string): string {
  const t = tool.toLowerCase();
  if (/plan|orchestr|skill|recall|memory|lesson/.test(t)) return 'CAUSAL';
  if (/read|search|list|web|fetch|grep|inspect/.test(t)) return 'ARCHIVE';
  if (/create|edit|write|exec|verify|run|build/.test(t)) return 'LATTICE';
  return 'SIGNAL';
}

export function waveOriginForLabel(label: string | undefined, random: () => number): THREE.Vector3 {
  if (label) {
    for (const anchor of WAVE_REGION_ANCHORS) {
      if (anchor.pattern.test(label)) {
        return new THREE.Vector3(
          anchor.origin.x + (random() - 0.5) * 0.1,
          anchor.origin.y + (random() - 0.5) * 0.1,
          anchor.origin.z + (random() - 0.5) * 0.1,
        );
      }
    }
  }
  return randomWaveOrigin(random);
}
