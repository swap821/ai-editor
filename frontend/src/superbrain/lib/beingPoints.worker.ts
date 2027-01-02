// The being's points, made beside the page (see useBeingPoints.ts).
import { loadFolds } from './cortexFolds';
import { buffersOf, computeBeingPoints, type BeingOrder } from './beingPoints';

const worker = self as unknown as {
  onmessage: (event: MessageEvent<BeingOrder>) => void;
  postMessage(message: unknown, transfer: Transferable[]): void;
};

worker.onmessage = async ({ data }) => {
  const points = computeBeingPoints({ ...data, folds: data.kind === 'brain' ? await loadFolds() : null });
  worker.postMessage(points, buffersOf(points));
};
