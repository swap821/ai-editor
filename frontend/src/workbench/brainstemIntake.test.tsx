import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { useRef } from 'react';
import GagosChrome from './GagosChrome';
import { INTAKE_GAP_VH, faceIntakeStyle, INTAKE_MARGIN_PX, intakePlacement, useBrainstemIntake } from './brainstemIntake';
import { setFunnelAnchor } from '../superbrain/lib/funnelAnchorBus';
import { readGagosChromeStylesheet } from '../test/gagosChromeStylesheet';
import { readLivingMirrorStylesheet } from '../test/livingMirrorStylesheet';

// Frontend plan Phase B, poster phase 2: "Brainstem intake at the base. You
// speak here." The composer follows the being's conus at rest on wide screens.

const VIEWPORT = { width: 1440, height: 900 };
const TALL = { width: 900, height: 1100 };
const INTAKE = { width: 560, height: 60 };
const HIDDEN = { x: 0, y: 0, visible: false, world: [0, 0, 0] as [number, number, number], intake: 0, flow: 0 };

describe('intakePlacement', () => {
  it('sits centred under the conus, below its rings, where the window is tall', () => {
    expect(intakePlacement({ x: 480, y: 700, visible: true }, TALL, INTAKE))
      .toEqual({ anchored: true, x: 480, y: Math.round(700 + INTAKE_GAP_VH * 1100) + INTAKE.height });
  });

  it('stands level with the corners in a window wider than tall, and keeps still while the body sways', () => {
    // The stop and the menu's button stand 28px from the edge; the line has 8px of padding.
    for (const y of [690, 698, 745]) {
      expect(intakePlacement({ x: 940, y, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: true, x: 940, y: 900 - 28 + 8 });
    }
  });

  it('is not anchored when the conus is hidden, non-finite or off-screen', () => {
    expect(intakePlacement({ x: 940, y: 745, visible: false }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: Number.NaN, y: 745, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: 940, y: Number.POSITIVE_INFINITY, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: -10, y: 745, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: 940, y: 901, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
  });

  it('never leaves the screen: clamped to the margins, low conus or edge conus', () => {
    const low = intakePlacement({ x: 480, y: 1090, visible: true }, TALL, INTAKE);
    expect(low).toEqual({ anchored: true, x: 480, y: 1100 - INTAKE_MARGIN_PX });
    const left = intakePlacement({ x: 30, y: 500, visible: true }, VIEWPORT, INTAKE);
    expect(left).toMatchObject({ anchored: true, x: INTAKE_MARGIN_PX + INTAKE.width / 2 });
    const right = intakePlacement({ x: 1430, y: 500, visible: true }, VIEWPORT, INTAKE);
    expect(right).toMatchObject({ anchored: true, x: 1440 - INTAKE_MARGIN_PX - INTAKE.width / 2 });
    const narrow = intakePlacement({ x: 100, y: 100, visible: true }, { width: 400, height: 900 }, INTAKE);
    expect(narrow).toMatchObject({ anchored: true, x: 200 });
  });
});

describe('useBrainstemIntake', () => {
  let frames: FrameRequestCallback[] = [];
  const realRaf = window.requestAnimationFrame;
  const realCancel = window.cancelAnimationFrame;
  const tick = () => {
    const due = frames;
    frames = [];
    for (const frame of due) frame(0);
  };

  beforeEach(() => {
    frames = [];
    window.requestAnimationFrame = (callback: FrameRequestCallback) => { frames.push(callback); return frames.length; };
    window.cancelAnimationFrame = () => { frames = []; };
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1440 });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 });
  });

  afterEach(() => {
    cleanup();
    setFunnelAnchor(HIDDEN);
    window.requestAnimationFrame = realRaf;
    window.cancelAnimationFrame = realCancel;
  });

  function Probe() {
    const ref = useRef<HTMLDivElement>(null);
    useBrainstemIntake(ref);
    return <div ref={ref} data-testid="intake" />;
  }

  it('writes the conus point while the body publishes it, and lets go when it does not', () => {
    setFunnelAnchor({ ...HIDDEN, x: 940, y: 745, visible: true });
    render(<Probe />);
    tick();
    const intake = screen.getByTestId('intake');
    expect(intake.dataset.intakeAnchored).toBe('true');
    expect(intake.style.getPropertyValue('--intake-x')).toBe('940px');
    expect(intake.style.getPropertyValue('--intake-y')).toBe(`${900 - INTAKE_MARGIN_PX}px`);

    setFunnelAnchor(HIDDEN);
    tick();
    expect(intake.dataset.intakeAnchored).toBeUndefined();
    expect(intake.style.getPropertyValue('--intake-x')).toBe('');
    expect(intake.style.getPropertyValue('--intake-y')).toBe('');
  });

  it('measures the line itself, so what waits above it never moves the words you write', () => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 900 });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 1100 });
    let rows = 0;
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockImplementation(function measured(this: HTMLElement) { return this.className === 'gagos-bar' ? 60 : 60 + rows; });
    function Line() {
      const ref = useRef<HTMLDivElement>(null);
      useBrainstemIntake(ref);
      return <div ref={ref} data-testid="intake"><div className="gagos-bar" /></div>;
    }
    setFunnelAnchor({ ...HIDDEN, x: 480, y: 700, visible: true });
    render(<Line />);
    tick();
    const before = screen.getByTestId('intake').style.getPropertyValue('--intake-y');
    rows = 52;
    tick();
    expect(before).toBe(`${Math.round(700 + INTAKE_GAP_VH * 1100) + 60}px`);
    expect(screen.getByTestId('intake').style.getPropertyValue('--intake-y')).toBe(before);
    height.mockRestore();
  });

  it('stops following the body when the face unmounts', () => {
    const { unmount } = render(<Probe />);
    expect(frames).toHaveLength(1);
    unmount();
    expect(frames).toHaveLength(0);
  });

  it("writes the point in the face's own rule, not on an element, so everything at the intake reads it and no layout observer wakes", () => {
    setFunnelAnchor({ ...HIDDEN, x: 700, y: 600, visible: true });
    const { unmount } = render(<div className="lm-app" data-testid="face"><Probe /></div>);
    const face = screen.getByTestId('face');
    const mutations: MutationRecord[] = [];
    const observer = new MutationObserver((records) => mutations.push(...records));
    observer.observe(face, { attributes: true, attributeFilter: ['style'] });
    tick();
    const rule = faceIntakeStyle()!;
    expect(face.dataset.intakeAnchored).toBe('true');
    expect(rule.getPropertyValue('--intake-x')).toBe('700px');
    expect(face.getAttribute('style')).toBeNull();
    expect(screen.getByTestId('intake').style.getPropertyValue('--intake-x')).toBe('');
    return Promise.resolve().then(() => {
      // The work tether and the work plane observe this attribute.
      expect(mutations).toHaveLength(0);
      observer.disconnect();
      unmount();
      expect(face.dataset.intakeAnchored).toBeUndefined();
      expect(rule.getPropertyValue('--intake-x')).toBe('');
    });
  });

  it('writes nothing while the face is working, when nothing reads the intake', () => {
    setFunnelAnchor({ ...HIDDEN, x: 700, y: 600, visible: true });
    render(<div className="lm-app" data-working="false" data-testid="face"><Probe /></div>);
    tick();
    const face = screen.getByTestId('face');
    expect(faceIntakeStyle()!.getPropertyValue('--intake-x')).toBe('700px');
    face.setAttribute('data-working', 'true');
    tick();
    expect(face.dataset.intakeAnchored).toBeUndefined();
    expect(faceIntakeStyle()!.getPropertyValue('--intake-x')).toBe('');
  });
});

