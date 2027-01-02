// Where the being's head opens. At rest it is closed; it opens where it thinks, at the
// place a human brain would use: in front for plans and memory, at the side for reading
// and searching, on top for doing and checking, at the back for signals.
import * as THREE from 'three';
import { BRAIN_CENTER, HUBS, hubIndexForEvent } from '../components/canvas/nodeLatticeData';

/** Where the rim of a hole lies, in its own width. */
const RIM = 0.8;
/** openEdge: how far from the nearest opening the eye looks through *place*: 0 its middle,
 *  0.8 its rim. openAt: how open the head is there, 0 closed, 1 open. openGlow: how much of
 *  the light inside reaches *place*. openAside: the folds part like a curtain: what lay over
 *  the hole now lies bunched at its rim. The width of a hole travels in w, so a head that
 *  comes nearer opens as wide. */
export const OPEN_GLSL = /* glsl */ `
  uniform vec4 uOpen[${HUBS.length}];
  // How wide an opening is that way: longer than high and a little crooked, as grown.
  float openWide(vec4 open, vec2 way) {
    vec2 to = way / max(length(way), 0.0001);
    return open.w * (1.0 + 0.16 * (to.x * to.x - to.y * to.y) + 0.1 * to.y * (3.0 - 4.0 * to.y * to.y) - 0.07 * to.x);
  }
  float openEdge(vec3 place) {
    float edge = 9.0;
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w <= 0.0) continue;
      vec2 way = place.xy * (uOpen[i].z / place.z) - uOpen[i].xy;
      edge = min(edge, length(way) / openWide(uOpen[i], way));
    }
    return edge;
  }
  float openAt(vec3 place) { return 1.0 - smoothstep(0.72, 0.9, openEdge(place)); }
  float openGlow(vec3 place) {
    float glow = 0.0;
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w <= 0.0) continue;
      vec3 way = (place - uOpen[i].xyz) / uOpen[i].w;
      glow = max(glow, 1.0 / (1.0 + 2.5 * dot(way, way)));
    }
    return glow;
  }
  vec3 openAside(vec3 place) {
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w <= 0.0) continue;
      float deeper = place.z / uOpen[i].z;
      vec2 way = place.xy / deeper - uOpen[i].xy;
      float edge = max(length(way) / openWide(uOpen[i], way), 0.001);
      float after = pow(edge * edge * edge + ${(RIM ** 3).toFixed(3)}, 1.0 / 3.0);
      place.xy = (uOpen[i].xy + way * after / edge) * deeper;
    }
    return place;
  }`;

export interface Mind {
  /** False when you stopped it or it waits for your yes: then nothing opens. */
  awake: boolean;
  thinking: boolean;
  checking: boolean;
}

/** How wide a place opens, in the head's own size (the head is about one wide). */
const WIDTH = 0.16;
/** The networks lie a little inside the head, and so do the holes over them. */
const INWARD = 0.1;
/** One step of work is over in a moment; its place stays open long enough to be seen. */
const STEP_S = 1.6;
const OPENS = 4, CLOSES = 2.2;
const at = (key: string) => HUBS.findIndex((hub) => hub.key === key);
const FRONT = at('CAUSAL'), TOP = at('LATTICE');

export class OpenPlaces {
  /** In view space: where (x, y, z) and how wide (w). Set at the draw itself. */
  readonly uOpen = { value: HUBS.map(() => new THREE.Vector4()) };
  readonly open = HUBS.map(() => 0);
  anyOpen = false;
  private readonly until = HUBS.map(() => -Infinity);
  private readonly place = new THREE.Vector3();

  /** A real step of work, from the bus every organ listens to. */
  worksAt(event: Parameters<typeof hubIndexForEvent>[0], now: number): void {
    const hub = hubIndexForEvent(event);
    if (hub !== null && hub >= 0) this.until[hub] = now + STEP_S;
  }

  tick(seconds: number, now: number, mind: Mind, atOnce: boolean): void {
    this.anyOpen = false;
    for (let i = 0; i < HUBS.length; i++) {
      if (!mind.awake) this.until[i] = -Infinity;
      const open = mind.awake && (now < this.until[i] || (mind.thinking && i === FRONT) || (mind.checking && i === TOP));
      const goal = open ? WIDTH : 0;
      const next = atOnce ? goal : THREE.MathUtils.damp(this.open[i], goal, open ? OPENS : CLOSES, seconds);
      this.open[i] = !open && next < 0.01 ? 0 : next;
      if (this.open[i] > 0) this.anyOpen = true;
    }
  }

  /** The places move with the head and the eye. */
  follow(head: THREE.Object3D, camera: THREE.Camera): void {
    const size = this.place.setFromMatrixScale(head.matrixWorld).x;
    HUBS.forEach(({ pos }, i) => {
      this.place.lerpVectors(pos, BRAIN_CENTER, INWARD).applyMatrix4(head.matrixWorld).applyMatrix4(camera.matrixWorldInverse);
      this.uOpen.value[i].set(this.place.x, this.place.y, this.place.z, this.open[i] * size);
    });
  }
}

/** The one head's. Its surface, its dots and the network inside all read it. */
export const openPlaces = new OpenPlaces();
