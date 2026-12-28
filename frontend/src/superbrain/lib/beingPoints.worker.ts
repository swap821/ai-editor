// The being's points, made beside the page (see useBeingPoints.ts).
import { buffersOf, computeBeingPoints, type BeingOrder } from './beingPoints';

const worker = self as unknown as {
  onmessage: (event: MessageEvent<BeingOrder>) => void;
  postMessage(message: unknown, transfer: Transferable[]): void;
};

worker.onmessage = ({ data }) => {
  const points = computeBeingPoints(data);
  worker.postMessage(points, buffersOf(points));
};
