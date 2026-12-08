import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import GagosChrome from './GagosChrome';
import { latestFinishedReply, transcriptIsShown } from './transcriptOnDemand';
import { readGagosChromeStylesheet } from '../test/gagosChromeStylesheet';
import { readLivingMirrorStylesheet } from '../test/livingMirrorStylesheet';

// Frontend plan Phase B, poster phase 3: "It listens, thinks, and speaks back
// as the being." The reply is body speech; the transcript is on demand.

describe('transcriptIsShown', () => {
  const receipt = { id: 'r1' };

  it('waits closed until the person opens it', () => {
    expect(transcriptIsShown({ open: false, receipt: null, closedReceipt: null })).toBe(false);
    expect(transcriptIsShown({ open: true, receipt: null, closedReceipt: null })).toBe(true);
  });

  it('opens for a new receipt, and stays closed once closed over that receipt', () => {
    expect(transcriptIsShown({ open: false, receipt, closedReceipt: null })).toBe(true);
    expect(transcriptIsShown({ open: false, receipt, closedReceipt: receipt })).toBe(false);
    expect(transcriptIsShown({ open: false, receipt: { id: 'r2' }, closedReceipt: receipt })).toBe(true);
  });
});

describe('latestFinishedReply', () => {
  it("is the last GAGOS reply that finished with words", () => {
    const messages = [
      { id: 1, role: 'user', text: 'hello' },
      { id: 2, role: 'gagos', text: 'first answer' },
      { id: 3, role: 'user', text: 'and then?' },
      { id: 4, role: 'gagos', text: 'second ans', streaming: true },
    ];
    expect(latestFinishedReply(messages)).toBe(messages[1]);
    expect(latestFinishedReply([...messages.slice(0, 3), { id: 4, role: 'gagos', text: 'second answer' }]))
      .toMatchObject({ id: 4 });
  });

  it('is nothing before any reply, or for a reply without words', () => {
    expect(latestFinishedReply([])).toBeNull();
    expect(latestFinishedReply([{ id: 1, role: 'user', text: 'hi' }, { id: 2, role: 'gagos', text: '' }])).toBeNull();
  });
});

describe('the transcript is summoned from the intake', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false, media: query, onchange: null,
        addEventListener: vi.fn(), removeEventListener: vi.fn(),
        addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: vi.fn(),
      })),
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('waits closed, and its toggle at the intake opens and closes it', () => {
    const { container } = render(<GagosChrome experienceMode="beginner" integrated />);
    const chat = container.querySelector('section.gagos-chat')!;
    const toggle = screen.getByRole('button', { name: 'Transcript' });
    expect(chat.getAttribute('data-transcript')).toBe('closed');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(toggle).toHaveAttribute('aria-controls', 'gagos-chat-context');
    expect(container.querySelector('#gagos-chat-context')).not.toBeNull();
    expect(container.querySelector('.gagos-intake')!.contains(toggle)).toBe(true);

    fireEvent.click(toggle);
    expect(chat.getAttribute('data-transcript')).toBe('open');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');

    fireEvent.click(toggle);
    expect(chat.getAttribute('data-transcript')).toBe('closed');
  });

  it('keeps a polite reply voice beside the log, empty before any reply', () => {
    const { container } = render(<GagosChrome experienceMode="beginner" integrated />);
    const voice = container.querySelector('.gagos-reply-voice')!;
    expect(voice).toHaveAttribute('aria-live', 'polite');
    expect(voice.textContent).toBe('');
  });

  it('closes only at rest on a wide screen; elsewhere the transcript and log stay as they were', () => {
    expect(readGagosChromeStylesheet())
      .toMatch(/\.gagos-transcript-toggle, \.gagos-reply-voice \{ display: none; \}/);
    const css = readLivingMirrorStylesheet();
    const rest = css.slice(css.lastIndexOf('@media (min-width: 1200px) and (min-height: 700px) {'));
    expect(rest).toMatch(/\.lm-app\[data-working="false"\] \.gagos-transcript-toggle \{\s*display: inline-flex;/);
    expect(rest).toContain('.lm-app[data-working="false"] .gagos-chat[data-transcript="closed"] .gagos-chat__context { display: none; }');
    // Exactly one of the log and the reply voice is in the accessibility tree.
    expect(rest).toMatch(/\.gagos-chat\[data-transcript="closed"\] \.gagos-reply-voice \{\s*display: block;[^}]*clip-path: inset\(50%\)/);
    const elsewhere = css.slice(0, css.lastIndexOf('@media (min-width: 1200px) and (min-height: 700px) {'));
    expect(elsewhere).not.toContain('data-transcript');
  });
});
