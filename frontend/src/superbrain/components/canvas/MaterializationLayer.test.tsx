import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { PendingApproval } from '../../lib/aiosAdapter';
import { publishCognition } from '../../lib/cognitionBus';
import { __resetCompletionReflexForTests } from '../../lib/completionReflex';
import { setPendingApprovalState } from '../../lib/pendingApprovalStore';
import {
  __resetTabStoreForTests,
  claimWorkMaterialization,
  getTabStoreSnapshot,
  showContentSurface,
  type MaterializedTabRecord,
} from '../../lib/tabStore';
import MaterializationLayer from './MaterializationLayer';

vi.mock('../../lib/beingMode', () => ({ readBeingMode: () => 'points' }));
// The 3D renderers need a WebGL canvas; stand in with plain DOM.
vi.mock('./MaterializedTab', () => ({
  default: ({ tab }: { tab: MaterializedTabRecord }) => (
    <div data-testid="surface" data-kind={tab.kind} data-lifecycle={tab.lifecycle}>
      {tab.content?.filepath ?? tab.approval?.summary}
    </div>
  ),
}));
vi.mock('./ReabsorptionParticles', () => ({
  default: () => <div data-testid="reabsorption" />,
}));
vi.mock('./AttentionConductionPulse', () => ({
  default: () => <div data-testid="attention-pulse" />,
}));
vi.mock('./CompletionMemoryBead', () => ({
  default: () => <div data-testid="completion-bead" />,
}));
vi.mock('./AnatomicalConductorOverlay', () => ({
  default: () => <div data-testid="anatomical-conductor" />,
}));

function emitCode(data: Record<string, unknown>): void {
  act(() => {
    publishCognition({ type: 'knowledge-acquired', label: 'CODE EMITTED', data });
  });
}

describe('MaterializationLayer', () => {
  beforeEach(() => {
    __resetTabStoreForTests();
    __resetCompletionReflexForTests();
    setPendingApprovalState(null);
  });

  it('carries attention between tabs along the spine in the points being, and keeps the mesh-era overlays off (Phase O)', () => {
    showContentSurface({ filepath: 'plan.md', code: '# plan', language: 'markdown', streaming: false }, { originLocal: [0, -1, 0], targetLocal: [1, -1, 0], seatIndex: 2 });
    showContentSurface({ filepath: 'api.py', code: 'pass', language: 'python', streaming: false }, { originLocal: [0, -1.4, 0], targetLocal: [1, -1.4, 0], seatIndex: 3 });
    render(<MaterializationLayer reducedMotion={false} />);
    expect(screen.getByTestId('attention-pulse')).toBeInTheDocument();
    // Their paths are body-local (the mesh spine; the slab's body-local
    // target), where point-field slabs are not: they stay off here.
    expect(screen.queryByTestId('completion-bead')).toBeNull();
    expect(screen.queryByTestId('anatomical-conductor')).toBeNull();
  });

  afterEach(() => {
    cleanup();
  });

  it('renders nothing at rest and ignores signals that carry no code', () => {
    const { container } = render(<MaterializationLayer reducedMotion />);

    emitCode({ filepath: 'lore.js' });
    emitCode({ filepath: 'blank.js', code: '   ' });

    expect(container.innerHTML).toBe('');
    expect(getTabStoreSnapshot().tabs).toEqual([]);
  });

  it('materializes emitted code once and refreshes it on a repeat emission', () => {
    render(<MaterializationLayer reducedMotion />);

    emitCode({ filepath: 'a.js', code: 'one', language: 'javascript' });
    emitCode({ filepath: 'a.js', code: 'two', language: 'javascript' });

    expect(screen.getAllByTestId('surface')).toHaveLength(1);
    expect(screen.getByTestId('surface').textContent).toBe('a.js');
    expect(getTabStoreSnapshot().tabs[0].content?.code).toBe('two');
  });

  it('steps aside while another driver has claimed materialization', () => {
    render(<MaterializationLayer reducedMotion />);
    claimWorkMaterialization();

    emitCode({ filepath: 'a.js', code: 'one' });

    expect(screen.queryByTestId('surface')).toBeNull();
    expect(getTabStoreSnapshot().tabs).toEqual([]);
  });

  it('shows a pending approval and retracts it once it is settled', () => {
    render(<MaterializationLayer reducedMotion />);

    act(() => {
      setPendingApprovalState({ summary: 'Create demo.py' } as PendingApproval);
    });
    const surface = screen.getByTestId('surface');
    expect(surface.getAttribute('data-kind')).toBe('approval');
    expect(surface.textContent).toBe('Create demo.py');
    expect(screen.queryByTestId('reabsorption')).toBeNull();

    act(() => {
      setPendingApprovalState(null);
    });
    expect(screen.getByTestId('surface').getAttribute('data-lifecycle')).toBe('retracting');
    expect(screen.getByTestId('reabsorption')).toBeTruthy();
  });

  it('stops listening after it unmounts', () => {
    const { unmount } = render(<MaterializationLayer reducedMotion />);
    unmount();

    emitCode({ filepath: 'late.js', code: 'late' });
    act(() => {
      setPendingApprovalState({ summary: 'Too late' } as PendingApproval);
    });

    expect(getTabStoreSnapshot().tabs).toEqual([]);
  });
});