describe('the composer is the brainstem intake', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false, media: query, onchange: null,
        addEventListener: vi.fn(), removeEventListener: vi.fn(),
        addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: vi.fn(),
      })),
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('holds the input, its controls and its route note, inside the conversation', () => {
    const { container } = render(<GagosChrome experienceMode="beginner" integrated />);
    const intake = container.querySelector('.gagos-intake');
    expect(intake).not.toBeNull();
    expect(intake!.closest('section[aria-label="Conversation"]')).not.toBeNull();
    expect(intake!.contains(screen.getByRole('textbox', { name: 'Talk to GAGOS' }))).toBe(true);
    expect(intake!.querySelector('.gagos-bar')).not.toBeNull();
    expect(intake!.querySelector('.gagos-draft-route')).not.toBeNull();
  });

  it('is layout-neutral by default and placed only at rest on a wide screen', () => {
    expect(readGagosChromeStylesheet()).toMatch(/\.gagos-intake\s*\{\s*display:\s*contents;\s*\}/);
    const css = readLivingMirrorStylesheet();
    const placed = restRule(css, '.lm-app[data-working="false"] .gagos-intake');
    expect(placed).toMatch(/position:\s*fixed/);
    expect(placed).toMatch(/left:\s*var\(--intake-x, 50%\)/);
    // Its lower edge: the offers and the jobs above the line grow upward.
    expect(placed).toContain('bottom: calc(100% - var(--intake-y, calc(100dvh - 20px)));');
    expect(placed).not.toMatch(/\btop:/);
    // Working keeps the column composer until Phase M: no working-state rule moves it.
    const intakeSelectors = css.match(/[^{}]*\.gagos-intake[^{]*\{/g) ?? [];
    for (const selector of intakeSelectors) expect(selector).toContain('[data-working="false"]');
  });
});

