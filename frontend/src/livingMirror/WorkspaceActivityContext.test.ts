import { createElement, type ReactNode } from 'react';
import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { WorkspaceActivityContext, useWorkspaceActive } from './WorkspaceActivityContext';

const provide = (value: boolean, children: ReactNode) =>
  createElement(WorkspaceActivityContext.Provider, { value }, children);

describe('useWorkspaceActive', () => {
  it('reports active when there is no provider', () => {
    const { result } = renderHook(() => useWorkspaceActive());

    expect(result.current).toBe(true);
  });

  it('follows the provider value as it changes', () => {
    let visible = false;
    const { result, rerender } = renderHook(() => useWorkspaceActive(), {
      wrapper: ({ children }: { children: ReactNode }) => provide(visible, children),
    });

    expect(result.current).toBe(false);

    visible = true;
    rerender();
    expect(result.current).toBe(true);

    visible = false;
    rerender();
    expect(result.current).toBe(false);
  });

  it('takes the value of the nearest provider', () => {
    const inactiveInsideActive = renderHook(() => useWorkspaceActive(), {
      wrapper: ({ children }: { children: ReactNode }) => provide(true, provide(false, children)),
    });
    const activeInsideInactive = renderHook(() => useWorkspaceActive(), {
      wrapper: ({ children }: { children: ReactNode }) => provide(false, provide(true, children)),
    });

    expect(inactiveInsideActive.result.current).toBe(false);
    expect(activeInsideInactive.result.current).toBe(true);
  });
});
