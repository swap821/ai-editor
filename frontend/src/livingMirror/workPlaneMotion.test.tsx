import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { __resetTabStoreForTests, getTabStoreSnapshot, openWorkspacePanel } from '../superbrain/lib/tabStore';
import { clearWorkPlaneContact, publishWorkPlaneContact, readWorkPlaneContact } from './being/workPlaneContact';
import { LivingWorkspaceShell } from './LivingWorkspaceShell';
import { readLivingMirrorStylesheet } from '../test/livingMirrorStylesheet';
import { WORK_BESIDE_LEAVE_MS, WORK_PLANE_FOLD_MS, WORK_PLANE_FORM_MS, foldKeyframes, foldWorkPlane, useKnownRoom, useWorkPlaneFormation } from './workPlaneMotion';

// Frontend plan Phase M, "born in 3D, read in a plane": the readable plane
// forms out of the point where the work nerve touches it and folds back into
// that point on Close. Blueprint: first surface formation 250-450ms,
// reabsorption 200-400ms; nothing when motion is reduced or paused.

afterEach(() => {
  clearWorkPlaneContact();
  __resetTabStoreForTests();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function fakeAnimation() {
  let finish: () => void = () => {};
  const finished = new Promise<void>((resolve) => { finish = resolve; });
  return { animation: { finished, cancel: vi.fn() } as unknown as Animation, finish: () => finish() };
}

function sized(element: HTMLElement, width = 900, height = 480) {
  vi.spyOn(element, 'getBoundingClientRect').mockReturnValue({
    x: 0, y: 0, left: 0, top: 0, width, height, right: width, bottom: height, toJSON: () => ({}),
  } as DOMRect);
}

describe('work beside the conversation', () => {
  it('goes back towards its nerve: there is no plane that could fold', () => {
    const page = document.createElement('div');
    page.dataset.work = 'beside';
    const room = page.appendChild(document.createElement('section'));
    const animate = vi.fn((_frames: Keyframe[], _timing: KeyframeAnimationOptions) => fakeAnimation().animation);
    room.animate = animate as unknown as typeof room.animate;
    sized(room);
    expect(foldWorkPlane(room, { x: 0, y: 100 }, false)).not.toBeNull();
    const [frames, timing] = animate.mock.calls[0]!;
    expect(timing.duration).toBe(WORK_BESIDE_LEAVE_MS);
    expect(JSON.stringify(frames)).not.toContain('clipPath');
    expect(frames[1]).toMatchObject({ opacity: 0 });
  });

  it('unfolds the first time; a room you opened before is simply there', () => {
    const shell = { current: document.createElement('div') };
    const known = () => shell.current.hasAttribute('data-room-known');
    const { rerender } = renderHook(({ id }: { id: string | null }) => useKnownRoom(shell, id), { initialProps: { id: 'first' as string | null } });
    expect(known()).toBe(false);
    rerender({ id: 'second' });
    expect(known()).toBe(false);
    rerender({ id: 'first' });
    expect(known()).toBe(true);
    rerender({ id: null });
    expect(known()).toBe(false);
  });
});

describe('the contact the tether publishes', () => {
  it('is read back only for the plane that published it, rounded, and ignores non-finite points', () => {
    expect(readWorkPlaneContact('tasks')).toBeNull();
    publishWorkPlaneContact('tasks', -2.4, 298.6);
    expect(readWorkPlaneContact('tasks')).toEqual({ x: -2, y: 299 });
    expect(readWorkPlaneContact('files')).toBeNull();
    publishWorkPlaneContact('tasks', Number.NaN, 10);
    expect(readWorkPlaneContact('tasks')).toEqual({ x: -2, y: 299 });
    clearWorkPlaneContact();
    expect(readWorkPlaneContact('tasks')).toBeNull();
  });
});

describe('the fold', () => {
  it('runs within the reabsorption range, and the formation within first surface formation', () => {
    expect(WORK_PLANE_FOLD_MS).toBeGreaterThanOrEqual(200);
    expect(WORK_PLANE_FOLD_MS).toBeLessThanOrEqual(400);
    expect(WORK_PLANE_FORM_MS).toBeGreaterThanOrEqual(250);
    expect(WORK_PLANE_FORM_MS).toBeLessThanOrEqual(450);
  });

  it('closes to a line through the contact, then to the contact itself, in the nerve’s light', () => {
    const frames = foldKeyframes({ x: -2, y: 300 }, { width: 900, height: 480 }, '#7bf5fb');
    expect(frames[0]).toMatchObject({ clipPath: 'inset(0px 0px 0px 0px round 14px)', opacity: 1 });
    expect(frames[1]).toMatchObject({ clipPath: 'inset(298px 0px 178px 0px round 2px)', backgroundColor: '#7bf5fb' });
    expect(frames[2]).toMatchObject({ clipPath: 'inset(298px 898px 178px 0px round 2px)', opacity: 0 });
  });

  it('without a known contact folds to the left edge a third of the way down, keeping its colour', () => {
    const frames = foldKeyframes(null, { width: 900, height: 480 });
    expect(frames[2].clipPath).toBe('inset(158px 898px 318px 0px round 2px)');
    expect(frames[1]).not.toHaveProperty('backgroundColor');
  });

  it('does not run when motion is reduced, without a plane, without Web Animations or without a size', () => {
    const plane = document.createElement('section');
    expect(foldWorkPlane(null, null, false)).toBeNull();
    expect(foldWorkPlane(plane, null, false)).toBeNull();
    const animate = vi.fn(() => fakeAnimation().animation);
    plane.animate = animate;
    expect(foldWorkPlane(plane, null, false)).toBeNull();
    sized(plane);
    expect(foldWorkPlane(plane, null, true)).toBeNull();
    expect(animate).not.toHaveBeenCalled();
    expect(foldWorkPlane(plane, { x: 0, y: 100 }, false)).not.toBeNull();
    expect(animate).toHaveBeenCalledWith(expect.any(Array), expect.objectContaining({ duration: WORK_PLANE_FOLD_MS, fill: 'forwards' }));
  });
});

function Formation({ id }: { id: string | null }) {
  const shell = useRef<HTMLDivElement>(null);
  useWorkPlaneFormation(shell, id);
  return <div ref={shell} data-testid="shell" />;
}

describe('the formation', () => {
  beforeEach(() => {
    let now = 1000;
    vi.spyOn(performance, 'now').mockImplementation(() => now);
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => { frames.push(callback); return frames.length; });
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    (globalThis as unknown as { stepFrame: (ms: number) => void }).stepFrame = (ms: number) => {
      now += ms;
      const due = frames.splice(0);
      due.forEach((callback) => callback(now));
    };
  });
  const stepFrame = (ms: number) => (globalThis as unknown as { stepFrame: (ms: number) => void }).stepFrame(ms);

  it('follows the tether’s contact on the shell while the plane forms, then stops, and clears when the plane goes', () => {
    publishWorkPlaneContact('tasks', 419, 4);
    const view = render(<Formation id="tasks" />);
    const shell = screen.getByTestId('shell');
    expect(shell.style.getPropertyValue('--lm-contact-x')).toBe('419px');
    publishWorkPlaneContact('tasks', -2, 298);
    act(() => stepFrame(16));
    expect(shell.style.getPropertyValue('--lm-contact-x')).toBe('-2px');
    expect(shell.style.getPropertyValue('--lm-contact-y')).toBe('298px');
    act(() => stepFrame(WORK_PLANE_FORM_MS));
    publishWorkPlaneContact('tasks', -2, 310);
    act(() => stepFrame(16));
    expect(shell.style.getPropertyValue('--lm-contact-y')).toBe('298px');
    view.rerender(<Formation id={null} />);
    expect(shell.style.getPropertyValue('--lm-contact-x')).toBe('');
    expect(shell.style.getPropertyValue('--lm-contact-y')).toBe('');
  });

  it('writes nothing for another plane’s contact', () => {
    publishWorkPlaneContact('files', 10, 20);
    render(<Formation id="tasks" />);
    expect(screen.getByTestId('shell').style.getPropertyValue('--lm-contact-x')).toBe('');
  });
});

describe('Close on the plane', () => {
  function openTasks() {
    vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
      media: query, matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    })));
  }

  it('folds the plane first, ignores a second Close meanwhile, and closes when the fold ends', async () => {
    openTasks();
    await act(async () => { render(<LivingWorkspaceShell experienceMode="expert" />); });
    act(() => openWorkspacePanel('tasks', 'Tasks', 'fixture'));
    const plane = screen.getByRole('region', { name: 'Selected workspace' });
    sized(plane);
    const fold = fakeAnimation();
    const animate = vi.fn(() => fold.animation);
    plane.animate = animate;
    const close = screen.getByRole('button', { name: 'Close workspace' });
    fireEvent.click(close);
    fireEvent.click(close);
    expect(animate).toHaveBeenCalledTimes(1);
    expect(getTabStoreSnapshot().focusId).toBe('tasks');
    await act(async () => { fold.finish(); await fold.animation.finished; });
    expect(getTabStoreSnapshot().focusId).toBeNull();
  });

  it('closes at once while ambient motion is paused', async () => {
    openTasks();
    await act(async () => { render(<LivingWorkspaceShell experienceMode="expert" />); });
    act(() => openWorkspacePanel('tasks', 'Tasks', 'fixture'));
    fireEvent.click(screen.getByRole('button', { name: 'Pause ambient motion' }));
    const plane = screen.getByRole('region', { name: 'Selected workspace' });
    sized(plane);
    const animate = vi.fn(() => fakeAnimation().animation);
    plane.animate = animate;
    fireEvent.click(screen.getByRole('button', { name: 'Close workspace' }));
    expect(animate).not.toHaveBeenCalled();
    expect(getTabStoreSnapshot().focusId).toBeNull();
  });
});

