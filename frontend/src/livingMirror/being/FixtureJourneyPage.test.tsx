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
  closeWorkspace,
  finishMaterializedTabRetraction,
  focusWorkspace,
  getTabStoreSnapshot,
  showContentSurface,
} from '../../superbrain/lib/tabStore';
import { getConversationPhase, setConversationPhase } from '../../superbrain/lib/conversationPhaseBus';
import { getReplyVoice } from '../../superbrain/lib/replyVoiceBus';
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
  // jsdom's window is 1024 x 768 and its cascade evaluates the being's media
  // query: since 2026-12-08 that is a screen where the face is the being alone
  // (beingRest.ts) and the transcript waits closed, summoned from the intake.
  // These journeys read the conversation, so they summon it first, as a person
  // would. Closed-by-default is pinned in transcriptOnDemand.test.tsx.
  const transcript = document.querySelector('.gagos-transcript-toggle');
  if (transcript?.getAttribute('aria-expanded') === 'false') fireEvent.click(transcript);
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

it('compacts only the fixture controls while preserving the label, draft and selected outcome',async()=>{
  await mount(false,false,true);
  const input=screen.getByRole<HTMLInputElement>('textbox',{name:'Talk to GAGOS'});
  fireEvent.change(input,{target:{value:'Keep this draft while comparing the layout.'}});
  fireEvent.change(screen.getByRole('combobox',{name:'Fixture outcome'}),{target:{value:'verified'}});
  const toggle=screen.getByRole('button',{name:'Compact fixture controls'});toggle.focus();fireEvent.click(toggle);
  expect(screen.getByText('Fixture—not backend work')).toBeVisible();
  expect(screen.getByText('No real files, permissions or checks.')).toBeVisible();
  expect(screen.queryByRole('button',{name:'Advance fixture'})).not.toBeInTheDocument();
  expect(screen.getByRole('textbox',{name:'Talk to GAGOS'})).toBe(input);
  expect(input).toHaveValue('Keep this draft while comparing the layout.');
  const reopen=screen.getByRole('button',{name:'Show fixture controls'});
  expect(reopen).toHaveFocus();expect(reopen).toHaveAttribute('aria-expanded','false');
  fireEvent.click(reopen);
  expect(screen.getByRole('combobox',{name:'Fixture outcome'})).toHaveValue('verified');
  expect(fixture.getSnapshot().pending).toBe(false);
});

// Development observation only: actual mirror admission, DOM/body projection,
// request owner and work retention stay real. No Stop/Clear command is granted.
it.each([[false, false], [false, true], [true, false], [true, true]])('shows fixture conversation in one readable reply and the body output; reduced=%s narrow=%s', async (reduced, narrow) => {
  await mount(reduced, false, narrow);
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Explain this preview' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send' }));
  await waitFor(() => expect(fixture.getSnapshot().pending).toBe(true));
  await advance();
  const log = screen.getByRole('log', { name: 'Conversation with GAGOS' });
  const partial = within(log).getByText(/fixture conversation/i);
  expect(partial).toBeVisible();
  expect(log).toHaveAttribute('aria-busy', 'true');
  expect(getConversationPhase()).toBe('streaming');
  expect(getReplyVoice()).toMatchObject({ phase: 'streaming', text: expect.stringMatching(/fixture conversation/i) });
  expect(getTabStoreSnapshot().tabs.filter(tab => tab.kind === 'content')).toHaveLength(0);
  expect(getPendingApproval()).toBeNull();
  for (let step = 0; step < 5 && fixture.getSnapshot().pending; step++) await advance();
  await waitFor(() => expect(log).toHaveAttribute('aria-busy', 'false'));
  expect(within(log).getByText(/fixture conversation/i)).toBe(partial);
  expect(partial).toHaveTextContent(/no model/i);
  expect(getConversationPhase()).toBe('complete');
  expect(getReplyVoice()).toMatchObject({ phase: 'complete' });
  expect(useMirrorStore.getState().lastVerification).toBeNull();
  expect(screen.getByText('Fixture—not backend work')).toBeVisible();
});

