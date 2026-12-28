import { readFileSync } from 'node:fs';
import { act, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { __resetTabStoreForTests, openWorkspacePanel } from '../superbrain/lib/tabStore';
import { LivingWorkspaceShell } from './LivingWorkspaceShell';
import { readLivingMirrorStylesheet } from '../test/livingMirrorStylesheet';

// Frontend plan Phase B: "Expert detail on demand, grown from the being." On a
// wide screen Expert's workspaces are one menu at the being's base, not a band
// across the top: at rest, and working too (livingMirror.working.css).

const BEING_REST = '(min-width: 768px) and (min-height: 521px)';

/** The two files that lay out the resting face: the being alone, and the conversation beside it. */
const restSheets = ['livingMirror.being.css', 'livingMirror.words.css'] as const;
function restSheet(name: typeof restSheets[number]): string {
  const sheet = readFileSync(`src/livingMirror/${name}`, 'utf8');
  expect(readLivingMirrorStylesheet(), `${name} is not loaded`).toContain(sheet);
  return sheet;
}

afterEach(() => {
  __resetTabStoreForTests();
  vi.unstubAllGlobals();
});

function wideScreen() {
  vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
    media: query,
    matches: query === BEING_REST,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })));
}

describe("Expert's workspaces at rest on a wide screen", () => {
  it('are one Workspaces menu, holding the motion control, with no band of groups', async () => {
    wideScreen();
    await act(async () => { render(<LivingWorkspaceShell experienceMode="expert" />); });
    const navigation = screen.getByRole('navigation', { name: 'Workspaces' });
    const menu = within(navigation).getByText('Workspaces', { exact: true }).closest('details');
    expect(menu).not.toBeNull();
    expect(menu!.classList.contains('lm-expert-mobile-surfaces')).toBe(true);
    expect(navigation.querySelector('.lm-expert-group')).toBeNull();
    expect(within(menu!).getByRole('button', { name: 'Pause ambient motion' })).toBeInTheDocument();
    expect(within(navigation).getByRole('button', { name: 'Conversation' })).toBeInTheDocument();
  });

  it('stay the Workspaces menu while work is open: no band then either', async () => {
    wideScreen();
    await act(async () => { render(<LivingWorkspaceShell experienceMode="expert" />); });
    act(() => openWorkspacePanel('test', 'Test workspace', 'fixture'));
    const navigation = screen.getByRole('navigation', { name: 'Workspaces' });
    expect(navigation.querySelector('.lm-expert-mobile-surfaces')).not.toBeNull();
    expect(navigation.querySelector('.lm-expert-group')).toBeNull();
  });

  it('are placed above Stop, where they also stand while work is open, opening upward, and the band\'s space goes to the being', () => {
    const rest = restSheet('livingMirror.being.css');
    expect(rest).toContain(`@media ${BEING_REST} {`);
    expect(rest).toMatch(/\.lm-app\[data-working="false"\]\[data-experience-mode="expert"\] \.lm-navigation,\s*\.lm-app\[data-working="false"\] \.lm-shell\[data-experience-mode="expert"\] \.lm-navigation \{[^}]*position: fixed;[^}]*left: 28px;[^}]*bottom: calc\(var\(--rest-floor\) \+ 56px\);/);
    expect(rest).toMatch(/\.lm-expert-mobile-surfaces__groups \{[^}]*bottom: calc\(100% \+ 8px\);/);
    expect(rest).toContain('.lm-app[data-working="false"]:has(.lm-shell[data-experience-mode="expert"]) .lm-scene { top: 0; }');
    expect(rest).toContain('.lm-app[data-working="false"] .lm-brand { display: none; }');
    expect(rest).toContain('.lm-app[data-working="false"] .gagos-chat[data-transcript="closed"] .gagos-coach { display: none; }');
  });

  it.each(restSheets)('touches nothing but the face at rest: every rule of %s is scoped to it', (name) => {
    const body = restSheet(name).replace(/\/\*[\s\S]*?\*\//g, '')
      // What only names a movement or a value draws nothing by itself.
      .replace(/@keyframes [\w-]+ \{(?:[^{}]*\{[^{}]*\})*\s*\}/g, '').replace(/@property [^{}]*\{[^{}]*\}/g, '');
    // No rule stands outside a block for wide screens, and a block's condition
    // is not a selector (LivingWorkspaceShell.beingEveryScreen.test.tsx).
    expect(body.trim()).toMatch(/^@media \(min-width: 768px\)/);
    const selectors = (body.match(/[^{}]+(?=\{)/g) ?? [])
      .filter((group) => !group.trim().startsWith('@media'));
    expect(selectors.length).toBeGreaterThan(10);
    for (const group of selectors) {
      for (const selector of group.split(',')) expect(selector.trim()).toMatch(/^\.lm-app\[data-working="false"\]/);
    }
  });

  it("leaves Guided's navigation alone: every navigation rule here is Expert's", () => {
    const rest = restSheets.map(restSheet).join('').replace(/\/\*[\s\S]*?\*\//g, '');
    const selectors = (rest.match(/[^{}]+(?=\{)/g) ?? []).flatMap((group) => group.split(','))
      .map((selector) => selector.trim()).filter((selector) => selector.includes('.lm-navigation'));
    expect(selectors.length).toBeGreaterThan(0);
    for (const selector of selectors) expect(selector).toContain('[data-experience-mode="expert"]');
  });
});
