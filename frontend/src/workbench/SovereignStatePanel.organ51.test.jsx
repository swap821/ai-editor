import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useMirrorStore } from '../superbrain/lib/mirrorStore';
import { __resetSovereignIdentityForTests, refreshSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import SovereignStatePanel, { SovereignHeartbeatSurfaceAuthority } from './SovereignStatePanel';

vi.mock('../superbrain/lib/aiosAdapter', () => ({
  approveFactProposal: vi.fn(),
  fetchPendingFacts: vi.fn().mockResolvedValue([]),
  rejectFactProposal: vi.fn(),
}));

function jsonOk(body) {
  return Promise.resolve({
    ok: true,
    json: async () => body,
  });
}

describe('Phase 2 organ 51 SovereignHeartbeatSurfaceAuthority reachability', () => {
  beforeEach(() => {
    __resetSovereignIdentityForTests();
    useMirrorStore.setState(useMirrorStore.getInitialState(), true);
    globalThis.fetch = vi.fn((url) => {
      const path = String(url);
      if (path.includes('/api/v1/mirror/executor')) {
        return jsonOk({ executor: {
          configured: { status: 'measured', value: true },
          reachable: { status: 'measured', value: true },
        } });
      }
      if (path.includes('/api/v1/mirror/governance')) {
        return jsonOk({
          emergencyStop: {
            engaged: {
              value: false,
              status: 'measured',
              measured_at: '2026-07-31T00:00:00Z',
              source: 'test',
              freshness: 0,
            },
          },
        });
      }
      if (path.includes('/curriculum/proposals')) {
        return jsonOk({ proposals: [] });
      }
      return jsonOk({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('panel render reaches SovereignHeartbeatSurfaceAuthority.badge', async () => {
    const badge = vi.spyOn(SovereignHeartbeatSurfaceAuthority.prototype, 'badge');

    render(<SovereignStatePanel />);

    await waitFor(() => {
      expect(badge).toHaveBeenCalled();
    });

    expect(badge.mock.results.at(-1)?.value).toEqual({
      className: 'ok',
      text: 'operational',
    });
  });

  it('holds the last-known badges until the reconnected panel completes a new read', async () => {
    useMirrorStore.setState({ projection: 'fresh' });
    render(<SovereignStatePanel />);
    expect(await screen.findByText('operational')).toBeInTheDocument();
    const executor = screen.getByRole('region', { name: /isolated executor/i });
    expect(within(executor).getByText('reachable')).toBeInTheDocument();

    act(() => useMirrorStore.setState({ projection: 'stale' }));
    expect(screen.getByTestId('emergency-stop-badge')).toHaveTextContent('Last known');
    expect(within(executor).queryByText('reachable')).not.toBeInTheDocument();
    expect(screen.getByText('Showing last-known state')).toBeInTheDocument();

    const initialFetch = globalThis.fetch.getMockImplementation();
    let finishRead;
    globalThis.fetch.mockImplementation((url, init) => {
      if (String(url).includes('/api/v1/mirror/governance')) {
        return new Promise((resolve) => { finishRead = resolve; });
      }
      return initialFetch(url, init);
    });
    act(() => useMirrorStore.setState({ projection: 'fresh' }));
    await waitFor(() => expect(finishRead).toBeTypeOf('function'));
    expect(screen.getByTestId('emergency-stop-badge')).toHaveTextContent('Last known');
    expect(screen.getByText('Checking sovereign state')).toBeInTheDocument();

    await act(async () => {
      finishRead(await initialFetch('/api/v1/mirror/governance'));
    });
    expect(await screen.findByText('operational')).toBeInTheDocument();
    expect(within(executor).getByText('reachable')).toBeInTheDocument();
  });

  it('lets a slow read finish across repeated mirror reconnects', async () => {
    const healthyFetch = globalThis.fetch.getMockImplementation();
    let finishExecutor;
    let executorSignal;
    let stopped = false;
    globalThis.fetch.mockImplementation((url, init) => {
      if (String(url).includes('/api/v1/mirror/executor') && !finishExecutor) {
        executorSignal = init.signal;
        return new Promise((resolve) => { finishExecutor = resolve; });
      }
      if (String(url).includes('/api/v1/mirror/governance') && stopped) {
        return jsonOk({ emergencyStop: { engaged: { status: 'measured', value: true } } });
      }
      return healthyFetch(url, init);
    });

    render(<SovereignStatePanel />);
    await waitFor(() => expect(finishExecutor).toBeTypeOf('function'));
    stopped = true;
    for (const projection of ['synchronizing', 'unavailable', 'stale', 'fresh', 'stale', 'fresh']) {
      act(() => useMirrorStore.setState({ projection }));
    }
    expect(executorSignal.aborted).toBe(false);
    const executorReads = () => globalThis.fetch.mock.calls.filter(([url]) => String(url).includes('/api/v1/mirror/executor'));
    expect(executorReads()).toHaveLength(1);

    await act(async () => { finishExecutor(await healthyFetch('/api/v1/mirror/executor')); });
    await waitFor(() => expect(screen.getByTestId('emergency-stop-badge')).toHaveTextContent(/stopped/i));
    expect(executorReads()).toHaveLength(1);
    expect(screen.getByRole('status')).toHaveTextContent('Last checked');
  });

  it('offers retry when every initial read fails', async () => {
    const healthyFetch = globalThis.fetch.getMockImplementation();
    globalThis.fetch.mockRejectedValue(new TypeError('Failed to fetch'));
    render(<SovereignStatePanel />);
    expect(await screen.findByText('Sovereign state link offline')).toBeInTheDocument();

    globalThis.fetch.mockImplementation(healthyFetch);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh sovereign state' }));
    expect(await screen.findByText('operational')).toBeInTheDocument();
  });

  it('reports a measured public stop read when the private mirror is unavailable', async () => {
    useMirrorStore.setState({ projection: 'unavailable' });
    const healthyFetch = globalThis.fetch.getMockImplementation();
    globalThis.fetch.mockImplementation((url, init) => (
      String(url).includes('/api/v1/auth/session')
        ? jsonOk({ authenticated: false })
        : healthyFetch(url, init)
    ));
    await refreshSovereignStatus();
    globalThis.fetch.mockClear();

    render(<SovereignStatePanel />);
    expect(await screen.findByText('operational')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Last checked');
    const executor = screen.getByRole('region', { name: /isolated executor/i });
    expect(within(executor).queryByText('reachable')).not.toBeInTheDocument();
    expect(globalThis.fetch.mock.calls).toEqual([
      [expect.stringContaining('/api/v1/mirror/governance'), expect.objectContaining({ credentials: 'omit' })],
    ]);

    globalThis.fetch.mockImplementation((url, init) => (
      String(url).includes('/api/v1/mirror/governance')
        ? jsonOk({ emergencyStop: { engaged: { status: 'measured', value: true } } })
        : healthyFetch(url, init)
    ));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh sovereign state' }));
    await waitFor(() => expect(screen.getByTestId('emergency-stop-badge')).toHaveTextContent(/stopped/i));
    expect(screen.getByTestId('emergency-stop-badge')).not.toHaveTextContent('Last known');
  });

  it('discards an in-flight private result when measured operator access ends', async () => {
    const healthyFetch = globalThis.fetch.getMockImplementation();
    let signedIn = true;
    let finishPrivateRead;
    let privateSignal;
    globalThis.fetch.mockImplementation((url, init) => {
      if (String(url).includes('/api/v1/auth/session')) {
        return jsonOk({ authenticated: signedIn, operatorId: signedIn ? 'operator-one' : null });
      }
      if (String(url).includes('/api/v1/mirror/executor')) {
        privateSignal = init.signal;
        return new Promise((resolve) => { finishPrivateRead = resolve; });
      }
      return healthyFetch(url, init);
    });

    await refreshSovereignStatus();
    render(<SovereignStatePanel />);
    await waitFor(() => expect(finishPrivateRead).toBeTypeOf('function'));
    signedIn = false;
    await act(async () => { await refreshSovereignStatus(); });
    expect(privateSignal.aborted).toBe(true);
    expect(await screen.findByText('operational')).toBeInTheDocument();

    await act(async () => { finishPrivateRead(await healthyFetch('/api/v1/mirror/executor')); });
    const executor = screen.getByRole('region', { name: /isolated executor/i });
    expect(within(executor).queryByText('reachable')).not.toBeInTheDocument();
  });

  it('does not treat a swallowed fact-read failure as an empty sovereign ledger', async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));

    render(<SovereignStatePanel />);

    await waitFor(() => {
      expect(screen.getByText('Sovereign state link offline')).toBeInTheDocument();
    });
    expect(screen.queryByText(/0 observed/)).not.toBeInTheDocument();
    expect(screen.queryByText('Nothing awaiting consumption right now.')).not.toBeInTheDocument();
    expect(screen.queryByText(/Quarantine is empty/)).not.toBeInTheDocument();
  });

  it('does not turn incomplete v10 records into confirmed zeroes', async () => {
    globalThis.fetch = vi.fn((url) => {
      if (String(url).includes('/api/v1/v10/status')) {
        return jsonOk({
          localOnly: true,
          constitution: { frozenCoreProtected: true },
          vulture: { lastScan: { findingCount: 2 } },
          ecosystem: { lastScan: { findingCount: 1 } },
          councilMemory: {},
          symbolRepoMap: { activation: 'proposal/evidence', lastScan: {} },
          metaLoop: { safetyStatus: 'ok' },
        });
      }
      if (String(url).includes('/curriculum/proposals')) return jsonOk({});
      return jsonOk({});
    });

    render(<SovereignStatePanel />);

    expect(await screen.findByText(/Sovereign Organism v10/)).toBeInTheDocument();
    expect(screen.getByText(/2 finding\(s\) · cloud calls unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/1 finding\(s\) · cloud calls unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/castes unavailable · frozen core protected/)).toBeInTheDocument();
    expect(screen.getByText(/deliberation\(s\) unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/symbols unavailable · proposal\/evidence/)).toBeInTheDocument();
    expect(screen.getByText(/ok · proposal\(s\) unavailable/)).toBeInTheDocument();
    expect(screen.getByText('scan state unavailable')).toBeInTheDocument();
    expect(screen.getByText(/unknown · cloud posture unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/run state unavailable/)).toBeInTheDocument();
    expect(screen.getByText('Pheromones').parentElement).toHaveTextContent('unavailable');
    expect(screen.getByText('Caste contracts').parentElement).toHaveTextContent('unavailable');
    expect(screen.getByText('Autonomy ledger unavailable.')).toBeInTheDocument();
    expect(screen.getByText('Skill trails are unavailable.')).toBeInTheDocument();
    expect(screen.getByText('Curriculum proposals are unavailable.')).toBeInTheDocument();
  });

  it('does not turn a missing pheromone strength into a zero-percent signal', async () => {
    globalThis.fetch = vi.fn((url) => {
      const path = String(url);
      if (path.includes('/api/v1/pheromones/surface')) {
        return jsonOk({
          pheromones: [{ id: 'trail-1', type: 'skill', resource: 'memory-search' }],
        });
      }
      if (path.includes('/curriculum/proposals')) return jsonOk({ proposals: [] });
      return jsonOk({});
    });

    render(<SovereignStatePanel />);

    expect(await screen.findByText(/skill · memory-search · strength unavailable/)).toBeInTheDocument();
    expect(screen.queryByText(/skill · memory-search · 0%/)).not.toBeInTheDocument();
  });
});
