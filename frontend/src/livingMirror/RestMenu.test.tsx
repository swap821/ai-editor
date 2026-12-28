import { useState, type ReactNode } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import GagosChrome from '../workbench/GagosChrome';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { EmergencyControl } from './EmergencyControl';
import { MirrorConnectionNotice } from './MirrorConnectionNotice';
import { RestMenu } from './RestMenu';
import { RestSlotsContext, type RestSlots } from './restSlots';
import { publishCognition } from '../superbrain/lib/cognitionBus';
import { interruptSpeech, setVoiceSpeakMuted } from '../workbench/voiceSpeak';

// 28 December, the operator's yes to the picture: at rest the bottom is one line. The
// stop is always there; everything that stood around it as a box waits behind one
// button. These tests hold that nothing was lost on the way and nothing urgent hides.

const signedIn = vi.hoisted(() => ({ value: true }));
vi.mock('../superbrain/lib/sovereignIdentity', async (original) => {
  const real = await original<typeof import('../superbrain/lib/sovereignIdentity')>();
  const status = () => ({ sessionActive: signedIn.value, operatorId: signedIn.value ? 'operator:one' : null, measured: 'measured' });
  return { ...real,
    subscribeSovereignStatus: (hear: (status: unknown) => void) => { hear(status()); return () => {}; },
    refreshSovereignStatus: async () => status() };
});
let engaged = false;
let failing = false;

beforeEach(() => {
  signedIn.value = true; engaged = false; failing = false;
  vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
    if (failing) throw new TypeError('offline');
    const body = String(url).includes('emergency-stop') ? { engaged, generation: 1, actions: {} } : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  useMirrorStore.setState({ status: 'online', connection: 'connected', projection: 'fresh', approvalRequired: false });
});
afterEach(() => {
  vi.unstubAllGlobals();
  useMirrorStore.setState(useMirrorStore.getInitialState(), true);
});

function Face({ resting = true, expert = false, children }: { resting?: boolean; expert?: boolean; children?: ReactNode }) {
  const [slots, setSlots] = useState<RestSlots | null>(null);
  const [focused, setFocused] = useState(false);
  const mode = expert ? 'expert' : 'beginner';
  return <RestSlotsContext.Provider value={slots}><div className="lm-app">
    <GagosChrome integrated experienceMode={mode} beingFocused={focused} onBeingFocusChange={setFocused} />
    <EmergencyControl guided={!expert} />
    <MirrorConnectionNotice experienceMode={mode} onOpenAuthority={() => {}} />
    {children}
    {resting ? <RestMenu onSlots={setSlots} /> : null}
  </div></RestSlotsContext.Provider>;
}

const show = async (face = <Face />) => {
  let view!: ReturnType<typeof render>;
  await act(async () => { view = render(face); });
  return view;
};
const more = () => screen.getByRole('button', { name: 'More controls' });
const panel = () => document.querySelector<HTMLElement>('.lm-rest-menu__panel')!;

