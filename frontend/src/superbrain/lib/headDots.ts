// The dots of the being's head, each in its own place.
//
// textures/being/head.bin is baked by tools/bake_head.py from the operator's own painted
// brain. First come the threads: dots like pearls on lines that run round every painted
// furrow. Then the skin between them, at even distances; its first dots alone are even too,
// so a weaker machine takes fewer and still sees no sand.

export interface HeadDots {
  count: number;
  /** So many of them lie on threads; they come first. */
  threads: number;
  place: Uint16Array;  // itemSize 3, in 65,535 steps of the head's box
  out: Int8Array;      // itemSize 3: away from the smooth head
  relief: Int8Array;   // itemSize 3: away from the folded skin, as the light meets it
  along: Int8Array;    // itemSize 3: the way the thread runs here
  height: Uint8Array;  // 0 the deepest furrow, 255 a ridge
  lane: Uint8Array;    // 0 skin, else the how manieth thread from its furrow
  weave: Uint8Array;   // which colour a dot wears where two meet
}

/** The box of the places (LOW and WIDE in tools/bake_head.py). */
export const HEAD_LOW = -0.5, HEAD_WIDE = 1.25;
const BYTES_A_DOT = 18, BEFORE = 8;
/** Later than this the head comes smooth: the being does not wait for its folds. */
const PATIENCE_MS = 2500;

/** What *file* holds, or null when it is something else (a missing file is answered with the page). */
export function readHead(file: ArrayBuffer): HeadDots | null {
  if (file.byteLength < BEFORE) return null;
  const [count, threads] = new Uint32Array(file, 0, 2);
  if (!count || threads > count || file.byteLength !== BEFORE + BYTES_A_DOT * count) return null;
  let at = BEFORE;
  const bytes = (size: number) => { at += size * count; return at - size * count; };
  return {
    count, threads,
    place: new Uint16Array(file, bytes(6), count * 3),
    out: new Int8Array(file, bytes(3), count * 3),
    relief: new Int8Array(file, bytes(3), count * 3),
    along: new Int8Array(file, bytes(3), count * 3),
    height: new Uint8Array(file, bytes(1), count),
    lane: new Uint8Array(file, bytes(1), count),
    weave: new Uint8Array(file, bytes(1), count),
  };
}

/** The dots, or null: without them the head is smooth, never missing. */
export async function loadHead(): Promise<HeadDots | null> {
  try {
    const answer = await fetch('/textures/being/head.bin', { signal: AbortSignal.timeout(PATIENCE_MS) });
    return answer.ok ? readHead(await answer.arrayBuffer()) : null;
  } catch {
    return null;
  }
}
