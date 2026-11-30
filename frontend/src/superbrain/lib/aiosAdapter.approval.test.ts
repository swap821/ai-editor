import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { approvePendingApproval, getPendingApproval, sendLocalDirective, subscribePendingApproval } from './aiosAdapter';

vi.mock('./sessionId', () => ({
  ensureSession: async () => ({}),
  __resetSessionForTests: () => {},
}));

type Pending = ReturnType<typeof getPendingApproval>;
type InjectFn = (over?: Partial<Record<string, unknown>>) => void;
type ClearFn = () => void;

const host = window as unknown as { __injectApproval?: InjectFn; __clearApproval?: ClearFn };

beforeEach(() => {
  host.__clearApproval?.();
});

afterEach(() => vi.unstubAllGlobals());

it('uses the strict endpoint for both initial work and approval replay', async () => {
  const response = (sse: string) => new Response(sse);
  const fetch = vi.fn()
    .mockResolvedValueOnce(response('event: turn.started\ndata: {"localOnly":true}\n\nevent: human_required\ndata: {"input":{"approvalToken":"fixture-local-token"}}\n\n'))
    .mockResolvedValueOnce(response('event: turn.started\ndata: {"localOnly":true}\n\nevent: text_chunk\ndata: {"text":"done"}\n\nevent: done\ndata: {}\n\n'));
  vi.stubGlobal('fetch', fetch);

  expect((await sendLocalDirective('build a fixture')).paused).toBe(true);
  expect(getPendingApproval()?.localOnly).toBe(true);
  expect((await approvePendingApproval()).answer).toBe('done');
  expect(fetch.mock.calls.map(([url, options]) => [new URL(url).pathname, options.redirect])).toEqual([
    ['/api/generate/local', 'error'], ['/api/generate/local', 'error'],
  ]);
  expect(JSON.parse(fetch.mock.calls[1][1].body).approvalTokens).toEqual(['fixture-local-token']);
});

it('refuses an unconfirmed stream and never falls back to Auto', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response('event: turn.started\ndata: {"mode":"conversation"}\n\nevent: text_chunk\ndata: {"text":"unconfirmed"}\n\nevent: done\ndata: {}\n\n'));
  vi.stubGlobal('fetch', fetch);
  const chunks = vi.fn();
  const result = await sendLocalDirective('build a fixture', undefined, chunks);
  expect(result.ok).toBe(false);
  expect(result.answer).toBe('');
  expect(chunks).not.toHaveBeenCalled();
  expect(fetch).toHaveBeenCalledTimes(1);
});

function busySecurityResponse(): Response {
  return new Response(JSON.stringify({ detail: { code: 'security_encoder_busy' } }), { status: 503 });
}

it('recognizes a retryable local security check without retrying automatically', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(busySecurityResponse());
  vi.stubGlobal('fetch', fetch);
  expect(await sendLocalDirective('build a fixture')).toMatchObject({
    ok: false, paused: false, localFailureCode: 'security_encoder_busy',
  });
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(new URL(fetch.mock.calls[0][0]).pathname).toBe('/api/generate/local');
});

it('keeps the exact pending permission for an explicit retry when local screening is busy', async () => {
  host.__injectApproval!({ token: 'exact-token', prompt: 'build a fixture', localOnly: true });
  const fetch = vi.fn().mockResolvedValueOnce(busySecurityResponse())
    .mockResolvedValueOnce(new Response('event: turn.started\ndata: {"localOnly":true}\n\nevent: done\ndata: {}\n\n'));
  vi.stubGlobal('fetch', fetch);

  expect(await approvePendingApproval({ expectedToken: 'exact-token' })).toMatchObject({
    ok: false, paused: true, localFailureCode: 'security_encoder_busy',
  });
  expect(getPendingApproval()?.token).toBe('exact-token');
  expect(fetch).toHaveBeenCalledTimes(1);
  expect((await approvePendingApproval({ expectedToken: 'exact-token' })).ok).toBe(true);
  expect(getPendingApproval()).toBeNull();
  expect(fetch.mock.calls.map(([, options]) => JSON.parse(options.body).approvalTokens)).toEqual([
    ['exact-token'], ['exact-token'],
  ]);
});

it('does not revive a busy replay after a newer turn takes ownership', async () => {
  host.__injectApproval!({ token: 'old-token', prompt: 'build the first fixture', localOnly: true });
  let resolveOld!: (response: Response) => void;
  const fetch = vi.fn()
    .mockImplementationOnce(() => new Promise<Response>((resolve) => { resolveOld = resolve; }))
    .mockResolvedValueOnce(new Response('event: turn.started\ndata: {"localOnly":true}\n\nevent: done\ndata: {}\n\n'));
  vi.stubGlobal('fetch', fetch);

  const old = approvePendingApproval({ expectedToken: 'old-token' });
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  expect((await sendLocalDirective('start the next fixture')).ok).toBe(true);
  resolveOld(busySecurityResponse());
  expect(await old).toMatchObject({ ok: false, paused: false, localFailureCode: 'security_encoder_busy' });
  expect(getPendingApproval()).toBeNull();
});

describe('approval single source of truth', () => {
  it('starts with no pending approval', () => {
    expect(getPendingApproval()).toBeNull();
  });

  it('subscribePendingApproval emits current state immediately on subscribe', () => {
    host.__injectApproval!({ token: 'late-sub-token', prompt: 'late' });

    const seen: Pending[] = [];
    const unsub = subscribePendingApproval((p) => seen.push(p));

    expect(seen.length).toBe(1);
    expect(seen[0]?.token).toBe('late-sub-token');
    unsub();
  });

  it('notifies every subscriber when state changes', () => {
    const a: Pending[] = [];
    const b: Pending[] = [];
    const unsubA = subscribePendingApproval((p) => a.push(p));
    const unsubB = subscribePendingApproval((p) => b.push(p));

    expect(a.length).toBe(1);
    expect(b.length).toBe(1);

    host.__injectApproval!({ token: 'multi', prompt: 'multi' });

    expect(a.length).toBe(2);
    expect(b.length).toBe(2);
    expect(a[1]?.token).toBe('multi');
    expect(b[1]?.token).toBe('multi');

    unsubA();
    unsubB();
  });

  it('does not notify a listener after it unsubscribes', () => {
    const seen: Pending[] = [];
    const unsub = subscribePendingApproval((p) => seen.push(p));

    unsub();
    host.__injectApproval!({ token: 'after-unsub' });

    expect(seen.length).toBe(1); // initial emission only
  });

  it('__clearApproval resets persisted truth and notifies subscribers', () => {
    host.__injectApproval!({ token: 'to-clear' });

    const seen: Pending[] = [];
    const unsub = subscribePendingApproval((p) => seen.push(p));

    expect(seen[0]?.token).toBe('to-clear');

    host.__clearApproval!();

    expect(getPendingApproval()).toBeNull();
    expect(seen.length).toBe(2);
    expect(seen[1]).toBeNull();

    unsub();
  });
});
