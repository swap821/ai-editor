import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useWarmModel } from './useWarmModel';

let asked;
beforeEach(() => {
  vi.useFakeTimers();
  asked = vi.fn(async () => new Response('{}'));
  vi.stubGlobal('fetch', asked);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('asks once, and again only when Ollama may have dropped the model', () => {
  const { result } = renderHook(() => useWarmModel({ enabled: true }));
  result.current();
  result.current();
  expect(asked).toHaveBeenCalledTimes(1);
  expect(asked).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/v1\/chat\/warm$/),
    expect.objectContaining({ method: 'POST', credentials: 'include' }),
  );
  vi.advanceTimersByTime(4 * 60_000);
  result.current();
  expect(asked).toHaveBeenCalledTimes(2);
});

it('leaves the laptop\'s model alone while Claude or GPT answers, and loads it when he chooses it again', () => {
  const { result, rerender } = renderHook((props) => useWarmModel({ enabled: true, ...props }), { initialProps: { modelId: 'plan.gpt-6.1-sol' } });
  result.current();
  rerender({ modelId: 'plan.claude-sonnet-5-5' });
  result.current();
  expect(asked).not.toHaveBeenCalled();
  rerender({ modelId: 'auto' });
  result.current();
  expect(asked).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(4 * 60_000);
  rerender({ modelId: undefined });
  result.current();
  expect(asked).toHaveBeenCalledTimes(2);
});

it('does nothing while the emergency stop is engaged', () => {
  const { result } = renderHook(() => useWarmModel({ enabled: false }));
  result.current();
  expect(asked).not.toHaveBeenCalled();
});

it('a failure is nobody\'s concern: the chat loads the model itself', async () => {
  asked.mockRejectedValue(new TypeError('Failed to fetch'));
  const { result } = renderHook(() => useWarmModel({ enabled: true }));
  expect(() => result.current()).not.toThrow();
  await vi.runAllTimersAsync();
});