it.each([false, true])('admits an observed Stop fixture and keeps new input/work until explicit post-clear send; reduced=%s', async reduced => {
  await mount(reduced);
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Create a greeting example' } });
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
  await advance();
  const reader = await screen.findByText('# Fixture preview — no file has been written');
  const first = getTabStoreSnapshot().tabs.find(tab => tab.kind === 'content')!;
  fireEvent.change(input, { target: { value: 'Create the next draft only after explicit send' } });
  fireEvent.click(screen.getByRole('button', { name: 'Simulate observed Stop' }));
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-phase', 'stopped'));
  await waitFor(() => expect(fixture.getSnapshot().pending).toBe(false));
  expect(input).toBeEnabled();
  expect(input).toHaveValue('Create the next draft only after explicit send');
  expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  expect(screen.getByText(/new requests cannot be sent/i)).toBeVisible();
  expect(screen.getByText('# Fixture preview — no file has been written')).toBe(reader);
  expect(getTabStoreSnapshot().tabs.find(tab => tab.id === first.id)?.content).toMatchObject({ streaming: false, completion: 'cancelled' });
  expect(getPendingApproval()).toBeNull();
  fireEvent.keyDown(input, { key: 'Enter' });
  expect(input).toHaveValue('Create the next draft only after explicit send');
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(getTabStoreSnapshot().tabs.filter(tab => tab.kind === 'content')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Simulate observed Clear' }));
  await waitFor(() => expect(document.querySelector('.lm-app')).not.toHaveAttribute('data-being-phase', 'stopped'));
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(input).toHaveValue('Create the next draft only after explicit send');
  expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
  expect(screen.getByText('# Fixture preview — no file has been written')).toBe(reader);
  fireEvent.click(screen.getByRole('button', { name: 'Send' }));
  await waitFor(() => expect(fixture.getSnapshot().pending).toBe(true));
  expect(input).toHaveValue('');
  expect(screen.getByText('Fixture—not backend work')).toBeVisible();
});

it.each(['close', 'escape', 'external'] as const)('returns Guided workspace %s to the real intake without changing the draft or running work', async (dismissal) => {
  await mount(false, false, true);
  const intake = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(intake, { target: { value: 'Keep this draft unsent.' } });
  intake.setSelectionRange(3, 16);
  let firstId = '';
  act(() => {
    firstId = showContentSurface({ filepath: 'first.py', code: 'first saved work', language: 'python' }, { seatIndex: 0 }).id;
    showContentSurface({ filepath: 'second.py', code: 'second saved work', language: 'python' }, { seatIndex: 1 });
    focusWorkspace(firstId);
  });
  const chooser = screen.getByRole('combobox', { name: 'Choose workspace' });
  chooser.focus();
  fireEvent.change(chooser, { target: { value: firstId } });
  const navigation = screen.getByRole('navigation', { hidden: true });
  // Guided navigation is now progressively available in More, not a
  // permanently CSS-hidden sibling. It must stay hidden while More is closed.
  expect(navigation.closest<HTMLDetailsElement>('.lm-compact-more')!.open).toBe(false);
  expect(navigation).not.toBeVisible();
  if (dismissal === 'close') fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
  else if (dismissal === 'escape') fireEvent.keyDown(screen.getByRole('heading', { name: 'first.py' }), { key: 'Escape' });
  else act(() => closeWorkspace(firstId));
  expect(intake).toHaveFocus();
  expect(intake).toHaveValue('Keep this draft unsent.');
  expect([intake.selectionStart, intake.selectionEnd]).toEqual([3, 16]);
  expect(screen.queryByRole('region', { name: 'Selected workspace' })).not.toBeInTheDocument();
  expect(getTabStoreSnapshot().recoverableTabs?.some((tab) => tab.id === firstId)).toBe(true);
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(fixture.getSnapshot().label).toBe('Type an example request in the real composer.');
});

it('does not move focus or lose oversized Guided work when Close cannot retain it', async () => {
  await mount(false, false, true);
  act(() => {
    const tab = showContentSurface({ filepath: 'large.py', code: 'x'.repeat(3 * 1024 * 1024), language: 'python' }, { seatIndex: 0 });
    focusWorkspace(tab.id);
  });
  const close = screen.getByRole('button', { name: 'Close workspace' });
  close.focus();
  fireEvent.click(close);
  expect(close).toHaveFocus();
  expect(screen.getByRole('region', { name: 'Selected workspace' })).toBeVisible();
  expect(screen.getByRole('status', { name: 'Result recovery' })).toHaveTextContent('remains open');
  expect(getTabStoreSnapshot().tabs.find((tab) => tab.kind === 'content')?.content?.code.length).toBe(3 * 1024 * 1024);
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).not.toHaveFocus();
});

