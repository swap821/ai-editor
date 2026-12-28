import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// The conversation beside the being (28 December, the operator's yes to the picture).
// What a page without a layout engine can hold: the rules that once put it in the wrong
// place. Where everything really stands is measured by `python -m tools.face_look states`.
const read = (name: string) => readFileSync(`src/livingMirror/${name}`, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const css = read('livingMirror.words.css');
const REST = '.lm-app[data-working="false"]:not([data-being-focus="true"])'
  + ':not(:has(.gagos-chrome[data-approval-pending="true"])):not(:has(.gagos-approval-hold))';
const rule = (selector: string, sheet = css) => {
  const at = sheet.indexOf(`${selector} {`);
  expect(at, `no rule for ${selector}`).toBeGreaterThan(-1);
  return sheet.slice(at, sheet.indexOf('}', at));
};

describe('the conversation beside the being', () => {
  it('fills its place in every window: no height from before is left', () => {
    const words = rule(`${REST} .gagos-chat`);
    expect(words).toContain('top: 28px;');
    expect(words).toContain('bottom: calc(var(--words-foot) + var(--words-line));');
    expect(words).toContain('height: auto;');
    expect(words).toContain('max-height: none;');
  });

  it('does not jump when the line comes: with it the words end exactly as much higher', () => {
    expect(rule(`${REST} .gagos-chat[data-line="words"]`)).toContain('bottom: var(--words-foot);');
    const line = rule(`${REST} .gagos-chat[data-line="words"] .gagos-intake`);
    const above = Number(/margin-top: (\d+)px;/.exec(line)?.[1]);
    expect(above + 60, 'the room above the line and the line itself').toBe(Number(/--words-line: (\d+)px;/.exec(css)?.[1]));
  });

  it('leaves the words free: Emergency stop tells its details beside them', () => {
    // With work open there is no room beside them: livingMirror.beside.css has its own place.
    const noWork = REST.replace('[data-working="false"]', '[data-working="false"]:not([data-work])');
    const detail = rule(`${noWork}:has(.gagos-chat[data-transcript="open"]) .lm-stop__detail`);
    expect(detail).toContain('left: calc(var(--words-w) + 16px);');
    expect(detail).toContain('width: min(450px, calc(100vw - var(--words-w) - 72px));');
    // Nor may they lie on the line you write on, while that still stands under the being.
    const overTheLine = rule(`${noWork}:has(.gagos-chat[data-transcript="open"]:not([data-line="words"])) .lm-stop__detail`);
    expect(overTheLine).toContain('bottom: 112px;');
    expect(overTheLine).toContain('max-height: calc(100dvh - 168px);');
  });

  it('shows at the foot that more of an answer waits there', () => {
    const words = rule('.lm-app[data-working="false"] .gagos-chat__context');
    const fade = (more: string) => `linear-gradient(transparent, #000 60px, #000 calc(100% - var(${more})), transparent)`;
    expect(words).toContain(` mask: ${fade('--nerve-more')} 0 0 / 36px 100% no-repeat, ${fade('--more')} 36px 0 / 100% 100% no-repeat;`);
    // Only the words wait there. The nerve goes on into the line, without a gap.
    expect(words).toContain('--nerve-more: var(--more);');
    expect(rule('.lm-app[data-working="false"] .gagos-chat[data-line="words"] .gagos-chat__context')).toContain('--nerve-more: 0px;');
    expect(words.indexOf('animation-timeline: scroll(self);'), 'the shorthand would reset it').toBeGreaterThan(words.indexOf('animation: gagos-more'));
  });

  it('shows your words at once, while the line is still on its way', () => {
    expect(rule('.lm-app[data-working="false"] .gagos-msg--user')).toContain('animation: none;');
  });

  it('hangs your words at the middle of their first line, whatever size they have', () => {
    const middle = 'calc(var(--words-size) * .73)';
    expect(rule('.lm-app[data-working="false"] .gagos-msg--user .gagos-msg__node')).toContain(`top: ${middle};`);
    expect(rule('.lm-app[data-working="false"] .gagos-msg--user::before')).toContain(`inset: ${middle} `);
  });

  it('lets the light of roots and nerve pass behind the words above the line', () => {
    const being = read('livingMirror.being.css');
    expect((/--word-ground: ([^;]*);/.exec(being)?.[1] ?? '').split('var(--lm-canvas)').length - 1, 'one soft layer does not cover').toBeGreaterThan(6);
    for (const word of ['.gagos-draft-route > p', '.gagos-local-work', '.gagos-input']) {
      expect(rule(`.lm-app[data-working="false"] .gagos-intake ${word}`, being)).toContain('text-shadow: var(--word-ground);');
    }
  });

  it('leaves the line in sight on a phone: where your words go is a row of its own there', () => {
    const phone = read('livingMirror.phone.css');
    expect(rule('.lm-app .gagos-draft-route:not([hidden])', phone)).toContain('flex-wrap: wrap;');
    expect(rule('.lm-app .gagos-draft-route > p', phone)).toContain('flex: 1 0 100%;');
  });

  it('grows with what you write where there is room, and stays one row everywhere else', () => {
    const field = rule('.lm-app[data-working="false"] .gagos-intake .gagos-input', read('livingMirror.being.css'));
    expect(field).toContain('field-sizing: content;');
    expect(field).toContain('white-space: pre-wrap;');
    expect(field).toContain('max-height: calc(44px + 4lh);');
    // Room inside would cut a row through its letters once the text moves.
    expect(field).toContain('padding-block: 0;');
    expect(field).toContain('border-block: calc((44px - 1lh) / 2) solid transparent;');
    // Send keeps its place while the line grows, and with it the nerve.
    expect(rule('.lm-app[data-working="false"] .gagos-intake .gagos-bar', read('livingMirror.being.css'))).toContain('align-items: flex-end;');
    const elsewhere = rule('.gagos-input', read('../workbench/GagosChrome.conversation.css'));
    expect(elsewhere).toContain('height: 44px;');
    expect(elsewhere).toContain('white-space: pre;');
    expect(elsewhere).toContain('padding: calc((44px - 1lh) / 2) 2px;');
  });

  it('never lets the nerve shine through Send, not even while there is nothing to send', () => {
    const send = rule('.lm-app[data-working="false"] .gagos-intake .gagos-send:disabled', read('livingMirror.being.css'));
    expect(send).toContain('opacity: 1;');
    // The button's other faces are gradients: between a colour and a gradient the browser
    // starts from nothing, and for a moment the nerve ran on into the paper plane.
    expect(send).toContain('background: linear-gradient(');
  });
});
