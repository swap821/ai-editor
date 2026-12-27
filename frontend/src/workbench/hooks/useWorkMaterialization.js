import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  sendDirective,
  sendLocalDirective,
  requestLocalTurnStop,
  readLocalTurnStop,
  sendVoiceTurn,
  fetchOnboardingState,
  correctHumanState,
  LOCAL_MODEL_INVENTORY_UNAVAILABLE,
  OPERATOR_SESSION_REQUIRED,
} from '../../superbrain/lib/aiosAdapter';
import { publishCognition } from '../../superbrain/lib/cognitionBus';
import { LOOK_IT_UP } from '../gagosChromeHelpers';
import { askForJob, takeBack, withTheQuestion } from '../jobs';
import { asksTheWeb, withoutSources } from '../webAnswer';
import {
  setConversationPhase,
  getConversationPhase,
} from '../../superbrain/lib/conversationPhaseBus';
import {
  showContentSurface,
  getOccupiedVertebraSeats,
  beginRetractingMaterializedTab,
  claimWorkMaterialization,
  releaseWorkMaterialization,
  updateMaterializedTab,
  getTabStoreSnapshot,
  focusMaterializedTab,
  setWorkResultOutcome,
} from '../../superbrain/lib/tabStore';
import {
  getContentSurfacePlacement,
  selectNextAvailableVertebraSeat,
} from '../../superbrain/lib/surfacePlacement';
import { useStatusAnswer } from './useStatusAnswer';
import { isCompleteWorkResult, isEstablishedTurn, localWorkFailureMessage, signInMessage } from './turnOutcome';
import { cleanText, extractStreamingCode, extractWork, stripAlignmentPreamble, workFilepath } from './workText';

export { extractStreamingCode, workFilepath };

const MAX_MESSAGES = 40;
// Text and its Local-only routing choice travel together in one per-tab record.
const DRAFT_STORAGE_KEY = 'gagos.composer.draft.v2';
const LEGACY_DRAFT_STORAGE_KEY = 'gagos.composer.draft';
const EMPTY_DRAFT = { text: '', localOnly: false };

function readStoredDraft() {
  try {
    const stored = window.sessionStorage.getItem(DRAFT_STORAGE_KEY);
    if (stored === null) {
      return { text: window.sessionStorage.getItem(LEGACY_DRAFT_STORAGE_KEY) ?? '', localOnly: false };
    }
    const record = JSON.parse(stored);
    if (typeof record?.text !== 'string' || typeof record.localOnly !== 'boolean') return EMPTY_DRAFT;
    return record.text ? { text: record.text, localOnly: record.localOnly } : EMPTY_DRAFT;
  } catch {
    return EMPTY_DRAFT;
  }
}

function writeStoredDraft(record) {
  try {
    if (record.text) window.sessionStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(record));
    window.sessionStorage.removeItem(LEGACY_DRAFT_STORAGE_KEY);
    if (!record.text) window.sessionStorage.removeItem(DRAFT_STORAGE_KEY);
  } catch {
    // Private mode, quota, or no window: the draft simply is not kept.
  }
}
// Surface IDs can be reused by another mounted shell for the same filepath.
// At most one current surface per hook instance; this tracks writers, not state.
const workSurfaceOwners = new Map();

/**
 * @typedef {{ id: number, role: string, text: string, streaming?: boolean,
 * retry?: string, retryLocalOnly?: boolean, retryWork?: boolean, retryModelId?: string,
 * retryJobQuestion?: { words: string, question: string } | null, asksAboutJob?: boolean,
 * localRequestToEdit?: string, checkLocalWorkSetup?: boolean, question?: string, modelId?: string,
 * questions?: import('../../superbrain/lib/aiosPolling').GagosQuestion[], proofs?: string[],
 * localModel?: string, interruptedReply?: string, reauthenticationRequired?: boolean, operatorSessionRequired?: boolean,
 * humanState?: import('../../superbrain/lib/aiosAdapter').HumanStateHypothesis & { corrected?: string | null } }} ConversationMessage
 */