/** The body of `selector`'s rule inside the being-only rest block: the last
 *  part of the face's stylesheet (livingMirror.being.css, loaded last). */
function restRule(css: string, selector: string): string {
  const start = css.lastIndexOf('@media (min-width: 768px) and (min-height: 521px) {');
  expect(start, 'no being-only rest block').toBeGreaterThanOrEqual(0);
  const block = css.slice(start);
  const at = block.indexOf(`${selector} {`);
  expect(at, `no rest rule for ${selector}`).toBeGreaterThanOrEqual(0);
  return block.slice(at, block.indexOf('}', at));
}

describe('status is read off the body, at rest on a wide screen', () => {
  const css = readLivingMirrorStylesheet();

  it('takes the status pills off the screen but keeps them for the screen reader', () => {
    const hidden = restRule(css, '.lm-app[data-working="false"] .gagos-status > .gagos-pill:not(.gagos-pill--bond)');
    expect(hidden).toMatch(/clip-path:\s*inset\(50%\)/);
    expect(hidden).toMatch(/width:\s*1px/);
    expect(hidden).not.toMatch(/display:\s*none/);
    expect(hidden).not.toMatch(/visibility:\s*hidden/);
    // An entrance transform left on the band would trap the fixed account control.
    expect(restRule(css, '.lm-app[data-working="false"] .gagos-status')).toMatch(/animation:\s*none/);
  });

  it('keeps Stop in the left corner, where it also stands while work is open, opening upward', () => {
    const stop = restRule(css, '.lm-app[data-working="false"] .lm-stop');
    expect(stop).toMatch(/position:\s*fixed/);
    expect(stop).toMatch(/left:\s*28px;\s*bottom:\s*var\(--rest-floor\)/);
    // 28px above the WINDOW's edge: a waiting decision can make the face taller
    // than a small window, and Stop slid out of sight with its lower edge.
    expect(restRule(css, '.lm-app[data-working="false"]')).toContain('--rest-floor: calc(100% - 100dvh + 28px);');
    const inspection = restRule(css, '.lm-app[data-working="false"] .lm-stop__detail');
    expect(inspection).toMatch(/bottom:\s*calc\(100% \+ 10px\)/);
    expect(inspection).toMatch(/top:\s*auto/);
  });

  it('gives the being all the room above the bottom line when only the being shows', () => {
    // Its empty box stood drawn in the middle of the screen, and the being above it.
    const box = restRule(css, '.lm-app[data-working="false"][data-being-focus="true"]:not(:has(.gagos-chrome[data-approval-pending="true"])):not(:has(.gagos-approval-hold)) .gagos-chat');
    expect(box).toMatch(/inset:\s*auto 0 0;/);
    expect(box).toMatch(/padding:\s*28px 0 0;/);
    expect(box).toMatch(/border:\s*0;/);
    expect(box).toMatch(/background:\s*none;/);
    expect(box).toMatch(/pointer-events:\s*none;/);
  });

  it('keeps Sign in in sight, beside the line that says you are not signed in', () => {
    const account = restRule(css, '.lm-app[data-working="false"] .gagos-status > .gagos-pill--bond');
    expect(account).toMatch(/position:\s*fixed/);
    expect(account).toMatch(/top:\s*28px;\s*right:\s*28px/);
    expect(restRule(css, '.lm-app[data-working="false"]:has(.gagos-status > .gagos-pill--bond) .lm-connection')).toMatch(/right:\s*126px/);
  });

  it('says a good connection quietly, and any other at the top right, without a panel', () => {
    const line = restRule(css, '.lm-app[data-working="false"][data-being-focus="true"] .lm-connection');
    expect(line).toMatch(/position:\s*fixed/);
    expect(line).toMatch(/inset:\s*28px 28px auto auto/);
    expect(line).toMatch(/background:\s*none/);
    expect(line).toMatch(/border:\s*0/);
    const quiet = restRule(css, '.lm-app[data-working="false"] .lm-connection[data-quiet="true"]');
    expect(quiet).toMatch(/clip-path:\s*inset\(50%\)/);
    expect(quiet).not.toMatch(/display:\s*none|visibility:\s*hidden/);
    // Its details are a visible disclosure in the menu (elsewhere the summary is hidden).
    expect(css).toMatch(/\.lm-rest-menu \.lm-connection__details > summary \{\s*position: relative;\s*display: flex;/);
  });
});