it.each(['awaiting-approval', 'awaiting-replay'] as const)('keeps an empty %s workspace reachable after Close', async (completion) => {
  await mount(false, false, true);
  let id = '';
  act(() => { id = showContentSurface({ filepath: 'waiting.py', code: '', language: 'python', completion }, { seatIndex: 2 }).id; });
  fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
  expect(getTabStoreSnapshot().focusId).toBeNull();
  expect(getTabStoreSnapshot().recoverableTabs?.some(tab => tab.id === id)).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Recent activity' }));
  fireEvent.click(within(screen.getByRole('region', { name: 'Closed work' })).getByRole('button', { name: 'Reopen waiting.py' }));
  expect(getTabStoreSnapshot().focusId).toBe(id);
  expect(getTabStoreSnapshot().tabs.find(tab => tab.id === id)?.content?.completion).toBe(completion);
});

it('keeps an unfinished empty workspace reachable when closed before the first chunk', async () => {
  await mount(false, false, true);
  const input = screen.getByRole('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(input, { target: { value: 'Create a greeting example' } });
  fireEvent.click(screen.getByRole('button', { name: 'Make it a job' }));
  await waitFor(() => expect(fixture.getSnapshot().label).toBe('Advance to partial work'));
  const initial = getTabStoreSnapshot().tabs.find(tab => tab.kind === 'content')!;
  expect(initial.content?.code).toBe('');
  expect(screen.getByText('Waiting for the first result. No completed outcome is established.')).toBeVisible();
  expect(screen.getByText('No generated content received yet. Project effects require separate receipts.')).toBeVisible();
  expect(screen.queryByText('Generated artifact · Project effects require separate receipts.')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
  expect(getTabStoreSnapshot().focusId).toBeNull();
  expect(getTabStoreSnapshot().tabs.some(tab => tab.id === initial.id)).toBe(true);
  expect(getTabStoreSnapshot().recoverableTabs?.some(tab => tab.id === initial.id)).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Recent activity' }));
  fireEvent.click(within(screen.getByRole('region', { name: 'Closed work' })).getByRole('button', { name: /^Reopen / }));
  expect(getTabStoreSnapshot().focusId).toBe(initial.id);
  fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
  expect(getTabStoreSnapshot().focusId).toBeNull();
  await advance(); await advance();
  fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await advance(); await advance(); await advance();
  const receipt = await screen.findByRole('status', { name: 'Finished, but not verified' });
  expect(getTabStoreSnapshot().focusId).toBeNull();
  expect(getTabStoreSnapshot().recoverableTabs?.find(tab => tab.id === initial.id)?.content?.code).toBe('print("Hello from the fixture")\n');
  fireEvent.click(within(receipt).getByRole('button', { name: 'Review' }));
  expect(await screen.findByText('print("Hello from the fixture")')).toBeVisible();
  expect(getTabStoreSnapshot().focusId).toBe(initial.id);
}, 15000);

it.each([false, true])('keeps explicit Conversation through admitted permission/replay/stream/outcome (reduced=%s)', async (reduced) => {
  await mount(reduced); await start();
  const tab = getTabStoreSnapshot().tabs.find((record) => record.kind === 'content')!;
  const mode = (name: 'Guided' | 'Expert / Mirror') => within(screen.getByRole('group', { name: 'Experience mode' })).getByRole('button', { name });
  fireEvent.click(mode('Expert / Mirror'));
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Workspaces' })).getByRole('button', { name: 'Conversation' }));
  const intake = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(intake, { target: { value: 'Keep this next draft unsent.' } });
  intake.setSelectionRange(5, 14);
  expect(getTabStoreSnapshot().focusId).toBeNull();
  const heldApproval = getPendingApproval();
  fireEvent.click(mode('Guided'));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-working', 'false');
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'needs-permission');
  expect(getTabStoreSnapshot().focusId).toBeNull();
  expect(getPendingApproval()).toBe(heldApproval);
  expect(screen.getByText('Holding for your approval before I build that.')).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Selected workspace' })).not.toBeInTheDocument();
  expect(intake).toHaveValue('Keep this next draft unsent.');
  expect([intake.selectionStart, intake.selectionEnd]).toEqual([5, 14]);
  fireEvent.click(mode('Expert / Mirror'));
  // A held decision stays accessible despite leaving its work reader.
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'AUTHORIZE' }));
  await advance(); await advance(); await advance();
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'done-unverified'));
  expect(getTabStoreSnapshot().focusId).toBeNull();
  expect(getTabStoreSnapshot().attention).toBeNull();
  expect(screen.queryByRole('region', { name: 'Selected workspace' })).not.toBeInTheDocument();
  expect(intake).toHaveValue('Keep this next draft unsent.');
  expect([intake.selectionStart, intake.selectionEnd]).toEqual([5, 14]);
  const completed = getTabStoreSnapshot().tabs.find((record) => record.id === tab.id)!;
  expect(completed.content).toMatchObject({ code: 'print("Hello from the fixture")\n', filepath: 'fixture/hello.py', streaming: false });
  expect(getTabStoreSnapshot().tabs.filter((record) => record.kind === 'content')).toHaveLength(1);
  fireEvent.click(mode('Guided'));
  fireEvent.click(within(screen.getByRole('region', { name: 'Conversation' })).getByRole('button', { name: 'Review' }));
  expect(getTabStoreSnapshot().focusId).toBe(tab.id);
  expect(screen.getByText('print("Hello from the fixture")')).toBeVisible();
  expect(intake).toHaveValue('Keep this next draft unsent.');
});

