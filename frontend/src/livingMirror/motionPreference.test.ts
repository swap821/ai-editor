import { afterEach, describe, expect, it, vi } from 'vitest';
import { detectSystemReducedMotion } from './motionPreference';

const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)';

function fakeSource(reduced: boolean) {
  const matchMedia = vi.fn(
    (query: string) => ({ matches: reduced && query === REDUCED_MOTION_QUERY }) as MediaQueryList,
  );
  return { matchMedia };
}

describe('detectSystemReducedMotion', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each([true, false])('reports %s as the source answers the reduced-motion query', (reduced) => {
    const source = fakeSource(reduced);

    expect(detectSystemReducedMotion(source)).toBe(reduced);
    expect(source.matchMedia).toHaveBeenCalledWith(REDUCED_MOTION_QUERY);
  });

  it('reports false when the source has no matchMedia', () => {
    const source = {} as Pick<Window, 'matchMedia'>;

    expect(detectSystemReducedMotion(source)).toBe(false);
  });

  it('reads the window preference when no source is given', () => {
    vi.stubGlobal('window', fakeSource(true));

    expect(detectSystemReducedMotion()).toBe(true);
  });

  it('reports false when no window exists', () => {
    vi.stubGlobal('window', undefined);

    expect(detectSystemReducedMotion()).toBe(false);
  });
});
