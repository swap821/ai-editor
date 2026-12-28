import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import GagosChrome from './GagosChrome';
import { latestFinishedReply, latestQuestions, transcriptIsShown } from './transcriptOnDemand';
import { readGagosChromeStylesheet } from '../test/gagosChromeStylesheet';
import { readLivingMirrorStylesheet } from '../test/livingMirrorStylesheet';

// Frontend plan Phase B, poster phase 3: "It listens, thinks, and speaks back
// as the being." The reply is body speech; the transcript is on demand.

describe('transcriptIsShown', () => {
  const receipt = { id: 'r1' };

  it('opens with the first words, and stays as the person leaves it', () => {
    expect(transcriptIsShown({ choice: null, said: false })).toBe(false);
    expect(transcriptIsShown({ choice: null, said: true })).toBe(true);
    expect(transcriptIsShown({ choice: 'closed', said: true })).toBe(false);
    expect(transcriptIsShown({ choice: 'open', said: false })).toBe(true);
  });

  it('opens again for what is new and wants something, not for what it was closed over', () => {
    const closed = { choice: 'closed', said: true } as const;
    const questions = [{ id: 'gt-1' }];
    expect(transcriptIsShown({ ...closed, wants: [receipt, null] })).toBe(true);
    expect(transcriptIsShown({ ...closed, wants: [receipt, null], closedOver: [receipt, null] })).toBe(false);
    expect(transcriptIsShown({ ...closed, wants: [receipt, questions], closedOver: [receipt, null] })).toBe(true);
    expect(transcriptIsShown({ ...closed, wants: [{ id: 'r2' }, questions], closedOver: [receipt, questions] })).toBe(true);
  });

  it('knows the newest questions as the same list', () => {
    const questions = [{ id: 'gt-1' }];
    expect(latestQuestions([{}, { questions }, { questions: [] }, {}])).toBe(questions);
    expect(latestQuestions([{}, { questions: [] }])).toBeNull();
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
    localStorage.removeItem('gagos-transcript');
  });

  it('opens with the first message, and closed by its toggle it stays closed after a reload', async () => {
    const answer = 'event: text_chunk\ndata: {"text":"Hi there."}\n\nevent: done\ndata: {}\n\n';
    vi.stubGlobal('fetch', vi.fn(async (url: string) => (String(url).endsWith('/api/v1/chat')
      ? new Response(answer, { headers: { 'Content-Type': 'text/event-stream' } })
      : new Response('{}', { headers: { 'Content-Type': 'application/json' } }))));
    const first = render(<GagosChrome experienceMode="beginner" integrated />);
    const shown = () => document.querySelector('section.gagos-chat')!.getAttribute('data-transcript');
    expect(shown()).toBe('closed');
    const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
    fireEvent.change(input, { target: { value: 'hello' } });
    expect(shown()).toBe('closed');
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(shown()).toBe('open'));
    await screen.findByText('Hi there.');

    fireEvent.click(screen.getByRole('button', { name: 'Transcript' }));
    expect(shown()).toBe('closed');
    first.unmount();
    render(<GagosChrome experienceMode="beginner" integrated />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Talk to GAGOS' }), { target: { value: 'again' } });
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Talk to GAGOS' }), { key: 'Enter' });
    await screen.findByText('Hi there.', { selector: '.gagos-msg__text' });
    expect(shown()).toBe('closed');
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
    const rest = readFileSync('src/livingMirror/livingMirror.being.css', 'utf8');
    expect(rest).toMatch(/\.lm-app\[data-working="false"\] \.lm-rest-menu__row > button,[^{}]*\{[^}]*display: flex;/);
    expect(rest).toContain('.lm-app[data-working="false"] .gagos-chat[data-transcript="closed"] .gagos-chat__context { display: none; }');
    // Exactly one of the log and the reply voice is in the accessibility tree.
    expect(rest).toMatch(/\.gagos-chat\[data-transcript="closed"\] \.gagos-reply-voice \{\s*display: block;[^}]*clip-path: inset\(50%\)/);
    // The sheets of the resting face, which open work beside the conversation goes on wearing:
    // LivingWorkspaceShell.beingRest.test.tsx and livingMirrorBeside.test.ts keep them there.
    const elsewhere = ['words', 'beside'].reduce((left, name) => left
      .replace(readFileSync(`src/livingMirror/livingMirror.${name}.css`, 'utf8'), ''), css.replace(rest, ''));
    expect(elsewhere).not.toContain('data-transcript');
  });
});