it('reveals a keyboard-focused accessory horizontally without changing draft, vertical scroll or starting work', async () => {
  await mount(false, false, true);
  fireEvent.click(screen.getByRole('button', { name: 'Expert / Mirror' }));
  const intake = screen.getByRole<HTMLInputElement>('textbox', { name: 'Talk to GAGOS' });
  fireEvent.change(intake, { target: { value: 'Keep this accessory-focus draft unsent.' } });
  intake.setSelectionRange(5, 14);
  const model = screen.getByRole('button', { name: /^Chat model:/ });
  const swarm = screen.getByRole('button', { name: /^Swarm mode off/ });
  const accessories = model.closest<HTMLElement>('.gagos-bar__accessories')!;
  // jsdom has no layout: substitute only browser measurements, while the
  // actual composer/focus handler, draft, owners and transport remain real.
  vi.spyOn(accessories, 'getBoundingClientRect').mockReturnValue(new DOMRect(100, 20, 110, 56));
  Object.defineProperties(accessories, { clientWidth: { configurable: true, value: 110 }, scrollWidth: { configurable: true, value: 180 } });
  vi.spyOn(swarm, 'getBoundingClientRect').mockReturnValue(new DOMRect(192, 22, 48, 44));
  const modelBounds = vi.spyOn(model, 'getBoundingClientRect').mockReturnValue(new DOMRect(88, 22, 44, 44));
  accessories.scrollLeft = 12; accessories.scrollTop = 7;
  act(() => swarm.focus());
  expect(swarm).toHaveFocus();
  expect(accessories.scrollLeft).toBe(42);
  act(() => model.focus());
  expect(accessories.scrollLeft).toBe(30);
  modelBounds.mockReturnValue(new DOMRect(132, 22, 44, 44));
  act(() => intake.focus()); act(() => model.focus());
  expect(accessories.scrollLeft).toBe(30);
  expect(accessories.scrollTop).toBe(7);
  expect(intake).toHaveValue('Keep this accessory-focus draft unsent.');
  expect([intake.selectionStart, intake.selectionEnd]).toEqual([5, 14]);
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(getPendingApproval()).toBeNull();
});

it('keeps opened Stop details above the real composer outside a permission request', async () => {
  await mount();
  const details = screen.getByRole('button', { name: 'Inspect emergency stop' });
  fireEvent.click(details);
  await screen.findByRole('region', { name: 'Stop state and outcomes' });
  const shell = document.querySelector('.lm-shell')!;
  expect(getComputedStyle(shell).zIndex).toBe('auto');
  expect(Number(getComputedStyle(document.querySelector('.lm-header')!).zIndex))
    .toBeGreaterThan(Number(getComputedStyle(document.querySelector('.gagos-chrome')!).zIndex));
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }));
  expect(getComputedStyle(shell).zIndex).toBe('30');
  await waitFor(() => expect(details).toHaveFocus());
});

