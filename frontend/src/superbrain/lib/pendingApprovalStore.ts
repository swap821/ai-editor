/**
 * The pending approval: the one approval awaiting the operator, its revision, and the subscribers bound to it.
 *
 * Moved verbatim out of aiosAdapter.ts on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. aiosAdapter.ts re-exports
 * what it exported before, so every importer is unchanged.
 */
import type { PendingApproval } from './aiosAdapter';

export let pendingApproval: PendingApproval | null = null;

export let pendingApprovalRevision = 0;

/** The approval currently awaiting the operator (null when none). */
export function getPendingApproval(): PendingApproval | null {
  return pendingApproval;
}

type ApprovalListener = (pending: PendingApproval | null) => void;

const approvalListeners = new Set<ApprovalListener>();

/** Subscribe to the PERSISTED pending-approval truth — the single source of
 *  truth the approval UI binds to. The listener is invoked IMMEDIATELY with the
 *  current value (so a late subscriber, or one that missed the transient
 *  'approval-required' bus event, still gets the real state) and again on every
 *  change. Returns an unsubscribe. A supervised pause must never be left
 *  un-actionable; binding the panel here, not to a fire-and-forget event,
 *  guarantees that. */
export function subscribePendingApproval(listener: ApprovalListener): () => void {
  approvalListeners.add(listener);
  listener(pendingApproval);
  return () => {
    approvalListeners.delete(listener);
  };
}

/** The ONLY writer of `pendingApproval`: assigns then notifies subscribers, so
 *  the persisted truth and every bound surface can never drift apart. */
export function setPendingApprovalState(next: PendingApproval | null): number {
  pendingApproval = next;
  const revision = ++pendingApprovalRevision;
  for (const listener of approvalListeners) listener(next);
  return revision;
}

// Dev aid (remote): inject a realistic pending approval to exercise the FULL approval
// render path (the being's approval surface) without a live LLM turn — so the elevated
// approval gate can be SEEN and tuned. window.__injectApproval(over?) / __clearApproval().
if (typeof window !== 'undefined' && process.env.NODE_ENV !== 'production') {
  const host = window as unknown as {
    __injectApproval?: (over?: Partial<PendingApproval>) => void;
    __clearApproval?: () => void;
  };
  host.__injectApproval = (over) =>
    setPendingApprovalState({
      token: 'dev-token',
      prompt: 'create a hello file',
      summary: 'Approval required to create hello_gate.py',
      explanation: 'The agent wants to create a new file. Review the contents and approve to write it.',
      diff: '--- /dev/null\n+++ b/hello_gate.py\n@@ -0,0 +1,3 @@\n+def main():\n+    print("hello from the gate")\n+    return 0',
      command: '',
      url: '',
      kind: 'create',
      filepath: 'hello_gate.py',
      content: 'def main():\n    print("hello from the gate")\n    return 0\n',
      ...over,
    });
  host.__clearApproval = () => setPendingApprovalState(null);
}
