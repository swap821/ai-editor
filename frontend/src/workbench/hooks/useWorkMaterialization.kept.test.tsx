import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { releaseSovereignSession } from '../../superbrain/lib/sovereignIdentity';
import { useWorkMaterialization } from './useWorkMaterialization';

/** Until 2026-12-27 every reload of the page, and every crash, took the conversation with it. */
beforeEach(() => { sessionStorage.clear(); });
afterEach(() => { cleanup(); sessionStorage.clear(); vi.restoreAllMocks(); });

const page = () => renderHook(() => useWorkMaterialization({
  setOnline: vi.fn(), setMilestones: vi.fn(), chatModelId: undefined,
}));
/** What was on the page, when the page is loaded again. */
const loadedAgain = (say: (pushMessage: ReturnType<typeof useWorkMaterialization>['pushMessage']) => void) => {
  const before = page();
  act(() => { say(before.result.current.pushMessage); });
  before.unmount();
  return page().result;
};

it('the conversation is there again when the page is loaded anew', () => {
  const now = loadedAgain((say) => {
    say('user', 'How are you?');
    say('gagos', 'Well. And you?', { modelId: 'qwen3.5:9b' });
  });
  expect(now.current.messages).toMatchObject([
    { id: 1, role: 'user', text: 'How are you?' },
    { id: 2, role: 'gagos', text: 'Well. And you?', modelId: 'qwen3.5:9b' },
  ]);
  act(() => { now.current.pushMessage('user', 'Fine.'); });
  expect(now.current.messages.map(({ id }) => id)).toEqual([1, 2, 3]);
});

it('an answer that was cut off says so, and streams no more', () => {
  const [answer] = loadedAgain((say) => { say('gagos', 'The first half', { streaming: true }); }).current.messages;
  expect(answer.streaming).toBe(false);
  expect(answer.text).toMatch(/^The first half\n\n.*loaded again before this answer was complete/);
});

it('a question about a job waits for no answer any more', () => {
  const [question] = loadedAgain((say) => { say('gagos', 'Which file?', { asksAboutJob: true }); }).current.messages;
  expect(question).toMatchObject({ text: 'Which file?', asksAboutJob: false });
});

it('whoever signs out takes the conversation along', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}')));
  const { result } = page();
  act(() => { result.current.pushMessage('user', 'Something private'); });
  expect(sessionStorage.getItem('gagos.conversation.v1')).toContain('Something private');
  await act(async () => { await releaseSovereignSession(); });
  vi.unstubAllGlobals();
  expect(result.current.messages).toEqual([]);
  expect(sessionStorage.getItem('gagos.conversation.v1')).toBeNull();
});

it.each(['not json', '{"a":1}', '[{"id":"x"},null,7]'])('what cannot be read (%s) is an empty conversation', (kept) => {
  sessionStorage.setItem('gagos.conversation.v1', kept);
  expect(page().result.current.messages).toEqual([]);
});

it('a browser that keeps nothing keeps the page working', () => {
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('full', 'QuotaExceededError'); });
  const { result } = page();
  act(() => { result.current.pushMessage('user', 'Hello'); });
  expect(result.current.messages).toHaveLength(1);
});