it.each([false, true])('keeps partial work, real Allow, Close and Reopen usable (reduced=%s)', async (reduced) => {
  await mount(reduced); await start();
  const tab = getTabStoreSnapshot().tabs.find((record) => record.kind === 'content')!;
  const reader = await screen.findByText('# Fixture preview — no file has been written');
  const scrollOwner = reader.closest<HTMLElement>('.lm-surface__body')!;
  scrollOwner.scrollTop = 21; fireEvent.scroll(scrollOwner);
  fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Allow once' }));
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-phase', 'awaiting-response'));
  expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'waiting-response');
  expect(screen.getByRole('status', { name: 'GAGOS organism status' })).toHaveTextContent('GAGOS is waiting for the replay response; completion is unconfirmed.');
  expect(document.querySelector('.lm-being-status')).toHaveTextContent('GAGOS is waiting for the replay response; completion is unconfirmed.');
  expect(screen.queryByText('GAGOS is resting.')).not.toBeInTheDocument();
  expect(screen.getByText(/permission submitted.*waiting for the replay response/i)).toBeVisible();
  expect(screen.getByText('# Fixture preview — no file has been written')).toBe(reader);
  expect(scrollOwner.scrollTop).toBe(21);
  await advance();
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-phase', 'acting'));
  expect(screen.queryByText('GAGOS is waiting for the replay response; completion is unconfirmed.')).not.toBeInTheDocument();
  await advance(); await advance();
  await waitFor(() => expect(document.querySelector('.lm-app')).toHaveAttribute('data-being-task-state', 'done-unverified'));
  expect(document.querySelector('.gagos-chrome')).toHaveAttribute('data-approval-pending', 'false');
  expect(screen.getByText('print("Hello from the fixture")')).toBe(reader);
  expect(scrollOwner.scrollTop).toBe(21);
  expect(getTabStoreSnapshot().tabs.find((record) => record.id === tab.id)?.content?.streaming).toBe(false);
  const receipt = within(scrollOwner).getByRole('status', { name: 'Finished, but not verified' });
  fireEvent.click(within(receipt).getByLabelText('Receipt details: Finished, but not verified'));
  await waitFor(() => expect(within(receipt).getByRole('button', { name: 'Run a check' })).toBeVisible());
  expect(within(receipt).getByRole('button', { name: 'Run a check' })).toBeVisible();
  expect(screen.getAllByRole('status', { name: 'Finished, but not verified' })).toHaveLength(1);
  fireEvent.click(within(receipt).getByRole('button', { name: 'Run a check' }));
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveFocus();
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toHaveValue('Run a check for fixture/hello.py.');
  expect(fixture.getSnapshot().pending).toBe(false);
  expect(getPendingApproval()).toBeNull();
  // GPU driver only: the development control requests loss, and the real
  // context-loss listener/fallback bridge remains responsible for the UI.
  await waitFor(() => expect(document.querySelector('canvas')).not.toBeNull());
  const canvas = document.querySelector('canvas')!;
  vi.spyOn(canvas, 'getContext').mockReturnValue({ getExtension: () => ({ loseContext: () => {
    canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true }));
  } }) } as unknown as WebGL2RenderingContext);
  fireEvent.click(screen.getByRole('button', { name: 'Simulate visual loss' }));
  await screen.findByTestId('renderer-fallback-notice');
  expect(screen.getByText('print("Hello from the fixture")')).toBe(reader);
  expect(scrollOwner.scrollTop).toBe(21);
  expect(screen.getByRole('textbox', { name: 'Talk to GAGOS' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
  act(() => { finishMaterializedTabRetraction(tab.id, getTabStoreSnapshot().tabs.find((record) => record.id === tab.id)?.retractionToken); });
  expect(getTabStoreSnapshot().tabs.some((record) => record.id === tab.id)).toBe(false);
  fireEvent.click(within(screen.getByRole('main', { name: 'GAGOS conversation' })).getByRole('button', { name: /^Recent activity$/ }));
  fireEvent.click(await screen.findByRole('button', { name: 'Reopen fixture/hello.py' }));
  const reopened = await screen.findByText('print("Hello from the fixture")');
  expect(reopened).toBeVisible();
  expect(reopened.closest('.lm-surface__body')!.scrollTop).toBe(21);
  expect(within(reopened.closest<HTMLElement>('.lm-surface__body')!).getByRole('status', { name: 'Finished, but not verified' })).toBeVisible();
  expect(getTabStoreSnapshot().tabs.find((record) => record.id === tab.id)?.content?.code).toBe('print("Hello from the fixture")\n');
  expect(fixture.getSnapshot().pending).toBe(false);
}, 15000);
