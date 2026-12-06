import { describe, expect, it, vi } from 'vitest';
import {
  getPendingApproval,
  pendingApproval,
  pendingApprovalRevision,
  setPendingApprovalState,
  subscribePendingApproval,
} from './pendingApprovalStore';

type Approval = NonNullable<Parameters<typeof setPendingApprovalState>[0]>;

describe('pending approval state', () => {
  it('immediately gives a late subscriber the current approval', () => {
    const approval = { prompt: 'Review this change' } as Approval;
    setPendingApprovalState(approval);
    const listener = vi.fn();

    const unsubscribe = subscribePendingApproval(listener);

    expect(listener).toHaveBeenCalledTimes(1);
    expect(listener).toHaveBeenCalledWith(approval);
    expect(getPendingApproval()).toBe(approval);
    expect(pendingApproval).toBe(approval);
    unsubscribe();
  });

  it('updates state before notifying listeners and increments each revision', () => {
    setPendingApprovalState(null);
    const approval = { prompt: 'Approve this action' } as Approval;
    const observed: Array<[Approval | null, Approval | null, number]> = [];
    const unsubscribe = subscribePendingApproval((value) => {
      observed.push([value, getPendingApproval(), pendingApprovalRevision]);
    });
    const initialRevision = pendingApprovalRevision;

    const firstRevision = setPendingApprovalState(approval);
    const secondRevision = setPendingApprovalState(null);

    expect(firstRevision).toBe(initialRevision + 1);
    expect(secondRevision).toBe(initialRevision + 2);
    expect(observed).toEqual([
      [null, null, initialRevision],
      [approval, approval, firstRevision],
      [null, null, secondRevision],
    ]);
    expect(pendingApproval).toBeNull();
    unsubscribe();
  });

  it('stops notifying an unsubscribed listener while retaining other listeners', () => {
    setPendingApprovalState(null);
    const first = vi.fn();
    const second = vi.fn();
    const unsubscribeFirst = subscribePendingApproval(first);
    const unsubscribeSecond = subscribePendingApproval(second);
    const approval = { prompt: 'Review the file' } as Approval;

    unsubscribeFirst();
    setPendingApprovalState(approval);

    expect(first).toHaveBeenCalledTimes(1);
    expect(second).toHaveBeenCalledTimes(2);
    expect(second).toHaveBeenLastCalledWith(approval);
    unsubscribeSecond();
  });
});
