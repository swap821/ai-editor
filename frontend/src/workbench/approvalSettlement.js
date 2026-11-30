import { LOCAL_MODEL_INVENTORY_UNAVAILABLE, OPERATOR_SESSION_REQUIRED, getPendingApproval } from '../superbrain/lib/aiosAdapter';
import { releaseWorkMaterialization, setWorkResultOutcome, updateMaterializedTab } from '../superbrain/lib/tabStore';
import { deriveReceipt } from '../livingMirror/experience/receipts';
import { localWorkFailureMessage } from './hooks/turnOutcome';
import { extractStreamingCode } from './hooks/useWorkMaterialization';

export function makeApprovalSettledHandler({
  approvalRecord,
  approvalRunsRef,
  finishApprovalReplay,
  ownsApproval,
  pushMessage,
  receiptInputRef,
  retainObservedCheck,
  setOnline,
  setPendingApproval,
  setReceipt,
  settleApprovalContent,
  writingTabIdRef,
}) {
  return (outcome, token) => {
    const context = approvalRunsRef.current.get(token);
    approvalRunsRef.current.delete(token);
    if (context?.replay && !finishApprovalReplay(context.replay)) return;
    if (!context || !ownsApproval(context)) return;
    setPendingApproval(getPendingApproval());
    const writeId = context.writeId;
    if (!outcome) {
      writingTabIdRef.current = null;
      return;
    }
    // A capability replay may encounter another real human_required frame.
    // Keep the newly captured approval as the only decision surface; do not
    // clear its work-tab identity, retract work, or emit a receipt for a turn
    // that has not completed.
    if (outcome.action === 'authorize' && outcome.paused && getPendingApproval()) {
      settleApprovalContent(context, 'awaiting-approval', outcome.emittedCode);
      if (outcome.localFailureCode === 'security_encoder_busy' || outcome.localFailureCode === 'conversation_rate_limited') setOnline(true);
      return;
    }
    const target = outcome.filepath
      || (outcome.kind === 'command' ? 'the command' : outcome.kind === 'browse' ? 'the page' : 'the change');
    if (outcome.action === 'reject') {
      settleApprovalContent(context, 'declined');
      writingTabIdRef.current = null;
      releaseWorkMaterialization();
      receiptInputRef.current = {
        action: 'reject',
        succeeded: outcome.succeeded,
        target,
        verification: 'unknown',
        localRequestToEdit: context.localRequestToEdit,
      };
      setReceipt(deriveReceipt(receiptInputRef.current));
      pushMessage('gagos', outcome.succeeded
        ? 'Stood down — that action was declined.'
        : 'No approval was sent. The decline is unconfirmed by the server.');
      return;
    }
    if (!outcome.succeeded) {
      const approvedWriteConfirmed = outcome.approvedWriteConfirmed === true;
      const failureReason = context.localRequestToEdit
        ? localWorkFailureMessage(outcome.localFailureCode)
          || (approvedWriteConfirmed ? 'The local reply ended before completion.' : undefined)
        : undefined;
      const retained = settleApprovalContent(context, 'incomplete', outcome.emittedCode);
      const hasPartialWork = Boolean(retained?.code.trim() || retained?.verifyOutput);
      writingTabIdRef.current = null;
      releaseWorkMaterialization();
      receiptInputRef.current = {
        action: 'authorize',
        succeeded: false,
        target,
        verification: 'unknown',
        approvedWriteConfirmed,
        targetTabId: failureReason && !hasPartialWork ? undefined : writeId || undefined,
        ...(failureReason ? { failureReason, localRequestToEdit: context.localRequestToEdit } : {}),
      };
      setReceipt(deriveReceipt(receiptInputRef.current));
      if (failureReason) setOnline(true);
      const clarification = outcome.localFailureCode === 'approval_deferred' && outcome.answer?.trim();
      const recovery = {};
      if (outcome.localFailureCode === 'reauthentication_required') recovery.reauthenticationRequired = true;
      if (outcome.localFailureCode === OPERATOR_SESSION_REQUIRED) recovery.operatorSessionRequired = true;
      if (outcome.localFailureCode === LOCAL_MODEL_INVENTORY_UNAVAILABLE) recovery.checkLocalWorkSetup = true;
      pushMessage('gagos', approvedWriteConfirmed
        ? `File write confirmed for ${target}. ${failureReason || 'The reply ended before completion.'}`
        : failureReason
          ? clarification || 'Local-only Work did not complete after the permission request.'
          : `↳ Failed to authorize ${target} — the request did not complete.`,
        recovery);
      return;
    }
    if (writeId) {
      const isFileKind = outcome.kind === 'create' || outcome.kind === 'edit';
      const textArtifact = extractStreamingCode(outcome.answer);
      const emittedNow = outcome.emittedCode?.code?.trim() ? outcome.emittedCode
        : textArtifact.code.trim() ? { ...textArtifact, code: textArtifact.code.trim() } : null;
      // A proposal describes requested work, not a returned artifact. Only
      // this replay's code/text snapshot may settle its reader as finished.
      const code = emittedNow?.code || '';
      if (isFileKind && code.trim()) {
        const filepath = emittedNow?.filepath || outcome.filepath || approvalRecord(writeId)?.content?.filepath || 'file';
        const ext = (filepath.split('.').pop() || '').toLowerCase();
        const language = (emittedNow && emittedNow.language)
          || (ext === 'py' ? 'python' : ext === 'ts' ? 'typescript' : ext === 'js' ? 'javascript' : ext || 'text');
        updateMaterializedTab(writeId, { content: retainObservedCheck(
          { code, language, filepath, streaming: false }, approvalRecord(writeId)?.content,
        ) });
      } else {
        settleApprovalContent(context, 'incomplete');
        if (isFileKind) {
          releaseWorkMaterialization();
          writingTabIdRef.current = null;
          receiptInputRef.current = null;
          setReceipt(null);
          const message = outcome.approvedWriteConfirmed
            ? `File write confirmed for ${target}. File preview unavailable.`
            : 'Replay ended without a generated artifact. Partial work stays available; the file outcome is unconfirmed.';
          const attribution = outcome.approvedWriteConfirmed && outcome.localModel
            ? { localModel: outcome.localModel } : undefined;
          pushMessage('gagos', message, attribution);
          return;
        }
      }
      releaseWorkMaterialization();
    }
    writingTabIdRef.current = null;
    if (writeId && !approvalRecord(writeId)?.content?.completion) setWorkResultOutcome(null);
    receiptInputRef.current = {
      action: 'authorize',
      succeeded: true,
      target,
      verification: 'unknown',
      targetTabId: writeId || undefined,
    };
    setReceipt(deriveReceipt(receiptInputRef.current));
    const verb = outcome.kind === 'create' ? 'Created'
      : outcome.kind === 'edit' ? 'Updated'
      : outcome.kind === 'command' ? 'Ran'
      : outcome.kind === 'browse' ? 'Fetched'
      : 'Approved';
    pushMessage('gagos', `↳ ${verb} ${target}.`,
      outcome.localModel ? { localModel: outcome.localModel } : undefined);
  };
}
