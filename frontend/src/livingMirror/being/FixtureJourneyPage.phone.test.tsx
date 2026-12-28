import { readLivingMirrorStylesheet } from '../../test/livingMirrorStylesheet';
import { readGagosChromeStylesheet } from '../../test/gagosChromeStylesheet';
import { StrictMode } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import FixtureJourneyPage from './FixtureJourneyPage';
import SuperbrainApp from '../../superbrain/SuperbrainApp';
import { createFixtureJourneyTransport } from './fixtureJourneyTransport';
import { installFixtureJourney } from './installFixtureJourney';
import { __resetAiosAdapterForTests, getPendingApproval } from '../../superbrain/lib/aiosAdapter';
import { useMirrorStore } from '../../superbrain/lib/mirrorStore';
import { __resetSovereignIdentityForTests } from '../../superbrain/lib/sovereignIdentity';
import {
  __resetTabStoreForTests,
  getTabStoreSnapshot,
  openWorkspacePanel,
  showContentSurface,
} from '../../superbrain/lib/tabStore';
import { setConversationPhase } from '../../superbrain/lib/conversationPhaseBus';
import { setAmbientMotionPaused } from '../../superbrain/lib/reducedMotion';
import { EXPERIENCE_MODE_STORAGE_KEY } from '../experienceMode';
import { readFileSync } from 'node:fs';
// Only the WebGL root is substituted. Composer, real SSE/session/mirror
// admission, permission/receipt, store and reader/recovery owners stay real.
// The explicit retirement callback below stands in for GPU animation finish;
// no native motion or device acceptance is claimed by this DOM test.
vi.mock('@/components/canvas/WorkspaceCanvas', () => ({ default: () => <div className="scene-layer"><canvas aria-hidden="true" /></div> }));
// This test substitutes the whole GPU root, so provide its breathing input
// without evaluating the scene module's real GLB preload in jsdom.
vi.mock('../../superbrain/components/canvas/SuperbrainScene', () => ({ SCENE_UNIFORMS: { uBreath: { value: .5 } } }));
let fixture: ReturnType<typeof createFixtureJourneyTransport>;
const previousMode = localStorage.getItem(EXPERIENCE_MODE_STORAGE_KEY);
const previousUrl = window.location.href;
const responsiveStyleCleanups: Array<() => void> = [];
afterEach(() => {
  cleanup(); fixture?.dispose(); __resetAiosAdapterForTests(); __resetTabStoreForTests();
  __resetSovereignIdentityForTests();
  responsiveStyleCleanups.splice(0).forEach(dispose => dispose());
  document.querySelectorAll('style[data-fixture-journey-test]').forEach((style) => style.remove());
  useMirrorStore.setState(useMirrorStore.getInitialState(), true); setConversationPhase('idle');
  setAmbientMotionPaused(false);
  vi.unstubAllGlobals(); vi.unstubAllEnvs();
  window.history.replaceState(null, '', previousUrl);
  if (previousMode === null) localStorage.removeItem(EXPERIENCE_MODE_STORAGE_KEY);
  else localStorage.setItem(EXPERIENCE_MODE_STORAGE_KEY, previousMode);
});
async function mount(reduced = false, isolate = false, narrow = false, responsiveMedia?: typeof window.matchMedia, officialEntry = false) {
  __resetAiosAdapterForTests(); __resetTabStoreForTests(); setConversationPhase('idle');
  useMirrorStore.setState(useMirrorStore.getInitialState(), true);
  localStorage.setItem(EXPERIENCE_MODE_STORAGE_KEY, 'beginner');
  vi.stubGlobal('matchMedia', responsiveMedia ?? vi.fn((query: string) => ({ matches: (reduced && query.includes('reduced-motion')) || (narrow && query === '(max-width: 767px)'), media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn() })));
  if (isolate) {
    // Capture every replaced global so the one-way installer is isolated to
    // this test's page, not restored during an actual app remount.
    for (const name of ['fetch', 'EventSource', 'WebSocket', 'XMLHttpRequest']) {
      vi.stubGlobal(name, Reflect.get(window, name));
    }
    vi.stubGlobal('fetch', vi.fn<typeof fetch>());
    vi.stubGlobal('SpeechRecognition', vi.fn(() => { throw new Error('Native recognition must not be offered'); }));
    vi.stubGlobal('webkitSpeechRecognition', window.SpeechRecognition);
    vi.stubGlobal('navigator', { language: 'en', languages: ['en'], userAgent: navigator.userAgent, sendBeacon: vi.fn(), mediaDevices: { getUserMedia: vi.fn() } });
    fixture = installFixtureJourney(window);
  } else fixture = createFixtureJourneyTransport({ origin: window.location.origin, assetFetch: vi.fn<typeof fetch>() });
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
    // Exercise the unflagged app with a measured test identity. The isolated
    // browser fixture continues to have a synthetic transport and no identity.
    if (officialEntry && (init?.method ?? 'GET') === 'GET' && String(input).endsWith('/api/v1/auth/session')) {
      return Promise.resolve(Response.json({ authenticated: true, operatorId: 'test-operator' }));
    }
    return fixture.fetch(input, init);
  });
  vi.stubGlobal('EventSource', fixture.EventSource);
  const style = document.createElement('style'); style.dataset.fixtureJourneyTest = 'true';
  // Read the real styles rather than Vitest's disabled CSS-import stub.
  style.textContent = readGagosChromeStylesheet()
    + readLivingMirrorStylesheet()
    + readFileSync('src/livingMirror/compactWorkingChrome.css', 'utf8'); document.head.append(style);
  // jsdom does not apply viewport media queries, but30.1.2 correctly refuses
  // focus on display:none ancestors. Apply the ACTUAL compact CSS rules for
  // the same mocked media owner; never focus a desktop-hidden phone control.
  // This supplies focus/visibility fidelity, not native layout/device proof.
  const compactCss = [...(style.sheet?.cssRules ?? [])]
    .filter((rule): rule is CSSMediaRule => rule.type === CSSRule.MEDIA_RULE
      && (rule as CSSMediaRule).conditionText === '(max-width: 767px)')
    .flatMap(rule => [...rule.cssRules].map(child => child.cssText)).join('\n');
  const compactStyle = document.createElement('style'); compactStyle.dataset.fixtureJourneyTest = 'true';
  const compactMedia = window.matchMedia('(max-width: 767px)');
  const syncCompactStyle = () => { compactStyle.textContent = compactMedia.matches ? compactCss : ''; };
  compactMedia.addEventListener('change', syncCompactStyle);
  responsiveStyleCleanups.push(() => compactMedia.removeEventListener('change', syncCompactStyle));
  syncCompactStyle(); document.head.append(compactStyle);
  render(<StrictMode>{officialEntry ? <SuperbrainApp /> : <FixtureJourneyPage fixture={fixture} />}</StrictMode>);
  await waitFor(() => expect(useMirrorStore.getState().projection).toBe('fresh'));
  if (!officialEntry) expect(screen.getByText('Fixture—not backend work')).toBeVisible();
}
function responsiveCompactMedia(initialNarrow: boolean) {
  let narrow = initialNarrow;
  const listeners = new Map<string, Set<(event: MediaQueryListEvent) => void>>();
  const matches = (query: string) => (query === '(max-width: 767px)' || query === '(max-width: 360px)') && narrow;
  const matchMedia = vi.fn((media: string) => {
    const callbacks = listeners.get(media) ?? new Set(); listeners.set(media, callbacks);
    return { media, get matches() { return matches(media); }, onchange: null,
      addEventListener: (_type: string, callback: (event: MediaQueryListEvent) => void) => callbacks.add(callback),
      removeEventListener: (_type: string, callback: (event: MediaQueryListEvent) => void) => callbacks.delete(callback),
      addListener: (callback: (event: MediaQueryListEvent) => void) => callbacks.add(callback),
      removeListener: (callback: (event: MediaQueryListEvent) => void) => callbacks.delete(callback),
      dispatchEvent: () => true,
    };
  }) as typeof window.matchMedia;
  const notify = (media: string) => {
    for (const callback of listeners.get(media) ?? []) callback({ media, matches: matches(media) } as MediaQueryListEvent);
  };
  return { matchMedia, setNarrow(nextNarrow: boolean) { narrow = nextNarrow; }, notify,
    notifySeparately(media: string) {
      for (const callback of listeners.get(media) ?? []) act(() => callback({ media, matches: matches(media) } as MediaQueryListEvent));
    }, resize(nextNarrow: boolean) {
    narrow = nextNarrow;
    for (const media of ['(max-width: 767px)', '(max-width: 360px)']) {
      notify(media);
    }
  } };
}
type ResizeControl = 'guided' | 'expert' | 'focus' | 'diagnostics' | 'quality' | 'more';
function resizeControl(key: ResizeControl): HTMLElement {
  if (key === 'guided' || key === 'expert') return screen.getByRole('button', { name: key === 'guided' ? 'Guided' : 'Expert / Mirror', hidden: true });
  return document.querySelector<HTMLElement>(key === 'focus' ? '.gagos-focus-toggle'
    : key === 'diagnostics' ? '.lm-connection__details > summary'
      : key === 'quality' ? '.lm-rendering-preferences select' : '.lm-compact-more > summary')!;
}
async function mountResizableWorkingChrome(narrow: boolean) {
  window.history.replaceState(null, '', '?physical-gallery=journey');
  const media = responsiveCompactMedia(narrow);
  await mount(false, false, narrow, media.matchMedia);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  act(() => { showContentSurface({ filepath: 'resize.py', code: 'retained resize work', language: 'python' }, { seatIndex: 0 }); });
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep this resize draft' } }); input.setSelectionRange(3, 12);
  if (narrow) {
    const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more')!;
    more.open = true; fireEvent(more, new Event('toggle'));
  }
  const diagnostics = document.querySelector<HTMLDetailsElement>('.lm-connection__details')!;
  diagnostics.open = true; fireEvent(diagnostics, new Event('toggle'));
  return { media, input, reader: document.querySelector('.lm-surface__body:not([hidden])') };
}