describe('the menu beside the bottom line', () => {
  it('holds what stood around the intake, and hides it until asked', async () => {
    await show();
    expect(panel()).not.toBeVisible();
    expect(screen.queryByRole('button', { name: 'Guided' })).toBeNull();
    fireEvent.click(more());
    expect(more()).toHaveAttribute('aria-expanded', 'true');
    const menu = within(panel());
    for (const name of ['Guided', 'Expert / Mirror', /^Focus on the being/, 'Transcript', /^Account identity status/, 'Inspect emergency stop']) {
      expect(menu.getByRole('button', { name })).toBeVisible();
    }
    expect(menu.getByText('Connection')).toBeVisible();
    expect(menu.getByText('Connected')).toBeVisible();
  });

  it('leaves the stop and the field outside, and each control exists once', async () => {
    await show(<Face expert />);
    expect(screen.getByRole('button', { name: 'Emergency stop' })).toBeVisible();
    expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Send' })).toBeVisible();
    fireEvent.click(more());
    for (const selector of ['.gagos-experience-switch', '.gagos-transcript-toggle', '.gagos-pill--bond', '.gagos-model', '.gagos-swarm', '.lm-connection__details']) {
      expect(document.querySelectorAll(selector), selector).toHaveLength(1);
      expect(panel().querySelector(selector), selector).not.toBeNull();
    }
  });

  it('gives every control back to its place when the menu goes', async () => {
    const view = await show();
    await act(async () => { view.rerender(<Face resting={false} />); });
    expect(document.querySelector('.lm-rest-menu')).toBeNull();
    expect(document.querySelector('.gagos-bar .gagos-transcript-toggle')).not.toBeNull();
    expect(document.querySelector('.gagos-status .gagos-pill--bond')).not.toBeNull();
    expect(document.querySelector('.lm-stop [aria-label="Inspect emergency stop"]')).not.toBeNull();
    expect(document.querySelector('.lm-connection .lm-connection__details')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Guided' })).toBeVisible();
  });
});

describe('what a person must see is never put away', () => {
  it('signed out, Sign in stays outside', async () => {
    signedIn.value = false;
    await show();
    const signIn = screen.getByRole('button', { name: 'Sign in to GAGOS' });
    expect(signIn).toBeVisible();
    expect(panel().contains(signIn)).toBe(false);
  });

  it('an engaged stop keeps its details beside it', async () => {
    engaged = true;
    await show();
    const details = await screen.findByRole('button', { name: 'Inspect emergency stop' });
    expect(details).toBeVisible();
    expect(panel().contains(details)).toBe(false);
  });

  it('a lost connection speaks up, a good one is quiet, and a decision that waits is not', async () => {
    await show(<Face expert />);
    const line = document.querySelector('.lm-connection')!;
    expect(line).toHaveAttribute('data-quiet', 'true');
    act(() => useMirrorStore.setState({ approvalRequired: true }));
    expect(line).toHaveAttribute('data-quiet', 'false');
    act(() => useMirrorStore.setState({ approvalRequired: false, projection: 'unavailable', connection: 'disconnected', status: 'offline' }));
    expect(line).toHaveAttribute('data-quiet', 'false');
    expect(within(line as HTMLElement).getByRole('button', { name: 'Try again' })).toBeVisible();
  });
});

describe('the button that interrupts GAGOS', () => {
  it('comes out of the menu while it speaks and goes back after, and the keyboard follows it', async () => {
    const voice = { localService: true, lang: 'en-IN', name: 'test' };
    vi.stubGlobal('SpeechSynthesisUtterance', class { constructor(public text: string) {} });
    vi.stubGlobal('speechSynthesis', {
      speak: (utterance: { onstart?: () => void }) => utterance.onstart?.(),
      cancel: () => {}, getVoices: () => [voice], pause: () => {}, resume: () => {},
      addEventListener: () => {}, removeEventListener: () => {},
    });
    await show();
    act(() => setVoiceSpeakMuted(false));
    fireEvent.click(more());
    const inMenu = within(panel()).getByRole('button', { name: 'Mute GAGOS voice' });
    act(() => inMenu.focus());
    await act(async () => {
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply', reply: 'Your day is free.' } });
      publishCognition({ type: 'voice-speaking', source: 'gagos', data: { phase: 'reply-complete' } });
    });
    const onLine = await screen.findByRole('button', { name: 'Interrupt speech' });
    expect(panel().contains(onLine)).toBe(false);
    expect(onLine).toHaveFocus();
    // Back in the closed menu nothing can hold the focus: it goes to the field.
    await act(async () => { interruptSpeech(); });
    expect(screen.queryByRole('button', { name: 'Interrupt speech' })).toBeNull();
    expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveFocus();
  });
});

describe('opening and closing it', () => {
  it('Escape closes it and gives the button the focus back', async () => {
    await show();
    fireEvent.click(more());
    const guided = screen.getByRole('button', { name: 'Guided' });
    guided.focus();
    fireEvent.keyDown(guided, { key: 'Escape' });
    expect(panel()).not.toBeVisible();
    expect(more()).toHaveFocus();
  });

  it('a press elsewhere closes it, a switch inside does not', async () => {
    await show(<Face expert />);
    fireEvent.click(more());
    fireEvent.click(screen.getByRole('button', { name: /^Swarm mode/ }));
    expect(panel()).toBeVisible();
    fireEvent.pointerDown(screen.getByRole('textbox', { name: 'Talk to GAGOS' }));
    expect(panel()).not.toBeVisible();
  });

  it('makes way for what it opens, and closing the stop details leaves the focus in sight', async () => {
    await show();
    fireEvent.click(more());
    fireEvent.click(screen.getByRole('button', { name: 'Inspect emergency stop' }));
    expect(panel()).not.toBeVisible();
    expect(screen.getByRole('region', { name: 'Stop state and outcomes' })).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Close details' }));
    expect(screen.getByRole('button', { name: 'Emergency stop' })).toHaveFocus();
  });
});
