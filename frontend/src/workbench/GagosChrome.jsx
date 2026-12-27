/**
 * GagosChrome — the crisp 2D product interface layer over the 3D being.
 *
 * Operator-approved pivot (2026-06-20): the earlier "everything is in-world 3D
 * text, no DOM chrome" direction read as floating debug labels. The being stays
 * the diegetic 3D hero on the canvas; identity / live status / the conversation
 * now live in a real, minimal 2D layer so the experience reads as a finished
 * product.
 *
 * Conversation is a left-docked CHAT THREAD (history) + input — docked left so it
 * never overlaps the centered being / spine; newest message sits at the bottom by
 * the input, history scrolls above it.
 *
 * Mounted as a DOM sibling of <WorkspaceCanvas/> (outside the <Canvas>), product
 * only — like BrainstemIntake, this file is NOT mirrored to the lab. It drives
 * turns through the same adapter the being already listens to (sendDirective /
 * sendVoiceTurn) and publishes the same cognition events (directive /
 * voice-speaking) so the 3D being still reacts (posture, glow).
 */
import './GagosChrome.css';
import './GagosChrome.conversation.css';
import {
  Suspense,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { CompactWorkingChrome } from '../livingMirror/CompactWorkingChrome';
import { restoreCompactControlFocus } from '../livingMirror/compactChromeFocus';
import { getPendingApproval, previewIntent, fetchOnboardingState, getSwarmMode } from '../superbrain/lib/aiosAdapter';
import { initSwarmCognitionBridge } from './swarmCognitionBridge';
import ApprovalPanel from '../superbrain/components/ui/ApprovalPanel';
import { ExpertAccountDialog } from '../livingMirror/ExpertAccountDialog';
import { refreshSovereignStatus, subscribeSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import { subscribeSwarmHUD } from '../superbrain/lib/swarmHUDStore';
import { triggerSpineFlash } from './spineFlashBridge';
import { useVoiceSpeak } from './voiceSpeak';
import { deriveCommandDockState } from '../superbrain/lib/commandDockState';
import { useReducedMotion } from '../superbrain/lib/reducedMotion';
import {
  useTabStore,
  updateMaterializedTab,
  beginRetractingMaterializedTab,
  focusMaterializedTab,
  getTabStoreSnapshot,
  reopenMaterializedTab,
  setWorkResultOutcome,
} from '../superbrain/lib/tabStore';
import { API_BASE } from '../config';
import { useCognitionBus } from './hooks/useCognitionBus';
import { useWorkMaterialization, extractStreamingCode } from './hooks/useWorkMaterialization';
import { useVoiceInput } from './hooks/useVoiceInput';
import { ExperienceModeSwitch } from '../livingMirror/ExperienceModeSwitch';
import { isWorkspacePanelVisible } from '../livingMirror/experience/workspaceVisibility';
import GuidedApprovalPanel from '../livingMirror/GuidedApprovalPanel';
import { GuidedAccountPanel } from '../livingMirror/GuidedAccountPanel';
import { presentVoiceStatus, voiceStatusNeedsAttention } from '../livingMirror/voicePresentation';
import { deriveReceipt } from '../livingMirror/experience/receipts';
import { useBeingPresentation } from '../livingMirror/being/useBeingPresentation';
import { beingStatusText } from '../livingMirror/being/presentationFromStores';
import { useEmergencyStopPresentation } from '../livingMirror/emergencyStopPresentation';
import { HINT_DISMISSED_KEY, CHAT_MODELS, chatModelEntry } from './gagosChromeHelpers';
import {
  ExpertSwarmHUD,
  ExpertCouncilDashboard,
  ExpertOperatorProfileCard,
  ExpertTrustHalo,
} from './GagosChromeParts';
import { GagosConversation } from './GagosConversation';
import { makeApprovalSettledHandler } from './approvalSettlement';
import { useNewerFace } from './hooks/useNewerFace';
import { useSpokenBrief } from './hooks/useSpokenBrief';

/**
 * @param {{ integrated?: boolean, experienceMode?: string,
 *   onExperienceModeChange?: (mode: import('../livingMirror/experienceMode').ExperienceMode) => void,
 *   onInputAttentionChange?: (active: boolean) => void,
 *   conversationInputRef?: import('react').RefObject<HTMLInputElement | null>,
 *   beingFocused?: boolean,
 *   onBeingFocusChange?: (focused: boolean) => void,
 *   compactWorkingChrome?: boolean,
 *   onCompactControlsHost?: (element: HTMLDivElement | null) => void,
 *   accountControlsHost?: HTMLElement | null }} props
 */
export default function GagosChrome({
  integrated = false,
  experienceMode = 'beginner',
  onExperienceModeChange = () => {},
  onInputAttentionChange,
  conversationInputRef,
  beingFocused = false,
  onBeingFocusChange = () => {},
  compactWorkingChrome = false,
  onCompactControlsHost,
  accountControlsHost = null,
}) {
  const guided = experienceMode === 'beginner';
  const [focused, setFocused] = useState(false);
  const [voiceSupported] = useState(
    () => typeof window !== 'undefined' && !!(window.SpeechRecognition ?? window.webkitSpeechRecognition),
  );
  const [swarmOn, setSwarmOn] = useState(() => getSwarmMode());
  const [localWork, setLocalWork] = useState(() => {
    try { return localStorage.getItem('gagos-work-local-only') === 'true'; } catch { return false; }
  });
  // A health link is unknown until the first measured response. Starting in
  // "connected" would turn boot latency into a false operational claim.
  const [online, setOnline] = useState(null);
  const [onboarded, setOnboarded] = useState(() => { try { return !!window.localStorage.getItem('gagos-onboarded'); } catch { return true; } });
  const [hintDismissed, setHintDismissed] = useState(() => { try { return !!window.localStorage.getItem(HINT_DISMISSED_KEY); } catch { return true; } });
  const [milestones, setMilestones] = useState(null);
  const [intentHint, setIntentHint] = useState('neutral');
  const [receipt, setReceipt] = useState(null);
  const [receiptHost, setReceiptHost] = useState(null);
  const receiptInputRef = useRef(null);
  const clearPreviousRecoveryReceipt = useCallback(() => {
    const previous = receiptInputRef.current;
    if (previous?.action !== 'reject' && !previous?.localRequestToEdit && !previous?.turnFailed) return;
    receiptInputRef.current = null;
    setReceipt(null);
  }, []);
  // A turn that ends in failure says so, and why, until the next turn starts.
  const showTurnFailure = useCallback((failureReason) => {
    receiptInputRef.current = { action: 'authorize', succeeded: false, target: 'your request', verification: 'unknown', failureReason, turnFailed: true };
    const failed = deriveReceipt(receiptInputRef.current);
    // No result exists to review; the reason is the receipt's own message.
    setReceipt({ ...failed, actions: failed.actions.filter((action) => action !== 'See what failed') });
  }, []);
  const approvalRunsRef = useRef(new Map());
  // Organ 30: which message's human-state correction picker is open (at most
  // one at a time -- a second tap on another message's affordance replaces it).
  const [openHumanStateMsgId, setOpenHumanStateMsgId] = useState(null);

  // Sovereign bond: measured identity state + the Bond ceremony panel.
  const [sovereign, setSovereign] = useState({ sessionActive: false, operatorId: null, measured: 'unknown' });
  const [bondOpen, setBondOpen] = useState(null);
  const bondButtonRef = useRef(null);
  const bondRecoveryTrigger = useRef(null);
  useEffect(() => {
    const unsub = subscribeSovereignStatus(setSovereign);
    refreshSovereignStatus();
    return unsub;
  }, []);

  const voice = useVoiceSpeak();
  const [voiceLang, setVoiceLang] = useState(() => {
    try { return localStorage.getItem('gagos-voice-lang') || 'en-IN'; } catch { return 'en-IN'; }
  });
  const cycleVoiceLang = useCallback(() => {
    setVoiceLang((prev) => {
      const next = prev === 'en-IN' ? 'hi-IN' : 'en-IN';
      try { localStorage.setItem('gagos-voice-lang', next); } catch { /* blocked */ }
      return next;
    });
  }, []);

  const [chatModelId, setChatModelId] = useState(() => {
    try {
      const saved = localStorage.getItem('gagos-chat-model') || undefined;
      // A choice no longer offered (Gemini, until 2026-11-03) is the local model.
      return CHAT_MODELS.some((m) => m.id === saved) ? saved : undefined;
    } catch { return undefined; }
  });
  const chatModel = chatModelEntry(chatModelId);
  const nextChatModel = CHAT_MODELS[(CHAT_MODELS.indexOf(chatModel) + 1) % CHAT_MODELS.length];
  const cycleChatModel = useCallback(() => {
    setChatModelId((prev) => {
      const current = chatModelEntry(prev);
      const next = CHAT_MODELS[(CHAT_MODELS.indexOf(current) + 1) % CHAT_MODELS.length].id;
      try {
        if (next) localStorage.setItem('gagos-chat-model', next);
        else localStorage.removeItem('gagos-chat-model');
      } catch { /* blocked */ }
      return next;
    });
  }, []);

  const reducedMotion = useReducedMotion();

  // 1. Cognition Bus custom hook
  const {
    brainChip,
    pendingApproval,
    convPhase,
    verifyToast,
    reflexActive,
    setPendingApproval,
  } = useCognitionBus(reducedMotion);
  const beingPresentation = useBeingPresentation();
  const emergencyStopPresentation = useEmergencyStopPresentation();
  const emergencyStopped = beingPresentation.signals.includes('emergency-stop') || emergencyStopPresentation === 'engaged';

  // 2. Work Materialization custom hook
  const {
    dropJobQuestion,
    messages,
    pushMessage,
    correctMessageHumanState,
    busy,
    stopStatus,
    localWorkPending,
    lookingItUp,
    lookingIntoItself,
    approvalReplayPending,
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
    turnTokenRef,
    ownsWorkSurface,
  } = useWorkMaterialization({
    setOnline,
    setMilestones,
    chatModelId,
    onTurnAdmitted: clearPreviousRecoveryReceipt,
    onTurnFailed: showTurnFailure,
    localWork,
    emergencyStopped,
  });

  useLayoutEffect(() => {
    // An observed global latch stops this local stream/output before paint.
    // This does not engage/clear the server latch or certify worker termination.
    if (emergencyStopped) stopTurn(true);
  }, [emergencyStopped, stopTurn]);

  useEffect(() => {
    if (!busy || stopStatus) return undefined;
    const stopOnEscape = (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.repeat || event.isComposing
        || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey
        || event.target?.closest?.('[role="dialog"], [role="alertdialog"], dialog')) return;
      event.preventDefault();
      stopTurn();
    };
    window.addEventListener('keydown', stopOnEscape);
    return () => window.removeEventListener('keydown', stopOnEscape);
  }, [busy, stopStatus, stopTurn]);

  const ownedInputRef = useRef(null);
  const inputRef = conversationInputRef ?? ownedInputRef;
  const sendButtonRef = useRef(null);
  const previousApprovalActiveRef = useRef(false);
  useEffect(() => {
    const previous = previousApprovalActiveRef.current;
    const current = Boolean(pendingApproval) || approvalReplayPending;
    previousApprovalActiveRef.current = current;
    if (!previous || current || emergencyStopped) return;
    // Recover focus if the dialog or replay leaves it on the page or on the
    // old Stop button when it becomes disabled Send. Keep any other focus.
    const active = document.activeElement;
    if (active === document.body || active === document.documentElement
      || (active === sendButtonRef.current && sendButtonRef.current?.disabled)) inputRef.current?.focus();
  }, [pendingApproval, approvalReplayPending, emergencyStopped, inputRef]);
  const chatContextRef = useRef(null);
  const followNewestRef = useRef(true);
  const newestUserIdRef = useRef(null);
  const onChatContextScroll = useCallback(() => {
    const el = chatContextRef.current;
    if (!el || el.clientHeight === 0) return;
    followNewestRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 32;
  }, []);
  const busyRef = useRef(busy);
  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  // 3. Voice Input custom hook
  const {
    listening,
    micLevel,
    transcriptPending,
    setTranscriptPending,
    startMic,
    stopMic,
    voiceState, voiceError, backendVoice, browserVoiceAvailable, browserVoiceAllowed, setBrowserVoiceAllowed,
  } = useVoiceInput({
    voiceLang,
    busyRef,
    inputRef,
    setDraft,
  });

  // Local attention is engagement, not unsent text or model work. A retained
  // draft must not keep the body's intake current lit after returning to a
  // reader. Relay only a boolean; the scene's permission/Stop gates still win.
  const inputAttentionActive = focused || listening;
  const lastReportedInputAttentionRef = useRef(false);
  useEffect(() => {
    if (lastReportedInputAttentionRef.current === inputAttentionActive) return;
    lastReportedInputAttentionRef.current = inputAttentionActive;
    onInputAttentionChange?.(inputAttentionActive);
  }, [inputAttentionActive, onInputAttentionChange]);

  const { tabs: liveTabs, recoverableTabs = [], panels: workspacePanels = [], focusId: workspaceFocusId } = useTabStore();
  const receiptTargetId = receipt?.targetTabId;
  const bindReceiptRoot = useCallback((element) => {
    // One current receipt, one matching selected reader. A foreign workspace,
    // Conversation or missing host keeps the original conversation fallback.
    // Event-bound DOM placement only: no new semantic owner or frame query.
    const target = element && integrated && receiptTargetId && receiptTargetId === workspaceFocusId
      ? [...document.querySelectorAll('.lm-artifact-receipt-host')].find((host) => host.dataset.artifactId === receiptTargetId)
      : null;
    setReceiptHost(target ?? null);
  }, [integrated, receiptTargetId, workspaceFocusId]);
  const beingWorking = liveTabs.some((t) => t.kind !== 'input' && t.lifecycle !== 'retracting');
  // Guided navigation is intentionally hidden. Recent remains its ordinary
  // return path from Conversation to open work as well as saved results.
  const recentWorkAvailable = recoverableTabs.length > 0
    || liveTabs.some((tab) => tab.kind === 'content' && tab.lifecycle !== 'retracting')
    || workspacePanels.some((panel) => panel.open && isWorkspacePanelVisible(panel, 'beginner'));

  // A completed replay is deliberately held as unverified until a real
  // verifier enriches the same materialized tab. No visual receipt is allowed
  // to promote itself based on elapsed time or a successful network response.
  useEffect(() => {
    const input = receiptInputRef.current;
    if (!input || !receipt || input.verification !== 'unknown' || !input.targetTabId) return;
    const tab = liveTabs.find((candidate) => candidate.id === input.targetTabId)
      ?? recoverableTabs.find((candidate) => candidate.id === input.targetTabId);
    const verdict = tab?.kind === 'content' ? tab.content?.verifyVerdict : undefined;
    if (verdict !== 'pass' && verdict !== 'fail') return;
    const next = deriveReceipt({ ...input, verification: verdict });
    if (next.kind !== receipt.kind || next.message !== receipt.message) setReceipt(next);
  }, [liveTabs, recoverableTabs, receipt]);

  // Keep the newest message in view only while the reader is at the bottom;
  // a reader who scrolled up is left in place. Recheck when the conversation
  // returns from the workspace, where compact mode can hide the scroller.
  useEffect(() => {
    const el = chatContextRef.current;
    if (!el || messages.length === 0) return;
    let newestUser = null;
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === 'user') {
        newestUser = messages[i];
        break;
      }
    }
    if (newestUser && newestUser.id !== newestUserIdRef.current) {
      newestUserIdRef.current = newestUser.id;
      followNewestRef.current = true;
    }
    if (followNewestRef.current) el.scrollTop = el.scrollHeight;
  }, [messages, workspaceFocusId]);

  // Focus intake on desktop mount
  useEffect(() => {
    const el = inputRef.current;
    if (el && typeof window !== 'undefined' && window.matchMedia('(min-width: 641px)').matches) {
      el.focus();
    }
  }, [inputRef]);

  // Poll backend /health
  useEffect(() => {
    let alive = true;
    const ping = async () => {
      const ctrl = new AbortController();
      const to = window.setTimeout(() => ctrl.abort(), 3000);
      try {
        const res = await fetch(`${API_BASE}/health`, { signal: ctrl.signal });
        if (alive) setOnline(res.ok);
      } catch {
        if (alive) setOnline(false);
      } finally {
        // A rejected probe may settle after a test/document teardown. The
        // browser timer is best-effort cleanup and must not become a second
        // failure when the global window is already gone.
        if (typeof window !== 'undefined') window.clearTimeout(to);
      }
    };
    ping();
    const id = window.setInterval(ping, 12000);
    return () => { alive = false; window.clearInterval(id); };
  }, []);

  // Onboarding milestones
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const state = await fetchOnboardingState();
      if (alive) setMilestones(state);
    };
    void load();
    return () => { alive = false; };
  }, []);

  // GAGOS speaks first: the brief since the operator last looked
  useSpokenBrief(pushMessage, messages);
  useNewerFace({ busy, listening, messages });
  // Swarm cognition bridge
  useEffect(() => initSwarmCognitionBridge(), []);

  // Spine flash on cloud route
  const hasCloudFlashedRef = useRef(false);
  useEffect(() => {
    return subscribeSwarmHUD((swarm) => {
      if (swarm.cloudIndices.length === 0 || hasCloudFlashedRef.current) return;
      hasCloudFlashedRef.current = true;
      try {
        if (!window.localStorage.getItem('gagos-cloudroute-flash-shown')) {
          triggerSpineFlash();
          window.localStorage.setItem('gagos-cloudroute-flash-shown', '1');
        }
      } catch {
        triggerSpineFlash();
      }
    });
  }, []);

  // Backend intent preview
  // A cleared draft resets the hint during render, not in an effect. Local-only
  // drafts use the composer’s local routing rules and stay out of the advisory
  // request, so they reset it too.
  const draftIsNeutral = !draft.trim() || draftRequiresLocalWork || localWork;
  const [draftWasNeutral, setDraftWasNeutral] = useState(draftIsNeutral);
  if (draftIsNeutral !== draftWasNeutral) {
    setDraftWasNeutral(draftIsNeutral);
    if (draftIsNeutral) setIntentHint('neutral');
  }
  const signedOut = sovereign.measured === 'measured' && !sovereign.operatorId;
  // Signed out the backend refuses this question every time: it is not asked.
  const mayAskIntent = !draftIsNeutral && !signedOut;
  useEffect(() => {
    if (!mayAskIntent) return undefined;
    let alive = true;
    const t = window.setTimeout(async () => {
      const result = await previewIntent(draft);
      if (alive) setIntentHint(result.intent);
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [draft, mayAskIntent]);

  const finishOnboarding = useCallback(() => {
    try { window.localStorage.setItem('gagos-onboarded', '1'); } catch { /* storage blocked */ }
    setOnboarded(true);
  }, []);

  const dismissHint = useCallback(() => {
    try { window.localStorage.setItem(HINT_DISMISSED_KEY, '1'); } catch { /* storage blocked */ }
    setHintDismissed(true);
  }, []);

  const canSend = draft.trim().length > 0 && !busy && !emergencyStopped;
  const draftRouteId = useId();
  // Enter asks the chat. Only a job brought back with "Edit request" is one at once.
  const jobDraft = canSend && draftRequiresLocalWork;
  const localDraft = jobDraft || (canSend && localWork);
  const draftRoute = canSend && !localDraft ? `Chat uses ${chatModel.name}.` : '';
  const showDraftRoute = canSend;
  const waitingForWork = stopStatus
    ? (stopStatus === 'stopping' ? 'Stopping Local-only Work…' : 'Requesting stop…')
    : approvalReplayPending
    ? (localWorkPending ? 'Waiting for Local-only Work to resume.' : 'Waiting for work to resume.')
    : localWorkPending ? 'Waiting for Local-only Work.'
    : lookingItUp ? 'Looking it up on the internet. That takes about half a minute.'
    : lookingIntoItself ? 'Finding out what has to change. That takes about half a minute, sometimes longer.' : '';

  const closeBond = useCallback(() => {
    setBondOpen(null);
    const recoveryTrigger = bondRecoveryTrigger.current;
    bondRecoveryTrigger.current = null;
    window.setTimeout(() => {
      if (recoveryTrigger?.isConnected) {
        recoveryTrigger.focus({ preventScroll: true });
        return;
      }
      const button = bondButtonRef.current;
      const root = button?.closest('.lm-app');
      if (root && button) restoreCompactControlFocus(root, { key: 'account', previous: button });
      else button?.focus();
    }, 0);
  }, []);

  const openExpertAccount = useCallback(() => {
    closeBond();
    onExperienceModeChange('expert');
  }, [closeBond, onExperienceModeChange]);

  const statusAnnouncement = emergencyStopped
    ? 'Emergency stop is engaged. New requests are blocked.'
    : waitingForWork
    ? waitingForWork
    : online === null
    ? 'Checking the GAGOS connection'
    : !online
      ? 'GAGOS is offline'
    : reflexActive
      ? 'GAGOS is reusing a verified routine'
      : convPhase === 'thinking' || convPhase === 'awakening'
      ? 'GAGOS is thinking'
      : convPhase === 'streaming'
        ? 'GAGOS is replying'
        : convPhase === 'complete'
          ? 'GAGOS replied'
          : convPhase === 'error'
            ? 'GAGOS could not complete that turn'
            : '';

  const dock = deriveCommandDockState({
    hasText: draft.trim().length > 0,
    focused,
    listening,
    sending: busy,
    working: beingWorking,
    reducedMotion,
  });

  const showHint = !hintDismissed && onboarded && messages.length === 0 && !busy;
  const voicePresentation = presentVoiceStatus({
    state: voiceState,
    error: voiceError,
    guided,
  });
  const voiceNeedsAttention = listening || voiceStatusNeedsAttention({ state: voiceState, error: voiceError });
  const showWelcomeBeforeVoiceStatus = guided && messages.length === 0 && !busy && !voiceNeedsAttention;
  const voiceStatusNode = (
    <div className="gagos-voice-state" role="status">
      {voicePresentation.status}{voicePresentation.error ? ` · ${voicePresentation.error}` : ''}
      {voice.localVoiceUnavailable ? <div>Speech needs a local voice. The reply is still readable.</div> : null}
    </div>
  );
  const voiceDetailsNode = !backendVoice.stt && browserVoiceAvailable ? (
    <details className="gagos-voice-options">
      <summary>{experienceMode === 'beginner' ? 'Voice options (optional)' : 'Voice route'}</summary>
      <label className="gagos-voice-route"><input type="checkbox" checked={browserVoiceAllowed} onChange={(event) => { stopMic(); setBrowserVoiceAllowed(event.target.checked); }} />
        Use browser recognition. Audio may be processed by your browser's speech service.
      </label>
      {experienceMode === 'beginner' ? (
        <p className="gagos-voice-note">Voice is for conversation; actions still need your approval.</p>
      ) : null}
    </details>
  ) : experienceMode === 'beginner' ? (
    <p className="gagos-voice-note">Voice is for conversation; actions still need your approval.</p>
  ) : null;
  // Streaming is already a reply in flight, not model-thought. Keep the
  // visible progress cue aligned with the same distinction used by the live
  // status announcement and the presentation kernel.
  const showThinkingEcho = busy && !waitingForWork && !reflexActive && (convPhase === 'thinking' || convPhase === 'awakening');
  const showReplyingEcho = busy && !waitingForWork && !reflexActive && convPhase === 'streaming';

  // A receipt keeps its original artifact identity after visual retirement.
  // Use the same recovery owner as History; never resubmit to restore reading.
  const reviewReceiptTarget = () => {
    const id = receipt?.targetTabId;
    const current = getTabStoreSnapshot();
    if (id && current.recoverableTabs?.some((tab) => tab.id === id)) {
      if (!reopenMaterializedTab(id)) {
        pushMessage('gagos', 'All workspace anchors are in use. Close another workspace before reopening; your saved result is unchanged.');
      }
    } else if (id && current.tabs.some((tab) => tab.id === id && tab.lifecycle !== 'retracting')) {
      focusMaterializedTab(id);
    } else {
      pushMessage('gagos', 'This result is no longer available in this browser session. The receipt remains available.');
      inputRef.current?.focus();
    }
  };

  // Capture ownership at the operator's action, not during render. A late
  // decision promise may settle only the original generation and reader.
  const captureApprovalContext = (token) => {
    const pending = getPendingApproval();
    const localApproval = pending?.token === token && pending.localOnly ? pending : undefined;
    const context = {
      generation: turnTokenRef.current,
      writeId: writingTabIdRef.current,
      localRequestToEdit: localApproval?.prompt,
      approvedWriteTarget: localApproval && { kind: localApproval.kind, filepath: localApproval.filepath },
    };
    approvalRunsRef.current.set(token, context);
    return context;
  };
  const ownsApproval = (context) => context.generation === turnTokenRef.current
    && context.writeId === writingTabIdRef.current
    && (!context.writeId || ownsWorkSurface(context.writeId, context.generation));
  const approvalRecord = (id) => {
    const snapshot = getTabStoreSnapshot();
    return [...snapshot.tabs, ...(snapshot.recoverableTabs || [])].find((tab) => tab.id === id);
  };
  const retainObservedCheck = (content, previous) => {
    // Preserve only evidence for this identical snapshot, never infer a
    // check for a new code/path/language or borrow another reader's result.
    const sameSnapshot = previous && previous.code === content.code
      && previous.filepath === content.filepath && previous.language === content.language;
    return sameSnapshot && ['pass', 'fail'].includes(previous.verifyVerdict)
      ? { ...content, verifyVerdict: previous.verifyVerdict, verifyOutput: previous.verifyOutput, verifyEventId: previous.verifyEventId }
      : content;
  };
  const settleApprovalContent = (context, completion, emittedCode) => {
    if (!ownsApproval(context)) return;
    const tab = approvalRecord(context.writeId);
    if (!tab?.content) return;
    const fresh = emittedCode?.code?.trim() ? emittedCode : null;
    const content = fresh ? retainObservedCheck({
      code: fresh.code, language: fresh.language || tab.content.language,
      filepath: fresh.filepath || tab.content.filepath,
    }, tab.content) : tab.content;
    updateMaterializedTab(tab.id, { content: { ...content, streaming: false, completion } });
    setWorkResultOutcome({ tabId: tab.id, completion });
    if ((completion === 'incomplete' || completion === 'declined') && !content.code.trim()
      && !content.verifyOutput && beginRetractingMaterializedTab(tab.id)) {
      workTabIdsRef.current = workTabIdsRef.current.filter((id) => id !== tab.id);
    }
    return content;
  };
  const startApprovalReplay = (token) => {
    const context = captureApprovalContext(token);
    const replay = beginApprovalReplay(context.localRequestToEdit, context.approvedWriteTarget);
    context.replay = replay;
    const { signal } = replay;
    if (!signal.aborted) settleApprovalContent(context, 'awaiting-replay');
    const admitCode = (code, language, filepath) => {
      if (signal.aborted || !ownsApproval(context) || !code?.trim()) return;
      const tab = approvalRecord(context.writeId);
      if (!tab?.content) return;
      updateMaterializedTab(tab.id, { content: retainObservedCheck({
        code, language: language || tab.content.language,
        filepath: filepath || tab.content.filepath, streaming: true,
      }, tab.content) });
      setWorkResultOutcome(null);
    };
    return {
      signal,
      ...replay.control,
      onCodeChunk: admitCode,
      onChunk: (answer) => {
        if (signal.aborted || !ownsApproval(context)) return;
        if (replay.localRequestToEdit) replay.partialAnswer = answer;
        const partial = extractStreamingCode(answer);
        admitCode(partial.code, partial.language);
      },
    };
  };
  // Built when the decision settles, not during render: the handler reads refs.
  const handleApprovalSettled = (outcome, token) => makeApprovalSettledHandler({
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
  })(outcome, token);

  const editLocalRequest = (text) => {
    if (busy || draft) return;
    restoreLocalDraft(text);
    setTranscriptPending(false);
    inputRef.current?.focus();
  };

  // Signed out there is one thing to do: the control is filled, and opens the window
  // with the credential field at once.
  // The measured account owner and handlers never move. Only its single DOM
  // trigger uses the existing phone disclosure instead of a hidden header.
  const accountControl = <button
    ref={bondButtonRef}
    type="button"
    className={`gagos-pill gagos-pill--bond${sovereign.operatorId ? ' gagos-pill--bond-sovereign' : ''}${signedOut ? ' gagos-pill--sign-in' : ''}`}
    onClick={() => setBondOpen((open) => open ? null : signedOut ? 'sign-in' : 'account')}
    aria-haspopup="dialog"
    aria-expanded={Boolean(bondOpen)}
    aria-label={signedOut
      ? 'Sign in to GAGOS'
      : sovereign.operatorId && !guided
      ? `Sovereign bond held by ${sovereign.operatorId}. Open the bond panel.`
      : guided ? 'Account identity status. Open the account panel.'
        : 'No sovereign session. Open the bond panel to claim or present a credential.'}
  >
    <span className={`gagos-dot ${sovereign.operatorId ? 'gagos-dot--bond-sovereign' : 'gagos-dot--bond-unbound'}`} aria-hidden="true" />
    <span className="gagos-pill__main">
      {sovereign.measured !== 'measured' ? (guided ? 'account…' : 'bond…')
        : sovereign.operatorId ? (guided ? 'account linked' : 'sovereign')
          : 'Sign in'}
    </span>
    {sovereign.operatorId && !guided ? <span className="gagos-pill__meta">{sovereign.operatorId}</span> : null}
  </button>;
  const experienceControls = <div className="gagos-experience-switch">
    <ExperienceModeSwitch mode={experienceMode} onChange={onExperienceModeChange} />
    {integrated ? <button type="button" className="gagos-focus-toggle" aria-pressed={beingFocused}
      aria-label={beingFocused ? 'Return to full workspace controls' : 'Focus on the being; hide conversation history and workspace navigation'}
      onClick={() => onBeingFocusChange(!beingFocused)}>{beingFocused ? 'Full view' : 'Focus'}</button> : null}
  </div>;
  return (
    <div
      className="gagos-chrome"
      data-experience-mode={experienceMode}
      data-approval-pending={pendingApproval && !emergencyStopped ? 'true' : 'false'}
      data-motion-reduced={reducedMotion ? 'true' : 'false'}
      aria-label="GAGOS conversation"
    >
      <button type="button" className="gagos-skip" onClick={() => inputRef.current?.focus()}>
        Skip to the chat
      </button>
      <div className="gagos-sr-only" role="status" aria-live="polite" aria-atomic="true">{statusAnnouncement}</div>
      <div className="gagos-sr-only" role="status" aria-label="GAGOS organism status" aria-live="polite" aria-atomic="true">
        {beingStatusText(beingPresentation)}
      </div>

      <header className="gagos-status" aria-label="GAGOS status">
        <span className={`gagos-pill ${online === null ? 'gagos-pill--checking' : online ? (guided ? 'gagos-pill--reachable' : 'gagos-pill--model') : 'gagos-pill--offline'}`}>
          <span className={`gagos-dot ${online === null ? 'gagos-dot--checking' : online ? (guided ? 'gagos-dot--reachable' : 'gagos-dot--model') : 'gagos-dot--offline'}`} aria-hidden="true" />
          <span className="gagos-pill__copy">
            <span className="gagos-pill__main">{online === null ? 'checking…' : guided ? (online ? 'reachable' : 'offline') : (online ? brainChip.name : 'offline')}</span>
            {!guided && online && brainChip.meta ? <span className="gagos-pill__meta">{brainChip.meta}</span> : null}
          </span>
        </span>
        <span
          className="gagos-pill gagos-pill--supervised"
          aria-label="Supervised: a human approval gate guards risky actions"
        >
          <span className="gagos-dot gagos-dot--supervised" aria-hidden="true" />
          <span className="gagos-pill__main">{guided ? 'approval protected' : 'supervised'}</span>
        </span>
        {accountControlsHost ? null : accountControl}
        {!guided && online && brainChip.mode ? (
          <span
            className={`gagos-pill gagos-pill--mode gagos-pill--mode-${brainChip.mode}`}
            aria-label={`Turn mode: ${brainChip.mode}`}
          >
            <span className="gagos-dot gagos-dot--mode" aria-hidden="true" />
            <span className="gagos-pill__main">{brainChip.mode}</span>
          </span>
        ) : null}
      </header>

      {accountControlsHost ? createPortal(accountControl, accountControlsHost) : null}

      {compactWorkingChrome ? <CompactWorkingChrome
        onHost={onCompactControlsHost} blocked={!!pendingApproval || emergencyStopped || Boolean(bondOpen)}>
        {experienceControls}
      </CompactWorkingChrome> : experienceControls}

      {verifyToast ? (
        <div
          className={`gagos-verify-toast gagos-verify-toast--${verifyToast.verdict}${verifyToast.leaving ? ' gagos-verify-toast--leaving' : ''}`}
          role="status"
          aria-live="polite"
        >
          <span className="gagos-verify-toast__dot" aria-hidden="true" />
          {verifyToast.verdict === 'pass' ? 'Verified' : verifyToast.verdict === 'fail' ? 'Verify failed' : 'Check not attributed'}
        </div>
      ) : null}

      {!integrated && !guided ? (
        <Suspense fallback={null}>
          <ExpertSwarmHUD />
          <ExpertCouncilDashboard />
          <ExpertOperatorProfileCard />
          <ExpertTrustHalo />
        </Suspense>
      ) : null}

      {bondOpen ? guided && bondOpen !== 'sign-in' ? (
        <GuidedAccountPanel
          status={sovereign}
          onClose={closeBond}
          onOpenExpert={openExpertAccount}
          onSignIn={() => setBondOpen('sign-in')}
        />
      ) : (
        <ExpertAccountDialog onClose={closeBond} startAtSignIn={bondOpen === 'sign-in'}
          onNoCredential={() => setBondOpen('account')} />
      ) : null}

      {pendingApproval && emergencyStopped ? (
        <div className="gagos-approval-hold approval-panel" role="alert" aria-live="assertive">
          Emergency stop is engaged. This permission request is being held.
        </div>
      ) : null}

      {pendingApproval && !emergencyStopped ? (
        guided ? (
          <GuidedApprovalPanel pending={pendingApproval}
            onReplayStarted={() => startApprovalReplay(pendingApproval.token)}
            onRejectStarted={() => captureApprovalContext(pendingApproval.token)}
            onSettled={(outcome) => handleApprovalSettled(outcome, pendingApproval.token)} />
        ) : (
          <ApprovalPanel
            pending={pendingApproval}
            onReplayStarted={() => startApprovalReplay(pendingApproval.token)}
            onRejectStarted={() => captureApprovalContext(pendingApproval.token)}
            onSettled={(outcome) => handleApprovalSettled(outcome, pendingApproval.token)}
          />
        )
      ) : null}

      <GagosConversation
        backendVoice={backendVoice}
        bindReceiptRoot={bindReceiptRoot}
        bondRecoveryTrigger={bondRecoveryTrigger}
        busy={busy}
        canSend={canSend}
        chatContextRef={chatContextRef}
        chatModel={chatModel}
        correctMessageHumanState={correctMessageHumanState}
        cycleChatModel={cycleChatModel}
        cycleVoiceLang={cycleVoiceLang}
        dismissHint={dismissHint}
        dock={dock}
        draft={draft}
        draftRoute={draftRoute}
        draftRouteId={draftRouteId}
        editLocalRequest={editLocalRequest}
        emergencyStopped={emergencyStopped}
        experienceMode={experienceMode}
        finishOnboarding={finishOnboarding}
        guided={guided}
        inputRef={inputRef}
        integrated={integrated}
        intentHint={intentHint}
        listening={listening}
        jobDraft={jobDraft}
        localDraft={localDraft}
        dropJobQuestion={dropJobQuestion}
        messages={messages}
        micLevel={micLevel}
        milestones={milestones}
        nextChatModel={nextChatModel}
        onChatContextScroll={onChatContextScroll}
        onExperienceModeChange={onExperienceModeChange}
        onboarded={onboarded}
        openHumanStateMsgId={openHumanStateMsgId}
        pushMessage={pushMessage}
        receipt={receipt}
        receiptHost={receiptHost}
        recentWorkAvailable={recentWorkAvailable}
        reflexActive={reflexActive}
        reviewReceiptTarget={reviewReceiptTarget}
        sendButtonRef={sendButtonRef}
        setBondOpen={setBondOpen}
        setDraft={setDraft}
        setDraftLocalOnly={setDraftLocalOnly}
        setFocused={setFocused}
        setLocalWork={setLocalWork}
        setOpenHumanStateMsgId={setOpenHumanStateMsgId}
        setSwarmOn={setSwarmOn}
        setTranscriptPending={setTranscriptPending}
        showDraftRoute={showDraftRoute}
        showHint={showHint}
        showReplyingEcho={showReplyingEcho}
        showThinkingEcho={showThinkingEcho}
        showWelcomeBeforeVoiceStatus={showWelcomeBeforeVoiceStatus}
        startMic={startMic}
        stopMic={stopMic}
        stopStatus={stopStatus}
        stopTurn={stopTurn}
        submit={submit}
        swarmOn={swarmOn}
        transcriptPending={transcriptPending}
        voice={voice}
        voiceDetailsNode={voiceDetailsNode}
        voiceLang={voiceLang}
        voiceStatusNode={voiceStatusNode}
        voiceSupported={voiceSupported}
        waitingForWork={waitingForWork}
        workTabIdsRef={workTabIdsRef}
      />
    </div>
  );
}
