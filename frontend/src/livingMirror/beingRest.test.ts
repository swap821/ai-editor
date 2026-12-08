import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { BEING_REST_QUERY, readBeingRestViewport, useBeingRestViewport } from './beingRest';

/** A controllable stand-in for the browser's media query list. */
function stubViewport(initial: boolean) {
  const listeners = new Set<() => void>();
  const list = {
    matches: initial,
    addEventListener: (type: string, listener: () => void) => {
      if (type === 'change') listeners.add(listener);
    },
    removeEventListener: (type: string, listener: () => void) => {
      if (type === 'change') listeners.delete(listener);
    },
  };
  const matchMedia = vi.fn((query: string) => ({
    ...list,
    matches: query === BEING_REST_QUERY && list.matches,
  }));
  vi.stubGlobal('matchMedia', matchMedia);
  return {
    listeners,
    resize(matches: boolean) {
      list.matches = matches;
      listeners.forEach((listener) => listener());
    },
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('beingRest', () => {
  it('asks for every screen the wide layout serves: 768px wide and 521px tall', () => {
    expect(BEING_REST_QUERY).toBe('(min-width: 768px) and (min-height: 521px)');
  });

  it('reads whether the screen matches the being-rest query', () => {
    const viewport = stubViewport(true);
    expect(readBeingRestViewport()).toBe(true);
    viewport.resize(false);
    expect(readBeingRestViewport()).toBe(false);
  });

  it('keeps the hook current as the window changes', () => {
    const viewport = stubViewport(false);
    const { result } = renderHook(() => useBeingRestViewport());
    expect(result.current).toBe(false);

    act(() => viewport.resize(true));
    expect(result.current).toBe(true);

    act(() => viewport.resize(false));
    expect(result.current).toBe(false);
  });

  it('stops listening once unmounted', () => {
    const viewport = stubViewport(true);
    const { unmount } = renderHook(() => useBeingRestViewport());
    expect(viewport.listeners.size).toBe(1);

    unmount();
    expect(viewport.listeners.size).toBe(0);
  });

  it('answers false where matchMedia is unavailable', () => {
    vi.stubGlobal('matchMedia', undefined);
    expect(readBeingRestViewport()).toBe(false);
    const { result } = renderHook(() => useBeingRestViewport());
    expect(result.current).toBe(false);
  });

  it('still reads the screen when the list cannot be subscribed to', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    const { result } = renderHook(() => useBeingRestViewport());
    expect(result.current).toBe(true);
  });
});
