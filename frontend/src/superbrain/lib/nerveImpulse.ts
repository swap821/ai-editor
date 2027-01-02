/**
 * nerveImpulse — light on the one nerve between the words and the being.
 *
 * Three things make a light, and nothing else: a word you finished, what you sent,
 * and a phrase GAGOS says. The page starts them (workbench/useNerveSignals.js).
 *
 *   a word   the line -> the nerve -> the root, and a ring spreads over the ground there
 *   Send     the line -> the nerve -> the root -> up the spine into the head
 *   a phrase down the spine -> the root -> the nerve -> the line -> the words
 *
 * The nerve draws its own part (CommandNerve3D), the body draws the rest
 * (BrainPointField). No timers and no subscriptions: whoever draws asks for the lights
 * of this moment.
 */

export type ImpulseKind = 'word' | 'send' | 'voice';

interface Impulse {
  kind: ImpulseKind;
  /** When it enters the nerve. */
  startsAt: number;
}

interface Course {
  /** How long it is on the nerve. */
  travelMs: number;
  /** Its light at the brightest, 0..1. */
  brightness: number;
  /** Half its length, as a share of the nerve. */
  halfLength: number;
  toTheBeing: boolean;
}

export const IMPULSES: Record<ImpulseKind, Course> = {
  word: { travelMs: 460, brightness: 0.55, halfLength: 0.035, toTheBeing: true },
  send: { travelMs: 320, brightness: 1, halfLength: 0.11, toTheBeing: true },
  voice: { travelMs: 420, brightness: 0.6, halfLength: 0.06, toTheBeing: false },
};

/** How long a phrase takes from the head down to the root. */
export const SPINE_MS = 360;
/** More than this at once is a flood, not a sentence. */
export const MAX_IMPULSES = 6;
/** Numbers per light: the place (0 the words, 1 the being), the brightness, half the
 *  length, and whose it is (0 yours, 1 GAGOS's). One vec4 in the shader. */
export const LIGHT_SIZE = 4;

/** The share of the way in which a light comes up, and goes out again. */
const EDGE = 0.1;
/** How long the end that was reached keeps glowing. */
const GLOW_MS = 520;
/** How long a ring runs over the ground, and how far: 1 is the outermost ring. */
const DROP_MS = 1100;
const DROP_REACH = 1.2;

export interface NerveLight {
  count: number;
  lights: Float32Array;
  /** The glow left at each end by what has just arrived there, 0..1. */
  words: number;
  being: number;
}

export interface BodyLight {
  /** The two newest rings on the ground: place, brightness, place, brightness. */
  drops: Float32Array;
  /** Where a phrase is on its way down: 1 the head, 0 the root, -1 none. */
  voiceAt: number;
}

export function nerveLight(): NerveLight {
  return { count: 0, lights: new Float32Array(MAX_IMPULSES * LIGHT_SIZE), words: 0, being: 0 };
}

export function bodyLight(): BodyLight {
  return { drops: new Float32Array(4), voiceAt: -1 };
}

/** So long after a word of yours you still count as writing. */
const WRITES_MS = 5000;

let impulses: Impulse[] = [];
let wordAt = -Infinity;

export function sendImpulse(kind: ImpulseKind, startsAt: number = performance.now()): void {
  const now = startsAt;
  if (kind === 'word') wordAt = now;
  impulses = impulses.filter((one) => now - one.startsAt < IMPULSES[one.kind].travelMs + DROP_MS);
  impulses.push({ kind, startsAt });
  if (impulses.length <= MAX_IMPULSES) return;
  const spare = impulses.findIndex((one) => one.kind !== 'send');
  impulses.splice(Math.max(0, spare), 1);
}

export function clearImpulses(): void {
  impulses = [];
  wordAt = -Infinity;
}

/** Whether you finished a word a moment ago. */
export function writesNow(now: number = performance.now()): boolean {
  return now - wordAt < WRITES_MS;
}

/** When the newest thing you sent reaches the being, or null. */
export function sendArrivesAt(): number | null {
  const sent = impulses.filter((one) => one.kind === 'send').pop();
  return sent ? sent.startsAt + IMPULSES.send.travelMs : null;
}

/** The nerve at *now*, written into *out*: nothing is allocated per picture. */
export function readNerve(now: number, out: NerveLight): NerveLight {
  out.count = 0;
  out.words = 0;
  out.being = 0;
  for (const { kind, startsAt } of impulses) {
    const course = IMPULSES[kind];
    const way = (now - startsAt) / course.travelMs;
    if (way < 0) continue;
    if (way < 1) {
      const at = out.count * LIGHT_SIZE;
      out.lights[at] = course.toTheBeing ? way : 1 - way;
      out.lights[at + 1] = course.brightness * Math.min(1, way / EDGE, (1 - way) / EDGE);
      out.lights[at + 2] = course.halfLength;
      out.lights[at + 3] = kind === 'voice' ? 1 : 0;
      out.count += 1;
      continue;
    }
    const left = 1 - (now - startsAt - course.travelMs) / GLOW_MS;
    if (left <= 0) continue;
    const glow = course.brightness * left * left;
    if (course.toTheBeing) out.being = Math.max(out.being, glow);
    else out.words = Math.max(out.words, glow);
  }
  return out;
}

/** The body's part at *now*, written into *out*. */
export function readBody(now: number, out: BodyLight): BodyLight {
  out.drops.fill(0);
  out.voiceAt = -1;
  let shown = 0;
  for (let i = impulses.length - 1; i >= 0; i -= 1) {
    const { kind, startsAt } = impulses[i];
    if (kind === 'voice') {
      const way = 1 - (startsAt - now) / SPINE_MS;
      if (way >= 0 && way < 1) out.voiceAt = 1 - way;
      continue;
    }
    const since = (now - startsAt - IMPULSES[kind].travelMs) / DROP_MS;
    if (since < 0 || since >= 1 || shown === 2) continue;
    out.drops[shown * 2] = DROP_REACH * (1 - (1 - since) * (1 - since));
    out.drops[shown * 2 + 1] = IMPULSES[kind].brightness * (1 - since) * (1 - since);
    shown += 1;
  }
  return out;
}
