'use client';

import { useEffect, useRef } from 'react';
import {
  ArrivalMode,
  LifecycleState,
  getLifecycleSnapshot,
  settleArrival,
  transitionToArriving,
} from '@/lib/lifecycleStateMachine';
import { hasBodyShape } from '@/lib/spineFusionBus';

/**
 * BodyArrival: the being arrives with no overlay (frontend plan Phase R,
 * poster phase 1, "the field assembles into the familiar body").
 *
 * It renders nothing. The app is booted at once, so the controls and the
 * local service's polling never wait on the arrival (blueprint: "assets or
 * animation never gate control access"). The body itself condenses: once
 * the point field has published its shape, or after ARRIVAL_WAIT_CAP_MS so
 * a slow or absent field never holds it, the lifecycle enters ARRIVING:
 * coalescence on this device's first visit, awakening after. Any key or
 * pointer press settles it to rest at once (skip), including a press made
 * before it began. It plays once per page: a remount (renderer recovery)
 * finds the lifecycle past BOOTING and does nothing.
 */
export const ARRIVAL_WAIT_CAP_MS = 2500;
const ARRIVED_KEY = 'gag-has-arrived-v1';

function firstVisit(): boolean {
  try {
    const first = window.localStorage.getItem(ARRIVED_KEY) === null;
    window.localStorage.setItem(ARRIVED_KEY, '1');
    return first;
  } catch {
    // Private mode: treat as the first visit (the richer opening).
    return true;
  }
}

export default function BodyArrival({ onComplete }: { onComplete: () => void }) {
  const onCompleteRef = useRef(onComplete);
  useEffect(() => {
    onCompleteRef.current = onComplete;
  }, [onComplete]);

  useEffect(() => {
    onCompleteRef.current();
    if (getLifecycleSnapshot().state !== LifecycleState.BOOTING) return;

    let begun = false;
    let skipped = false;
    let frame = 0;
    let cap = 0;
    const begin = () => {
      if (begun) return;
      begun = true;
      window.cancelAnimationFrame(frame);
      window.clearTimeout(cap);
      transitionToArriving(firstVisit() ? ArrivalMode.COALESCENCE : ArrivalMode.AWAKENING);
      if (skipped) settleArrival();
    };
    const watch = () => {
      if (hasBodyShape()) begin();
      else frame = window.requestAnimationFrame(watch);
    };
    const skip = () => {
      skipped = true;
      if (getLifecycleSnapshot().state === LifecycleState.ARRIVING) settleArrival();
    };
    cap = window.setTimeout(begin, ARRIVAL_WAIT_CAP_MS);
    frame = window.requestAnimationFrame(watch);
    window.addEventListener('pointerdown', skip, true);
    window.addEventListener('keydown', skip, true);
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(cap);
      window.removeEventListener('pointerdown', skip, true);
      window.removeEventListener('keydown', skip, true);
    };
  }, []);

  return null;
}
