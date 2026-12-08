import { afterAll, describe, expect, it, vi } from 'vitest';
import { AIOS_BASE, FETCH_CREDENTIALS, authHeaders } from './aiosHttp';

// AIOS_BASE is read once at import, so the override is cleared before that.
vi.hoisted(() => {
  vi.stubEnv('NEXT_PUBLIC_AIOS_URL', undefined);
});

afterAll(() => {
  vi.unstubAllEnvs();
});

describe('aiosHttp', () => {
  it('falls back to the local backend when no URL is configured', () => {
    expect(AIOS_BASE).toBe('http://localhost:8000');
  });

  it('sends credentials with cross-origin requests', () => {
    expect(FETCH_CREDENTIALS).toBe('include');
  });

  it('adds no auth headers', () => {
    expect(authHeaders()).toStrictEqual({});
  });

  it('returns a fresh header object, so a caller cannot leak headers into later calls', () => {
    const first = authHeaders();
    first['X-Added-By-Caller'] = 'yes';

    expect(authHeaders()).toStrictEqual({});
  });
});
