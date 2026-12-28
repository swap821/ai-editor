// frontend/src/superbrain/lib/useBeingPoints.ts
//
// The being's points for whoever shows them: made once, beside the page, and kept.
//
// They used to be made inside the component. React throws that work away whenever
// anything else in the scene still waits, so at every opening the same 256,000
// points were made three times, and the page stood still for 0.7 seconds
// (2026-12-28). Kept here, a scene that starts over finds them again.
import { useEffect, useMemo, useState } from 'react';
import * as THREE from 'three';
import { computeBeingPoints, orderFor, type BeingOrder, type BeingPoints, type BeingWanted } from './beingPoints';

interface Making {
  points: BeingPoints | null;
  failed: { why: unknown; at: number } | null;
  done: Promise<void>;
}

/** By the model's surface, then by how many points: at most one per density. */
const kept = new WeakMap<THREE.BufferGeometry, Map<string, Making>>();

/** A worker needs about 0.3 seconds. After this long the page does it itself. */
const PATIENCE_MS = 5000;
/** A failure is told first; who tries again later than this begins anew. */
const TOLD_AFTER_MS = 1000;

function onThePage(order: BeingOrder): Making {
  return { points: computeBeingPoints(order), failed: null, done: Promise.resolve() };
}

function inWorker(order: BeingOrder): Promise<BeingPoints> {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL('./beingPoints.worker.ts', import.meta.url), { type: 'module' });
    const end = (settle: () => void) => {
      clearTimeout(limit);
      worker.terminate();
      settle();
    };
    const fail = (why: string) => end(() => reject(new Error(why)));
    const limit = setTimeout(() => fail('it did not answer'), PATIENCE_MS);
    worker.onmessage = ({ data }: MessageEvent<BeingPoints>) => end(() => resolve(data));
    worker.onerror = ({ message }) => fail(message || 'it could not start');
    worker.onmessageerror = () => fail('its answer could not be read');
    worker.postMessage(order);
  });
}

function besideThePage(order: BeingOrder): Making {
  const making: Making = { points: null, failed: null, done: Promise.resolve() };
  making.done = inWorker(order)
    .catch((why: Error) => {
      // The being must never be missing for want of a worker.
      console.warn('[being] no worker made its points, so the page does:', why.message);
      return computeBeingPoints(order);
    })
    .then((points) => { making.points = points; }, (why) => { making.failed = { why, at: Date.now() }; });
  return making;
}

function makingOf(wanted: BeingWanted): Making {
  const { kind, source, count, spineCount, spineScale } = wanted;
  const surfaces: THREE.Mesh[] = [];
  source?.updateMatrixWorld(true);
  source?.traverse((object) => { if (object instanceof THREE.Mesh) surfaces.push(object); });
  // Without a surface to remember them by, whoever waits would begin anew each time.
  if (!surfaces.length) return onThePage(orderFor(wanted));
  const [{ geometry, matrixWorld }] = surfaces;
  const key = [kind, count, spineCount, spineScale, ...matrixWorld.elements].join();
  let densities = kept.get(geometry);
  if (!densities) kept.set(geometry, densities = new Map());
  let making = densities.get(key);
  if (!making || (making.failed && Date.now() - making.failed.at > TOLD_AFTER_MS)) {
    making = (typeof Worker === 'undefined' ? onThePage : besideThePage)(orderFor(wanted));
    densities.set(key, making);
  }
  return making;
}

/**
 * The points wanted. The first time the caller waits for them, as it waits for the
 * model (Suspense). When other ones are wanted later, it keeps those it has until
 * the new ones are there: the being never disappears for a change of density.
 */
export function useBeingPoints({ kind, source, count, spineCount, spineScale }: BeingWanted): BeingPoints {
  const making = useMemo(() => makingOf({ kind, source, count, spineCount, spineScale }),
    [kind, source, count, spineCount, spineScale]);
  const [shown, setShown] = useState(making.points);
  useEffect(() => {
    let here = true;
    void making.done.then(() => { if (here && making.points) setShown(making.points); });
    return () => { here = false; };
  }, [making]);
  const points = making.points ?? shown;
  if (points) return points;
  throw making.failed ? making.failed.why : making.done;
}
