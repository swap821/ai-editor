import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { BEING_REST_QUERY } from './beingRest';

// 2026-12-08: the being-only face began at 1200 x 700, so the operator's own
// 1264 x 625 laptop window, and every tablet, still showed the old column
// (welcome, composer, pills and the connection notice stacked at the left, the
// composer over the starter cards at 1024 x 700). It now covers every screen
// 768 x 521 or more. Below 1200 wide one row cannot hold Stop, the intake and
// the connection line, so the last block re-places them; phones and screens
// under 521 tall keep their own layout.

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

  it('re-places the intake row on narrower screens in one last block, at rest only', () => {
    expect(rest.indexOf(NARROW)).toBeGreaterThan(rest.indexOf(REST));
    expect(rest.indexOf('@media', rest.indexOf(NARROW) + 1)).toBe(-1);
    const selectors = (narrow.match(/[^{}]+(?=\{)/g) ?? [])
      .flatMap((group) => group.split(','))
      .map((selector) => selector.trim())
      .filter(Boolean);
    expect(selectors.length).toBeGreaterThan(8);
    for (const selector of selectors) expect(selector).toMatch(/^\.lm-app\[data-working="false"\]/);
  });

  it('keeps the intake under the conus, never wider than fits beside it', () => {
    expect(narrowRule('.lm-app[data-working="false"][data-experience-mode="expert"]'))
      .toContain('--intake-w: min(560px, calc(2 * (100vw - 16px - var(--intake-x, 50vw))));');
    expect(narrowRule('.lm-app[data-working="false"] .gagos-intake .gagos-bar')).toContain('flex-wrap: wrap;');
  });

  it('puts Stop just above the intake on its left, opening upward and inward', () => {
    expect(narrowRule('.lm-app[data-working="false"][data-intake-anchored="true"] .lm-stop'))
      .toContain('top: calc(var(--intake-y) - 56px);');
    expect(narrowRule('.lm-app[data-working="false"] .lm-stop')).toContain('transform: none;');
    expect(narrowRule('.lm-app[data-working="false"] .lm-stop__detail')).toContain('left: 0;');
  });

  it('waits the connection line at the top right, out of the intake row', () => {
    const connection = narrowRule('.lm-app[data-working="false"][data-intake-anchored="true"] .lm-connection');
    expect(connection).toMatch(/right: 16px;[^}]*top: 16px;[^}]*bottom: auto;/);
  });
});

// Frontend plan: "Guided and Expert remain as visibility levels, not chrome".
// The mode switch was the last thing left at the top of the resting face; it
// now waits at the intake, its bottom anchored above it on the right, so its
// own height can never push it into the intake.
const restBlock = rest
  .slice(rest.indexOf(REST) + REST.length, rest.indexOf(NARROW))
  .replace(/\/\*[\s\S]*?\*\//g, '');
function restRule(selector: string): string {
  const at = restBlock.indexOf(`${selector} {`);
  expect(at, `no rest rule for ${selector}`).toBeGreaterThanOrEqual(0);
  return restBlock.slice(at, restBlock.indexOf('}', at));
}

describe('how you work waits at the intake, not at the top of the screen', () => {
  it('sits above the intake, its right edge on the intake\'s right edge', () => {
    const resting = restRule('.lm-app[data-working="false"] .gagos-experience-switch');
    expect(resting).toMatch(/position: fixed;[^}]*top: auto;[^}]*right: auto;/);
    expect(resting).toContain('left: calc(var(--intake-x, 50%) + var(--intake-w) / 2);');
    expect(restRule('.lm-app[data-working="false"][data-intake-anchored="true"] .gagos-experience-switch'))
      .toMatch(/top: calc\(var\(--intake-y\) - 8px\);[^}]*transform: translate\(-100%, -100%\);/);
  });

  it('keeps its words for the screen reader while showing only the choices', () => {
    const words = restRule('.lm-app[data-working="false"] .gagos-experience-mode__state');
    expect(words).toContain('clip-path: inset(50%);');
    expect(words).not.toContain('display: none');
  });

  it('waits a row higher on narrower screens, above the account', () => {
    expect(narrowRule('.lm-app[data-working="false"][data-intake-anchored="true"] .gagos-experience-switch'))
      .toMatch(/top: calc\(var\(--intake-y\) - 60px\);[^}]*transform: translate\(-100%, -100%\);/);
  });
});
