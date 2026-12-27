import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useWorkMaterialization } from './useWorkMaterialization';
import { __resetAiosAdapterForTests } from '../../superbrain/lib/aiosAdapter';
import { subscribeCognition } from '../../superbrain/lib/cognitionBus';

/** Only the wire is faked: the question, the brief's reader and the message
 *  list are the real ones. */
let asked: string[] = [];
let briefResponse: () => Response;

beforeEach(() => {
  asked = [];
  __resetAiosAdapterForTests();
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    asked.push(String(url));
    return String(url).includes('/api/gagos/brief') ? briefResponse() : new Response('{}', { status: 503 });
  }));
});

afterEach(() => {
  cleanup();
  __resetAiosAdapterForTests();
  vi.unstubAllGlobals();
});

const hook = (options = {}) => renderHook(() => useWorkMaterialization({
  setOnline: vi.fn(), setMilestones: vi.fn(), chatModelId: undefined, ...options,
})).result;

const models = () => asked.filter((url) => /\/api\/(?:v1\/chat|generate)/.test(url));

describe('"update?" in the chat', () => {
  it('is answered from the brief, with no model and no turn', async () => {
    briefResponse = () => new Response(JSON.stringify({ brief: {
      since: 's', now: 'n', did: [], broke: [], quiet: false,
      waiting: ['Pull request #956 is ready for your merge: Talking to GAGOS'],
      standing: ["Master's checks passed."],
    } }));
    const heard: string[] = [];
    let spoken = '';
    const stop = subscribeCognition((event) => {
      const data = event.data as { phase?: string; reply?: string } | undefined;
      if (event.type === 'voice-speaking' && data?.phase) heard.push(data.phase);
      if (data?.reply) spoken = data.reply;
    });
    const result = hook();

    await act(async () => { await result.current.submit('Update?'); });
    stop();

    expect(result.current.messages.map(({ role, text }) => [role, text])).toEqual([
      ['user', 'Update?'],
      ['gagos', "Waiting on you:\n- Pull request #956 is ready for your merge: Talking to GAGOS\nRight now:\n- Master's checks passed."],
    ]);
    expect(models()).toEqual([]);
    expect(heard).toEqual(['question', 'reply', 'reply-complete']);
    expect(spoken).toMatch(/^Waiting on you:\nPull request #956 .*\nRight now:\nMaster's checks passed\.$/);
    expect(result.current.busy).toBe(false);
  });

  it('answers "everything done?" with what is open in the plan', async () => {
    briefResponse = () => new Response(JSON.stringify({ brief: {
      since: 's', now: 'n', did: ['Took 1 goal.'], waiting: [], broke: [], standing: [], quiet: false,
      plan: { as_of: '2026-12-27', open: ['One memory.'], waiting: [], decided: [] },
    } }));
    const result = hook();
    await act(async () => { await result.current.submit('So everything done honestly?'); });
    expect(models()).toEqual([]);
    expect(result.current.messages[1].text).toBe('As of 27 December, 1 thing is open.\nOpen, in this order:\n- One memory.');
  });

  it('takes "the plan" for its own, until the operator talks about another one', async () => {
    briefResponse = () => new Response(JSON.stringify({ brief: {
      since: 's', now: 'n', did: [], waiting: [], broke: [], standing: [], quiet: false,
      plan: { as_of: '2026-12-27', open: ['The plan of the memory.'], waiting: [], decided: [] },
    } }));
    const result = hook();
    const ask = (text: string) => act(async () => { await result.current.submit(text); });
    const last = () => result.current.messages[result.current.messages.length - 1].text;
    // What GAGOS and its operator say about GAGOS's plan is no other plan.
    await ask('how much of the plan is done?');
    await ask('what is a binary search?');
    const turns = models().length;
    expect(turns).toBeGreaterThan(0);
    await ask("what's next in the plan?");
    expect(models()).toHaveLength(turns);
    expect(last()).toMatch(/^As of 27 December, 1 thing is open\./);

    await ask('write me a plan for a trip');
    const more = models().length;
    expect(more).toBeGreaterThan(turns);
    await ask("what's next in the plan?");
    expect(models().length).toBeGreaterThan(more);
    await ask('is everything we decided in this chat done?');
    expect(last()).toMatch(/^As of 27 December, 1 thing is open\./);
  });

  it('leaves "is it working?" to the model right after a turn, but not "update?"', async () => {
    briefResponse = () => new Response(JSON.stringify({ brief: {
      since: 's', now: 'n', did: ['Took 1 goal.'], waiting: [], broke: [], standing: [], quiet: false,
    } }));
    const result = hook();
    await act(async () => { await result.current.submit('what is a binary search?'); });
    const firstTurn = models().length;
    expect(firstTurn).toBeGreaterThan(0);

    await act(async () => { await result.current.submit('is it working?'); });
    expect(models().length).toBeGreaterThan(firstTurn);
    expect(asked.filter((url) => url.includes('brief'))).toEqual([]);

    const turns = models().length;
    await act(async () => { await result.current.submit('update?'); });
    expect(models()).toHaveLength(turns);
    expect(result.current.messages[result.current.messages.length - 1].text).toBe('In the last 24 hours:\n- Took 1 goal.');
  });

  it('takes one question at a time, and Stop does not call it a cancelled generation', async () => {
    let answer: (response: Response) => void = () => {};
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      asked.push(String(url));
      return String(url).includes('/api/gagos/brief')
        ? new Promise<Response>((resolve) => { answer = resolve; })
        : new Response('{}', { status: 503 });
    }));
    const result = hook();

    await act(async () => {
      const reading = result.current.submit('update?');
      await vi.waitFor(() => expect(asked.some((url) => url.includes('brief'))).toBe(true));
      await result.current.submit('what is a binary search?');
      result.current.stopTurn(true);
      answer(new Response(JSON.stringify({ brief: { since: 's', now: 'n', did: ['Took 1 goal.'] } })));
      await reading;
    });

    expect(models()).toEqual([]);
    expect(result.current.messages.map(({ text }) => text)).toEqual([
      'update?', 'In the last 24 hours:\n- Took 1 goal.',
    ]);
  });

  it('says so when its records cannot be read, and takes the next question', async () => {
    briefResponse = () => new Response('{}', { status: 401 });
    const result = hook();

    await act(async () => { await result.current.submit('any good news?'); });
    await act(async () => { await result.current.submit('update?'); });

    const replies = result.current.messages.filter(({ role }) => role === 'gagos');
    expect(replies).toHaveLength(2);
    expect(replies[0].text).toMatch(/can't read my own records/);
    expect(models()).toEqual([]);
  });

  it('stays silent while the emergency stop is engaged, like every request', async () => {
    briefResponse = () => new Response('{}');
    const result = hook({ emergencyStopped: true });

    await act(async () => { await result.current.submit('update?'); });

    expect(result.current.messages).toEqual([]);
    expect(asked.filter((url) => url.includes('brief'))).toEqual([]);
  });
});
