/**
 * metricsStore — single source of truth for every live metric on screen.
 *
 * The brain's region callouts and the HUD's intake rows MUST display the same
 * number for the same channel; two readouts disagreeing is the fastest way to
 * prove the numbers are painted on. Everything subscribes here.
 *
 * A channel is UNKNOWN (null) until the GAGOS adapter's first real poll sets
 * it; it then holds the last real sample and reacts to cognitionBus
 * 'knowledge-acquired' events with a bump that eases back. (2026-12-01,
 * frontend plan F4: it used to start from demo numbers -- 93/89/78/83 -- and
 * showed them as if measured until a poll arrived, or forever offline.)
 * Listeners hear about a change only when a value actually changes.
 * SSR-safe: the ticker starts lazily in the browser; the server snapshot is
 * all-unknown, so hydration always matches.
 */

import { useSyncExternalStore } from 'react';
import { subscribeCognition } from './cognitionBus';

export type MetricKey = 'research' | 'memory' | 'tools' | 'signals';

/** A real sample (5-99), or null before the first real poll. */
export type MetricValue = number | null;

const METRIC_KEYS: readonly MetricKey[] = ['research', 'memory', 'tools', 'signals'];

const UNKNOWN: Readonly<Record<MetricKey, MetricValue>> = Object.freeze({
  research: null,
  memory: null,
  tools: null,
  signals: null,
});

/** Semantic routing of a knowledge-acquired label to its metric channel, by what
 *  the event MEANS. (BUG-B: the old `label.includes(key)` over the metric KEYS
 *  never matched a real label like "VERIFICATION GREEN" or "trail #N reinforced",
 *  so every bump silently round-robined.) Returns null for an unrecognized label. */
const METRIC_ROUTES: ReadonlyArray<readonly [RegExp, MetricKey]> = [
  [/verif|build|\bcode\b|create|edit|exec|\brun\b|test|compile|tool/i, 'tools'],
  [/recall|memory|skill|trail|master|capab|lesson|reflect|knowledge/i, 'memory'],
  [/research|read|search|archive|web|fetch|grep|inspect|list|mythos/i, 'research'],
  [/signal|route|synth|telemetr|intent|autonom|titan|delta/i, 'signals'],
];

export function routeMetric(label: string): MetricKey | null {
  for (const [re, key] of METRIC_ROUTES) if (re.test(label)) return key;
  return null;
}

type Snapshot = Record<MetricKey, MetricValue>;

/** The last REAL sample per channel; null until the adapter's first poll. */
const bases: Snapshot = { ...UNKNOWN };

/** True while the adapter's link is up.
 *
 *  This used to gate an idle drift: online the number moved only on real polls,
 *  offline it wandered on `Math.random()`. The wander is gone — a readout that
 *  invents motion while the backend is down lies at the one moment the operator
 *  is trying to tell whether anything is alive.
 *
 *  The flag is still worth carrying, but as something a caller can READ rather
 *  than a switch between real and imagined: with the link down the numbers are
 *  the last real samples, and a consumer should be able to say "stale" rather
 *  than presenting them as current. */
let linkUp = false;

export function setMetricLink(up: boolean): void {
  linkUp = up;
}

/** Are the displayed metrics backed by a live link, or are they last-known? */
export function isMetricLinkUp(): boolean {
  return linkUp;
}

/** Real history per channel (one sample per successful adapter poll), the
 *  truth source for the HUD sparklines. Arrays are replaced, not mutated,
 *  so useSyncExternalStore sees referential change. */
const HISTORY_MAX = 8;
let history: Record<MetricKey, number[]> = {
  research: [],
  memory: [],
  tools: [],
  signals: [],
};

export function getMetricHistory(): Record<MetricKey, number[]> {
  return history;
}

/** Point the metric channels at real data (NaN/undefined entries ignored). */
export function setMetricBases(next: Partial<Record<MetricKey, number>>): void {
  let historyChanged = false;
  const nextHistory = { ...history };
  for (const key of METRIC_KEYS) {
    const value = next[key];
    if (typeof value === 'number' && Number.isFinite(value)) {
      const sample = Math.round(Math.max(5, Math.min(99, value)));
      bases[key] = sample;
      nextHistory[key] = [...nextHistory[key], sample].slice(-HISTORY_MAX);
      historyChanged = true;
    }
  }
  if (historyChanged) history = nextHistory;
  // A real sample shows at once, not on the next tick.
  if (recompute() || historyChanged) emit();
}

