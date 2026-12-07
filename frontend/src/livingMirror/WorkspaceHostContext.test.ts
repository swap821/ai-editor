import { renderHook } from '@testing-library/react';
import { createElement, useContext, type ReactNode } from 'react';
import { describe, expect, it } from 'vitest';
import { WorkspaceHostContext } from './WorkspaceHostContext';

function readWithProviders(...values: boolean[]) {
  const wrapper = ({ children }: { children: ReactNode }) =>
    values.reduceRight<ReactNode>(
      (inner, value) => createElement(WorkspaceHostContext.Provider, { value }, inner),
      children,
    );
  return renderHook(() => useContext(WorkspaceHostContext), { wrapper }).result.current;
}

describe('WorkspaceHostContext', () => {
  it('reads false when there is no provider', () => {
    expect(readWithProviders()).toBe(false);
  });

  it('reads true inside a provider that supplies true', () => {
    expect(readWithProviders(true)).toBe(true);
  });

  it('lets the nearest provider win when providers are nested', () => {
    expect(readWithProviders(true, false)).toBe(false);
    expect(readWithProviders(false, true)).toBe(true);
  });
});
