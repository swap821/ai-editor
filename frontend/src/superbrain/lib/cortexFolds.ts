// The folds of the being's head, from the operator's own painted brain.
//
// textures/being/folds.png is baked by tools/bake_folds.py from the painted normal.png
// and diffuse.png, which stay as they are: red is how high a place lies, green how much
// light it catches from above.

export interface FoldPicture { size: number; data: Uint8ClampedArray }

/** Later than this the head comes smooth: the being does not wait for its folds. */
const PATIENCE_MS = 2500;

/** How high a place of the head lies and how much light it catches, both 0 to 1. */
export function readFold({ size, data }: FoldPicture, u: number, v: number): { height: number; light: number } {
  const on = (at: number) => Math.min(size - 1, Math.max(0, Math.floor(at * size)));
  const at = (on(v) * size + on(u)) * 4;
  return { height: data[at] / 255, light: data[at + 1] / 255 };
}

/** The picture, or null: without it the head is smooth, never missing. */
export async function loadFolds(): Promise<FoldPicture | null> {
  try {
    const answer = await fetch('/textures/being/folds.png', { signal: AbortSignal.timeout(PATIENCE_MS) });
    if (!answer.ok) return null;
    const picture = await createImageBitmap(await answer.blob(), { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
    const ink = new OffscreenCanvas(picture.width, picture.height).getContext('2d')!;
    ink.drawImage(picture, 0, 0);
    return { size: picture.width, data: ink.getImageData(0, 0, picture.width, picture.height).data };
  } catch {
    return null;
  }
}
