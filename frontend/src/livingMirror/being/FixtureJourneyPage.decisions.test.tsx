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
  finishMaterializedTabRetraction,
  focusWorkspace,
  getTabStoreSnapshot,
  showContentSurface,
  updateMaterializedTab,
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
async function advance() {
  // This is the fixture's transport control, not a product action. Scope the
  // accessible query to its real labeled owner instead of naming every hidden
  // Expert control in the app for each wait/click. Keep normal visibility checks.
  const controls = within(screen.getByRole('complementary', { name: 'Isolated development journey' }));
  await waitFor(() => expect(controls.getByRole('button', { name: 'Advance fixture' })).toBeEnabled());
  fireEvent.click(controls.getByRole('button', { name: 'Advance fixture' }));
  await act(async () => {});
}
async function start(previewSelected = true) {
  fireEvent.change(screen.getByRole('textbox', { name: 'Talk to GAGOS' }), { target: { value: 'Create a greeting example' } });
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
  await waitFor(() => expect(fixture.getSnapshot().label).toBe('Advance to partial work'));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'working');
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-phase', 'acting');
  await advance();
  if (previewSelected) await screen.findByText('# Fixture preview — no file has been written');
  else await waitFor(() => expect(getTabStoreSnapshot().tabs.some((tab) =>
    tab.content?.code.trim() === '# Fixture preview — no file has been written')).toBe(true));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'working');
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-phase', 'acting');
  expect(document.querySelector('.lm-app')).not.toHaveAttribute('data-being-motion', 'verify');
  await advance();
  await screen.findByRole('alertdialog');
  expect(getPendingApproval()?.token).toMatch(/^fixture-/);
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'needs-permission');
  const chrome = document.querySelector('.gagos-chrome')!;
  const workspace = document.querySelector('.lm-surface')!;
  expect(getComputedStyle(document.querySelector('.lm-shell')!).zIndex).toBe('auto');
  expect(Number(getComputedStyle(chrome).zIndex)).toBeGreaterThan(Number(getComputedStyle(workspace).zIndex || 30));
  expect(Number(getComputedStyle(screen.getByRole('alertdialog')).zIndex)).toBeGreaterThan(20);
  const header = document.querySelector('.lm-header')!;
  expect(Number(getComputedStyle(header).zIndex)).toBeGreaterThan(Number(getComputedStyle(chrome).zIndex));
}

it('never attaches the current receipt to a different same-path artifact reader', async () => {
  await mount(); await start();
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await advance(); await advance(); await advance();
  const own = getTabStoreSnapshot().tabs.find(tab => tab.kind === 'content')!;
  const receipt = screen.getByRole('status', { name: 'Finished, but not verified' });
  expect(receipt.closest<HTMLElement>('.lm-artifact-receipt-host')?.dataset.artifactId).toBe(own.id);
  let foreignId = '';
  act(() => {
    // The surface owner intentionally reuses an existing same-path surface.
    // Model a genuinely different generation, then admit its final path.
    foreignId = showContentSurface({ filepath: 'writing', code: 'Different same-path artifact', language: 'python' }).id;
    updateMaterializedTab(foreignId, { content: { filepath: 'fixture/hello.py', code: 'Different same-path artifact', language: 'python' } });
    focusWorkspace(foreignId);
  });
  expect(foreignId).not.toBe(own.id);
  const foreignReader = screen.getByText('Different same-path artifact').closest<HTMLElement>('.lm-surface__body')!;
  expect(foreignReader.querySelector('.gagos-receipt')).toBeNull();
  expect(screen.getByRole('status', { name: 'Finished, but not verified' }).closest('.gagos-chat__context')).not.toBeNull();
  expect(screen.getAllByRole('status', { name: 'Finished, but not verified' })).toHaveLength(1);
  act(() => focusWorkspace(own.id));
  expect(screen.getByRole('status', { name: 'Finished, but not verified' }).closest<HTMLElement>('.lm-artifact-receipt-host')?.dataset.artifactId).toBe(own.id);
  expect(getTabStoreSnapshot().tabs.find(tab => tab.id === foreignId)?.content?.code).toBe('Different same-path artifact');
  expect(fixture.getSnapshot().pending).toBe(false);
});

