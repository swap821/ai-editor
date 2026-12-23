import { render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import SecurityAuditPanel from './SecurityAuditPanel';

afterEach(() => {
  vi.unstubAllGlobals();
});

it.each([
  [true, 'Hash chain: valid', 'is-ok'],
  [false, 'Hash chain: consistent, but not anchored', 'is-warn'],
  [undefined, 'Hash chain: consistent, but not anchored', 'is-warn'],
])('shows trustAnchored %s as %s with class %s', async (trustAnchored, words, className) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    entries: [],
    chainValid: true,
    trustAnchored,
  }))));

  render(<SecurityAuditPanel />);

  expect(await screen.findByText(words)).toHaveClass(className);
});
