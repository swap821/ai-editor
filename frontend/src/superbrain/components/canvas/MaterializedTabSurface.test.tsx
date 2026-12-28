import { fireEvent, render } from '@testing-library/react';
import type { ReactNode } from 'react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MaterializedTabSurface, type MaterializedTabSurfaceInputs } from './MaterializedTabSurface';

const store = vi.hoisted(() => ({
  beginRetractingMaterializedTab: vi.fn(),
  focusMaterializedTab: vi.fn(),
}));

vi.mock('@/lib/tabStore', () => store);
vi.mock('./materializedTabConstants', () => ({
  BEAD_COUNT: 4,
  CONDUCTOR_BEAD_COUNT: 4,
  CONDUCTOR_PUNCTA_PER_ROOT: 6,
  POINTS: true,
  passSurfaceRaycast: () => undefined,
  skipDelegatedSurfaceRaycast: () => false,
}));
vi.mock('./materializedTab/WorkspaceEdgeDust', () => ({ WorkspaceEdgeDust: () => null }));
vi.mock('./MaterializedTabSkins', () => ({
  LivingMembraneSkin: () => null,
  OrganPointFieldSkin: () => null,
  OutcomeImprintSkin: () => null,
  ReabsorbNode: () => null,
}));
vi.mock('@react-three/drei', () => ({
  Text: ({ children }: { children?: ReactNode }) => <span>{children}</span>,
}));
vi.mock('./materializedTab/WorkTabLiveDashboard', () => ({ WorkTabLiveDashboard: () => <div data-testid="dashboard" /> }));
vi.mock('./materializedTab/ApprovalActionButton', () => ({
  ApprovalActionButton: (props: { label: string; disabled: boolean; onActivate: () => void }) => (
    <button type="button" disabled={props.disabled} onClick={props.onActivate}>
      {props.label}
    </button>
  ),
}));

function makeProps(overrides: Record<string, unknown> = {}): MaterializedTabSurfaceInputs {
  const color = new THREE.Color();
  return {
    approvalBusy: false,
    approvalOverflowLabel: '',
    approvalPreview: { lines: [] },
    beadRefs: { current: [] },
    buttonDisabled: false,
    contentOverflowLabel: '',
    contentPreview: { lines: [] },
    dimensions: { width: 1, height: 1, thickness: 0.1, tilt: [0, 0, 0] },
    domWorkPlane: false,
    focused: false,
    hasOutputPane: false,
    headerLabel: 'header',
    isFocused: true,
    organMaterial: { tissue: { headerOpacityScale: 1 } },
    revealedCount: 0,
    skin: { headerBandOpacity: 1 },
    streaming: false,
    surfaceDial: {},
    tab: { id: 'tab-1', kind: 'content' },
    theme: { reach: color, frame: color },
    waitingIndex: 0,
    ...overrides,
  } as unknown as MaterializedTabSurfaceInputs;
}

describe('MaterializedTabSurface', () => {
  beforeEach(() => {
    // R3F elements are unknown DOM tags under jsdom; silence React's warnings about them.
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    store.focusMaterializedTab.mockClear();
  });

  it('reveals only the first lines of content, with a cursor on the last until all are shown', () => {
    const contentPreview = { lines: ['alpha', 'beta', 'gamma'] };
    const { queryByText, rerender } = render(
      <MaterializedTabSurface {...makeProps({ contentPreview, revealedCount: 2 })} />,
    );
    expect(queryByText('alpha')).not.toBeNull();
    expect(queryByText('beta|')).not.toBeNull();
    expect(queryByText(/gamma/)).toBeNull();

    rerender(<MaterializedTabSurface {...makeProps({ contentPreview, revealedCount: 3 })} />);
    expect(queryByText('gamma')).not.toBeNull();
    expect(queryByText(/\|/)).toBeNull();
  });

  it('shows the run output and verdict in place of the live dashboard on a focused tab', () => {
    const { queryByText, queryByTestId, rerender } = render(
      <MaterializedTabSurface {...makeProps({ focused: true })} />,
    );
    expect(queryByTestId('dashboard')).not.toBeNull();
    expect(queryByText('OUTPUT')).toBeNull();

    const result = {
      focused: true,
      hasOutputPane: true,
      verifyVerdict: 'fail',
      verifyOutputPreview: { lines: ['1 test failed'] },
    };
    rerender(<MaterializedTabSurface {...makeProps(result)} />);
    expect(queryByTestId('dashboard')).toBeNull();
    expect(queryByText('failed')).not.toBeNull();
    expect(queryByText('OUTPUT')).not.toBeNull();
    expect(queryByText('1 test failed')).not.toBeNull();
  });

  it('wires APPROVE and REJECT to their own handlers on an approval tab', () => {
    const handleApprove = vi.fn(async () => {});
    const handleReject = vi.fn(async () => {});
    const tab = { id: 'tab-2', kind: 'approval' };
    const { getByText, queryByText } = render(
      <MaterializedTabSurface {...makeProps({ tab, handleApprove, handleReject })} />,
    );
    expect(queryByText('Approval required')).not.toBeNull();

    fireEvent.click(getByText('APPROVE'));
    expect(handleApprove).toHaveBeenCalledTimes(1);
    expect(handleReject).not.toHaveBeenCalled();

    fireEvent.click(getByText('REJECT'));
    expect(handleReject).toHaveBeenCalledTimes(1);
    expect(handleApprove).toHaveBeenCalledTimes(1);
  });

  it('focuses the tab on click, except for input tabs and delegated DOM work planes', () => {
    const { container, rerender } = render(
      <MaterializedTabSurface {...makeProps({ domWorkPlane: true })} />,
    );
    const clickSurface = () => fireEvent.click(container.querySelector('group') as Element);
    clickSurface();
    rerender(<MaterializedTabSurface {...makeProps({ tab: { id: 'tab-3', kind: 'input' } })} />);
    clickSurface();
    expect(store.focusMaterializedTab).not.toHaveBeenCalled();

    rerender(<MaterializedTabSurface {...makeProps()} />);
    clickSurface();
    expect(store.focusMaterializedTab).toHaveBeenCalledExactlyOnceWith('tab-1');
  });
});