it('keeps Deny on the actual permission owner and exposes a declined partial reader', async () => {
  await mount();
  const appViewport = document.querySelector<HTMLElement>('.fixture-journey__app')!;
  // Native typing scrolls this short development frame before the decision.
  // A newly admitted critical request must expose Stop/body at its start.
  appViewport.scrollTop = 97;
  await start();
  expect(appViewport.scrollTop).toBe(0);
  const reader = screen.getByText('# Fixture preview — no file has been written');
  reader.closest('.lm-surface__body')!.scrollTop = 21;
  appViewport.scrollTop = 55;
  fireEvent.change(screen.getByRole('textbox', { name: 'Talk to GAGOS' }), { target: { value: 'Keep this unsent draft.' } });
  expect(appViewport.scrollTop).toBe(55);
  expect(reader.closest('.lm-surface__body')!.scrollTop).toBe(21);
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: "Don't allow" }));
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'refused'));
  expect(screen.getByText('# Fixture preview — no file has been written')).toBeVisible();
  expect(fixture.getSnapshot().label).toMatch(/no file was written/i);
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  expect(document.querySelector('.gagos-chrome')).toHaveAttribute('data-approval-pending', 'false');
  expect(screen.getByText('# Fixture preview — no file has been written')).toBe(reader);
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveValue('Keep this unsent draft.');
});

it('releases a held decision when the actual composer supersedes its turn', async () => {
  await mount(); await start();
  const oldToken = getPendingApproval()!.token;
  fireEvent.change(screen.getByRole('textbox', { name: 'Talk to GAGOS' }), { target: { value: 'Create a newer greeting example' } });
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
  await advance(); await advance();
  await waitFor(() => expect(getPendingApproval()?.token).toBeTruthy());
  expect(getPendingApproval()!.token).not.toBe(oldToken);
  expect(fixture.getSnapshot().waitingForDecision).toBe(true);
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: "Don't allow" }));
  await waitFor(() => expect(fixture.getSnapshot().waitingForDecision).toBe(false));
});

it('keeps a synthetic matching verification on the actual replay receipt', async () => {
  await mount(); act(() => fixture.setOutcome('verified')); await start();
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await advance(); await advance(); await advance(); await advance();
  await screen.findByRole('status', { name: 'Done' });
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'done-verified');
  expect(getTabStoreSnapshot().tabs.find((tab) => tab.kind === 'content')?.content?.verifyEventId)
    .toBe(useMirrorStore.getState().lastVerificationEventId);
  expect(screen.getByText('Fixture—not backend work')).toBeVisible();
  fireEvent.click(screen.getByText('Reported check output'));
  expect(screen.getByText('Fixture observation only; not an executed check.')).toBeVisible();
}, 15000);