export function useWorkMaterialization({
  setOnline,
  setMilestones,
  chatModelId,
  onTurnAdmitted = undefined,
  onTurnFailed = undefined,
  localWork = false,
  emergencyStopped = false,
}) {
  const [messages, setMessages] = useState(/** @type {ConversationMessage[]} */ ([]));
  const [runningRoute, setRunningRoute] = useState(/** @type {'local' | 'default' | 'job' | 'web' | 'local-replay' | 'default-replay' | null} */ (null));
  const [stopStatus, setStopStatus] = useState(/** @type {'requesting' | 'stopping' | null} */ (null));
  const busy = runningRoute !== null;
  const [draftRecord, setDraftRecord] = useState(readStoredDraft);
  const { text: draft, localOnly: draftRequiresLocalWork } = draftRecord;
  const setDraft = useCallback((text) => {
    setDraftRecord((current) => (text ? { text, localOnly: current.localOnly } : EMPTY_DRAFT));
  }, []);
  const setDraftLocalOnly = useCallback((localOnly) => {
    setDraftRecord((current) => current.text && current.localOnly !== localOnly
      ? { ...current, localOnly }
      : current);
  }, []);
  const restoreLocalDraft = useCallback((text) => {
    setDraftRecord((current) => !current.text && text ? { text, localOnly: true } : current);
  }, []);
  useEffect(() => {
    writeStoredDraft(draftRecord);
  }, [draftRecord]);

  const msgSeqRef = useRef(0);
  const turnTokenRef = useRef(0);
  const busyRef = useRef(false);
  const abortRef = useRef(null);
  const activeReplayRef = useRef(null);
  const workTabIdsRef = useRef([]);
  const writingTabIdRef = useRef(null);
  const activeWorkRef = useRef(null);
  const activeReplyRef = useRef(null);
  /** What GAGOS asked about a job: the next words answer it, and its message says so. */
  const jobQuestionRef = useRef(null);
  /** The scout looks: nothing is generated yet, and a job may begin any moment. */
  const scoutingRef = useRef(false);
  const mountedRef = useRef(false);
  const ownedSurfaceRef = useRef(null);

  const ownsWorkSurface = useCallback((id, token = turnTokenRef.current) => {
    const owned = ownedSurfaceRef.current;
    return Boolean(owned && owned.id === id && owned.token === token && workSurfaceOwners.get(id) === owned);
  }, []);
  const releaseOwnedSurface = useCallback(() => {
    const owned = ownedSurfaceRef.current;
    if (owned && workSurfaceOwners.get(owned.id) === owned) workSurfaceOwners.delete(owned.id);
    ownedSurfaceRef.current = null;
  }, []);
  const claimSurface = useCallback((id, token) => {
    releaseOwnedSurface();
    const owned = { id, token };
    ownedSurfaceRef.current = owned;
    workSurfaceOwners.set(id, owned);
  }, [releaseOwnedSurface]);

  const settlePartialWork = useCallback((token, completion, publishOutcome = true) => {
    const active = activeWorkRef.current;
    if (!active || active.token !== token) return;
    activeWorkRef.current = null;
    if (!ownsWorkSurface(active.id, token)) return;
    const snapshot = getTabStoreSnapshot();
    const tab = [...snapshot.tabs, ...(snapshot.recoverableTabs || [])].find((record) => record.id === active.id);
    if (!tab?.content) return;
    updateMaterializedTab(active.id, { content: { ...tab.content, streaming: false, completion } });
    if (publishOutcome) setWorkResultOutcome({ tabId: active.id, completion });
    // Retain real partial work in place. Only an empty placeholder may retire;
    // explicit Close/Reopen continues to own the reader's visibility and identity.
    if (!tab.content.code.trim() && !tab.content.verifyOutput
      && beginRetractingMaterializedTab(active.id)) {
      workTabIdsRef.current = workTabIdsRef.current.filter((id) => id !== active.id);
    }
  }, [ownsWorkSurface]);

  const pushMessage = useCallback((role, text, extra) => {
    const id = (msgSeqRef.current += 1);
    setMessages((prev) => [...prev, { id, role, text, ...(extra || {}) }].slice(-MAX_MESSAGES));
    return id;
  }, []);

  const updateMessage = useCallback((id, text, extra) => {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, text, ...(extra || {}) } : m)));
  }, []);

  const retireChatReply = useCallback((token) => {
    const reply = activeReplyRef.current;
    if (!reply || reply.token !== token) return;
    activeReplyRef.current = null;
    setMessages((prev) => prev.map((m) => m.id === reply.id ? { ...m, streaming: false } : m));
  }, []);

  useLayoutEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      const token = turnTokenRef.current;
      // Retire before abort: an abort-ignoring wire or approval continuation
      // cannot speak/materialize for a removed owner. This is local disposal,
      // not an operator Stop or proof that backend work terminated.
      turnTokenRef.current += 1;
      settlePartialWork(token, 'incomplete', false);
      releaseOwnedSurface();
      retireChatReply(token);
      abortRef.current?.abort();
      abortRef.current = null;
      activeReplayRef.current = null;
      busyRef.current = false;
      setRunningRoute(null);
      // Do not publish a global Stop, clear an approval/receipt, or release
      // the shared materialization claim: another owner may already use it.
    };
  }, [settlePartialWork, retireChatReply, releaseOwnedSurface]);

  /* Organ 30: submit a real correction for one message's human-state guess.
   * Optimistic locally (marks `corrected` immediately so the affordance
   * closes without waiting on the network) but the durable ground truth is
   * whatever the backend actually recorded -- a failed request leaves the
   * message's `humanState.corrected` unset so the user can retry.
   *
   * `turnId` must be read from the current `messages` state directly, not
   * from inside the `setMessages` updater -- a real bug caught by live
   * verification: React does not guarantee an updater function runs
   * synchronously before the next line executes, so a closure variable
   * assigned inside it could still be `null` when checked immediately
   * after, silently skipping the actual network call while the optimistic
   * UI still showed "noted" (a correction that was never really recorded). */
  const correctMessageHumanState = useCallback(async (messageId, correctedState) => {
    if (!mountedRef.current) return false;
    const turnId = messages.find((m) => m.id === messageId)?.humanState?.turnId;
    if (!turnId) return false;
    setMessages((prev) => prev.map((m) => (
      m.id === messageId && m.humanState
        ? { ...m, humanState: { ...m.humanState, corrected: correctedState } }
        : m
    )));
    const ok = await correctHumanState(turnId, correctedState);
    if (!ok && mountedRef.current) {
      setMessages((prev) => prev.map((m) => (
        m.id === messageId && m.humanState
          ? { ...m, humanState: { ...m.humanState, corrected: null } }
          : m
      )));
    }
    return ok;
  }, [messages]);

  const finishLocalStop = useCallback((confirmed = false, approvedWriteConfirmed = false, operatorSessionRequired = false) => {
    if (!mountedRef.current) return;
    if (busyRef.current) {
      const token = turnTokenRef.current;
      const activeWork = activeWorkRef.current;
      const replay = activeReplayRef.current;
      const stoppedWork = replay ?? (activeWork?.token === token ? activeWork : undefined);
      const localRequestToEdit = stoppedWork?.localRequestToEdit;
      const writtenFile = approvedWriteConfirmed ? replay?.approvedWriteTarget?.filepath : undefined;
      // The reader owns fenced snapshots, including a fence without a closing marker.
      const interruptedReply = localRequestToEdit
        ? stripAlignmentPreamble(stoppedWork.partialAnswer).replace(/```[\s\S]*?(?:```|$)/g, '').trim()
        : '';
      // Invalidate callbacks before aborting: even a synchronously delivered
      // abort callback must not mutate the retained result or a subsequent turn.
      turnTokenRef.current += 1;
      settlePartialWork(token, confirmed ? 'stopped' : 'cancelled');
      retireChatReply(token);
      if (replay) writingTabIdRef.current = null;
      activeReplayRef.current = null;
      if (abortRef.current) abortRef.current.abort();
      busyRef.current = false;
      setRunningRoute(null);
      setStopStatus(null);
      releaseWorkMaterialization();
      setConversationPhase('idle');
      const status = scoutingRef.current ? 'Stopped. Should your job begin all the same, I take it back.'
        : confirmed ? 'Stop confirmed.' : 'Generation cancelled locally; backend termination is unconfirmed.';
      const signIn = operatorSessionRequired ? ' Sign in to continue.' : '';
      const write = writtenFile ? ` File write confirmed for ${writtenFile}.` : '';
      pushMessage('gagos', `${status}${signIn}${write}`, localRequestToEdit ? {
        localRequestToEdit, operatorSessionRequired,
        ...(interruptedReply ? { interruptedReply } : {}),
      } : undefined);
    }
    // Audio/glyph output can outlive the finished network request. The same
    // explicit stop retires queued/playing output without deleting DOM history.
    publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0, data: { phase: 'stopped' } });
  }, [pushMessage, settlePartialWork, retireChatReply]);

  const stopTurn = useCallback((forceLocal = false) => {
    const work = activeReplayRef.current ?? activeWorkRef.current;
    if (forceLocal || !work?.stopTurnId || !mountedRef.current || !busyRef.current) {
      finishLocalStop();
      return;
    }
    if (work.stopRequested) return;
    work.stopRequested = true;
    setStopStatus('requesting');
    const stillCurrent = () => mountedRef.current && busyRef.current
      && (activeReplayRef.current ?? activeWorkRef.current) === work;
    const deadline = AbortSignal.timeout(20_000);
    work.stopDeadline = deadline;
    deadline.addEventListener('abort', () => {
      if (stillCurrent()) finishLocalStop(false, work.approvedWriteConfirmed);
    }, { once: true });
    work.stopResponse = requestLocalTurnStop(work.stopTurnId, deadline, work.approvedWriteTarget)
      .catch(() => ({ status: 'unconfirmed' }));
    void work.stopResponse.then(({ status, approvedWriteConfirmed, operatorSessionRequired }) => {
      if (!stillCurrent()) return;
      work.approvedWriteConfirmed ||= approvedWriteConfirmed;
      if (status === 'stopped') finishLocalStop(true, approvedWriteConfirmed);
      else if (status === 'stopping') setStopStatus('stopping');
      else if (status === 'unconfirmed') finishLocalStop(false, work.approvedWriteConfirmed, operatorSessionRequired);
      // A normal terminal frame or held decision may have won the race.
    });
  }, [finishLocalStop]);

  const workControl = useCallback((work, ownerRef) => ({
    onStopAvailable: (turnId) => {
      if (ownerRef.current === work) work.stopTurnId = turnId;
    },
    onStopped: (_turnId, approvedWriteConfirmed) => {
      if (ownerRef.current === work) finishLocalStop(true, approvedWriteConfirmed || work.approvedWriteConfirmed);
    },
    onStopStreamLost: async (turnId) => {
      const ownsRun = () => mountedRef.current && busyRef.current && ownerRef.current === work;
      if (!ownsRun() || work.stopTurnId !== turnId || !work.stopResponse) return;
      let receipt = await work.stopResponse;
      while (ownsRun() && receipt.status === 'stopping' && !work.stopDeadline.aborted) {
        receipt = await readLocalTurnStop(turnId, work.stopDeadline, work.approvedWriteTarget)
          .catch(() => ({ status: 'unconfirmed' }));
        if (!ownsRun()) return;
        work.approvedWriteConfirmed ||= receipt.approvedWriteConfirmed;
        if (receipt.status === 'stopping') await new Promise((resolve) => setTimeout(resolve, 300));
      }
      if (ownsRun()) finishLocalStop(receipt.status === 'stopped', work.approvedWriteConfirmed, receipt.operatorSessionRequired);
    },
  }), [finishLocalStop]);

  const beginApprovalReplay = useCallback((localRequestToEdit, approvedWriteTarget) => {
    if (!mountedRef.current || busyRef.current || emergencyStopped) {
      return { signal: AbortSignal.abort() };
    }
    // Keep the held request's signal until replay can redeem its permission.
    // Each replay gets a distinct identity even when it shares that signal.
    if (!abortRef.current || abortRef.current.signal.aborted) abortRef.current = new AbortController();
    const replay = { signal: abortRef.current.signal, localRequestToEdit, approvedWriteTarget, partialAnswer: '' };
    activeReplayRef.current = replay;
    replay.control = workControl(replay, activeReplayRef);
    const id = writingTabIdRef.current;
    const token = turnTokenRef.current;
    if (id && ownsWorkSurface(id, token)) activeWorkRef.current = { id, token };
    busyRef.current = true;
    setRunningRoute(localRequestToEdit ? 'local-replay' : 'default-replay');
    return replay;
  }, [emergencyStopped, ownsWorkSurface, workControl]);

  const finishApprovalReplay = useCallback((replay) => {
    if (activeReplayRef.current !== replay) return false;
    activeReplayRef.current = null;
    activeWorkRef.current = null;
    busyRef.current = false;
    setRunningRoute(null);
    setStopStatus(null);
    return true;
  }, []);

  const answerStatus = useStatusAnswer({ mountedRef, setDraft, pushMessage });

  const submit = useCallback(async (raw, retry) => {
    const text = String(raw ?? '').trim();
    // Known Stop blocks every entry point BEFORE consuming the draft,
    // changing generation/history or allocating a work surface. Unknown is
    // not an observed latch; the backend remains the authority either way.
    if (!mountedRef.current || !text || busyRef.current || emergencyStopped) return;
    // "Update?" is read from GAGOS's own records: no turn, no model.
    const answering = retry ? null : answerStatus(text);
    if (answering) return answering;
    // A job is what the operator calls one ("Make it a job"); no word in the text
    // decides it. Until 2026-12-27 nine verbs did, and "scaffold" was not among them.
    // The internet is asked when the operator names it, or by its button.
    const askedOf = retry ? retry.modelId : (!localWork && asksTheWeb(text) ? LOOK_IT_UP : undefined);
    const forceLocalWork = !askedOf && (retry ? retry.localOnly === true : draftRequiresLocalWork);
    const jobQuestion = askedOf || forceLocalWork ? null
      : retry && 'jobQuestion' in retry ? retry.jobQuestion : jobQuestionRef.current;
    jobQuestionRef.current = null;
    const workIntent = !askedOf && (forceLocalWork || Boolean(jobQuestion) || retry?.work === true);
    const localOnly = workIntent && (forceLocalWork || (retry?.localOnly ?? localWork));
    // "Local only" keeps the chat on this laptop too, whatever brain is chosen for it.
    const brain = askedOf || (localWork ? undefined : chatModelId);

    const previousToken = turnTokenRef.current;
    const token = previousToken + 1;
    turnTokenRef.current = token;
    // A new local request supersedes an unfinished approval/replay reader.
    // Retain its partial content and invalidate its callbacks before aborting.
    const heldId = writingTabIdRef.current;
    writingTabIdRef.current = null;
    if (heldId && ownsWorkSurface(heldId, previousToken)) {
      const previous = getTabStoreSnapshot();
      const held = [...previous.tabs, ...(previous.recoverableTabs || [])].find((record) => record.id === heldId);
      if (held?.content) updateMaterializedTab(heldId, { content: { ...held.content, streaming: false, completion: 'cancelled' } });
    }
    releaseOwnedSurface();
    busyRef.current = true;
    setRunningRoute(localOnly ? 'local' : askedOf === LOOK_IT_UP ? 'web' : workIntent ? 'job' : 'default');
    if (!retry) setDraft('');
    onTurnAdmitted?.();
    if (abortRef.current) abortRef.current.abort();
    abortRef.current = new AbortController();

    // Text as typed: React escapes what it renders. Escaping it here as well
    // showed `a < b` as entity codes and deleted anything shaped like a tag.
    const userMsgId = pushMessage('user', cleanText(text));
    let gagosId = null;
    let partialReply = '';

    setConversationPhase('thinking');
    setWorkResultOutcome(null);
    publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 1, data: { phase: 'question', text } });
    if (workIntent) {
      publishCognition({ type: 'directive', label: text.slice(0, 80), intensity: 1, source: 'gagos' });
    }

    let work = workIntent;
    try {
      if (workIntent && !localOnly) {
        const words = jobQuestion ? withTheQuestion(jobQuestion, text) : text;
        scoutingRef.current = true;
        const job = await askForJob(words).finally(() => { scoutingRef.current = false; });
        if (turnTokenRef.current !== token) {
          // Stopped while the scout looked: what began meanwhile is taken back.
          if (job?.id && await takeBack(job.id) && mountedRef.current) {
            pushMessage('gagos', 'Your job had just begun. I took it back.');
          }
          return;
        }
        if (job) {
          const asks = job.kind === 'question' ? { words, question: job.text } : null;
          jobQuestionRef.current = asks;
          pushMessage('gagos', job.kind === 'job' ? `I do it: ${job.text}` : job.text, {
            ...(asks ? { asksAboutJob: true } : {}),
            ...(job.kind === 'failed' ? { retry: text, retryWork: true, retryJobQuestion: jobQuestion, ...job.extra } : {}),
          });
          setConversationPhase(job.kind === 'failed' ? 'error' : 'complete');
          publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.82, data: { phase: 'reply', reply: job.text } });
          publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.6, data: { phase: 'reply-complete' } });
          return;
        }
        // Not about GAGOS itself: a model does it, as before. What was no answer to its
        // question after all is a message like any other: the chat takes it.
        work = !jobQuestion;
        setRunningRoute('default');
      }
      if (work) {
        claimWorkMaterialization();
        const destinationSnapshot = getTabStoreSnapshot();
        // A late-discovered filename cannot replace work created or revised
        // after submission, even after its writer submits again or unmounts.
        // Retain bounded content revisions for this request, not global history.
        const destinationContents = new Map([...destinationSnapshot.tabs,
          ...(destinationSnapshot.recoverableTabs || [])].map(tab => [tab.id, tab.content]));
        const requestFromConversation = destinationSnapshot.focusId === null;
        const writeSeat = selectNextAvailableVertebraSeat(getOccupiedVertebraSeats());
        const writingTab = showContentSurface(
          { code: '', language: 'text', filepath: workFilepath(text), streaming: true },
          getContentSurfacePlacement(writeSeat),
        );
        // A new human submission may open its work immediately. Later stream
        // arrival cannot repeat this choice after the human returns elsewhere.
        if (requestFromConversation && getTabStoreSnapshot().focusId === null) focusMaterializedTab(writingTab.id);
        activeWorkRef.current = { id: writingTab.id, token, localRequestToEdit: localOnly ? text : undefined };
        claimSurface(writingTab.id, token);
        const retained = getTabStoreSnapshot();
        const records = new Map(retained.tabs.map((tab) => [tab.id, tab]));
        // Count retained surfaces, not submissions. Re-editing a file reuses
        // its ID; duplicate queue entries used to evict that current result.
        workTabIdsRef.current = [
          ...workTabIdsRef.current.filter((id) => id !== writingTab.id
            && records.has(id) && records.get(id).lifecycle !== 'retracting'),
          writingTab.id,
        ];
        while (workTabIdsRef.current.length > 5) {
          const index = workTabIdsRef.current.findIndex((id) => {
            const tab = records.get(id);
            return id !== writingTab.id && id !== retained.focusId
              && tab && !tab.pinned && !tab.content?.streaming && !tab.content?.completion;
          });
          // Five is a retention target, not permission to discard protected
          // work. Explicit dismissal remains available for those surfaces.
          if (index < 0) break;
          const oldest = workTabIdsRef.current[index];
          if (!oldest || !beginRetractingMaterializedTab(oldest)) break;
          workTabIdsRef.current.splice(index, 1);
        }
        // A prompt guess is only a placeholder. Once this request names its
        // actual path, text-only/pathless updates cannot erase that evidence.
        let observedFilepath = '';
        const onWritingChunk = (answer) => {
          const activeWork = activeWorkRef.current;
          if (turnTokenRef.current !== token || activeWork?.token !== token || !ownsWorkSurface(writingTab.id, token)) return;
          if (localOnly) activeWork.partialAnswer = answer;
          claimWorkMaterialization();
          const partial = extractStreamingCode(answer);
          if (partial.code && partial.code.trim()) {
            updateMaterializedTab(writingTab.id, {
              content: {
                code: partial.code,
                language: (partial.language || 'text').toLowerCase(),
                filepath: observedFilepath || workFilepath(text),
                streaming: true,
              },
            });
          }
        };

        const onWritingCodeChunk = (code, language, filepath) => {
          if (turnTokenRef.current !== token || activeWorkRef.current?.token !== token || !ownsWorkSurface(writingTab.id, token)) return;
          if (filepath) observedFilepath = filepath;
          claimWorkMaterialization();
          if (!code || !code.trim()) return;
          updateMaterializedTab(writingTab.id, {
            content: {
              code,
              language: (language || 'text').toLowerCase(),
              filepath: observedFilepath || workFilepath(text, language),
              streaming: true,
            },
          });
        };

        const signal = abortRef.current?.signal;
        const result = localOnly
          ? await sendLocalDirective(text, signal, onWritingChunk, onWritingCodeChunk,
            workControl(activeWorkRef.current, activeWorkRef))
          : await sendDirective(text, signal, onWritingChunk, onWritingCodeChunk);

        // Cancel already released this turn's claim. A late response cannot
        // release the claim held by a newer submission.
        if (turnTokenRef.current !== token || !ownsWorkSurface(writingTab.id, token)) return;

        if (result?.paused) {
          activeWorkRef.current = null;
          writingTabIdRef.current = writingTab.id;
          const current = getTabStoreSnapshot();
          const held = [...current.tabs, ...(current.recoverableTabs || [])].find((record) => record.id === writingTab.id);
          if (held?.content) {
            // A terminal code snapshot may precede the permission frame
            // without ever triggering the streaming-code callback.
            const fresh = result.emittedCode?.code?.trim() ? result.emittedCode : null;
            const content = fresh ? {
              code: fresh.code, language: fresh.language || held.content.language,
              filepath: fresh.filepath || observedFilepath || held.content.filepath,
            } : held.content;
            updateMaterializedTab(writingTab.id, { content: { ...content, streaming: false, completion: 'awaiting-approval' } });
          }
          setWorkResultOutcome({ tabId: writingTab.id, completion: 'awaiting-approval' });
          claimWorkMaterialization(600000);
          pushMessage('gagos', 'Holding for your approval before I build that.');
        } else {
          // Only this request's returned snapshot can establish its artifact.
          // A concurrent/cancelled stream may change the legacy global cache.
          const fresh = result?.emittedCode?.code ? result.emittedCode : null;
          const extracted = extractWork(result?.answer);
          const code = fresh ? fresh.code : extracted.code;
          const language = fresh ? (fresh.language || 'text').toLowerCase() : extracted.language;
          const hasCode = Boolean((fresh || extracted.hasCode) && code.trim());

          if (isCompleteWorkResult(result, hasCode)) {
            const filepath =
              fresh?.filepath || observedFilepath || workFilepath(text, language);
            const dup = getTabStoreSnapshot().tabs.find(
              (t) =>
                t.kind === 'content' &&
                t.id !== writingTab.id &&
                t.lifecycle !== 'retracting' &&
                t.content?.filepath === filepath &&
                destinationContents.get(t.id) === t.content &&
                // A discovered path is not authority to take a destination
                // retained by another request. Keep both actual results.
                (!workSurfaceOwners.has(t.id) || ownsWorkSurface(t.id, token)),
            );
            const targetId = dup ? dup.id : writingTab.id;
            if (dup) {
              // Transfer an attended placeholder, not an explicit return to
              // Conversation or another reader while this request was in flight.
              const wasAttended = getTabStoreSnapshot().focusId === writingTab.id;
              const sourceSnapshot = getTabStoreSnapshot();
              const source = [...sourceSnapshot.tabs, ...(sourceSnapshot.recoverableTabs || [])]
                .find((tab) => tab.id === writingTab.id);
              if (source?.content) {
                // Settle readable source work with this turn's complete snapshot
                // before retirement. A full recovery cache must leave a truthful,
                // readable result in place, not an orphaned partial stream. A
                // closed empty writer is already retained and must receive this
                // result under its original identity before any transfer.
                const readable = Boolean(source.content.code || source.content.verifyOutput
                  || sourceSnapshot.recoverableTabs?.some((tab) => tab.id === writingTab.id));
                updateMaterializedTab(writingTab.id, { content: readable
                  ? { code, language, filepath, streaming: false }
                  : { ...source.content, streaming: false } });
              }
              if (beginRetractingMaterializedTab(writingTab.id)) {
                workTabIdsRef.current = workTabIdsRef.current.filter((id) => id !== writingTab.id);
              }
              if (wasAttended && !getTabStoreSnapshot().focusId) focusMaterializedTab(dup.id);
            }
            if (targetId !== writingTab.id) claimSurface(targetId, token);
            updateMaterializedTab(targetId, { content: { code, language, filepath, streaming: false } });
            activeWorkRef.current = null;
            pushMessage('gagos', `↳ I've materialized ${filepath} on the spine.`,
              result.localModel ? { localModel: result.localModel } : undefined);
          } else {
            if (hasCode) {
              updateMaterializedTab(writingTab.id, { content: {
                code, language, filepath: fresh?.filepath || observedFilepath || workFilepath(text, language), streaming: true,
              } });
            }
            const replyText = cleanText(stripAlignmentPreamble(result?.answer));
            const replied = result?.ok && Boolean(replyText);
            // A completed Local-only reply can be an explanation or a clarification.
            // Retire its empty writer or retain its partial reader without publishing a turn failure.
            settlePartialWork(token, 'incomplete', !(localOnly && replied));
            const localFailure = localOnly ? localWorkFailureMessage(result?.localFailureCode, result?.retryAfterSeconds)
              : signInMessage(result?.localFailureCode);
            if (replied) {
              pushMessage('gagos', replyText,
                localOnly ? { localRequestToEdit: text, localModel: result.localModel } : undefined);
            } else {
              const failure = localFailure || result?.routeError || (localOnly
                ? 'Local-only Work ended without a reply.'
                : result?.failureText ? `GAGOS could not finish: ${result.failureText}`
                : 'COGNITION FAULT: the stream ended before any code or reply arrived.');
              const cut = localFailure || result?.failureText || 'response interrupted before completion';
              const message = replyText ? `${replyText}\n\n[${cut}]` : failure;
              // Local-only failures keep their own editable recovery in the log.
              if (!localOnly) onTurnFailed?.(replyText ? `The reply stopped before it finished: ${cut}` : failure);
              const canRetry = result?.localFailureCode === 'security_encoder_busy'
                || result?.localFailureCode === 'conversation_rate_limited'
                || result?.localFailureCode === 'model_out_of_memory';
              const recovery = !canRetry && (localFailure || replyText)
                ? { localRequestToEdit: text }
                : { retry: text, retryLocalOnly: true, retryWork: true };
              const checkLocalWorkSetup = Boolean(result?.routeError)
                || result?.localFailureCode === LOCAL_MODEL_INVENTORY_UNAVAILABLE;
              pushMessage('gagos', message, localOnly || localFailure
                ? {
                  ...(localOnly ? recovery : { retry: text, retryWork: true }),
                  ...(checkLocalWorkSetup ? { checkLocalWorkSetup } : {}),
                  ...(result?.localFailureCode === 'reauthentication_required' ? { reauthenticationRequired: true } : {}),
                  ...(result?.localFailureCode === OPERATOR_SESSION_REQUIRED ? { operatorSessionRequired: true } : {}),
                }
                : undefined);
              if (localFailure) setOnline(true);
              setConversationPhase('error');
              publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.4, data: { phase: 'error' } });
            }
          }
          releaseWorkMaterialization();
          if (isEstablishedTurn(result)) setOnline(true);
        }

        if (getConversationPhase() !== 'error') {
          setConversationPhase('idle');
        }
      } else {
        const reply = await sendVoiceTurn(text, {
          signal: abortRef.current?.signal,
          modelId: brain,
          onChunk: (partial) => {
            if (turnTokenRef.current !== token) return;
            const chunk = cleanText(partial);
            if (chunk) {
              partialReply = chunk;
              if (gagosId === null) {
                gagosId = pushMessage('gagos', chunk, { streaming: true });
                activeReplyRef.current = { token, id: gagosId };
              } else {
                updateMessage(gagosId, chunk);
              }
              setConversationPhase('streaming');
              publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.82, data: { phase: 'reply', reply: askedOf === LOOK_IT_UP ? withoutSources(chunk) : chunk } });
            }
          },
          // Organ 30: advisory only -- never gates the turn, only attaches
          // the guess to the user's own message so a correction affordance
          // can render (and be dismissed) beside it.
          onHumanState: (hypothesis) => {
            if (turnTokenRef.current !== token) return;
            setMessages((prev) => prev.map((m) => (
              m.id === userMsgId ? { ...m, humanState: hypothesis } : m
            )));
          },
        });
        if (turnTokenRef.current !== token) return;
        retireChatReply(token);
        if (!reply.trim()) {
          pushMessage('gagos', 'COGNITION FAULT: the stream ended before any reply arrived.');
          onTurnFailed?.('The stream ended before any reply arrived.');
          setConversationPhase('error');
          publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.4, data: { phase: 'error' } });
          return;
        }
        // The conversational reply is a real user-facing result, not only a
        // speech/3D event. Keep it in the DOM conversation log so Guided users
        // and assistive technology can read the same answer that voice speaks.
        const answered = { question: text, modelId: brain };
        if (gagosId === null) pushMessage('gagos', cleanText(reply), answered);
        else updateMessage(gagosId, cleanText(reply), answered);
        setConversationPhase('complete');
        setOnline(true);
      }
      if (getConversationPhase() !== 'error') {
        publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.6, data: { phase: 'reply-complete' } });
      }
    } catch (error) {
      if (turnTokenRef.current !== token) return;
      retireChatReply(token);
      settlePartialWork(token, 'incomplete');
      if (work) releaseWorkMaterialization();
      const isAbort = error instanceof Error && error.name === 'AbortError';
      if (isAbort) {
        setConversationPhase('error');
        pushMessage('gagos', 'Generation interrupted. No completed outcome is established.',
          localOnly ? { localRequestToEdit: text } : undefined);
        return;
      }

      const detail = error instanceof Error ? error.message : 'link unavailable';
      const offline = error instanceof TypeError || /failed to fetch|networkerror|load failed|abort/i.test(detail);
      if (offline) setOnline(false);
      const msg = offline
        ? "I can't reach my backend right now. It may be offline; your words are safe, retry when it's back."
        : `That turn was interrupted (${detail}).`;
      if (gagosId !== null) {
        updateMessage(gagosId, partialReply ? partialReply + '\n\n' + msg : msg, { retry: text, retryLocalOnly: localOnly, retryModelId: askedOf, retryWork: work, streaming: false });
      } else {
        pushMessage('gagos', msg, { retry: text, retryLocalOnly: localOnly, retryModelId: askedOf, retryWork: work });
      }
      if (!localOnly) onTurnFailed?.(msg);
      setConversationPhase('error');
      publishCognition({ type: 'voice-speaking', source: 'gagos', intensity: 0.4, data: { phase: 'error' } });
    } finally {
      if (mountedRef.current && turnTokenRef.current === token) {
        void fetchOnboardingState().then((milestones) => {
          if (mountedRef.current && turnTokenRef.current === token) setMilestones(milestones);
        });
        busyRef.current = false;
        setRunningRoute(null);
        setStopStatus(null);
      }
    }
  }, [pushMessage, updateMessage, setOnline, setMilestones, chatModelId, localWork, draftRequiresLocalWork, setDraft, onTurnAdmitted, onTurnFailed, settlePartialWork, retireChatReply, emergencyStopped, ownsWorkSurface, releaseOwnedSurface, claimSurface, workControl, answerStatus]);

  /** "Never mind": the next words are a message like any other again. */
  const dropJobQuestion = useCallback(() => {
    jobQuestionRef.current = null;
    setMessages((prev) => prev.map((m) => (m.asksAboutJob ? { ...m, asksAboutJob: false } : m)));
  }, []);

  return {
    dropJobQuestion,
    messages,
    setMessages,
    pushMessage,
    updateMessage,
    correctMessageHumanState,
    busy,
    stopStatus,
    localWorkPending: runningRoute === 'local' || runningRoute === 'local-replay',
    lookingItUp: runningRoute === 'web',
    lookingIntoItself: runningRoute === 'job',
    approvalReplayPending: runningRoute === 'local-replay' || runningRoute === 'default-replay',
    draft,
    setDraft,
    draftRequiresLocalWork,
    setDraftLocalOnly,
    restoreLocalDraft,
    stopTurn,
    beginApprovalReplay,
    finishApprovalReplay,
    submit,
    writingTabIdRef,
    workTabIdsRef,
    // Read-only generation identity for the existing approval consumer.
    turnTokenRef,
    ownsWorkSurface,
  };
}
