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
import {
  getPendingApproval,
  previewIntent,
  fetchOnboardingState,
  fetchGagosBrief,
  LOCAL_MODEL_INVENTORY_UNAVAILABLE,
  OPERATOR_SESSION_REQUIRED,
  getSwarmMode,
} from '../superbrain/lib/aiosAdapter';
import { initSwarmCognitionBridge } from './swarmCognitionBridge';
import ApprovalPanel from '../superbrain/components/ui/ApprovalPanel';
import { ExpertAccountDialog } from '../livingMirror/ExpertAccountDialog';
import { refreshSovereignStatus, subscribeSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import { subscribeSwarmHUD } from '../superbrain/lib/swarmHUDStore';
import { triggerSpineFlash } from './spineFlashBridge';
import { useVoiceSpeak, speakAsGagos } from './voiceSpeak';
import { deriveCommandDockState } from '../superbrain/lib/commandDockState';
import { isWorkIntent } from '../superbrain/lib/intentRouting';
import { useReducedMotion } from '../superbrain/lib/reducedMotion';
import {
  useTabStore,
  updateMaterializedTab,
  beginRetractingMaterializedTab,
  releaseWorkMaterialization,
  focusMaterializedTab,
  getTabStoreSnapshot,
  reopenMaterializedTab,
  setWorkResultOutcome,
} from '../superbrain/lib/tabStore';
import { API_BASE } from '../config';
import { useCognitionBus } from './hooks/useCognitionBus';
import { useWorkMaterialization, extractStreamingCode } from './hooks/useWorkMaterialization';
import { localWorkFailureMessage } from './hooks/turnOutcome';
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
    if (previous?.action !== 'reject' && !previous?.localRequestToEdit) return;
    receiptInputRef.current = null;
    setReceipt(null);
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
    messages,
    pushMessage,
    correctMessageHumanState,
    busy,
    stopStatus,
    localWorkPending,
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
    localWork,
    emergencyStopped,
  });

  useLayoutEffect(() => {
    // An observed global latch stops this local stream/output before paint.
    // This does not engage/clear the server latch or certify worker termination.
    if (emergencyStopped) stopTurn(true);
  }, [emergencyStopped, stopTurn]);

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
  const pushMessageRef = useRef(pushMessage);
  useEffect(() => {
    pushMessageRef.current = pushMessage;
  }, [pushMessage]);
  useEffect(() => {
    let alive = true;
    let spoken = '';
    let dropListeners = () => {};
    const sayBrief = () => {
      dropListeners();
      speakAsGagos(spoken);
    };
    const loadBrief = async () => {
      try {
        let seen = null;
        try { seen = window.localStorage.getItem('gagos-brief-seen'); } catch { seen = null; }
        const brief = await fetchGagosBrief(seen);
        if (!alive || !brief || brief.quiet) return;
        const lines = brief.did.length > 0
          ? ['Since you last looked:', ...brief.did.map((item) => `- ${item}`)]
          : [];
        if (brief.waiting.length > 0) {
          lines.push('Waiting on you:', ...brief.waiting.map((item) => `- ${item}`));
        }
        if (brief.broke.length > 0) {
          lines.push('Broken:', ...brief.broke.map((item) => `- ${item}`));
        }
        pushMessageRef.current('gagos', lines.join('\n'));
        spoken = lines.map((line) => line.replace(/^- /, '')).join(' ');
        window.addEventListener('pointerdown', sayBrief);
        window.addEventListener('keydown', sayBrief);
        dropListeners = () => {
          window.removeEventListener('pointerdown', sayBrief);
          window.removeEventListener('keydown', sayBrief);
        };
        try { window.localStorage.setItem('gagos-brief-seen', brief.now); } catch { /* storage blocked */ }
      } catch {
        /* the brief is best-effort; never throw from the effect */
      }
    };
    void loadBrief();
    return () => { alive = false; dropListeners(); };
  }, []);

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
  const draftIsNeutral = !draft.trim() || draftRequiresLocalWork;
  const [draftWasNeutral, setDraftWasNeutral] = useState(draftIsNeutral);
  if (draftIsNeutral !== draftWasNeutral) {
    setDraftWasNeutral(draftIsNeutral);
    if (draftIsNeutral) setIntentHint('neutral');
  }
  useEffect(() => {
    if (draftIsNeutral) return undefined;
    let alive = true;
    const t = window.setTimeout(async () => {
      const result = await previewIntent(draft);
      if (alive) setIntentHint(result.intent);
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [draft, draftIsNeutral]);

  const finishOnboarding = useCallback(() => {
    try { window.localStorage.setItem('gagos-onboarded', '1'); } catch { /* storage blocked */ }
    setOnboarded(true);
  }, []);

  const dismissHint = useCallback(() => {
    try { window.localStorage.setItem(HINT_DISMISSED_KEY, '1'); } catch { /* storage blocked */ }
    setHintDismissed(true);
  }, []);

  const canSend = draft.trim().length > 0 && !busy && !emergencyStopped;
  const workIntent = isWorkIntent(draft);
  const workDraft = canSend && (draftRequiresLocalWork || workIntent);
  const draftRouteId = useId();
  const localWorkDraft = workDraft && (draftRequiresLocalWork || localWork);
  const draftRoute = canSend && !localWorkDraft
    ? workDraft
      ? 'Work uses Auto. Cloud use follows your routing rules.'
      : `Chat uses ${chatModel.name}.`
    : '';
  const showDraftRoute = localWorkDraft || !!draftRoute;
  const waitingForWork = stopStatus
    ? (stopStatus === 'stopping' ? 'Stopping Local-only Work…' : 'Requesting stop…')
    : approvalReplayPending
    ? (localWorkPending ? 'Waiting for Local-only Work to resume.' : 'Waiting for work to resume.')
    : (localWorkPending ? 'Waiting for Local-only Work.' : '');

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
  const handleApprovalSettled = (outcome, token) => {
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

  const editLocalRequest = (text) => {
    if (busy || draft) return;
    restoreLocalDraft(text);
    setTranscriptPending(false);
    inputRef.current?.focus();
  };

  // The measured account owner and handlers never move. Only its single DOM
  // trigger uses the existing phone disclosure instead of a hidden header.
  const accountControl = <button
    ref={bondButtonRef}
    type="button"
    className={`gagos-pill gagos-pill--bond${sovereign.operatorId ? ' gagos-pill--bond-sovereign' : ''}`}
    onClick={() => setBondOpen((open) => open ? null : 'account')}
    aria-haspopup="dialog"
    aria-expanded={Boolean(bondOpen)}
    aria-label={sovereign.measured === 'measured' && !sovereign.operatorId
      ? 'Sign in or claim the account. Open the account panel to sign in.'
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

      {bondOpen ? guided ? (
        <GuidedAccountPanel
          status={sovereign}
          onClose={closeBond}
          onOpenExpert={openExpertAccount}
        />
      ) : (
        <ExpertAccountDialog onClose={closeBond} startAtSignIn={bondOpen === 'sign-in'} />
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
        localWorkDraft={localWorkDraft}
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
        workDraft={workDraft}
        workIntent={workIntent}
        workTabIdsRef={workTabIdsRef}
      />
    </div>
  );
}
