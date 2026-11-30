import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  getMetricsSnapshot,
  isMetricLinkUp,
  routeMetric,
  setMetricBases,
  setMetricLink,
  subscribeMetrics,
} from './metricsStore';

type Snapshot = ReturnType<typeof getMetricsSnapshot>;

/** Real samples, as an adapter poll would deliver them. */
const REAL_SAMPLE = { research: 60, memory: 55, tools: 70, signals: 65 };

/**
 * The store used to keep an idle `(Math.random() - 0.5) * 1.6` wander that ran
 * only while the adapter's link was DOWN. A gauge that invents motion while the
 * backend is unreachable lies at exactly the moment the operator is trying to
 * tell whether anything is alive, so the wander was removed.
 *
 * These tests pin that by behaviour rather than by grepping for `Math.random`:
 * they drive the real 1800ms ticker with fake timers and assert the readout
 * holds still, then that it still moves for the two things that are real.
 */
describe('metricsStore holds still when nothing real happened', () => {
  let unsubscribe: () => void;

  beforeEach(() => {
    vi.useFakeTimers();
    setMetricLink(false);
    setMetricBases({ ...REAL_SAMPLE });
    // Subscribing is what starts the ticker; the store is lazy by design.
    unsubscribe = subscribeMetrics(() => {});
  });

  afterEach(() => {
    unsubscribe();
    vi.useRealTimers();
  });

  /**
   * Sample EVERY tick, not just the last one.
   *
   * The old wander was +-0.8 around an integer base, so any single tick had a
   * ~62% chance of rounding back to the starting value -- checking only the
   * final snapshot passes by luck about one run in seven. Measured: with the
   * drift restored, a final-snapshot-only assertion passed. Comparing all 20
   * samples makes a false pass ~0.625^80.
   */
  function samplesOver(ticks: number): Snapshot[] {
    const seen: Snapshot[] = [];
    for (let i = 0; i < ticks; i += 1) {
      vi.advanceTimersByTime(1800);
      seen.push({ ...getMetricsSnapshot() });
    }
    return seen;
  }

  /** One settling tick first: `current` is module state and carries over
   *  between tests, so the baseline must be what the ticker itself computes
   *  from `bases`, not whatever the previous test left behind. */
  function settledBaseline(): Snapshot {
    return samplesOver(1)[0];
  }

  it('does not drift across many ticks while the link is down', () => {
    const before = settledBaseline();
    for (const sample of samplesOver(20)) expect(sample).toEqual(before);
  });

  it('does not drift while the link is up either', () => {
    setMetricLink(true);
    const before = settledBaseline();
    for (const sample of samplesOver(20)) expect(sample).toEqual(before);
  });

  it('still moves when a real sample arrives, and only on that channel', () => {
    setMetricBases({ research: 41 });
    for (const sample of samplesOver(5)) {
      expect(sample.research).toBe(41);
      // Untouched channels stay exactly where they were, every tick.
      expect(sample.memory).toBe(REAL_SAMPLE.memory);
    }
  });

  it('reports link state so a consumer can mark the readout stale', () => {
    // `linkUp` was write-only once the drift it gated was removed; a frozen
    // number is only honest if a caller can say WHY it is frozen.
    setMetricLink(false);
    expect(isMetricLinkUp()).toBe(false);
    setMetricLink(true);
    expect(isMetricLinkUp()).toBe(true);
  });
});

describe('routeMetric sends an event to the channel it means', () => {
  it('routes by meaning, not by the literal channel name', () => {
    expect(routeMetric('VERIFICATION GREEN')).toBe('tools');
    expect(routeMetric('trail #7 reinforced')).toBe('memory');
    expect(routeMetric('archive search complete')).toBe('research');
    expect(routeMetric('router synthesised a plan')).toBe('signals');
  });

  it('returns null for a label it does not recognise', () => {
    // The caller rotates as a fallback; conflating "no match" with a match is
    // how every bump silently round-robined before.
    expect(routeMetric('zzzz')).toBeNull();
  });
});

/**
 * 2026-12-01 (frontend plan F4): the store started from demo numbers
 * (93/89/78/83) and showed them as if measured until a poll arrived, or for
 * ever offline. Each test imports a FRESH store: its state is module-level.
 */
describe('a channel is unknown until its first real sample', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  const UNKNOWN = { research: null, memory: null, tools: null, signals: null };

  it('starts with every channel unknown, never a demo number', async () => {
    const store = await import('./metricsStore');
    const stop = store.subscribeMetrics(() => {});
    vi.advanceTimersByTime(1800 * 3);
    expect(store.getMetricsSnapshot()).toEqual(UNKNOWN);
    stop();
  });

  it('shows a real sample at once, and only on its channel', async () => {
    const store = await import('./metricsStore');
    const stop = store.subscribeMetrics(() => {});
    store.setMetricBases({ tools: 47 });
    expect(store.getMetricsSnapshot()).toEqual({ ...UNKNOWN, tools: 47 });
    stop();
  });

  it('tells listeners only when a value really changes', async () => {
    const store = await import('./metricsStore');
    let heard = 0;
    const stop = store.subscribeMetrics(() => {
      heard += 1;
    });
    vi.advanceTimersByTime(1800 * 5);
    expect(heard).toBe(0); // nothing real happened: no re-render
    store.setMetricBases({ memory: 52 });
    expect(heard).toBe(1);
    vi.advanceTimersByTime(1800 * 5);
    expect(heard).toBe(1); // the same value again is not news
    stop();
  });

  it('does not bump a channel that has no real sample', async () => {
    const store = await import('./metricsStore');
    const bus = await import('./cognitionBus');
    const stop = store.subscribeMetrics(() => {});
    bus.publishCognition({ type: 'knowledge-acquired', label: 'VERIFICATION GREEN', intensity: 1 });
    vi.advanceTimersByTime(1800);
    expect(store.getMetricsSnapshot().tools).toBeNull();

    store.setMetricBases({ tools: 40 });
    bus.publishCognition({ type: 'knowledge-acquired', label: 'VERIFICATION GREEN', intensity: 1 });
    vi.advanceTimersByTime(1800);
    expect(store.getMetricsSnapshot().tools).toBeGreaterThan(40); // a real channel still reacts
    stop();
  });
});
