import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { approvePendingApproval, rejectPendingApproval } from '@/lib/aiosAdapter';
import type { MaterializedTabRecord } from '@/lib/tabStore';
import MaterializedTab from './MaterializedTab';
import type { MaterializedTabSurface } from './MaterializedTabSurface';

vi.mock('@react-three/fiber', () => ({
  useFrame: () => undefined,
  useThree: (select: (state: unknown) => unknown) =>
    select({ camera: {}, size: { width: 1280, height: 800 } }),
}));
vi.mock('@/lib/aiosAdapter', () => ({
  approvePendingApproval: vi.fn(),
  rejectPendingApproval: vi.fn(),
}));
vi.mock('@/lib/useDomWorkPlane', () => ({ useDomWorkPlane: () => false }));
vi.mock('./MaterializedTabSurface', () => ({
  MaterializedTabSurface: (props: ComponentProps<typeof MaterializedTabSurface>) => (
    <div>
      <output data-testid="revealed">{props.revealedCount}</output>
      <output data-testid="overflow">{props.contentOverflowLabel}</output>
      <output data-testid="approval-line">{props.approvalOverflowLabel}</output>
      <output data-testid="streaming">{String(props.streaming)}</output>
      <button type="button" disabled={props.buttonDisabled} onClick={() => void props.handleApprove()}>
        approve
      </button>
      <button type="button" disabled={props.buttonDisabled} onClick={() => void props.handleReject()}>
        reject
      </button>
    </div>
  ),
}));

function makeTab(overrides: Partial<MaterializedTabRecord>): MaterializedTabRecord {
  return {
    id: 'tab-1',
    kind: 'content',
    lifecycle: 'live',
    originLocal: [0, 0, 0],
    targetLocal: [1, 0.5, 0.4],
    seatIndex: 0,
    content: null,
    input: null,
    approval: null,
    bornAt: 0,
    phaseStartedAt: 0,
    ...overrides,
  };
}

const contentTab = (code: string, streaming = false) =>
  makeTab({ content: { code, language: 'python', filepath: 'demo.py', streaming } });

const approvalTab = (lifecycle: MaterializedTabRecord['lifecycle']) =>
  makeTab({
    kind: 'approval',
    lifecycle,
    approval: {
      requestRef: 'req-1',
      summary: 'Run a command',
      explanation: '',
      diff: '',
      command: 'ls',
      kindLabel: 'shell',
      filepath: '',
      content: '',
    },
  });

const textOf = (id: string) => screen.getByTestId(id).textContent;
const buttonNamed = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });

describe('MaterializedTab', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(approvePendingApproval).mockReset();
    vi.mocked(rejectPendingApproval).mockReset();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('reveals content line by line and continues when the same surface grows', () => {
    const view = render(<MaterializedTab tab={contentTab('a\nb\nc')} reducedMotion={false} />);
    expect(textOf('revealed')).toBe('1');
    act(() => vi.advanceTimersByTime(90));
    expect(textOf('revealed')).toBe('2');
    act(() => vi.advanceTimersByTime(900));
    expect(textOf('revealed')).toBe('3');

    view.rerender(<MaterializedTab tab={contentTab('a\nb\nc\nd\ne')} reducedMotion={false} />);
    expect(textOf('revealed')).toBe('3');
    act(() => vi.advanceTimersByTime(90));
    expect(textOf('revealed')).toBe('4');
  });

  it('shows all content at once under reduced motion', () => {
    render(<MaterializedTab tab={contentTab('a\nb\nc')} reducedMotion />);
    expect(textOf('revealed')).toBe('3');
    expect(textOf('overflow')).toBe('python');
  });

  it('flags streaming only while no code has arrived', () => {
    const view = render(<MaterializedTab tab={contentTab('  ', true)} reducedMotion />);
    expect(textOf('streaming')).toBe('true');
    view.rerender(<MaterializedTab tab={contentTab('x = 1', true)} reducedMotion />);
    expect(textOf('streaming')).toBe('false');
  });

  it('locks both decisions while an approval is in flight', async () => {
    let finish: () => void = () => undefined;
    vi.mocked(approvePendingApproval).mockImplementation(
      () => new Promise((resolve) => {
        finish = () => resolve({ ok: true, paused: false, answer: '' });
      }),
    );
    render(<MaterializedTab tab={approvalTab('live')} reducedMotion />);

    fireEvent.click(buttonNamed('approve'));
    expect(approvePendingApproval).toHaveBeenCalledTimes(1);
    expect(buttonNamed('approve').disabled).toBe(true);
    expect(buttonNamed('reject').disabled).toBe(true);

    await act(async () => finish());
    expect(buttonNamed('approve').disabled).toBe(false);
    expect(rejectPendingApproval).not.toHaveBeenCalled();
  });

  it('sends a rejection through the reject action only', async () => {
    vi.mocked(rejectPendingApproval).mockResolvedValue({ confirmed: true });
    render(<MaterializedTab tab={approvalTab('live')} reducedMotion />);

    await act(async () => {
      fireEvent.click(buttonNamed('reject'));
    });
    expect(rejectPendingApproval).toHaveBeenCalledTimes(1);
    expect(approvePendingApproval).not.toHaveBeenCalled();
  });

  it('disables the decisions until the surface is live', () => {
    render(<MaterializedTab tab={approvalTab('unfurling')} reducedMotion />);
    expect(buttonNamed('approve').disabled).toBe(true);
    expect(buttonNamed('reject').disabled).toBe(true);
  });

  it.each([
    ['approve', () => vi.mocked(approvePendingApproval).mockRejectedValue(new Error('offline'))],
    ['reject', () => vi.mocked(rejectPendingApproval).mockResolvedValue({ confirmed: false })],
  ] as const)('says that the answer "%s" may not have arrived', async (name, lose) => {
    lose();
    render(<MaterializedTab tab={approvalTab('live')} reducedMotion />);
    expect(textOf('approval-line')).not.toContain('may not have arrived');
    await act(async () => {
      fireEvent.click(buttonNamed(name));
    });
    expect(textOf('approval-line')).toContain('may not have arrived');
    expect(buttonNamed(name).disabled).toBe(false);
  });
});
