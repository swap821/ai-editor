import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  fetchGagosBrief,
  fetchOperatorModel,
  previewIntent,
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
