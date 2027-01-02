// Where the being's head opens. At rest it is closed; it opens where it thinks, at the
// place a human brain would use: in front for plans and memory, at the side for reading
// and searching, on top for doing and checking, at the back for signals.
import * as THREE from 'three';
import { HUBS, hubIndexForEvent } from '../components/canvas/nodeLatticeData';

/** How open the head is where the eye looks through *place*: 0 closed, 1 open. The
 *  radius of a hole travels in w, so a head that comes nearer opens as wide. */
export const OPEN_GLSL = /* glsl */ `
  uniform vec4 uOpen[${HUBS.length}];
  float openAt(vec3 place) {
    float open = 0.0;
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w <= 0.0) continue;
      float away = distance(place.xy * (uOpen[i].z / place.z), uOpen[i].xy);
      open = max(open, 1.0 - smoothstep(0.72, 1.0, away / uOpen[i].w));
    }
    return open;
  }`;

export interface Mind {
  /** False when you stopped it or it waits for your yes: then nothing opens. */
  awake: boolean;
  thinking: boolean;
  checking: boolean;
}

/** How wide a place opens, in the head's own size (the head is about one wide). */
const WIDTH = 0.3;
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
      this.place.copy(pos).applyMatrix4(head.matrixWorld).applyMatrix4(camera.matrixWorldInverse);
      this.uOpen.value[i].set(this.place.x, this.place.y, this.place.z, this.open[i] * size);
    });
  }
}

/** The one head's. Its surface, its dots and the network inside all read it. */
export const openPlaces = new OpenPlaces();
