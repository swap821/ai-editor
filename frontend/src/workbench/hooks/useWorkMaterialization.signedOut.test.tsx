import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useWorkMaterialization } from './useWorkMaterialization';
import { __resetAiosAdapterForTests } from '../../superbrain/lib/aiosAdapter';

/** A sign-in ends after 12 hours. A work request then said "COGNITION FAULT:
 *  the stream ended before any code or reply arrived". */
let refusal: () => Response;

beforeEach(() => {
  __resetAiosAdapterForTests();
  vi.stubGlobal('fetch', vi.fn(async (url: string) => (
    String(url).includes('/api/generate') ? refusal() : new Response('{}', { status: 503 })
  )));
});

afterEach(() => {
  cleanup();
  __resetAiosAdapterForTests();
  vi.unstubAllGlobals();
});

const ask = 'write a python program to print hello world';
const answerTo = async (status: number, code: string | null, detail: string) => {
  refusal = () => new Response(JSON.stringify({ detail }), {
    status, headers: code ? { 'X-AIOS-Rejection-Code': code } : {},
  });
  const { result } = renderHook(() => useWorkMaterialization({
    setOnline: vi.fn(), setMilestones: vi.fn(), chatModelId: undefined,
  }));
  await act(async () => { await result.current.submit(ask, { work: true }); });
  return result.current.messages[result.current.messages.length - 1];
};

it.each([
  ['named in the header', 'operator_session_required'],
  ['named in the text only', null],
])('says that he is signed out, %s, and keeps his request', async (_, code) => {
  const last = await answerTo(401, code, 'authenticated operator session required');
  expect(last).toMatchObject({
    role: 'gagos', text: 'You are signed out. Sign in, then press Retry.',
    operatorSessionRequired: true, retry: ask,
  });
});

it('asks for the key where a work request still needs it', async () => {
  const last = await answerTo(403, 'reauthentication_required', 'recent strong Human Sovereign re-authentication required');
  expect(last).toMatchObject({
    text: 'In Sovereign Bond, enter your credential and choose Rotate session. Then press Retry.',
    reauthenticationRequired: true, retry: ask,
  });
});

it('does not call any other refusal a missing sign-in', async () => {
  const last = await answerTo(403, null, 'unknown mutation route blocked by policy');
  expect(last.text).not.toMatch(/sign|credential/i);
  expect(last).not.toHaveProperty('operatorSessionRequired');
});
