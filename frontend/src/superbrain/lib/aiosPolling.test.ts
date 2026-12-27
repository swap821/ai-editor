import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  approveFactProposal,
  fetchGagosBrief,
  fetchOperatorModel,
  previewIntent,
  rejectFactProposal,
  trailLabel,
} from './aiosPolling';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('trailLabel', () => {
  it('normalizes whitespace, truncates to 48 characters, and uppercases', () => {
    expect(trailLabel(`  hello \n world  ${'a'.repeat(50)} `))
      .toBe(`HELLO WORLD ${'A'.repeat(36)}`);
  });
});

describe('previewIntent', () => {
  it('posts the text and normalizes invalid response fields', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ intent: 'work', confidence: 'high', tool: 7 }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await expect(previewIntent('build a chart')).resolves.toEqual({
      intent: 'work',
      confidence: 0.5,
      tool: null,
    });
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      method: 'POST',
      body: JSON.stringify({ text: 'build a chart' }),
    });
  });

  it('falls back to chat when the request fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));

    await expect(previewIntent('hello')).resolves.toEqual({
      intent: 'chat',
      confidence: 0.5,
      tool: null,
    });
  });
});

describe('fetchGagosBrief', () => {
  it('encodes the since value and filters non-string list entries', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        brief: {
          since: 5,
          now: 'today',
          did: ['one', 2],
          waiting: null,
          broke: ['issue', false],
          plan: { as_of: '2026-12-27', open: ['a window', 3], waiting: null },
          questions: [{ kind: 'goal', id: 'gt-1', text: 'May I?' }, { kind: 'goal', text: 'no id' }, 'x', null],
          yesterday: [{ text: 'I ran.', proof: ['09:12', 3] }, { proof: [] }, null],
          quiet: 1,
        },
      }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await expect(fetchGagosBrief('a & b')).resolves.toEqual({
      since: '5',
      now: 'today',
      did: ['one'],
      waiting: [],
      broke: ['issue'],
      standing: [],
      plan: { asOf: '2026-12-27', open: ['a window'], waiting: [], decided: [] },
      questions: [{ kind: 'goal', id: 'gt-1', text: 'May I?', detail: '' }],
      yesterday: [{ text: 'I ran.', proof: ['09:12'] }],
      quiet: true,
    });
    expect(fetchMock.mock.calls[0][0]).toContain('?since=a%20%26%20b');
  });

  it('returns null when no brief is available', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ brief: null }),
    }));

    await expect(fetchGagosBrief(null)).resolves.toBeNull();
  });
});

describe('fetchOperatorModel', () => {
  it('maps project context and defaults malformed fields', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        preferences: null,
        attributes: 'invalid',
        project_context: [{ predicate: 'uses', object: 'TypeScript' }],
      }),
    }));

    await expect(fetchOperatorModel()).resolves.toEqual({
      preferences: [],
      attributes: {},
      projectContext: [{ predicate: 'uses', object: 'TypeScript' }],
    });
  });

  it('distinguishes an HTTP error from an unavailable service', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: false, status: 503 })
      .mockRejectedValueOnce(new Error('offline'));
    vi.stubGlobal('fetch', fetchMock);

    await expect(fetchOperatorModel()).rejects.toThrow(
      'Operator records could not be read (HTTP 503).',
    );
    await expect(fetchOperatorModel()).rejects.toThrow(
      'Local operator records are unavailable.',
    );
  });
});

describe('the operator answers a proposed sentence', () => {
  const answered = (status: number, body: unknown) => ({ ok: status < 300, status, json: async () => body });
  const challenge = (path: string) => answered(428, { detail: { approvalToken: 'once', route: path } });

  it.each(['approve', 'reject'] as const)('sends the token of the server back with "%s"', async (answer) => {
    const path = `/api/v1/memory/facts/pending/7/${answer}`;
    const fetchMock = vi.fn().mockResolvedValueOnce(challenge(path)).mockResolvedValueOnce(answered(200, { committed: true }));
    vi.stubGlobal('fetch', fetchMock);

    expect(answer === 'approve' ? await approveFactProposal(7) : await rejectFactProposal(7))
      .toBe(answer === 'approve' ? 'approved' : true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][0]).toContain(path);
    expect(fetchMock.mock.calls[1][1].headers).toMatchObject({ 'X-AIOS-Capability': 'once' });
  });

  it('says a contradiction and a refusal apart', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(answered(409, { detail: { reason: 'contradiction' } })));
    expect(await approveFactProposal(7)).toBe('contradiction');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(answered(403, { detail: 'reauthentication_required' })));
    expect(await approveFactProposal(7)).toBe('failed');
    expect(await rejectFactProposal(7)).toBe(false);
  });
});
