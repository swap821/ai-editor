import { act, Component, Suspense, type ReactNode } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { computeBeingPoints, type BeingOrder, type BeingPoints } from './beingPoints';
import { samplePointField } from './pointFieldSampler';
import { useBeingPoints } from './useBeingPoints';

vi.mock('./pointFieldSampler', { spy: true });

/** Stands in for the browser's worker. What goes in and comes out is cloned, as there. */
class StandInWorker {
  static all: StandInWorker[] = [];
  static forbidden = false;
  onmessage: ((event: { data: BeingPoints }) => void) | null = null;
  onerror: ((event: { message: string }) => void) | null = null;
  onmessageerror: (() => void) | null = null;
  terminate = vi.fn();
  order!: BeingOrder;
  constructor(readonly address: URL, readonly options?: WorkerOptions) {
    if (StandInWorker.forbidden) throw new Error('not allowed here');
    StandInWorker.all.push(this);
  }
  postMessage(order: BeingOrder) { this.order = structuredClone(order); }
  answer() { this.onmessage!({ data: structuredClone(computeBeingPoints(this.order)) }); }
}

class Caught extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() { return this.state.error ? <p>failed: {this.state.error.message}</p> : this.props.children; }
}

function Being({ source, count = 300 }: { source: THREE.Object3D; count?: number }) {
  const points = useBeingPoints({ kind: 'brain', source, count, spineCount: 100, spineScale: 0.33 });
  return <output data-testid="being">{points.count} points, first at {points.positions[0]}</output>;
}
const page = (source: THREE.Object3D, count?: number) => (
  <Caught><Suspense fallback={<p>not there yet</p>}><Being source={source} count={count} /></Suspense></Caught>
);
const model = () => new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial());
const shown = () => screen.queryByTestId('being')?.textContent ?? null;
const worker = () => StandInWorker.all[StandInWorker.all.length - 1];

beforeEach(() => {
  StandInWorker.all = [];
  StandInWorker.forbidden = false;
  vi.mocked(samplePointField).mockClear();
  vi.spyOn(console, 'warn').mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('where there are no workers', () => {
  it('makes the points at once, and once for all who show them', () => {
    const source = model();
    render(<>{page(source)}{page(source.clone(true))}</>);
    expect(screen.getAllByTestId('being')).toHaveLength(2);
    expect(samplePointField).toHaveBeenCalledTimes(1);
  });
});

describe('beside the page', () => {
  beforeEach(() => vi.stubGlobal('Worker', StandInWorker));

  it('makes them in a worker: the page computes nothing and waits as it waits for the model', async () => {
    const source = model();
    render(page(source));
    expect(screen.getByText('not there yet')).toBeInTheDocument();
    expect(StandInWorker.all).toHaveLength(1);
    expect(samplePointField).not.toHaveBeenCalled();

    await act(async () => worker().answer());
    const beside = shown();
    expect(beside).toContain('400 points');
    expect(worker().terminate).toHaveBeenCalled();

    // The page itself would have made the very same ones.
    vi.stubGlobal('Worker', undefined);
    cleanup();
    render(page(model()));
    expect(shown()).toBe(beside);
  });

  it.each([
    ['it may not start', () => { StandInWorker.forbidden = true; }, () => {}],
    ['it breaks', () => {}, () => worker().onerror!({ message: 'no such file' })],
    ['its answer cannot be read', () => {}, () => worker().onmessageerror!()],
  ])('when %s, the page makes them itself', async (_what, before, then) => {
    before();
    render(page(model()));
    await act(async () => then());
    expect(shown()).toContain('400 points');
    expect(samplePointField).toHaveBeenCalledTimes(1);
  });

  it('when it stays silent, the page makes them itself after five seconds', async () => {
    vi.useFakeTimers();
    render(page(model()));
    await act(async () => { await vi.advanceTimersByTimeAsync(4900); });
    expect(shown()).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(shown()).toContain('400 points');
    expect(worker().terminate).toHaveBeenCalled();
  });

  it('a new density: the being keeps its points until the new ones are there', async () => {
    const source = model();
    const { rerender } = render(page(source));
    await act(async () => worker().answer());
    rerender(page(source, 200));
    expect(shown()).toContain('400 points');
    expect(StandInWorker.all).toHaveLength(2);

    await act(async () => worker().answer());
    expect(shown()).toContain('300 points');

    rerender(page(source));
    expect(shown()).toContain('400 points');
    expect(StandInWorker.all).toHaveLength(2);
  });

  it('when nobody can make them, it says so instead of waiting for ever', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(samplePointField).mockImplementation(() => { throw new RangeError('no memory left'); });
    render(page(model()));
    await act(async () => worker().onerror!({ message: 'broken' }));
    expect(screen.getByText('failed: no memory left')).toBeInTheDocument();
  });
});