it.each([false, true])('keeps a repeated same-path check unattributed across body and receipt (closed=%s)', async (closed) => {
  await mount(); act(() => fixture.setOutcome('verified')); await start();
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await advance(); await advance(); await advance(); await advance();
  await screen.findByRole('status', { name: 'Done' });
  const previous = getTabStoreSnapshot().tabs.find((tab) => tab.kind === 'content')!;
  if (closed) {
    fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
    act(() => finishMaterializedTabRetraction(previous.id, getTabStoreSnapshot().tabs.find((tab) => tab.id === previous.id)?.retractionToken));
    expect(getTabStoreSnapshot().tabs.some((tab) => tab.id === previous.id)).toBe(false);
  }
  await start(closed);
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await advance(); await advance(); await advance();
  expect(screen.getByText('Check not attributed')).toHaveClass('gagos-verify-toast--unknown');
  expect(screen.queryByText('Verified')).not.toBeInTheDocument();
  await advance();
  await screen.findByRole('status', { name: 'Finished, but not verified' });
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'done-unverified'));
  const snapshot = getTabStoreSnapshot();
  const versions = [...new Map([...snapshot.tabs, ...(snapshot.recoverableTabs ?? [])]
    .filter((tab) => tab.kind === 'content').map((tab) => [tab.id, tab])).values()];
  expect(versions).toHaveLength(2);
  expect(versions.find((tab) => tab.id === previous.id)?.content?.verifyVerdict).toBe('pass');
  expect(versions.find((tab) => tab.id !== previous.id)?.content?.verifyVerdict).toBeUndefined();
  expect(versions.find((tab) => tab.id !== previous.id)?.content?.verifyEventId).toBeUndefined();
  if (closed) {
    fireEvent.click(within(screen.getByRole('main', { name: 'GAGOS conversation' })).getByRole('button', { name: /^Recent activity$/ }));
    const resultNumber = previous.id.replace('materialized-tab-', '');
    fireEvent.click(await screen.findByRole('button', { name: `Forget fixture/hello.py — result ${resultNumber}` }));
    fireEvent.click(screen.getByRole('button', { name: 'Forget permanently' }));
    expect(getTabStoreSnapshot().recoverableTabs ?? []).toHaveLength(0);
    expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'done-unverified');
    expect(screen.getByRole('status', { name: 'Finished, but not verified' })).toBeVisible();
  }
  expect(screen.getByText('Fixture—not backend work')).toBeVisible();
}, 15000);

it('reports a matching failed observation without losing partial work or claiming completion', async () => {
  await mount(); act(() => fixture.setOutcome('failed')); await start();
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await advance(); await advance(); await advance(); await advance();
  const receipt = await screen.findByRole('status', { name: 'That did not work.' });
  await waitFor(() => expect(within(receipt).getByText('The request did not complete. A reported check failed.')).toBeVisible());
  expect(screen.getByText('print("Hello from the fixture")')).toBeVisible();
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'failed');
}, 15000);

it('does not offer a crashing browser recognition route after the actual installer', async () => {
  await mount(false, true);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  expect(screen.queryByText(/Use browser recognition/)).not.toBeInTheDocument();
  expect(window.SpeechRecognition).toBeUndefined();
  expect(window.webkitSpeechRecognition).toBeUndefined();
  const composer = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(composer, { target: { value: 'Typing remains available' } });
  expect(composer).toHaveValue('Typing remains available');
  expect(screen.getByRole('button', { name: /^Send$/ })).toBeEnabled();
});

it('opts into quieter working chrome without moving Stop, input or the result into More', async () => {
  window.history.replaceState(null, '', '?physical-gallery=journey');
  await mount(false, false, true);
  expect(document.querySelector('.lm-compact-more')).toBeNull(); // resting unchanged
  act(() => { showContentSurface({ filepath: 'prototype.py', code: 'retained prototype result', language: 'python' }, { seatIndex: 0 }); });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more')!;
  await waitFor(() => expect(more.querySelector('.lm-navigation')).not.toBeNull());
  expect(more.open).toBe(false);
  expect(more.querySelector('.lm-connection__details')).not.toBeNull();
  expect(document.querySelectorAll('.lm-navigation')).toHaveLength(1);
  expect(document.querySelectorAll('.gagos-experience-switch')).toHaveLength(1);
  expect(more.querySelector('.lm-stop')).toBeNull();
  expect(more.querySelector('.gagos-input')).toBeNull();
  expect(more.querySelector('.lm-surface')).toBeNull();
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep this prototype draft' } });
  more.open = true; fireEvent(more, new Event('toggle'));
  fireEvent.click(within(more).getByRole('button', { name: 'Expert / Mirror' }));
  expect(input).toHaveValue('Keep this prototype draft');
  expect(screen.getByText('retained prototype result')).toBeVisible();
  fireEvent.keyDown(more, { key: 'Escape' });
  await waitFor(() => expect(more.open).toBe(false));
  expect(document.activeElement).toBe(more.querySelector('summary'));
  fireEvent.click(screen.getByRole('button', { name: 'Simulate observed Stop' }));
  await waitFor(() => expect(more.querySelector('summary')).toHaveAttribute('aria-disabled', 'true'));
  expect(input).toHaveValue('Keep this prototype draft');
  expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  expect(screen.getByText('retained prototype result')).toBeVisible();
});

