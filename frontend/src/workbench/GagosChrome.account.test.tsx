import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import GagosChrome from './GagosChrome';

interface SessionReply {
  authenticated: boolean;
  cookieBased: boolean;
  operatorId: string | null;
  csrfToken: string | null;
}

const SIGNED_OUT: SessionReply = {
  authenticated: false,
  cookieBased: true,
  operatorId: null,
  csrfToken: null,
};

const LINKED: SessionReply = {
  authenticated: true,
  cookieBased: true,
  operatorId: 'operator-1',
  csrfToken: 'csrf-operator-1',
};

const SIGN_IN_NAME = 'Sign in to GAGOS';

function stubSession(session: SessionReply) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      const body = url.includes('/session') ? session : {};
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
}

describe('GagosChrome account pill', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('reads "Sign in" in guided mode when no operator is linked', async () => {
    stubSession(SIGNED_OUT);
    render(<GagosChrome experienceMode="beginner" />);
    const pill = await screen.findByRole('button', { name: SIGN_IN_NAME });
    expect(pill.textContent).toContain('Sign in');
  });

  it('reads "Sign in" in expert mode when no operator is linked', async () => {
    stubSession(SIGNED_OUT);
    render(<GagosChrome experienceMode="expert" integrated />);
    const pill = await screen.findByRole('button', { name: SIGN_IN_NAME });
    expect(pill.textContent).toContain('Sign in');
  });

  // 2026-12-27: it was the faintest control on the screen, and a panel that only
  // explained stood between it and the credential.
  it.each(['beginner', 'expert'])('is filled when signed out and leads to the credential in one press: %s', async (mode) => {
    stubSession(SIGNED_OUT);
    const onExperienceModeChange = vi.fn();
    render(<GagosChrome experienceMode={mode} onExperienceModeChange={onExperienceModeChange} />);
    const pill = await screen.findByRole('button', { name: SIGN_IN_NAME });
    expect(pill).toHaveClass('gagos-pill--sign-in');
    fireEvent.click(pill);
    const signIn = await screen.findByRole('dialog', { name: 'Sovereign bond' });
    expect(within(signIn).getByLabelText('Credential')).toBeVisible();
    expect(onExperienceModeChange).not.toHaveBeenCalled();
  });

  it.each([[true, 'Credential'], [false, 'Close']])('with a mouse (%s) the focus stands on: %s', async (mouse, name) => {
    stubSession(SIGNED_OUT);
    vi.mocked(window.matchMedia).mockImplementation((query: string) => ({
      matches: mouse && query === '(pointer: fine)', media: query, onchange: null,
      addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: vi.fn(),
    }));
    render(<GagosChrome experienceMode="beginner" />);
    fireEvent.click(await screen.findByRole('button', { name: SIGN_IN_NAME }));
    const signIn = await screen.findByRole('dialog', { name: 'Sovereign bond' });
    expect(within(signIn).getByLabelText(name)).toHaveFocus();
  });

  it('asks the backend nothing it always refuses while nobody is signed in', async () => {
    stubSession(SIGNED_OUT);
    render(<GagosChrome experienceMode="beginner" />);
    await screen.findByRole('button', { name: SIGN_IN_NAME });
    fireEvent.change(screen.getByRole('textbox', { name: 'Talk to GAGOS' }), { target: { value: 'write a story' } });
    await new Promise((resolve) => { setTimeout(resolve, 400); });
    const asked = vi.mocked(fetch).mock.calls.map(([url]) => String(url));
    expect(asked.some((url) => url.includes('/session'))).toBe(true);
    expect(asked.filter((url) => url.includes('/intent/preview'))).toEqual([]);
  });

  it('leads somebody who never had a credential to the account panel', async () => {
    stubSession(SIGNED_OUT);
    render(<GagosChrome experienceMode="beginner" />);
    fireEvent.click(await screen.findByRole('button', { name: SIGN_IN_NAME }));
    fireEvent.click(await screen.findByRole('button', { name: 'I never had one' }));
    const panel = await screen.findByRole('dialog', { name: 'You are not signed in' });
    expect(within(panel).getByRole('button', { name: 'Open Expert / Mirror' })).toBeVisible();
  });

  it('keeps the linked wording when an operator is linked', async () => {
    stubSession(LINKED);
    render(<GagosChrome experienceMode="beginner" />);
    const pill = await screen.findByRole('button', {
      name: 'Account identity status. Open the account panel.',
    });
    expect(pill.textContent).toContain('account linked');
    expect(pill).not.toHaveClass('gagos-pill--sign-in');
    expect(screen.queryByRole('button', { name: SIGN_IN_NAME })).toBeNull();
  });
});
