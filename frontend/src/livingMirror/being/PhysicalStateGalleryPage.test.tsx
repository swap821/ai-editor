import { Children, isValidElement, type ReactNode } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PhysicalStateGalleryPage from './PhysicalStateGalleryPage';

interface TabOverride {
  focusId: string | null;
  tabs: { kind: string; seatIndex: number }[];
}

const mocks = vi.hoisted(() => ({
  getReducedMotionSnapshot: vi.fn(),
  setAmbientMotionPaused: vi.fn(),
  effects: vi.fn(),
}));

// The Canvas stand-in drops the three.js host elements, which jsdom cannot draw.
vi.mock('@react-three/fiber', () => ({
  Canvas: ({ children }: { children: ReactNode }) => (
    <div>{Children.toArray(children).filter((child) => isValidElement(child) && typeof child.type !== 'string')}</div>
  ),
}));
vi.mock('../../superbrain/core/CortexEngine', () => ({ default: () => null }));
vi.mock('../../superbrain/components/QualityTierProvider', () => ({
  QualityTierProvider: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('../../superbrain/lib/reducedMotion', () => ({
  getReducedMotionSnapshot: mocks.getReducedMotionSnapshot,
  setAmbientMotionPaused: mocks.setAmbientMotionPaused,
}));
vi.mock('../../workbench/SuperbrainReactiveEffects', () => ({
  default: (props: { tabSnapshotOverride?: TabOverride }) => {
    mocks.effects(props);
    return null;
  },
}));

const PAUSE_KEY = 'gagos-pause-motion-v1';

function lastTabOverride(): TabOverride | undefined {
  return mocks.effects.mock.lastCall?.[0].tabSnapshotOverride;
}

function choose(label: string) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }));
}

describe('PhysicalStateGalleryPage', () => {
  beforeEach(() => {
    window.localStorage.clear();
    mocks.getReducedMotionSnapshot.mockReturnValue(false);
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('starts on the resting fixture and follows a chosen fixture and quality', () => {
    render(<PhysicalStateGalleryPage />);
    const page = screen.getByTestId('physical-gallery');
    const status = screen.getByRole('status');
    const quality = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Quality' });

    expect(page.getAttribute('data-state')).toBe('resting');
    expect(quality.value).toBe('medium');
    expect(status.textContent).toBe('Selected Resting / ready. Quality Medium. Full motion enabled.');
    expect(lastTabOverride()).toBeUndefined();

    choose('Degraded / unavailable mirror');
    expect(page.getAttribute('data-state')).toBe('degraded');
    expect(quality.value).toBe('high');
    expect(screen.getByRole('button', { name: /Degraded \/ unavailable/ }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: /Resting \/ ready/ }).getAttribute('aria-pressed')).toBe('false');

    fireEvent.change(quality, { target: { value: 'low' } });
    expect(status.textContent).toBe('Selected Degraded / unavailable mirror. Quality Low. Full motion enabled.');
  });

  it('retargets the focused workspace between seats 3 and 4 only while acting', () => {
    render(<PhysicalStateGalleryPage />);
    const page = screen.getByTestId('physical-gallery');
    expect(screen.queryByRole('button', { name: /Move focused workspace/ })).toBeNull();

    choose('Conducting admitted work');
    expect(page.getAttribute('data-attention-seat')).toBe('3');
    expect(lastTabOverride()?.tabs[0]).toMatchObject({ kind: 'content', seatIndex: 3 });

    fireEvent.click(screen.getByRole('button', { name: 'Move focused workspace to seat 4' }));
    expect(page.getAttribute('data-attention-seat')).toBe('4');
    expect(lastTabOverride()?.tabs[0].seatIndex).toBe(4);
    expect(screen.getByRole('status').textContent).toContain('Focused workspace on anatomical seat 4.');
    expect(screen.getByRole('button', { name: 'Move focused workspace to seat 3' })).toBeTruthy();

    choose('Awaiting a human boundary');
    expect(page.hasAttribute('data-attention-seat')).toBe(false);
    expect(lastTabOverride()?.tabs[0]).toMatchObject({ kind: 'approval', seatIndex: 6 });
  });

  it('applies the reduced motion choice to ambient motion and the announcement', () => {
    mocks.getReducedMotionSnapshot.mockReturnValue(true);
    render(<PhysicalStateGalleryPage />);
    const toggle = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Reduced motion' });

    expect(toggle.checked).toBe(true);
    expect(mocks.setAmbientMotionPaused).toHaveBeenLastCalledWith(true);
    expect(screen.getByRole('status').textContent).toContain('Reduced motion enabled.');

    fireEvent.click(toggle);
    expect(mocks.setAmbientMotionPaused).toHaveBeenLastCalledWith(false);
    expect(screen.getByRole('status').textContent).toContain('Full motion enabled.');
  });

  it.each([null, '0'])('restores a stored pause preference of %s on unmount', (stored) => {
    if (stored !== null) window.localStorage.setItem(PAUSE_KEY, stored);
    const listener = vi.fn();
    window.addEventListener('gagos:motion-preference', listener);
    const { unmount } = render(<PhysicalStateGalleryPage />);
    window.localStorage.setItem(PAUSE_KEY, '1');

    unmount();
    window.removeEventListener('gagos:motion-preference', listener);

    expect(window.localStorage.getItem(PAUSE_KEY)).toBe(stored);
    expect(listener).toHaveBeenCalledTimes(1);
  });
});