it.each(['desktop-work', 'phone-rest'] as const)('keeps the official %s composition outside compact working chrome', async (scenario) => {
  vi.stubEnv('DEV', false);
  window.history.replaceState(null, '', '/');
  await mount(false, false, scenario === 'phone-rest', undefined, true);
  if (scenario === 'desktop-work') act(() => { showContentSurface({ filepath: 'desktop.py', code: 'desktop work', language: 'python' }, { seatIndex: 0 }); });
  expect(document.querySelector('.lm-compact-more')).toBeNull();
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toBeEnabled();
  expect(screen.getByRole('button', { name: 'Emergency stop' })).toBeEnabled();
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['guided', 'expert', 'focus', 'diagnostics', 'quality', 'more'] as const)('keeps %s focus when the working phone prototype widens', async (key) => {
  const { media, input, reader } = await mountResizableWorkingChrome(true);
  resizeControl(key).focus();
  act(() => media.resize(false));
  await waitFor(() => expect(document.querySelector('.lm-compact-more')).toBeNull());
  // The desktop diagnostic summary is CSS-hidden. Its visible quality
  // control is the equivalent destination, not an unfocusable disclosure.
  const destination = resizeControl(key === 'more' ? 'expert' : key === 'diagnostics' ? 'quality' : key);
  await waitFor(() => expect(document.activeElement).toBe(destination));
  expect(destination).toBeVisible();
  expect(input).toHaveValue('Keep this resize draft');
  expect([input.selectionStart, input.selectionEnd]).toEqual([3, 12]);
  expect(document.querySelector('.lm-surface__body:not([hidden])')).toBe(reader);
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['guided', 'expert', 'focus', 'quality'] as const)('keeps %s reachable when desktop controls fold into closed More', async (key) => {
  const { media, input, reader } = await mountResizableWorkingChrome(false);
  resizeControl(key).focus();
  act(() => media.resize(true));
  await waitFor(() => expect(document.querySelector('.lm-compact-more')).not.toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(resizeControl('more')));
  expect(document.querySelector<HTMLDetailsElement>('.lm-compact-more')!.open).toBe(false);
  expect(input).toHaveValue('Keep this resize draft');
  expect(document.querySelector('.lm-surface__body:not([hidden])')).toBe(reader);
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['input', 'reader'] as const)('does not steal an explicit %s focus handoff during prototype resize', async (destination) => {
  const { media, input, reader } = await mountResizableWorkingChrome(true);
  resizeControl('expert').focus();
  const target = destination === 'input' ? input : reader!.querySelector<HTMLElement>('pre')!;
  act(() => { media.resize(false); target.focus(); });
  await waitFor(() => expect(document.querySelector('.lm-compact-more')).toBeNull());
  expect(document.activeElement).toBe(target);
  expect(input).toHaveValue('Keep this resize draft');
});

it.each(['expert', 'quality'] as const)('keeps %s focus when the shell media event precedes the parent prototype event', async (key) => {
  const { media, input, reader } = await mountResizableWorkingChrome(false);
  resizeControl(key).focus();
  media.setNarrow(true);
  // Native media callbacks need not share a React batch. The shell can learn
  // about the compact width before the parent learns to mount the More slot.
  act(() => media.notify('(max-width: 360px)'));
  expect(document.activeElement).toBe(resizeControl(key));
  act(() => media.notify('(max-width: 767px)'));
  await waitFor(() => expect(document.activeElement).toBe(resizeControl('more')));
  expect(document.querySelector<HTMLDetailsElement>('.lm-compact-more')!.open).toBe(false);
  expect(input).toHaveValue('Keep this resize draft');
  expect(document.querySelector('.lm-surface__body:not([hidden])')).toBe(reader);
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['action', 'group'] as const)('keeps desktop navigation %s focus reachable when it folds into More', async (control) => {
  const { media, input, reader } = await mountResizableWorkingChrome(false);
  const navigation = document.querySelector<HTMLElement>('.lm-navigation')!;
  const target = control === 'action' ? within(navigation).getByRole('button', { name: 'Missions' })
    : within(navigation).getByText('Authority', { selector: 'summary' });
  target.focus();
  act(() => media.resize(true));
  await waitFor(() => expect(document.activeElement).toBe(resizeControl('more')));
  expect(document.querySelector<HTMLDetailsElement>('.lm-compact-more')!.open).toBe(false);
  expect(input).toHaveValue('Keep this resize draft');
  expect(document.querySelector('.lm-surface__body:not([hidden])')).toBe(reader);
  expect(fixture.getSnapshot().pending).toBe(false);
});

it('uses the existing Conversation entry for phone navigation focus on widening', async () => {
  const { media, input } = await mountResizableWorkingChrome(true);
  document.querySelector<HTMLElement>('.lm-expert-mobile-surfaces > summary')!.focus();
  act(() => media.resize(false));
  await waitFor(() => expect(document.activeElement).toBe(within(screen.getByRole('navigation')).getByRole('button', { name: 'Conversation' })));
  expect(input).toHaveValue('Keep this resize draft');
  expect(fixture.getSnapshot().pending).toBe(false);
});

it('recovers navigation focus when phone CSS hides its desktop group before the media callback', async () => {
  const { media, input } = await mountResizableWorkingChrome(false);
  const navigation = document.querySelector<HTMLElement>('.lm-navigation')!;
  const target = within(navigation).getByRole('button', { name: 'Project files' });
  target.focus();
  expect(document.activeElement).toBe(target);
  // Native CSS is applied before matchMedia callbacks. jsdom does not apply
  // viewport queries, so reproduce that observed focus-loss boundary directly.
  target.closest<HTMLElement>('.lm-expert-group')!.style.display = 'none';
  // jsdom does not automatically run browser focus fixup on CSS hiding, and
  // blur() now refuses an already non-focusable target. Use its public
  // viewport focus step to reproduce native BODY focus, not a focus mock.
  document.documentElement.focus();
  expect(document.activeElement).toBe(document.body);
  act(() => media.resize(true));
  await waitFor(() => expect(document.activeElement).toBe(resizeControl('more')));
  expect(input).toHaveValue('Keep this resize draft');
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['pointer', 'outside-pointer', 'outside-focus', 'window-blur'] as const)('does not restore deliberately abandoned navigation after %s', async (abandonment) => {
  const { media, input } = await mountResizableWorkingChrome(false);
  const navigation = document.querySelector<HTMLElement>('.lm-navigation')!;
  const target = within(navigation).getByRole('button', { name: 'Project files' });
  target.focus();
  if (abandonment === 'pointer') {
    // The real renderer host exists even while its lazy visual is loading.
    const bodyPane = document.querySelector('.lm-stage');
    expect(bodyPane).not.toBeNull();
    fireEvent.pointerDown(bodyPane!);
  }
  else if (abandonment === 'outside-pointer') fireEvent.pointerDown(screen.getByRole('button', { name: 'Simulate visual loss' }));
  else if (abandonment === 'outside-focus') { const outside = screen.getByRole('button', { name: 'Simulate visual loss' }); outside.focus(); outside.blur(); }
  else fireEvent(window, new Event('blur'));
  target.blur();
  target.closest<HTMLElement>('.lm-expert-group')!.style.display = 'none';
  act(() => media.resize(true));
  await waitFor(() => expect(document.querySelector('.lm-compact-more')).not.toBeNull());
  expect(document.activeElement).not.toBe(resizeControl('more'));
  expect(input).toHaveValue('Keep this resize draft');
  expect(fixture.getSnapshot().pending).toBe(false);
});

it('returns to resting chrome when Guided hides the selected Expert-only panel', async () => {
  await mountResizableWorkingChrome(true);
  act(() => openWorkspacePanel('settings', 'Settings'));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-working', 'true');
  fireEvent.click(screen.getByRole('button', { name: 'Guided' }));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-working', 'false');
  expect(document.querySelector('.lm-compact-more')).toBeNull();
  expect(getTabStoreSnapshot().panels?.some((panel) => panel.id === 'settings' && panel.open)).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-working', 'true');
  expect(document.querySelector('.lm-compact-more')).not.toBeNull();
  expect(getTabStoreSnapshot().focusId).toBe('settings');
  await act(async () => {});
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each([false, true])('phone account entry uses the existing disclosure and returns visible focus; working=%s', async working => {
  await mount(false, false, true);
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep the phone account draft unsent' } });
  if (working) act(() => { showContentSurface({ filepath: 'account.py', code: 'retained account reading', language: 'python' }, { seatIndex: 0 }); });
  const reader = document.querySelector('.lm-surface__body:not([hidden])');
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more');
  if (more) { more.open = true; fireEvent(more, new Event('toggle')); }
  const details = document.querySelector<HTMLDetailsElement>('.lm-connection__details')!;
  details.open = true; fireEvent(details, new Event('toggle'));
  const trigger = document.querySelector<HTMLButtonElement>('.gagos-pill--bond')!;
  expect(details, 'the one existing account entry must not remain in the phone-hidden header').toContainElement(trigger);
  expect(document.querySelectorAll('.gagos-pill--bond')).toHaveLength(1);
  expect(trigger).toBeVisible();
  trigger.focus(); fireEvent.click(trigger);
  const dialog = await screen.findByRole('dialog', { name: 'Sovereign bond' });
  const close = within(dialog).getByRole('button', { name: 'Close' });
  expect(close).toHaveFocus();
  close.focus(); fireEvent.click(close);
  const destination = more ? more.querySelector('summary') : trigger;
  await waitFor(() => expect(destination).toHaveFocus());
  expect(document.querySelector('.gagos-pill--bond')).toBe(trigger);
  expect(input).toHaveValue('Keep the phone account draft unsent');
  if (working) {
    expect(screen.getByText('retained account reading')).toBeVisible();
    expect(document.querySelector('.lm-surface__body:not([hidden])')).toBe(reader);
    expect(more).not.toHaveAttribute('open');
  }
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(getPendingApproval()).toBeNull();
});

it.each([false, true])('phone account focus follows its existing disclosure across rest and work breakpoints; working=%s', async working => {
  const media = responsiveCompactMedia(false);
  await mount(false, false, false, media.matchMedia);
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep account resize context' } });
  if (working) act(() => { showContentSurface({ filepath: 'account-resize.py', code: 'account resize reading', language: 'python' }, { seatIndex: 0 }); });
  const reader = document.querySelector('.lm-surface__body:not([hidden])');
  const desktopTrigger = document.querySelector<HTMLButtonElement>('.gagos-pill--bond')!;
  desktopTrigger.focus();
  act(() => media.resize(true));
  await waitFor(() => expect(document.querySelector('.lm-connection__details')).toContainElement(document.querySelector('.gagos-pill--bond')));
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more');
  const details = document.querySelector<HTMLDetailsElement>('.lm-connection__details')!;
  await waitFor(() => expect(more ? more.querySelector('summary') : details.querySelector('summary')).toHaveFocus());
  if (more) { more.open = true; fireEvent(more, new Event('toggle')); }
  details.open = true; fireEvent(details, new Event('toggle'));
  document.querySelector<HTMLButtonElement>('.gagos-pill--bond')!.focus();
  act(() => media.resize(false));
  await waitFor(() => expect(document.querySelector('.gagos-status .gagos-pill--bond')).toHaveFocus());
  expect(document.querySelectorAll('.gagos-pill--bond')).toHaveLength(1);
  expect(input).toHaveValue('Keep account resize context');
  if (working) expect(document.querySelector('.lm-surface__body:not([hidden])')).toBe(reader);
  expect(fixture.getSnapshot().pending).toBe(false);
});

it('phone account adaptation does not replace an explicit typing focus handoff', async () => {
  const media = responsiveCompactMedia(false);
  await mount(false, false, false, media.matchMedia);
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Explicit account-resize destination' } });
  document.querySelector<HTMLButtonElement>('.gagos-pill--bond')!.focus();
  act(() => { media.resize(true); input.focus(); });
  await waitFor(() => expect(document.querySelector('.lm-connection__details')).toContainElement(document.querySelector('.gagos-pill--bond')));
  expect(input).toHaveFocus();
  expect(input).toHaveValue('Explicit account-resize destination');
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each([false, true])('phone account Expert opening transfers focus into its existing dialog; working=%s', async working => {
  await mount(false, false, true);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Expert account draft stays unsent' } });
  if (working) act(() => { showContentSurface({ filepath: 'expert-account.py', code: 'Expert account reading', language: 'python' }, { seatIndex: 0 }); });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more');
  if (more) { more.open = true; fireEvent(more, new Event('toggle')); }
  const details = document.querySelector<HTMLDetailsElement>('.lm-connection__details')!;
  details.open = true; fireEvent(details, new Event('toggle'));
  const trigger = document.querySelector<HTMLButtonElement>('.gagos-pill--bond')!;
  trigger.focus(); fireEvent.click(trigger);
  const dialog = await screen.findByRole('dialog', { name: 'Sovereign bond' });
  const close = within(dialog).getByRole('button', { name: 'Close' });
  expect(close).toHaveFocus();
  const last = within(dialog).getByText('I cannot find it');
  last.focus(); fireEvent.keyDown(last, { key: 'Tab' });
  expect(close).toHaveFocus();
  fireEvent.keyDown(close, { key: 'Tab', shiftKey: true });
  expect(last).toHaveFocus();
  close.focus();
  fireEvent.click(close);
  await waitFor(() => expect(more ? more.querySelector('summary') : trigger).toHaveFocus());
  expect(input).toHaveValue('Expert account draft stays unsent');
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(getPendingApproval()).toBeNull();
});

it.each([false, true])('phone account resize survives native CSS focus fixup before its media callback; working=%s', async working => {
  const media = responsiveCompactMedia(false);
  await mount(false, false, false, media.matchMedia);
  if (working) act(() => { showContentSurface({ filepath: 'account-native-resize.py', code: 'native resize account reading', language: 'python' }, { seatIndex: 0 }); });
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Native account resize context' } });
  const trigger = document.querySelector<HTMLButtonElement>('.gagos-pill--bond')!;
  trigger.focus();
  // Native viewport CSS hides the desktop status before matchMedia callbacks.
  // Use real DOM focus fixup, as the existing navigation regression does.
  trigger.closest<HTMLElement>('.gagos-status')!.style.display = 'none';
  document.documentElement.focus();
  expect(document.activeElement).toBe(document.body);
  fireEvent.focusIn(document.body);
  media.setNarrow(true);
  media.notifySeparately('(max-width: 767px)');
  media.notifySeparately('(max-width: 360px)');
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more');
  const details = document.querySelector<HTMLDetailsElement>('.lm-connection__details')!;
  await waitFor(() => expect(more ? more.querySelector('summary') : details.querySelector('summary')).toHaveFocus());
  expect(input).toHaveValue('Native account resize context');
  expect(document.querySelectorAll('.gagos-pill--bond')).toHaveLength(1);
});

it.each([
  ['Enter', { isComposing: true }],
  ['Escape', { isComposing: true }],
  ['Enter', { keyCode: 229 }],
  ['Escape', { keyCode: 229 }],
] as const)('keeps a composer draft when %s belongs to the input method (%j)', async (key, composition) => {
  await mount(false, false, true);
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'unfinished composition' } });
  act(() => input.focus());
  fireEvent.keyDown(input, { key, ...composition });
  expect(input).toHaveValue('unfinished composition');
  expect(input).toHaveFocus();
  expect(fixture.getSnapshot().pending).toBe(false);
  fireEvent.keyDown(input, { key });
  if (key === 'Enter') await waitFor(() => expect(fixture.getSnapshot().pending).toBe(true));
  else {
    // It steps out of the line and never throws away what was written.
    expect(input).toHaveValue('unfinished composition');
    expect(input).not.toHaveFocus();
    expect(fixture.getSnapshot().pending).toBe(false);
  }
});
