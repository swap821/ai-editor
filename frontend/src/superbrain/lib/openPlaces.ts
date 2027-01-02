// Where the being's head opens. At rest it is closed; it opens where it thinks, at the
// place a human brain would use: in front for plans and memory, at the side for reading
// and searching, on top for doing and checking, at the back for signals.
import * as THREE from 'three';
import { HUBS, hubIndexForEvent } from '../components/canvas/nodeLatticeData';

/** An opening has its own measure: 0 its middle, RIM its rim. */
const RIM = 0.8;
/** It is a cleft, not a hole: LONG the way the folds run there, NARROW across, with a BEND in
 *  it, and its sides are made of folds: ridges lean in, furrows draw back (FRAY). A round
 *  opening looked like an eye, and a glowing one like a wound. */
const LONG = 1.8, NARROW = 0.56, BEND = 0.34, FRAY = 0.4;
/** openIn: *way* from an opening's middle, as the eye sees it, in the opening's own measure;
 *  openOut: back again. openEdge: how far *place* is from the nearest opening. openAt: how
 *  open the head is there, 0 closed, 1 open. openGlow: how much of the light inside reaches
 *  *place*. openNear: 0 deep in an opening, 1 near the eye. openAside: the folds part like a
 *  curtain, only to the sides: what lay over the opening lies beside it now, and w says how
 *  much of its light a dot may keep where they crowd. The width travels in uOpen.w, so a head
 *  that comes nearer opens as wide. */
export const OPEN_GLSL = /* glsl */ `
  uniform vec4 uOpen[${HUBS.length}];
  uniform vec2 uAlong[${HUBS.length}];
  float openHalf(float along) { return ${NARROW.toFixed(2)} * (1.0 + 0.24 * sin(2.7 * along + 0.9)); }
  float openBend(float along) { return ${BEND.toFixed(2)} * sin(1.9 * along + 0.5); }
  float openRim(float ridge) { return ${RIM.toFixed(1)} * (1.0 + ${FRAY.toFixed(1)} * (0.5 - ridge)); }
  vec2 openIn(int i, vec2 way) {
    vec2 a = uAlong[i];
    vec2 q = vec2(dot(way, a), a.x * way.y - a.y * way.x) / uOpen[i].w;
    return vec2(q.x / ${LONG.toFixed(1)}, (q.y - openBend(q.x)) / openHalf(q.x));
  }
  vec2 openOut(int i, vec2 q) {
    vec2 a = uAlong[i];
    float along = q.x * ${LONG.toFixed(1)}, across = q.y * openHalf(along) + openBend(along);
    return vec2(a.x * along - a.y * across, a.y * along + a.x * across) * uOpen[i].w;
  }
  float openEdge(vec3 place) {
    float edge = 9.0;
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w > 0.0) edge = min(edge, length(openIn(i, place.xy * (uOpen[i].z / place.z) - uOpen[i].xy)));
    }
    return edge;
  }
  float openAt(vec3 place) { return 1.0 - smoothstep(${(RIM * 0.9).toFixed(2)}, ${(RIM * 1.125).toFixed(2)}, openEdge(place)); }
  float openGlow(vec3 place) {
    float glow = 0.0;
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w <= 0.0) continue;
      vec3 way = (place - uOpen[i].xyz) / uOpen[i].w;
      glow = max(glow, 1.0 / (1.0 + 2.5 * dot(way, way)));
    }
    return glow;
  }
  float openNear(vec3 place) {
    float near = 0.5;
    for (int i = 0; i < ${HUBS.length}; i++) {
      vec3 way = place - uOpen[i].xyz;
      if (length(way) < 2.5 * uOpen[i].w) near = clamp(0.5 + 0.45 * way.z / uOpen[i].w, 0.0, 1.0);
    }
    return near;
  }
  vec4 openAside(vec3 place, float rim) {
    float light = 1.0;
    for (int i = 0; i < ${HUBS.length}; i++) {
      if (uOpen[i].w <= 0.0) continue;
      float deeper = place.z / uOpen[i].z;
      vec2 q = openIn(i, place.xy / deeper - uOpen[i].xy);
      float gap = sqrt(max(rim * rim - q.x * q.x, 0.0)), off = max(abs(q.y), 0.001);
      float aside = pow(off * off * off + gap * gap * gap, 1.0 / 3.0);
      light *= pow(off / aside, 1.3);
      place.xy = (uOpen[i].xy + openOut(i, vec2(q.x, q.y < 0.0 ? -aside : aside))) * deeper;
    }
    return vec4(place, light);
  }`;

export interface Mind {
  /** False when you stopped it or it waits for your yes: then nothing opens. */
  awake: boolean;
  thinking: boolean;
  checking: boolean;
}

/** How wide a place opens, in the head's own size (the head is about one wide). */
const WIDTH = 0.16;
/** One step of work is over in a moment; its place stays open long enough to be seen. */
const STEP_S = 1.6;
const OPENS = 4, CLOSES = 2.2;
const at = (key: string) => HUBS.findIndex((hub) => hub.key === key);
const FRONT = at('CAUSAL'), TOP = at('LATTICE');

export class OpenPlaces {
  /** In view space: where (x, y, z) and how wide (w). Set at the draw itself. */
  readonly uOpen = { value: HUBS.map(() => new THREE.Vector4()) };
  /** Which way each opening runs, as the eye sees it. */
  readonly uAlong = { value: HUBS.map(() => new THREE.Vector2(1, 0)) };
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
    HUBS.forEach(({ inside, along }, i) => {
      const { x, y, z } = this.place.copy(inside).applyMatrix4(head.matrixWorld).applyMatrix4(camera.matrixWorldInverse);
      this.uOpen.value[i].set(x, y, z, this.open[i] * size);
      this.place.copy(along).transformDirection(head.matrixWorld).transformDirection(camera.matrixWorldInverse);
      // Seen end on it has no direction: then it keeps the last one.
      if (Math.hypot(this.place.x, this.place.y) > 0.05) this.uAlong.value[i].set(this.place.x, this.place.y).normalize();
    });
  }
}

/** The one head's. Its surface, its dots and the network inside all read it. */
export const openPlaces = new OpenPlaces();