it('reveals the being after the compact Focus toggle without losing the selected work or draft', async () => {
  window.history.replaceState(null, '', '?physical-gallery=journey');
  await mount(false, false, true);
  let artifactId = '';
  act(() => { artifactId = showContentSurface({ filepath: 'focus.py', code: 'retained focus work', language: 'python' }, { seatIndex: 0 }).id; });
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep my unsent focus draft' } });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more')!;
  await waitFor(() => expect(more.querySelector('.lm-navigation')).not.toBeNull());
  more.open = true; fireEvent(more, new Event('toggle'));
  const focus = within(more).getByRole('button', { name: 'Focus on the being; hide conversation history and workspace navigation' });
  focus.focus(); fireEvent.click(focus);
  await waitFor(() => expect(more.open).toBe(false));
  expect(more.querySelector('summary')).toHaveFocus();
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-focus', 'true');
  expect(getTabStoreSnapshot().focusId).toBe(artifactId);
  expect(screen.getByText('retained focus work')).toBeVisible();
  expect(input).toHaveValue('Keep my unsent focus draft');
  more.open = true; fireEvent(more, new Event('toggle'));
  const fullView = within(more).getByRole('button', { name: 'Return to full workspace controls' });
  fullView.focus(); fireEvent.click(fullView);
  await waitFor(() => expect(more.open).toBe(false));
  expect(more.querySelector('summary')).toHaveFocus();
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-focus', 'false');
  expect(getTabStoreSnapshot().focusId).toBe(artifactId);
  expect(input).toHaveValue('Keep my unsent focus draft');
});

it.each(['motion', 'workspace'] as const)('dismisses More after a portaled %s action without hiding focus or losing work', async (action) => {
  window.history.replaceState(null, '', '?physical-gallery=journey');
  await mount(false, false, true);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  let artifactId = '';
  act(() => { artifactId = showContentSurface({ filepath: 'menu.py', code: 'retained menu work', language: 'python' }, { seatIndex: 0 }).id; });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more')!;
  await waitFor(() => expect(more.querySelector('.lm-navigation')).not.toBeNull());
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep this prototype menu draft' } });
  more.open = true; fireEvent(more, new Event('toggle'));
  more.querySelector<HTMLDetailsElement>('.lm-expert-mobile-surfaces')!.open = true;
  const taskGroup = [...more.querySelectorAll<HTMLDetailsElement>('.lm-expert-mobile-surface-group')]
    .find(group => group.querySelector('summary')?.textContent === 'Task')!;
  taskGroup.open = true;
  // matchMedia selects the real mobile owner, but jsdom does not apply the
  // phone CSS viewport. Native checks separately prove these controls paint.
  const button = within(more).getByRole('button', { name: action === 'motion' ? 'Pause ambient motion' : 'Recent observations', hidden: true });
  button.focus(); fireEvent.click(button);
  await waitFor(() => expect(more.open).toBe(false));
  if (action === 'motion') expect(document.activeElement).toBe(more.querySelector('summary'));
  else await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Recent observations', level: 2 })));
  // A closed details still paints its summary. Only its hidden content must
  // release focus; treating that visible summary as hidden is a false oracle.
  expect(more.querySelector('.lm-compact-more__content')!.contains(document.activeElement)).toBe(false);
  expect(input).toHaveValue('Keep this prototype menu draft');
  expect(getTabStoreSnapshot().tabs.find(tab => tab.id === artifactId)?.content?.code).toBe('retained menu work');
  expect(fixture.getSnapshot().pending).toBe(false);
  if (action === 'motion') {
    more.open = true; fireEvent(more, new Event('toggle'));
    fireEvent.click(within(more).getByRole('button', { name: 'Resume ambient motion', hidden: true }));
  }
});