let current: Snapshot = { ...UNKNOWN };
/** Transient offsets from acquisition bumps; eased back toward 0 each tick. */
const bumps: Record<MetricKey, number> = { research: 0, memory: 0, tools: 0, signals: 0 };
const listeners = new Set<() => void>();

let tickerStarted = false;
let rotation = 0;
let tickerInterval: number | null = null;
let cognitionUnsubscribe: (() => void) | null = null;

function emit() {
  for (const listener of listeners) listener();
}

/** Derive the displayed snapshot; true when any value changed. A channel with
 *  no real sample stays null: there is nothing honest to bump or show. */
function recompute(): boolean {
  let changed = false;
  const next: Snapshot = { ...current };
  for (const key of METRIC_KEYS) {
    const base = bases[key];
    const value = base === null ? null : Math.round(Math.max(1, Math.min(99, base + bumps[key])));
    if (value !== current[key]) changed = true;
    next[key] = value;
  }
  if (changed) current = next;
  return changed;
}

function startTicker() {
  if (tickerStarted || typeof window === 'undefined') return;
  tickerStarted = true;

  tickerInterval = window.setInterval(() => {
    for (const key of METRIC_KEYS) bumps[key] *= 0.82; // acquisition bumps ease back
    // The number moves only on real polls and real acquisition bumps.
    //
    // Offline it used to keep a `(Math.random() - 0.5) * 1.6` wander, labelled
    // "the demo imagination". A number that invents motion while the backend
    // is down is a readout that lies exactly when it matters most -- the one
    // moment the operator is trying to tell whether anything is alive. Held
    // still instead: a frozen gauge is honestly stale, a drifting one is not.
    //
    // Listeners hear only a REAL change (2026-12-01): every subscriber used to
    // re-render every 1.8 s whether or not a number had moved.
    if (recompute()) emit();
  }, 1800);

  cognitionUnsubscribe = subscribeCognition((event) => {
    if (event.type !== 'knowledge-acquired') return;
    // Route the bump to the channel the event MEANS; rotate only as a genuine
    // fallback for an unrecognized label (BUG-B fix — see routeMetric).
    const key = routeMetric(event.label ?? '') ?? METRIC_KEYS[rotation++ % METRIC_KEYS.length];
    if (bases[key] === null) return; // no real sample yet: nothing to bump
    bumps[key] += 2.5 + (event.intensity ?? 0.5) * 1.5;
  });
}

function stopTicker() {
  if (!tickerStarted) return;
  if (tickerInterval !== null) {
    window.clearInterval(tickerInterval);
    tickerInterval = null;
  }
  if (cognitionUnsubscribe) {
    cognitionUnsubscribe();
    cognitionUnsubscribe = null;
  }
  tickerStarted = false;
}

export function subscribeMetrics(listener: () => void): () => void {
  if (listeners.size === 0) startTicker();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) stopTicker();
  };
}

export function getMetricsSnapshot(): Snapshot {
  return current;
}

function getServerSnapshot(): Snapshot {
  return UNKNOWN;
}

/** React hook — one live value, identical everywhere it is displayed; null
 *  until the first real sample, so a consumer shows nothing rather than a
 *  number nobody measured. */
export function useMetric(key: MetricKey): MetricValue {
  const snapshot = useSyncExternalStore(subscribeMetrics, getMetricsSnapshot, getServerSnapshot);
  return snapshot[key];
}

const EMPTY_HISTORY: number[] = [];
const SERVER_HISTORY: Record<MetricKey, number[]> = Object.freeze({
  research: EMPTY_HISTORY,
  memory: EMPTY_HISTORY,
  tools: EMPTY_HISTORY,
  signals: EMPTY_HISTORY,
});

function getServerHistory(): Record<MetricKey, number[]> {
  return SERVER_HISTORY;
}

/** React hook — the channel's REAL sample history (one point per poll). */
export function useMetricHistory(key: MetricKey): number[] {
  const snapshot = useSyncExternalStore(subscribeMetrics, getMetricHistory, getServerHistory);
  return snapshot[key];
}