describe('the plane in the stylesheet', () => {
  const css = readLivingMirrorStylesheet();

  it('forms on its formation timeline each time it is shown, out of the contact', () => {
    expect(css).toMatch(new RegExp(`\\.lm-app\\[data-working="true"\\] \\.lm-surface \\{[^}]*animation: lm-plane-form ${WORK_PLANE_FORM_MS}ms [^;]*backwards;`));
    const keyframes = css.slice(css.indexOf('@keyframes lm-plane-form'));
    expect(keyframes).toContain('var(--lm-contact-y, 30%)');
    expect(keyframes).toContain('var(--lm-contact-x, 0px)');
    expect(keyframes).toMatch(/100% \{ clip-path: inset\(0px round 14px\); background-color: var\(--lm-surface\); \}/);
  });

  it('carries a living rim from the palette tokens, with no colour typed in', () => {
    const rule = css.match(/\.lm-app\[data-working="true"\] \.lm-surface \{([^}]*)\}/)![1];
    expect(rule).toContain('var(--lm-cyan)');
    expect(rule).toContain('var(--lm-purple)');
    expect(rule).not.toMatch(/#[0-9a-f]{3,8}\b|rgba?\(/i);
  });

  it('does not form when motion is reduced by the system or paused', () => {
    expect(css).toContain('.lm-shell[data-motion-reduced="true"] .lm-surface { animation: none; }');
    expect(css).toContain('@media (prefers-reduced-motion: reduce) { .lm-app .lm-surface { animation: none; } }');
  });
});
