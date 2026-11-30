/**
 * aiosAdapter's HTTP basics: the backend's base URL, its credentials mode and auth headers.
 *
 * Moved verbatim out of aiosAdapter.ts on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. aiosAdapter.ts re-exports
 * what it exported before, so every importer is unchanged.
 */
export const AIOS_BASE =
  process.env.NEXT_PUBLIC_AIOS_URL ?? 'http://localhost:8000';

export function authHeaders(): Record<string, string> {
  return {};
}

export const FETCH_CREDENTIALS: RequestCredentials = 'include';
