import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getPendingApproval } from '../superbrain/lib/aiosAdapter';
import { releaseWorkMaterialization } from '../superbrain/lib/tabStore';
import { deriveReceipt } from '../livingMirror/experience/receipts';
import { makeApprovalSettledHandler } from './approvalSettlement';

vi.mock('../superbrain/lib/aiosAdapter', () => ({
  LOCAL_MODEL_INVENTORY_UNAVAILABLE: 'inventory_unavailable',
  OPERATOR_SESSION_REQUIRED: 'session_required',
  getPendingApproval: vi.fn(),
}));

vi.mock('../superbrain/lib/tabStore', () => ({
  releaseWorkMaterialization: vi.fn(),
  setWorkResultOutcome: vi.fn(),
  updateMaterializedTab: vi.fn(),
}));

vi.mock('../livingMirror/experience/receipts', () => ({
  deriveReceipt: vi.fn(),
}));

vi.mock('./hooks/turnOutcome', () => ({
  localWorkFailureMessage: vi.fn(),
}));

vi.mock('./hooks/useWorkMaterialization', () => ({
  extractStreamingCode: vi.fn(),
}));

describe('makeApprovalSettledHandler', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  function setup(context) {
    const options = {
      approvalRecord: vi.fn(),
      approvalRunsRef: { current: new Map([['run-1', context]]) },
      finishApprovalReplay: vi.fn(() => true),
      ownsApproval: vi.fn(() => true),
      pushMessage: vi.fn(),
      receiptInputRef: { current: null },
      retainObservedCheck: vi.fn(),
      setOnline: vi.fn(),
      setPendingApproval: vi.fn(),
      setReceipt: vi.fn(),
      settleApprovalContent: vi.fn(),
      writingTabIdRef: { current: 'tab-1' },
    };

    return { options, settle: makeApprovalSettledHandler(options) };
  }

  it('removes the run and stops when its replay cannot finish', () => {
    const context = { replay: 'replay-1' };
    const { options, settle } = setup(context);
    options.finishApprovalReplay.mockReturnValue(false);

    settle({ action: 'reject' }, 'run-1');

    expect(options.approvalRunsRef.current.has('run-1')).toBe(false);
    expect(options.finishApprovalReplay).toHaveBeenCalledWith('replay-1');
    expect(options.ownsApproval).not.toHaveBeenCalled();
    expect(options.setPendingApproval).not.toHaveBeenCalled();
  });

  it('records a declined command and releases its work', () => {
    const context = { writeId: 'tab-1', localRequestToEdit: false };
    const { options, settle } = setup(context);
    const receipt = { status: 'declined' };
    getPendingApproval.mockReturnValue(null);
    deriveReceipt.mockReturnValue(receipt);

    settle({ action: 'reject', succeeded: true, kind: 'command' }, 'run-1');

    expect(options.setPendingApproval).toHaveBeenCalledWith(null);
    expect(options.settleApprovalContent).toHaveBeenCalledWith(context, 'declined');
    expect(options.writingTabIdRef.current).toBe(null);
    expect(releaseWorkMaterialization).toHaveBeenCalledOnce();
    expect(options.receiptInputRef.current).toEqual({
      action: 'reject',
      succeeded: true,
      target: 'the command',
      verification: 'unknown',
      localRequestToEdit: false,
    });
    expect(deriveReceipt).toHaveBeenCalledWith(options.receiptInputRef.current);
    expect(options.setReceipt).toHaveBeenCalledWith(receipt);
    expect(options.pushMessage).toHaveBeenCalledWith(
      'gagos',
      'Stood down — that action was declined.',
    );
  });

  it('keeps the work open when authorization pauses for another approval', () => {
    const context = { writeId: 'tab-1' };
    const { options, settle } = setup(context);
    const pending = { id: 'next-approval' };
    const emitted = { code: 'partial' };
    getPendingApproval.mockReturnValue(pending);

    settle({
      action: 'authorize',
      paused: true,
      emittedCode: emitted,
      localFailureCode: 'security_encoder_busy',
    }, 'run-1');

    expect(options.setPendingApproval).toHaveBeenCalledWith(pending);
    expect(options.settleApprovalContent).toHaveBeenCalledWith(
      context,
      'awaiting-approval',
      emitted,
    );
    expect(options.setOnline).toHaveBeenCalledWith(true);
    expect(options.writingTabIdRef.current).toBe('tab-1');
    expect(releaseWorkMaterialization).not.toHaveBeenCalled();
    expect(options.setReceipt).not.toHaveBeenCalled();
  });
});
