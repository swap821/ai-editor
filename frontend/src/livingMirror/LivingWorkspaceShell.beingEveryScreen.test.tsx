import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { BEING_REST_QUERY } from './beingRest';

// 2026-12-08: the being-only face began at 1200 x 700, so the operator's own
// 1264 x 625 laptop window, and every tablet, still showed the old column
// (welcome, composer, pills and the connection notice stacked at the left, the
// composer over the starter cards at 1024 x 700). It now covers every screen
// 768 x 521 or more. Since 2026-12-28 the bottom is one line (Stop, the
// intake, the menu's button) that fits every one of these widths; below 1200
// only the intake narrows. Phones and screens under 521 tall keep their own layout.

const REST = '@media (min-width: 768px) and (min-height: 521px) {';
const NARROW = '@media (min-width: 768px) and (max-width: 1199px) and (min-height: 521px) {';
const rest = readFileSync('src/livingMirror/livingMirror.being.css', 'utf8');
const working = readFileSync('src/livingMirror/livingMirror.working.css', 'utf8');
const narrow = rest.slice(rest.indexOf(NARROW) + NARROW.length).replace(/\/\*[\s\S]*?\*\//g, '');

function narrowRule(selector: string): string {
  const at = narrow.indexOf(`${selector} {`);
  expect(at, `no narrow rule for ${selector}`).toBeGreaterThanOrEqual(0);
  return narrow.slice(at, narrow.indexOf('}', at));
}

describe('the being is the whole face on every laptop and tablet', () => {
  it('rest, working and the component read one query: 768 x 521 or more', () => {
    expect(BEING_REST_QUERY).toBe('(min-width: 768px) and (min-height: 521px)');
    expect(rest).toContain(REST);
    expect(working).toContain(REST);
    // Never the old 700-tall threshold again: that is what left 1264 x 625 out.
    for (const sheet of [rest, working]) expect(sheet).not.toContain('min-height: 700px');
  });

  it('changes only the width of the intake on narrower screens, in one last block, at rest only', () => {
    expect(rest.indexOf(NARROW)).toBeGreaterThan(rest.indexOf(REST));
    expect(rest.indexOf('@media', rest.indexOf(NARROW) + 1)).toBe(-1);
    const selectors = (narrow.match(/[^{}]+(?=\{)/g) ?? []).map((selector) => selector.trim()).filter(Boolean);
    expect(selectors).toEqual(['.lm-app[data-working="false"]']);
  });

  it('keeps the intake under the conus, never under the menu\'s button nor the stop', () => {
    // 96px: the button, its distance from the edge, and air. 240px: the same for an
    // engaged stop with its details, which the line ran under when only the being shows.
    expect(narrowRule('.lm-app[data-working="false"]')).toContain('--intake-w: min(560px, max(300px, '
      + 'min(2 * (100vw - 96px - var(--intake-x, 50vw)), 2 * (var(--intake-x, 50vw) - 240px))));');
  });
});

// Frontend plan: "Guided and Expert remain as visibility levels, not chrome".
// The switch waited above the intake until 2026-12-28; now it is the first row
// of the resting menu (RestMenu), which opens upward from the right corner.
const restBlock = rest
  .slice(rest.indexOf(REST) + REST.length, rest.indexOf(NARROW))
  .replace(/\/\*[\s\S]*?\*\//g, '');
function restRule(selector: string): string {
  const at = restBlock.indexOf(`${selector} {`);
  expect(at, `no rest rule for ${selector}`).toBeGreaterThanOrEqual(0);
  return restBlock.slice(at, restBlock.indexOf('}', at));
}

describe('what is not the line waits in one menu at the right corner', () => {
  it('has one button in the corner, and a panel that opens upward and never leaves the window', () => {
    expect(restRule('.lm-app[data-working="false"] .lm-rest-menu')).toMatch(/position: fixed;[^}]*right: 28px;[^}]*bottom: var\(--rest-floor\);/);
    // Typed words bring offers above the line; they lay over the open menu's last row.
    expect(restRule('.lm-app[data-working="false"] .lm-rest-menu:has(> .lm-rest-menu__panel:not([hidden]))')).toContain('z-index: 55;');
    const panel = restRule('.lm-app[data-working="false"] .lm-rest-menu__panel:not([hidden])');
    expect(panel).toMatch(/right: 0;[^}]*bottom: calc\(100% \+ var\(--space-4\)\);/);
    expect(panel).toMatch(/width: min\(340px, calc\(100vw - 56px\)\);[^}]*max-height: calc\(100dvh - 120px\);[^}]*overflow-y: auto;/);
  });

  it('takes no switch out of the menu again: how you work has no place of its own', () => {
    for (const selector of restBlock.match(/[^{},]+(?=[,{])/g) ?? []) {
      if (/\.gagos-(experience-switch|focus-toggle|transcript-toggle)/.test(selector)) expect(selector).toContain('.lm-rest-menu ');
    }
  });

  it('keeps the words of how you work for the screen reader while showing only the choices', () => {
    const words = restRule('.lm-app[data-working="false"] .lm-rest-menu .gagos-experience-mode__state');
    expect(words).toContain('clip-path: inset(50%);');
    expect(words).not.toContain('display: none');
  });

  it('shows by the dot whether GAGOS is connected', () => {
    expect(restRule('.lm-app[data-working="false"] .lm-rest-menu__signal')).toContain('background: var(--lm-orange);');
    expect(restRule('.lm-app[data-working="false"]:has(.lm-connection--ready) .lm-rest-menu__signal')).toContain('background: var(--lm-green);');
  });
});
