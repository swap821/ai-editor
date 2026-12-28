import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { readLivingMirrorStylesheet } from '../test/livingMirrorStylesheet';
import { BESIDE_QUERY } from './besideWork';

const sheet = readFileSync('src/livingMirror/livingMirror.beside.css', 'utf8');
const rules = sheet.replace(/\/\*[\s\S]*?\*\//g, '');

it('is loaded last, so that it can place the being and the work anew', () => {
  expect(readLivingMirrorStylesheet().endsWith(sheet)).toBe(true);
  const shell = readFileSync('src/livingMirror/LivingWorkspaceShell.tsx', 'utf8');
  expect((shell.match(/import '\.\/livingMirror[\w.]*\.css';/g) ?? []).slice(-1)[0]).toBe("import './livingMirror.beside.css';");
});

const [, query, body] = /@media ([^{]+) \{([\s\S]*)\}\s*$/.exec(rules)!;
const selectors = (body!.match(/[^{}]+(?=\{)/g) ?? []).flatMap((group) => group.split(',')).map((one) => one.trim());

it('speaks only while work stands beside the conversation, on the windows the page means by it', () => {
  expect(query).toBe(BESIDE_QUERY);
  expect(selectors.length).toBeGreaterThan(10);
  expect(selectors.filter((one) => !one.startsWith('.lm-app[data-work="beside"]'))).toEqual([]);
});

it('leaves your words, your writing line, Emergency stop and the menu where they are', () => {
  expect(rules).not.toContain('data-working');
  // What a rule is about, without the conditions it holds under.
  const about = selectors.map((one) => one.replace(/:(?:has|not)\([^()]*(?:\([^()]*\)[^()]*)*\)/g, ''));
  expect(about.filter((one) => /gagos-(chat|intake|bar|msg|thread)|lm-stop(?!__detail)|lm-rest-menu/.test(one))).toEqual([]);
});

it('lists open workspaces one below the other, however many there are', () => {
  const being = readFileSync('src/livingMirror/livingMirror.being.css', 'utf8');
  for (const part of ['.lm-expert-mobile-surfaces__groups {', '.lm-expert-mobile-open {']) {
    const at = being.indexOf(part);
    expect(being.slice(at, being.indexOf('}', at)), part).toContain('grid-template-columns: minmax(0, 1fr)');
  }
});

it('lets the work fade out over its lower margin, where a line was cut in half', () => {
  const [, foot, fade] = /surface__body \{\s*padding: 10px 0 (\d+)px;\s*mask-image: linear-gradient\(#000 calc\(100% - (\d+)px\), transparent\)/.exec(body!) ?? [];
  expect(Number(fade)).toBeGreaterThan(0);
  expect(foot).toBe(fade); // scrolled to its end, nothing of the work stands in the fade
});

it('gives the top right to the work: notices and Sign in stand at the foot, beside the menu', () => {
  for (const one of ['.gagos-status > .gagos-pill--bond', '.lm-connection', '.gagos-account-panel', '.bond-panel']) {
    const at = body!.indexOf(one);
    const rule = at < 0 ? '' : body!.slice(body!.indexOf('{', at), body!.indexOf('}', at));
    expect(rule, one).toMatch(/top: auto|inset: auto/);
    expect(rule, one).toContain('var(--rest-floor)');
  }
});