it('retires hidden More focus on an admitted Stop without reopening or sending the draft on Clear', async () => {
  window.history.replaceState(null, '', '?physical-gallery=journey');
  await mount(false, false, true);
  act(() => { showContentSurface({ filepath: 'held-menu.py', code: 'retained through Stop', language: 'python' }, { seatIndex: 0 }); });
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep my interrupted menu draft' } });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more')!;
  more.open = true; fireEvent(more, new Event('toggle'));
  within(more).getByRole('button', { name: 'Expert / Mirror' }).focus();
  // A transport observation arrives without an outside pointer moving focus.
  act(() => fixture.observeStop(true));
  await waitFor(() => expect(more.querySelector('summary')).toHaveAttribute('aria-disabled', 'true'));
  expect(more.open).toBe(false);
  expect(document.activeElement).toBe(more.querySelector('summary'));
  expect(input).toHaveValue('Keep my interrupted menu draft');
  expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  act(() => fixture.observeStop(false));
  await waitFor(() => expect(more.querySelector('summary')).not.toHaveAttribute('aria-disabled'));
  expect(more.open).toBe(false);
  expect(input).toHaveValue('Keep my interrupted menu draft');
  expect(screen.getByText('retained through Stop')).toBeVisible();
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['diagnostics', 'closed-navigation', 'open-navigation'] as const)('routes Escape from %s through the real portaled controls', async (route) => {
  window.history.replaceState(null, '', '?physical-gallery=journey');
  await mount(false, false, true);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  act(() => { showContentSurface({ filepath: 'escape.py', code: 'retained Escape work', language: 'python' }, { seatIndex: 0 }); });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more')!;
  await waitFor(() => expect(more.querySelector('.lm-navigation')).not.toBeNull());
  more.open = true; fireEvent(more, new Event('toggle'));
  const navigation = more.querySelector<HTMLDetailsElement>('.lm-expert-mobile-surfaces')!;
  navigation.open = route === 'open-navigation';
  const target = more.querySelector<HTMLElement>(route === 'diagnostics' ? '.lm-connection__details > summary' : '.lm-expert-mobile-surfaces > summary')!;
  target.focus(); fireEvent.keyDown(target, { key: 'Escape' });
  if (route === 'open-navigation') {
    expect(navigation.open).toBe(false);
    expect(more.open).toBe(true);
    expect(document.activeElement).toBe(target);
    fireEvent.keyDown(target, { key: 'Escape' });
  }
  await waitFor(() => expect(more.open).toBe(false));
  expect(document.activeElement).toBe(more.querySelector('summary'));
  expect(screen.getByText('retained Escape work')).toBeVisible();
  expect(fixture.getSnapshot().pending).toBe(false);
});

it.each(['beginner', 'expert'] as const)('uses compact working chrome at the official production entry in %s mode without a query flag', async (mode) => {
  vi.stubEnv('DEV', false);
  window.history.replaceState(null, '', '/');
  await mount(false, false, true, undefined, true);
  if (mode === 'expert') fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Keep this official-entry draft' } });
  act(() => { showContentSurface({ filepath: 'official.py', code: 'official entry retained work', language: 'python' }, { seatIndex: 0 }); });
  const more = document.querySelector<HTMLDetailsElement>('.lm-compact-more');
  expect(more).not.toBeNull();
  expect(document.querySelector('.lm-surface__body:not([hidden])')).not.toBeNull();
  expect(input).toHaveValue('Keep this official-entry draft');
  expect(screen.getByText('official entry retained work')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Emergency stop' })).toBeEnabled();
  expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
  more!.open = true; fireEvent(more!, new Event('toggle'));
  expect(within(more!).getByRole('button', { name: 'Expert / Mirror', hidden: true })).toBeInTheDocument();
  expect(more!.querySelector('.lm-navigation')).not.toBeNull();
  expect(more!.querySelector('.lm-connection__details')).not.toBeNull();
  expect(document.querySelectorAll('.lm-navigation')).toHaveLength(1);
  expect(fixture.getSnapshot().pending).toBe(false);
});
