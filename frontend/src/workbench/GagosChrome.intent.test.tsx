import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { act } from 'react';

vi.mock('../superbrain/SuperbrainApp', () => ({
  default: () => <div data-testid="mock-being">being</div>,
}));

const previewIntent = vi.fn();
const sendLocalDirective = vi.fn();
const sendVoiceTurn = vi.fn();
const fetchOnboardingState = vi.fn().mockResolvedValue({
  firstDirective: false,
  firstApproval: false,
  firstVerify: false,
  firstCloudRoute: false,
  firstAutonomy: false,
});

vi.mock('../superbrain/lib/aiosAdapter', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/aiosAdapter')>(
    '../superbrain/lib/aiosAdapter',
  );
  return {
    ...actual,
    previewIntent,
    sendLocalDirective,
    sendVoiceTurn,
    fetchOnboardingState,
  };
});

describe('GagosChrome intent preview', () => {
  beforeEach(() => {
    previewIntent.mockReset().mockResolvedValue({ intent: 'neutral', confidence: 0 });
    sendLocalDirective.mockReset();
    sendVoiceTurn.mockReset();
    localStorage.removeItem('gagos-work-local-only');
    sessionStorage.removeItem('gagos.composer.draft');
    sessionStorage.removeItem('gagos.composer.draft.v2');
    // The preview is for a signed-in operator; signed out the backend refuses it.
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(String(input).includes('/session')
      ? { authenticated: true, cookieBased: true, operatorId: 'operator-1', csrfToken: 'csrf' } : {}),
    { status: 200, headers: { 'Content-Type': 'application/json' } })));
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
  });

  afterEach(() => { vi.unstubAllGlobals(); });

  it('shows a backend-driven intent icon when typing a code directive', async () => {
    previewIntent.mockResolvedValue({ intent: 'code', confidence: 0.95, tool: 'edit_file' });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    const input = screen.getByLabelText('Talk to GAGOS');
    await act(async () => {
      fireEvent.change(input, { target: { value: 'write a login page' } });
    });

    await waitFor(() => {
      expect(previewIntent).toHaveBeenCalled();
    });

    await waitFor(() => {
      expect(input.parentElement).toHaveClass('intent-code');
    });
  });

  it('asks the chat with Enter whatever the first word is, and offers the job beside it', async () => {
    previewIntent.mockResolvedValue({ intent: 'code', confidence: 0.9 });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
    const send = screen.getByRole('button', { name: 'Send' });
    fireEvent.change(input, { target: { value: '' } });
    expect(send).not.toHaveAccessibleDescription();
    expect(screen.queryByRole('button', { name: 'Make it a job' })).not.toBeInTheDocument();
    const message = 'Stays on this laptop.';
    for (const text of ['  Build a dashboard', 'scaffold a dashboard', 'Explain this dashboard']) {
      fireEvent.change(input, { target: { value: text } });
      expect(screen.getByText(message)).toBeVisible();
      expect(input).toHaveAccessibleDescription(message);
      await waitFor(() => expect(previewIntent).toHaveBeenCalledWith(text));
      expect(send).toHaveAccessibleDescription(message);
      expect(screen.getByRole('button', { name: 'Make it a job' })).toBeEnabled();
    }
  });

  it('discloses the saved cloud chat route when the Guided composer hides the model switch', async () => {
    localStorage.setItem('gagos-chat-model', 'plan.claude-sonnet-5-5');
    try {
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome experienceMode="beginner" />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'What did we change?' } });

      expect(screen.queryByRole('button', { name: /Chat model/i })).not.toBeInTheDocument();
      const message = 'Goes to Claude Sonnet, on your plan.';
      expect(screen.getByText(message)).toBeVisible();
      expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription(message);
    } finally {
      localStorage.removeItem('gagos-chat-model');
    }
  });

  it('keeps everything on the laptop while Local only is on, through a new text and a reload', async () => {
    localStorage.setItem('gagos-chat-model', 'plan.claude-sonnet-5-5');
    sendVoiceTurn.mockResolvedValue('Said here.');
    sendLocalDirective.mockResolvedValue({ ok: true, paused: false, answer: 'Here it is.' });
    try {
      const { default: GagosChrome } = await import('./GagosChrome');
      const first = render(<GagosChrome experienceMode="beginner" />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'Build a checklist' } });
      const toggle = screen.getByRole('button', { name: 'Local-only Work' });
      expect(toggle).toHaveAttribute('aria-pressed', 'false');
      fireEvent.click(toggle);
      fireEvent.change(input, { target: { value: 'Explain the checklist' } });
      expect(toggle).toHaveAttribute('aria-pressed', 'true');
      expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription(/Chat and jobs stay on this laptop/);
      first.unmount();

      render(<GagosChrome experienceMode="beginner" />);
      const restored = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      expect(restored).toHaveValue('Explain the checklist');
      const send = screen.getByRole('button', { name: 'Send' });
      expect(send).toHaveAccessibleDescription(/Chat and jobs stay on this laptop/);
      fireEvent.keyDown(restored, { key: 'Enter' });
      await screen.findByText('Said here.');
      expect(sendVoiceTurn.mock.calls[0]).toMatchObject(['Explain the checklist', { modelId: undefined }]);

      fireEvent.change(restored, { target: { value: 'Build it' } });
      fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
      await screen.findByText('Here it is.');
      expect(sendLocalDirective.mock.calls[0][0]).toBe('Build it');

      fireEvent.change(restored, { target: { value: 'What did we change?' } });
      expect(send).toHaveAccessibleDescription(/Chat and jobs stay on this laptop/);
      fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
      expect(send).toHaveAccessibleDescription('Goes to Claude Sonnet, on your plan.');
    } finally {
      localStorage.removeItem('gagos-chat-model');
    }
  });

  it('lets an operator intentionally leave Local-only and see the applicable Chat route', async () => {
    localStorage.setItem('gagos-work-local-only', 'true');
    localStorage.setItem('gagos-chat-model', 'plan.claude-sonnet-5-5');
    try {
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'Build a checklist' } });
      fireEvent.change(input, { target: { value: 'Explain the checklist' } });
      const toggle = screen.getByRole('button', { name: 'Local-only Work' });
      expect(toggle).toHaveAttribute('aria-pressed', 'true');
      fireEvent.click(toggle);
      expect(input).toHaveValue('Explain the checklist');
      expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription('Goes to Claude Sonnet, on your plan.');
      expect(toggle).toHaveAttribute('aria-pressed', 'false');
      expect(sendLocalDirective).not.toHaveBeenCalled();
    } finally {
      localStorage.removeItem('gagos-chat-model');
    }
  });

  it('keeps the optional intent preview off for Local-only drafts and restores it after an explicit opt-out', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    vi.useFakeTimers();
    try {
      const { unmount } = render(<GagosChrome />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'Build a private checklist' } });
      const toggle = screen.getByRole('button', { name: 'Local-only Work' });
      fireEvent.click(toggle);
      await act(async () => { await vi.advanceTimersByTimeAsync(400); });
      expect(previewIntent).not.toHaveBeenCalled();

      fireEvent.change(input, { target: { value: 'Explain the private checklist' } });
      unmount();
      render(<GagosChrome />);
      expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveValue('Explain the private checklist');
      await act(async () => { await vi.advanceTimersByTimeAsync(400); });
      expect(previewIntent).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
      await act(async () => { await vi.advanceTimersByTimeAsync(400); });
      expect(previewIntent).toHaveBeenCalledExactlyOnceWith('Explain the private checklist');
    } finally {
      vi.useRealTimers();
    }
  });

  it('rechecks an unreadable model list without sending or changing the draft', async () => {
    const statusPath = '/api/v1/models/local/work-readiness';
    let resolveCheck: (response: Response) => void = () => {};
    const refreshResponse = new Promise<Response>((resolve) => { resolveCheck = resolve; });
    let checks = 0;
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      if (!String(url).endsWith(statusPath)) return new Response('{}');
      checks += 1;
      return checks === 1 ? new Response('{"status":"ollama_unreachable"}') : refreshResponse;
    });
    try {
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'Build a private checklist' } });
      fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
      const refresh = await screen.findByRole('button', { name: 'Check again' });
      refresh.focus();
      fireEvent.click(refresh);
      expect(await screen.findByText(/Checking Ollama/)).toBeVisible();
      fireEvent.click(refresh);
      expect(checks).toBe(2);
      expect(refresh).toHaveFocus();
      await act(async () => {
        resolveCheck(new Response('{"status":"ready","model":"qwen2.5-coder:7b"}'));
      });
      const send = screen.getByRole('button', { name: 'Send' });
      expect(send).toHaveAccessibleDescription(/qwen2.5-coder:7b is installed/);
      expect(input).toHaveValue('Build a private checklist');
      expect(refresh).toHaveFocus();
      expect(sendLocalDirective).not.toHaveBeenCalled();
      expect(fetch.mock.calls.filter(([url]) => String(url).endsWith(statusPath)).every(([, init]) => !init?.body)).toBe(true);
    } finally {
      fetch.mockRestore();
    }
  });

  it.each([
    ['transport_unavailable', 'GAGOS could not verify a local Ollama connection.'],
    ['ollama_unreachable', 'GAGOS could not read the model list. Check that Ollama is running.'],
    ['model_unavailable', 'The configured local Work model is unavailable.'],
    ['ready', 'Could not check Ollama readiness.'],
  ])('shows measured Local-only readiness before Send (%s)', async (status, advice) => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => (
      new Response(JSON.stringify(String(input).endsWith('/api/v1/models/local/work-readiness')
        ? { status }
        : {}))
    ));
    try {
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'Build a checklist' } });
      expect(fetch.mock.calls.some(([url]) => String(url).includes('/work-readiness'))).toBe(false);
      const toggle = screen.getByRole('button', { name: 'Local-only Work' });
      fireEvent.click(toggle);
      const message = `Chat and jobs stay on this laptop. ${advice}`;
      expect(await screen.findByText(message)).toBeVisible();
      expect(toggle).toHaveAttribute('aria-pressed', 'true');
      expect(screen.getByRole('button', { name: 'Send' })).toHaveAccessibleDescription(message);
      fireEvent.click(toggle);
      expect(screen.queryByText(message)).not.toBeInTheDocument();
    } finally {
      fetch.mockRestore();
    }
  });

  it('checks local setup on demand after Work could not start without resending or changing a draft', async () => {
    const readinessPath = '/api/v1/models/local/work-readiness';
    const results = [
      { status: 'ready', model: 'qwen2.5:3b' },
      { status: 'ready', model: 'qwen2.5:3b' },
      { status: 'ollama_unreachable' },
      { status: 'ready', model: 'qwen2.5:3b' },
    ];
    const reads: RequestInit[] = [];
    const wire = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      if (!String(url).endsWith(readinessPath)) return new Response('{}');
      reads.push(init ?? {});
      return Response.json(results[reads.length - 1]);
    });
    sendLocalDirective.mockResolvedValue({ ok: false, paused: false, answer: '', routeError: 'Local-only Work could not start.' });
    localStorage.setItem('gagos-work-local-only', 'true');
    try {
      const { default: GagosChrome } = await import('./GagosChrome');
      render(<GagosChrome experienceMode="beginner" />);
      const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
      fireEvent.change(input, { target: { value: 'Build a private checklist' } });
      await screen.findByText(/qwen2.5:3b is installed/);
      fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
      await screen.findByText('Local-only Work could not start.');
      expect(reads).toHaveLength(1);
      fireEvent.change(input, { target: { value: 'Keep this separate draft' } });
      await screen.findByText(/^Chat and jobs stay on this laptop\. qwen2.5:3b is installed/);
      expect(reads).toHaveLength(2);

      const check = screen.getByRole('button', { name: 'Check local setup' });
      check.focus();
      fireEvent.click(check);
      await screen.findByText('Local setup. GAGOS could not read the model list. Check that Ollama is running.');
      const checkAgain = screen.getByRole('button', { name: 'Check again' });
      expect(checkAgain).toBe(check);
      expect(checkAgain).toHaveFocus();
      fireEvent.click(checkAgain);
      await screen.findByText('Local setup. qwen2.5:3b is installed.');
      expect(reads).toHaveLength(4);
      for (const read of reads) {
        expect(read.method ?? 'GET').toBe('GET');
        expect(read.body).toBeUndefined();
        expect(read.redirect).toBe('error');
      }
      expect(input).toHaveValue('Keep this separate draft');
      expect(sendLocalDirective).toHaveBeenCalledTimes(1);
    } finally {
      wire.mockRestore();
    }
  });

  it.each([
    ['Local model unavailable.', 'Local model unavailable.'],
    [undefined, 'The job on this laptop ended without an answer.'],
  ])('retries failed Local-only Work locally after the preference changes (%s)', async (routeError, message) => {
    sendLocalDirective.mockResolvedValue({ ok: false, paused: false, answer: '', routeError });
    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="beginner" />);
    const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
    fireEvent.change(input, { target: { value: 'Build a checklist' } });
    fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
    fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
    await screen.findByText(message);

    fireEvent.change(input, { target: { value: 'Build something else' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Local-only Work' }));
    const retry = screen.getByRole('button', { name: 'Retry: Build a checklist' });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    await waitFor(() => expect(sendLocalDirective).toHaveBeenCalledTimes(2));
    expect(sendLocalDirective.mock.calls[1][0]).toBe('Build a checklist');
    expect(input).toHaveValue('Build something else');
  });

  it('edits and reloads a failed request without weakening its Local-only route', async () => {
    sendLocalDirective
      .mockResolvedValueOnce({ ok: false, paused: false, answer: '' })
      .mockResolvedValueOnce({ ok: true, paused: false, answer: 'Here it is.' });
    const { default: GagosChrome } = await import('./GagosChrome');
    const view = render(<GagosChrome />);
    const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
    fireEvent.change(input, { target: { value: 'Build a checklist' } });
    fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
    fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
    const edit = await screen.findByRole('button', { name: 'Edit failed request: Build a checklist' });

    fireEvent.change(input, { target: { value: 'Build another draft' } });
    fireEvent.click(screen.getByRole('button', { name: 'Local-only Work' }));
    expect(edit).toBeDisabled();
    expect(input).toHaveValue('Build another draft');
    fireEvent.change(input, { target: { value: '' } });
    fireEvent.click(edit);
    expect(input).toHaveFocus();
    expect(input).toHaveValue('Build a checklist');
    expect(sendLocalDirective).toHaveBeenCalledTimes(1);

    // The retained route is independent of automatic intent and the saved Work preference.
    fireEvent.change(input, { target: { value: 'Explain the checklist' } });
    view.unmount();
    render(<GagosChrome />);
    expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveValue('Explain the checklist');
    const send = screen.getByRole('button', { name: 'Send' });
    expect(send).toHaveAccessibleDescription(/Work requests Local-only inference/);
    fireEvent.click(send);
    await waitFor(() => expect(sendLocalDirective).toHaveBeenCalledTimes(2));
    expect(sendLocalDirective.mock.calls[1][0]).toBe('Explain the checklist');
  });
});
