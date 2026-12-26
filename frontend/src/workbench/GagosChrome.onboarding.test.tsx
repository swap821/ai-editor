import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { act } from 'react';

vi.mock('../superbrain/SuperbrainApp', () => ({
  default: () => <div data-testid="mock-being">being</div>,
}));

const previewIntent = vi.fn().mockResolvedValue({ intent: 'chat', confidence: 0.5, tool: null });
const fetchOnboardingState = vi.fn();

vi.mock('../superbrain/lib/aiosAdapter', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/aiosAdapter')>(
    '../superbrain/lib/aiosAdapter',
  );
  return {
    ...actual,
    previewIntent,
    fetchOnboardingState,
  };
});

describe('GagosChrome onboarding coach', () => {
  beforeEach(() => {
    fetchOnboardingState.mockReset();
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
    // Ensure the coach is not already dismissed.
    window.localStorage.removeItem('gagos-onboarded');
    window.localStorage.removeItem('gagos-onboarding-hint-dismissed');
  });

  it('shows the first directive card when no milestones are reached', async () => {
    fetchOnboardingState.mockResolvedValue({
      firstDirective: false,
      firstApproval: false,
      firstVerify: false,
      firstCloudRoute: false,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    await waitFor(() => {
      expect(screen.getByText(/Ask me anything and press Enter/i)).toBeInTheDocument();
    });
  });

  it('keeps conversation context scrollable above a separate request composer', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    const { container } = render(<GagosChrome experienceMode="expert" />);

    await waitFor(() => {
      expect(screen.getByRole('group', { name: 'Getting started with GAGOS' })).toBeInTheDocument();
    });

    const chat = container.querySelector('.gagos-chat');
    const context = chat?.querySelector('.gagos-chat__context');
    const composer = chat?.querySelector('.gagos-bar');

    expect(context).not.toBeNull();
    expect(context).toContainElement(screen.getByRole('group', { name: 'Getting started with GAGOS' }));
    expect(context).toContainElement(screen.getByRole('log', { name: 'Conversation with GAGOS' }));
    expect(composer).not.toBeNull();
    // The composer is the brainstem intake (Phase B): the intake is the
    // chat's own child, beside the scrolling context, never inside it.
    const intake = chat?.querySelector(':scope > .gagos-intake');
    expect(intake).not.toBeNull();
    expect(composer?.parentElement).toBe(intake);
    expect(context?.contains(composer ?? null)).toBe(false);
  });

  it('leads an empty Guided conversation with the welcome before settled voice status', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    const { container } = render(<GagosChrome experienceMode="beginner" />);

    await waitFor(() => {
      expect(screen.getByRole('group', { name: 'Getting started with GAGOS' })).toBeInTheDocument();
    });

    const context = container.querySelector('.gagos-chat__context');
    const welcome = context?.querySelector('.gagos-welcome');
    const voiceState = context?.querySelector('.gagos-voice-state');

    expect(welcome).not.toBeNull();
    expect(voiceState).not.toBeNull();
    expect(welcome!.compareDocumentPosition(voiceState!) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
  });

  it('keeps the primary send path separate from horizontally scrollable composer accessories', async () => {
    const { default: GagosChrome } = await import('./GagosChrome');
    const { container } = render(<GagosChrome experienceMode="expert" />);

    const composer = container.querySelector('.gagos-bar');
    const accessories = composer?.querySelector('.gagos-bar__accessories');

    expect(accessories).not.toBeNull();
    expect(accessories).toContainElement(screen.getByRole('button', { name: /Chat model:/i }));
    expect(accessories).toContainElement(screen.getByRole('button', { name: /Swarm mode off/i }));
    expect(accessories).not.toContainElement(screen.getByRole('button', { name: 'Send' }));
    expect(composer).toContainElement(screen.getByLabelText('Talk to GAGOS'));
  });

  it('leads with a "what is this" identity card on the very first run', async () => {
    fetchOnboardingState.mockResolvedValue({
      firstDirective: false,
      firstApproval: false,
      firstVerify: false,
      firstCloudRoute: false,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    await waitFor(() => {
      // "what is this" — the identity, the front door's missing half.
      expect(
        screen.getByText(/local-first AI that acts only with your approval/i),
      ).toBeInTheDocument();
    });
    // ...alongside the safe first action.
    expect(screen.getByText(/Ask me anything and press Enter/i)).toBeInTheDocument();
  });

  it('keeps later milestone guidance in human language in Guided mode', async () => {
    fetchOnboardingState.mockResolvedValue({
      firstDirective: true,
      firstApproval: true,
      firstVerify: true,
      firstCloudRoute: true,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="beginner" />);

    await waitFor(() => {
      expect(screen.getByText(/Trusted routines can become quicker after repeated verified success/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/earned autonomy|cloud factory|worker colony|council/i)).not.toBeInTheDocument();
  });

  it('advances to the approval milestone card after firstDirective', async () => {
    fetchOnboardingState.mockResolvedValue({
      firstDirective: true,
      firstApproval: false,
      firstVerify: false,
      firstCloudRoute: false,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    await waitFor(() => {
      expect(screen.getByText(/pause before I change files, run commands, or fetch pages/i)).toBeInTheDocument();
    });
  });

  it('shows the example placeholder and organs hint after the coach is dismissed', async () => {
    // Coach already dismissed -> hint should appear.
    window.localStorage.setItem('gagos-onboarded', '1');
    fetchOnboardingState.mockResolvedValue({
      firstDirective: false,
      firstApproval: false,
      firstVerify: false,
      firstCloudRoute: false,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Try: 'scaffold a FastAPI \/health endpoint'/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('note', { name: /Onboarding hint/i })).toBeInTheDocument();
    expect(screen.getByText(/▣ ORGANS · forge/i)).toBeInTheDocument();
  });

  it('hides the hint and writes the dismissal flag when the X is clicked', async () => {
    window.localStorage.setItem('gagos-onboarded', '1');
    fetchOnboardingState.mockResolvedValue({
      firstDirective: false,
      firstApproval: false,
      firstVerify: false,
      firstCloudRoute: false,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome experienceMode="expert" />);

    await waitFor(() => {
      expect(screen.getByRole('note', { name: /Onboarding hint/i })).toBeInTheDocument();
    });

    await act(async () => {
      screen.getByRole('button', { name: /Dismiss onboarding hint/i }).click();
    });

    await waitFor(() => {
      expect(screen.queryByRole('note', { name: /Onboarding hint/i })).not.toBeInTheDocument();
    });
    expect(window.localStorage.getItem('gagos-onboarding-hint-dismissed')).toBe('1');
  });

  it('does not show the hint if it was already dismissed', async () => {
    window.localStorage.setItem('gagos-onboarded', '1');
    window.localStorage.setItem('gagos-onboarding-hint-dismissed', '1');
    fetchOnboardingState.mockResolvedValue({
      firstDirective: false,
      firstApproval: false,
      firstVerify: false,
      firstCloudRoute: false,
      firstAutonomy: false,
    });

    const { default: GagosChrome } = await import('./GagosChrome');
    render(<GagosChrome />);

    await waitFor(() => {
      expect(screen.queryByRole('note', { name: /Onboarding hint/i })).not.toBeInTheDocument();
    });
    expect(screen.getByPlaceholderText(/talk to GAGOS/i)).toBeInTheDocument();
  });
});
