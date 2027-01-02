import { afterEach, describe, expect, it, vi } from 'vitest';
import { loadFolds, readFold, type FoldPicture } from './cortexFolds';

const picture: FoldPicture = { size: 2, data: new Uint8ClampedArray([
  255, 0, 0, 255, /**/ 0, 255, 0, 255,
  51, 102, 0, 255, /**/ 0, 0, 0, 255]) };

afterEach(() => vi.unstubAllGlobals());

describe('the painted folds', () => {
  it('say how high a place lies and how much light it catches', () => {
    expect(readFold(picture, 0.1, 0.1)).toEqual({ height: 1, light: 0 });
    expect(readFold(picture, 0.9, 0.1)).toEqual({ height: 0, light: 1 });
    expect(readFold(picture, 0.1, 0.9)).toEqual({ height: 0.2, light: 0.4 });
  });

  it('have an answer at and beyond their edges', () => {
    expect(readFold(picture, -3, 0)).toEqual({ height: 1, light: 0 });
    expect(readFold(picture, 1, 0)).toEqual({ height: 0, light: 1 });
  });

  it('are null, and not an error, when the picture does not come', async () => {
    vi.stubGlobal('fetch', async () => new Response('', { status: 404 }));
    expect(await loadFolds()).toBeNull();
    vi.stubGlobal('fetch', async () => { throw new TypeError('no connection'); });
    expect(await loadFolds()).toBeNull();
  });
});
