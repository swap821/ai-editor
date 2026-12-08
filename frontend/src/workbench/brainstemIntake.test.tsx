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
const INTAKE = { width: 560, height: 60 };
const HIDDEN = { x: 0, y: 0, visible: false, world: [0, 0, 0] as [number, number, number], intake: 0, flow: 0 };

describe('intakePlacement', () => {
  it('sits centred under the conus, below its rings', () => {
    expect(intakePlacement({ x: 940, y: 745, visible: true }, VIEWPORT, INTAKE))
      .toEqual({ anchored: true, x: 940, y: Math.round(745 + INTAKE_GAP_VH * 900) });
  });

  it('is not anchored when the conus is hidden, non-finite or off-screen', () => {
    expect(intakePlacement({ x: 940, y: 745, visible: false }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: Number.NaN, y: 745, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: 940, y: Number.POSITIVE_INFINITY, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: -10, y: 745, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
    expect(intakePlacement({ x: 940, y: 901, visible: true }, VIEWPORT, INTAKE)).toEqual({ anchored: false });
  });

  it('never leaves the screen: clamped to the margins, low conus or edge conus', () => {
    const low = intakePlacement({ x: 940, y: 880, visible: true }, VIEWPORT, INTAKE);
    expect(low).toEqual({ anchored: true, x: 940, y: 900 - INTAKE_MARGIN_PX - INTAKE.height });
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
    expect(intake.style.getPropertyValue('--intake-y')).toBe(`${Math.round(745 + INTAKE_GAP_VH * 900)}px`);

    setFunnelAnchor(HIDDEN);
    tick();
    expect(intake.dataset.intakeAnchored).toBeUndefined();
    expect(intake.style.getPropertyValue('--intake-x')).toBe('');
    expect(intake.style.getPropertyValue('--intake-y')).toBe('');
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
    expect(restRule(css, '.lm-app[data-working="false"][data-intake-anchored="true"] .gagos-intake'))
      .toMatch(/top:\s*var\(--intake-y\)/);
    // Working keeps the column composer until Phase M: no working-state rule moves it.
    const intakeSelectors = css.match(/[^{}]*\.gagos-intake[^{]*\{/g) ?? [];
    for (const selector of intakeSelectors) expect(selector).toContain('[data-working="false"]');
  });
});

/** The body of `selector`'s rule inside the being-only rest block: the last
 *  part of the face's stylesheet (livingMirror.being.css, loaded last). */
function restRule(css: string, selector: string): string {
  const start = css.lastIndexOf('@media (min-width: 1200px) and (min-height: 700px) {');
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

  it('keeps Stop at the brainstem, beside the intake on its left, opening upward', () => {
    const stop = restRule(css, '.lm-app[data-working="false"] .lm-stop');
    expect(stop).toMatch(/position:\s*fixed/);
    expect(stop).toMatch(/left:\s*calc\(var\(--intake-x, 50%\) - var\(--intake-w\) \/ 2 - 12px\)/);
    expect(stop).toMatch(/translateX\(-100%\)/);
    expect(restRule(css, '.lm-app[data-working="false"][data-intake-anchored="true"] .lm-stop'))
      .toMatch(/top:\s*calc\(var\(--intake-y\) \+ 12px\)/);
    const inspection = restRule(css, '.lm-app[data-working="false"] .lm-stop__detail');
    expect(inspection).toMatch(/bottom:\s*calc\(100% \+ 10px\)/);
    expect(inspection).toMatch(/top:\s*auto/);
  });

  it('keeps the account control above Stop, beside the intake on its left', () => {
    const account = restRule(css, '.lm-app[data-working="false"] .gagos-status > .gagos-pill--bond');
    expect(account).toMatch(/position:\s*fixed/);
    expect(account).toMatch(/left:\s*calc\(var\(--intake-x, 50%\) - var\(--intake-w\) \/ 2 - 12px\)/);
    expect(account).toMatch(/translateX\(-100%\)/);
    expect(restRule(css, '.lm-app[data-working="false"][data-intake-anchored="true"] .gagos-status > .gagos-pill--bond'))
      .toMatch(/top:\s*calc\(var\(--intake-y\) - 40px\)/);
  });

  it('keeps the connection line beside the intake, on its right, without a panel', () => {
    const line = restRule(css, '.lm-app[data-working="false"][data-being-focus="true"] .lm-connection');
    expect(line).toMatch(/position:\s*fixed/);
    expect(line).toMatch(/left:\s*calc\(var\(--intake-x, 50%\) \+ var\(--intake-w\) \/ 2 \+ 14px\)/);
    expect(line).toMatch(/background:\s*none/);
    expect(line).toMatch(/border:\s*0/);
    expect(restRule(css, '.lm-app[data-working="false"][data-intake-anchored="true"] .lm-connection'))
      .toMatch(/bottom:\s*calc\(100dvh - var\(--intake-y\) - var\(--intake-h\)\)/);
    // Its details are a visible disclosure there (elsewhere the summary is hidden).
    expect(restRule(css, '.lm-app[data-working="false"] .lm-connection__details > summary'))
      .toMatch(/display:\s*flex/);
  });
});
