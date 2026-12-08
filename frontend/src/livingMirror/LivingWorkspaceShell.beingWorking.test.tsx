import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Frontend plan Phase B carried into working: while work is open on a wide
// screen the face keeps the being-only laws (no top bar, status off the body,
// Stop at the being's base), and only there.

const WIDE = '@media (min-width: 1200px) and (min-height: 700px) {';
const css = readFileSync('src/livingMirror/livingMirror.working.css', 'utf8');
const body = css.slice(css.indexOf(WIDE) + WIDE.length, css.lastIndexOf('}')).replace(/\/\*[\s\S]*?\*\//g, '');
const selectors = (body.match(/[^{}]+(?=\{)/g) ?? []).flatMap((group) => group.split(',')).map((selector) => selector.trim());
function rule(selector: string): string {
  const at = body.indexOf(`${selector} {`);
  expect(at, `no working rule for ${selector}`).toBeGreaterThanOrEqual(0);
  return body.slice(at, body.indexOf('}', at));
}

describe('the working face on a wide screen (Phase B, working)', () => {
  it('is one wide-screen block, and touches nothing but the face while working', () => {
    expect(css.indexOf(WIDE)).toBeGreaterThanOrEqual(0);
    expect(css.indexOf('@media', css.indexOf(WIDE) + 1)).toBe(-1);
    expect(selectors.length).toBeGreaterThan(8);
    for (const selector of selectors) expect(selector).toMatch(/^\.lm-app\[data-working="true"\]/);
  });

  it('puts Stop at the being\'s base, its inspection opening upward', () => {
    expect(rule('.lm-app[data-working="true"] .lm-stop')).toMatch(/position: fixed;[^}]*left: 28px;[^}]*bottom: 28px;/);
    expect(rule('.lm-app[data-working="true"] .lm-stop__detail')).toMatch(/bottom: calc\(100% \+ 10px\);/);
  });

  it('reads status off the body: the pills leave the screen, the account stays', () => {
    expect(rule('.lm-app[data-working="true"] .gagos-status > .gagos-pill:not(.gagos-pill--bond)')).toMatch(/clip-path: inset\(50%\);/);
    expect(rule('.lm-app[data-working="true"] .lm-brand')).toMatch(/display: none;/);
  });

  it("places only Expert's navigation, as the Workspaces menu above Stop", () => {
    const navigation = selectors.filter((selector) => selector.includes('.lm-navigation'));
    expect(navigation.length).toBeGreaterThan(0);
    for (const selector of navigation) expect(selector).toContain('[data-experience-mode="expert"]');
    expect(rule('.lm-app[data-working="true"] .lm-expert-mobile-surfaces__groups')).toMatch(/bottom: calc\(100% \+ 8px\);/);
  });

  it('never moves the composer: it stays under the plane', () => {
    for (const selector of selectors) expect(selector).not.toMatch(/\.gagos-intake\s*$/);
  });
});
