import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { act } from 'react';
import { __resetTabStoreForTests } from '../superbrain/lib/tabStore';

// ASK-01 (2026-12-08): the local model timed out, the stream ended with an
// error frame, and the face showed no receipt and a generic "COGNITION FAULT"
// in place of the backend's reason. A failed turn now says so, and why, in a
// failure receipt that lasts until the next turn is admitted.

vi.mock('../superbrain/SuperbrainApp', () => ({
  default: () => <div data-testid="mock-being">being</div>,
}));

vi.mock('../superbrain/lib/intentRouting', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/intentRouting')>(
    '../superbrain/lib/intentRouting',
  );
  return { ...actual, isWorkIntent: () => true };
});

let resolveDirective: (r: unknown) => void = () => {};
const sendDirective = vi.fn(() => new Promise((res) => {
  resolveDirective = res as (r: unknown) => void;
}));
const getLastEmittedCode = vi.fn<() => unknown>(() => null);
const previewIntent = vi.fn().mockResolvedValue({ intent: 'code', confidence: 0.9, tool: 'create_file' });
const fetchOnboardingState = vi.fn().mockResolvedValue({
  firstDirective: true, firstApproval: true, firstVerify: true, firstCloudRoute: true, firstAutonomy: true,
});

vi.mock('../superbrain/lib/aiosAdapter', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/aiosAdapter')>(
    '../superbrain/lib/aiosAdapter',
  );
  return { ...actual, sendDirective, getLastEmittedCode, previewIntent, fetchOnboardingState };
});

const REASON = 'Local inference error: Ollama chat to http://127.0.0.1:11434 failed: timed out';

async function send(text: string) {
  const input = screen.getByLabelText('Talk to GAGOS');
  await act(async () => {
    fireEvent.change(input, { target: { value: text } });
  });
  await act(async () => {
    fireEvent.keyDown(input, { key: 'Enter' });
  });
  await waitFor(() => expect(sendDirective).toHaveBeenCalled());
}

const failureReceipt = () => document.querySelector('section.gagos-receipt--failure');

describe('GagosChrome — a turn that fails says so, and why', () => {
  beforeEach(() => {
    __resetTabStoreForTests();
    sendDirective.mockClear();
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((q: string) => ({
        matches: false, media: q, onchange: null,
        addListener: vi.fn(), removeListener: vi.fn(),
        addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
      })),
    });
  });

  it("shows a failure receipt with the backend's own reason", async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    await send('write a python program to print hello world');

    await act(async () => {
      resolveDirective({ ok: false, paused: false, answer: '', failureText: REASON });
    });

    await waitFor(() => expect(failureReceipt()).not.toBeNull());
    const receipt = failureReceipt() as HTMLElement;
    expect(receipt.textContent).toContain(`GAGOS could not finish: ${REASON}`);
    // No result exists to review, so the receipt offers none.
    expect(receipt.textContent).not.toContain('See what failed');
    expect(screen.getByRole('button', { name: 'Try another approach' })).toBeTruthy();
    // The transcript says the same reason, not the generic fault.
    expect(document.body.textContent).not.toContain('COGNITION FAULT');
  });

  it('still shows a failure receipt when the backend sent no reason', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    await send('write a python program to print hello world');

    await act(async () => {
      resolveDirective({ ok: false, paused: false, answer: '' });
    });

    await waitFor(() => expect(failureReceipt()).not.toBeNull());
    expect(failureReceipt()?.textContent).toContain('the stream ended before any code or reply arrived');
  });

  it('clears the failure receipt when the next turn is admitted', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);
    await send('write a python program to print hello world');
    await act(async () => {
      resolveDirective({ ok: false, paused: false, answer: '', failureText: REASON });
    });
    await waitFor(() => expect(failureReceipt()).not.toBeNull());

    sendDirective.mockClear();
    await send('try again, please');

    await waitFor(() => expect(failureReceipt()).toBeNull());
  });
});
