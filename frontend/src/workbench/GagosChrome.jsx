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
import { lazy, Suspense, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { CompactWorkingChrome } from '../livingMirror/CompactWorkingChrome';
import { restoreCompactControlFocus } from '../livingMirror/compactChromeFocus';
import {
  getPendingApproval,
  previewIntent,
  fetchOnboardingState,
  fetchGagosBrief,
  BACKEND_REDACTION_MARKER_RE,
  LOCAL_MODEL_INVENTORY_UNAVAILABLE,
  OPERATOR_SESSION_REQUIRED,
  setSwarmMode,
  getSwarmMode,
} from '../superbrain/lib/aiosAdapter';
import { initSwarmCognitionBridge } from './swarmCognitionBridge';
import ApprovalPanel from '../superbrain/components/ui/ApprovalPanel';
import { ExpertAccountDialog } from '../livingMirror/ExpertAccountDialog';
import {
  refreshSovereignStatus,
  subscribeSovereignStatus,
} from '../superbrain/lib/sovereignIdentity';
import { subscribeSwarmHUD } from '../superbrain/lib/swarmHUDStore';
import { triggerSpineFlash } from './spineFlashBridge';
import { useVoiceSpeak, setVoiceSpeakMuted, interruptSpeech, speakAsGagos } from './voiceSpeak';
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
  openWorkspacePanel,
  setWorkResultOutcome,
} from '../superbrain/lib/tabStore';
import { API_BASE } from '../config';
import { sanitizeToText } from '../utils/sanitizeHtml';
import './GagosChrome.css';

import { useCognitionBus } from './hooks/useCognitionBus';
import { useWorkMaterialization, extractStreamingCode } from './hooks/useWorkMaterialization';
import { localWorkFailureMessage } from './hooks/turnOutcome';
import { useVoiceInput } from './hooks/useVoiceInput';
import { ExperienceModeSwitch } from '../livingMirror/ExperienceModeSwitch';
import { isWorkspacePanelVisible } from '../livingMirror/experience/workspaceVisibility';
import { BootstrapReadiness } from '../livingMirror/BootstrapReadiness';
import { StarterPaths } from '../livingMirror/StarterPaths';
import GuidedApprovalPanel from '../livingMirror/GuidedApprovalPanel';

// Keyboard focus must reveal a whole accessory, not just its clipped centre.
// Scroll this row only; scrollIntoView can move the app/Stop/held decision.
function revealAccessoryFocus(event) {
  const row = event.currentTarget;
  const target = event.target;
  if (!(target instanceof HTMLElement) || row.clientWidth <= 0 || row.scrollWidth <= row.clientWidth) return;
  const left = row.getBoundingClientRect().left + row.clientLeft;
  const bounds = target.getBoundingClientRect();
  if (bounds.left < left) row.scrollLeft += bounds.left - left;
  else if (bounds.right > left + row.clientWidth) row.scrollLeft += bounds.right - left - row.clientWidth;
}
import { GuidedAccountPanel } from '../livingMirror/GuidedAccountPanel';
import { presentVoiceStatus, voiceStatusNeedsAttention } from '../livingMirror/voicePresentation';
import { ReceiptCard } from '../livingMirror/experience/ReceiptCard';
import { deriveReceipt } from '../livingMirror/experience/receipts';
import { useBeingPresentation } from '../livingMirror/being/useBeingPresentation';
import { beingStatusText } from '../livingMirror/being/presentationFromStores';
import { useEmergencyStopPresentation } from '../livingMirror/emergencyStopPresentation';
import { useResource } from '../livingMirror/resource';

const localWorkReadinessAdvice = {
  ready: '',
  transport_unavailable: ' GAGOS could not verify a local Ollama connection.',
  ollama_unreachable: ' GAGOS could not read the model list. Check that Ollama is running.',
  model_unavailable: ' The configured local Work model is unavailable.',
};
const localWorkReadinessRequest = { cache: 'no-store', redirect: 'error' };

function readLocalWorkReadiness(payload) {
  const status = payload?.status;
  if (!Object.hasOwn(localWorkReadinessAdvice, status)) {
    throw new Error('Unsupported Local-only Work readiness response');
  }
  const model = typeof payload.model === 'string' ? payload.model.trim() : '';
  if (status === 'ready' && !model) throw new Error('Local readiness did not identify an installed model');
  return { status, model };
}

const readinessIsEmpty = () => false;

function useLocalWorkReadiness(enabled = true) {
  const readiness = useResource(
    enabled ? '/api/v1/models/local/work-readiness' : null, readLocalWorkReadiness, readinessIsEmpty, localWorkReadinessRequest,
  );
  const checking = readiness.status === 'loading';
  const result = readiness.status === 'available' ? readiness.data : null;
  const advice = checking ? ' Checking Ollama…'
    : !result ? ' Could not check Ollama readiness.'
    : result.status === 'ready' && result.model ? ` ${result.model} is installed.`
    : localWorkReadinessAdvice[result.status];
  return { checking, result, advice, refresh: readiness.refresh };
}

function LocalWorkRouteStatus({ id }) {
  const [requestedCheck, setRequestedCheck] = useState(false);
  const { checking, result, advice, refresh } = useLocalWorkReadiness();
  const canRecheck = requestedCheck || (!checking && result?.status !== 'ready');
  return (
    <div className="gagos-local-status">
      <p id={id} role="status">Work requests Local-only inference.{advice}</p>
      {canRecheck ? (
        <button type="button" className="gagos-local-work" aria-disabled={checking}
          onClick={() => {
            if (checking) return;
            setRequestedCheck(true);
            refresh();
          }}>Check again</button>
      ) : null}
    </div>
  );
}

function LocalWorkSetupCheck() {
  const id = useId();
  const resultRef = useRef(null);
  const [requestedCheck, setRequestedCheck] = useState(false);
  const { checking, advice, refresh } = useLocalWorkReadiness(requestedCheck);
  useLayoutEffect(() => {
    if (!requestedCheck) return;
    const result = resultRef.current;
    const context = result?.closest('.gagos-chat__context');
    if (!context?.clientHeight) return;
    const overflow = result.getBoundingClientRect().bottom - context.getBoundingClientRect().bottom;
    if (overflow > 0) context.scrollTop += overflow;
  }, [requestedCheck, advice]);
  return <>
    <button type="button" className="gagos-retry" aria-disabled={requestedCheck && checking}
      aria-describedby={requestedCheck ? id : undefined}
      onClick={() => {
        if (!requestedCheck) setRequestedCheck(true);
        else if (!checking) refresh();
      }}>{requestedCheck ? 'Check again' : 'Check local setup'}</button>
    <span ref={resultRef} id={id} role="status" className={requestedCheck ? 'gagos-local-check-result' : 'gagos-sr-only'}>
      {requestedCheck ? `Local setup.${advice}` : ''}
    </span>
  </>;
}

// These surfaces are Expert-only. Keep their modules out of Guided startup;
// the same components remain available when the technical mode is selected.
const ExpertSwarmHUD = lazy(() => import('../superbrain/components/ui/SwarmHUD'));
const ExpertCouncilDashboard = lazy(() => import('./CouncilDashboard'));
const ExpertOperatorProfileCard = lazy(() => import('./OperatorProfileCard'));
const ExpertTrustHalo = lazy(() => import('./TrustHalo'));

const EXAMPLE_DIRECTIVE = "Try: 'scaffold a FastAPI /health endpoint'";
const HINT_DISMISSED_KEY = 'gagos-onboarding-hint-dismissed';

function deriveCoachCards(state, guided = false) {
  if (!state) return [];
  if (!state.firstDirective)
    return [
      guided
        ? 'GAGOS explains first and asks before it acts.'
        : 'GAGOS — a local-first AI that acts only with your approval.',
      'Type a goal and press Enter.',
    ];
  if (!state.firstApproval) {
    return [guided
      ? 'I pause before I change files, run commands, or fetch pages.'
      : 'I pause for your approval on writes, commands, and fetches.'];
  }
  if (!state.firstVerify) {
    return [guided
      ? 'I check important work before I call it done.'
      : 'Watch for the green verify badge when a tool passes.'];
  }
  if (!state.firstCloudRoute) {
    return [guided
      ? 'Some work may be handled away from this device when your settings allow it.'
      : 'Some subtasks burst to the cloud factory — see the spine flash.'];
  }
  if (!state.firstAutonomy) {
    return [guided
      ? 'Trusted routines can become quicker after repeated verified success.'
      : 'Earned autonomy lets trusted actions run automatically.'];
  }
  return ["You're fully underway. Keep building."];
}

function renderWithRedactionChips(text) {
  const value = String(text ?? '');
  // BACKEND_REDACTION_MARKER_RE has no capturing group, so String.split()
  // would silently drop any text after the last match rather than
  // interleaving it -- walk matches explicitly instead. Clone the shared
  // /g regex per aiosAdapter.ts's own documented convention: exec() is
  // stateful via lastIndex, and the module-level constant is reused
  // elsewhere.
  const re = new RegExp(BACKEND_REDACTION_MARKER_RE.source, 'g');
  const out = [];
  let lastIndex = 0;
  let match;
  let key = 0;
  while ((match = re.exec(value)) !== null) {
    if (match.index > lastIndex) out.push(value.slice(lastIndex, match.index));
    out.push(
      <span key={key++} className="gagos-redaction" title="Withheld by privacy policy">
        restricted
      </span>,
    );
    lastIndex = match.index + match[0].length;
  }
  if (out.length === 0) return value;
  if (lastIndex < value.length) out.push(value.slice(lastIndex));
  return out;
}

function SendIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <line x1="22" y1="2" x2="11" y2="13" />
      <polygon points="22 2 15 22 11 13 2 9 22 2" />
    </svg>
  );
}

function StopIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <rect x="4" y="4" width="16" height="16" rx="2" />
    </svg>
  );
}

function MicIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
      <line x1="12" y1="19" x2="12" y2="23" />
      <line x1="8" y1="23" x2="16" y2="23" />
    </svg>
  );
}

function SpeakerIcon({ muted }) {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
      {muted ? (
        <>
          <line x1="22" y1="9" x2="16" y2="15" />
          <line x1="16" y1="9" x2="22" y2="15" />
        </>
      ) : (
        <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
      )}
    </svg>
  );
}

/** Organ 30: the deterministic classify_human_state() guess, always visible
 *  and always correctable -- never gates or authorizes anything (the backend
 *  pins grants_authority: false on every hypothesis). A quiet, closable hint
 *  under the operator's own message, not a modal or an interruption. */
const HUMAN_STATE_LABELS = {
  frustrated: 'frustrated',
  rushed: 'in a hurry',
  decisive: 'decisive',
  uncertain: 'unsure',
  exploratory: 'exploring',
  neutral: 'neutral',
};

function HumanStateHint({ humanState, open, onToggle, onCorrect }) {
  if (!humanState) return null;
  if (humanState.corrected) {
    return (
      <span className="gagos-humanstate gagos-humanstate--noted" aria-live="polite">
        noted
      </span>
    );
  }
  return (
    <span className="gagos-humanstate">
      <button
        type="button"
        className="gagos-humanstate__toggle"
        onClick={onToggle}
        aria-expanded={open}
        aria-label={`Sensed: ${HUMAN_STATE_LABELS[humanState.state] || humanState.state}. Correct this.`}
      >
        sensed: {HUMAN_STATE_LABELS[humanState.state] || humanState.state}
        <span className="gagos-humanstate__edit" aria-hidden="true">
          {' '}
          · not quite?
        </span>
      </button>
      {open ? (
        <span className="gagos-humanstate__picker" role="group" aria-label="Correct the sensed state">
          {Object.keys(HUMAN_STATE_LABELS).map((state) => (
            <button
              key={state}
              type="button"
              className="gagos-humanstate__option"
              disabled={state === humanState.state}
              onClick={() => onCorrect(state)}
            >
              {HUMAN_STATE_LABELS[state]}
            </button>
          ))}
        </span>
      ) : null}
    </span>
  );
}

/**
 * The chat brain the expert toggle cycles through (2026-11-03: the operator's
 * own plans at the counter). Local is the laptop's model; Auto lets GAGOS route
 * by his cloud tasks (reasoning and coding may use his plans); Sonnet and GPT
 * are his plans, chosen outright. Gemini left the cycle: no Gemini key is held.
 */
const CHAT_MODELS = [
  { id: undefined, label: 'LOCAL', name: 'Local (Ollama)' },
  { id: 'auto', label: 'AUTO', name: 'Auto (your routing rules)' },
  { id: 'plan.claude-sonnet-5-5', label: 'SONNET', name: 'Claude Sonnet (your plan)' },
  { id: 'plan.gpt-6.1-sol', label: 'GPT', name: 'GPT-6.1 sol (your plan)' },
];

function chatModelEntry(id) {
  return CHAT_MODELS.find((m) => m.id === id) || CHAT_MODELS[0];
}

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

      <section className="gagos-chat" aria-label="Conversation">
        <div id="gagos-chat-context" className="gagos-chat__context" ref={chatContextRef} onScroll={onChatContextScroll}>
          {emergencyStopped ? (
            <p id="gagos-stop-request-hold" className="gagos-voice-note">
              Emergency stop is engaged. New requests cannot be sent; your draft is kept. Use the emergency stop control to clear it, then send explicitly.
            </p>
          ) : null}
          {!showWelcomeBeforeVoiceStatus ? voiceStatusNode : null}
          {!showWelcomeBeforeVoiceStatus ? voiceDetailsNode : null}
          {listening && <button type="button" onClick={stopMic}>Stop microphone</button>}
          {messages.length === 0 && !busy ? (
            <div className="gagos-welcome" role="group" aria-label="Getting started with GAGOS">
              <p className="gagos-welcome__eyebrow">{listening ? 'Microphone capturing' : 'Begin a conversation'}</p>
              <p className="gagos-welcome__greeting">
                I'm <span className="gagos-welcome__name">GAGOS</span>. What would you like to get done?
              </p>
              {experienceMode === 'beginner' ? (
                <p className="gagos-welcome__guidance">
                  Say it, type it, or choose an example. I explain first and ask before I act.
                </p>
              ) : null}
              {experienceMode === 'beginner' ? (
                <StarterPaths onChoose={(text) => { setDraft(text); inputRef.current?.focus(); }} />
              ) : (
                <div className="gagos-starters" role="list" aria-label="Suggested prompts">
                  {[
                    'What can you help me with?',
                    'Summarise this project',
                    'Find bugs in my code',
                    'Explain how this works',
                  ].map((text) => (
                    <button
                      key={text}
                      className="gagos-starter"
                      role="listitem"
                      onClick={() => { setDraft(text); inputRef.current?.focus(); }}
                    >
                      {text}
                    </button>
                  ))}
                </div>
              )}
              {integrated && experienceMode === 'beginner' ? <BootstrapReadiness /> : null}
            </div>
          ) : null}
          {showWelcomeBeforeVoiceStatus ? voiceStatusNode : null}
          {showWelcomeBeforeVoiceStatus ? voiceDetailsNode : null}

          <div className="gagos-thread" role="log" aria-label="Conversation with GAGOS" aria-busy={messages.some(message => message.streaming)} tabIndex={0}>
            {messages.map((m, i) => {
              const depth = messages.length - 1 - i;
              const streaming = m.role === 'gagos' && Boolean(m.streaming);
              const localRequestToEdit = m.localRequestToEdit || (m.retryLocalOnly ? m.retry : undefined);
              return (
                <div
                  key={m.id}
                  className={`gagos-msg gagos-msg--${m.role}${depth === 0 ? ' is-latest' : ''}`}
                  style={{ '--depth': depth }}
                >
                  <span className="gagos-sr-only">{m.role === 'gagos' ? 'GAGOS: ' : 'You: '}</span>
                  <span className="gagos-msg__node" aria-hidden="true" />
                  {m.role === 'gagos' && !m.text
                    ? <span className="gagos-typing"><i /><i /><i /></span>
                    : <span className="gagos-msg__text">
                        {m.interruptedReply ? (
                          <span className="gagos-msg__interrupted">
                            <strong>Partial reply</strong>
                            <span>{renderWithRedactionChips(sanitizeToText(m.interruptedReply))}</span>
                          </span>
                        ) : null}
                        {renderWithRedactionChips(sanitizeToText(m.text))}
                        {streaming ? <span className="gagos-caret" aria-hidden="true" /> : null}
                        {m.localModel ? <span className="gagos-msg__model">Local model used · {m.localModel}</span> : null}
                        {m.retry || localRequestToEdit || m.checkLocalWorkSetup || m.reauthenticationRequired || m.operatorSessionRequired ? (
                          <span className="gagos-retry-actions">
                            {m.checkLocalWorkSetup ? <LocalWorkSetupCheck /> : null}
                            {m.reauthenticationRequired || m.operatorSessionRequired ? (
                              <button type="button" className="gagos-retry" aria-haspopup="dialog" onClick={(event) => {
                                bondRecoveryTrigger.current = event.currentTarget;
                                if (guided) onExperienceModeChange('expert');
                                setBondOpen(m.operatorSessionRequired ? 'sign-in' : 'account');
                              }}>{m.operatorSessionRequired ? 'Sign in again' : 'Open Sovereign Bond'}</button>
                            ) : null}
                            {m.retry ? (
                              <button type="button" className="gagos-retry" onClick={() => submit(m.retry, { localOnly: m.retryLocalOnly })} disabled={emergencyStopped || busy} aria-label={`Retry: ${m.retry.slice(0, 40)}`}>
                                Retry
                              </button>
                            ) : null}
                            {localRequestToEdit ? (
                              <button type="button" className="gagos-retry" disabled={busy || Boolean(draft)}
                                title={draft ? 'Clear the composer before restoring this request.' : undefined}
                                aria-label={`Edit ${m.retry ? 'failed' : 'original'} request: ${localRequestToEdit.slice(0, 40)}`}
                                onClick={() => editLocalRequest(localRequestToEdit)}>Edit request</button>
                            ) : null}
                          </span>
                        ) : null}
                      </span>}
                  {m.role === 'user' && m.humanState ? (
                    <HumanStateHint
                      humanState={m.humanState}
                      open={openHumanStateMsgId === m.id}
                      onToggle={() => setOpenHumanStateMsgId((prev) => (prev === m.id ? null : m.id))}
                      onCorrect={(state) => {
                        setOpenHumanStateMsgId(null);
                        void correctMessageHumanState(m.id, state);
                      }}
                    />
                  ) : null}
                </div>
              );
            })}
          </div>

          {showThinkingEcho || showReplyingEcho ? (
            <div className="gagos-thinking-echo" aria-hidden="true">
              <span className="gagos-thinking-echo__label">{showReplyingEcho ? 'replying…' : 'thinking…'}</span>
              <span className="gagos-typing"><i /><i /><i /></span>
            </div>
          ) : null}
          {reflexActive && busy ? (
            <div className="gagos-reflex-echo" role="status">
              {guided ? 'Using a verified routine.' : 'Used a verified routine. No model call.'}
            </div>
          ) : null}

          {receipt ? (
            <ReceiptCard
              receipt={receipt}
              host={receiptHost}
              onRootChange={bindReceiptRoot}
              onReview={reviewReceiptTarget}
              onCheck={() => {
                // Commit the restored reader and its normal heading-focus
                // effect before this explicit composer action. No delayed
                // focus race, new submission or competing workspace owner.
                flushSync(() => {
                  reviewReceiptTarget();
                  setDraft(`Run a check for ${receipt.target}.`);
                });
                inputRef.current?.focus();
              }}
              onDiscard={() => {
                const id = receipt.targetTabId;
                const current = getTabStoreSnapshot();
                if (id && current.recoverableTabs?.some((tab) => tab.id === id)) {
                  pushMessage('gagos', 'This result is already closed. Reopen it from Recent activity. No project files were deleted.');
                  return;
                }
                if (!id || !current.tabs.some((tab) => tab.id === id && tab.kind === 'content')) {
                  pushMessage('gagos', 'No result is available to close. The receipt remains available; no project files were deleted.');
                  return;
                }
                if (!beginRetractingMaterializedTab(id)) {
                  pushMessage('gagos', 'Kept this result open because session-only recovery is full or this result is too large. Use Recent activity to forget a closed result, or keep this result open. No project files were deleted.');
                  return;
                }
                workTabIdsRef.current = workTabIdsRef.current.filter((tabId) => tabId !== id);
                pushMessage('gagos', getTabStoreSnapshot().recoverableTabs?.some((tab) => tab.id === id)
                  ? 'Closed this result. Reopen it from Recent activity. The receipt remains available; no project files were deleted.'
                  : 'Closed the work surface. No generated result was available to retain. The receipt remains available; no project files were deleted.');
              }}
              primaryDisabled={Boolean(receipt.localRequestToEdit) && (busy || Boolean(draft))}
              onPrimary={() => {
                if (receipt.localRequestToEdit) editLocalRequest(receipt.localRequestToEdit);
                else inputRef.current?.focus();
              }}
            />
          ) : null}
        </div>

        <div className="gagos-draft-route" hidden={!showDraftRoute && !waitingForWork}>
          {waitingForWork
            ? <p id={draftRouteId}>{waitingForWork}</p>
            : localWorkDraft
            ? <LocalWorkRouteStatus id={draftRouteId} />
            : <p id={draftRouteId} role="status">{draftRoute}</p>}
          {workDraft ? (
            <button type="button" className="gagos-local-work" aria-label="Local-only Work" aria-pressed={localWorkDraft}
              onClick={() => {
                const next = !localWorkDraft;
                setDraftLocalOnly(next);
                setLocalWork(next);
                try { localStorage.setItem('gagos-work-local-only', String(next)); } catch { /* storage blocked */ }
                if (!next && !workIntent) inputRef.current?.focus();
              }}>Local only</button>
          ) : null}
        </div>
        <div
          className={`gagos-bar intent-${intentHint}${dock.active ? ' is-active' : ''}${dock.minimized ? ' is-minimized' : ''}`}
          style={{ '--dock-intensity': dock.intensity }}
        >
          <span className="gagos-intent" aria-hidden="true">
            {intentHint === 'code' && '</>'}
            {intentHint === 'browse' && '🌐'}
            {intentHint === 'swarm' && '◫'}
            {intentHint === 'command' && '$'}
          </span>
          <input
            ref={inputRef}
            className={`gagos-input${transcriptPending ? ' has-transcript' : ''}`}
            type="text"
            value={draft}
            placeholder={listening ? 'listening…' : showHint ? EXAMPLE_DIRECTIVE : 'talk to GAGOS…'}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            onChange={(e) => { setDraft(e.target.value); setTranscriptPending(false); }}
            onAnimationEnd={() => setTranscriptPending(false)}
            onKeyDown={(e) => {
              // Enter and Escape belong to the active input method until it finishes.
              if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return;
              if (e.key === 'Enter') { e.preventDefault(); setTranscriptPending(false); void submit(draft); }
              else if (e.key === 'Escape') {
                if (listening) { stopMic(); }
                else if (draft) { setDraft(''); setTranscriptPending(false); }
                else { inputRef.current?.blur(); }
              }
            }}
            aria-label="Talk to GAGOS"
            aria-describedby={emergencyStopped ? 'gagos-stop-request-hold' : showDraftRoute ? draftRouteId : undefined}
          />
          <div className="gagos-bar__accessories" onFocusCapture={revealAccessoryFocus}>
          {emergencyStopped ? (
            <span className="gagos-voice-note" aria-hidden="true">Stopped · draft kept</span>
          ) : null}
          {integrated && guided && recentWorkAvailable && <button
            type="button"
            className="gagos-btn gagos-recent"
            aria-label="Recent activity"
            title="Review open work or reopen closed work in Recent activity"
            onClick={() => openWorkspacePanel('history', 'Recent activity')}
          >Recent</button>}
          {voiceSupported || backendVoice.stt ? (
            <button
              type="button"
              className={`gagos-btn gagos-mic ${listening ? 'is-listening' : ''}`}
              style={{ '--mic-level': micLevel }}
              disabled={busy}
              aria-disabled={busy}
              aria-pressed={listening}
              onPointerDown={(e) => { e.preventDefault(); startMic(); }}
              onPointerUp={(e) => { e.preventDefault(); stopMic(); }}
              onPointerLeave={(e) => { e.preventDefault(); stopMic(); }}
              onPointerCancel={stopMic}
              onKeyDown={(e) => {
                if (e.repeat || busy) return;
                if (e.key === ' ' || e.key === 'Enter') {
                  e.preventDefault();
                  startMic();
                }
              }}
              onKeyUp={(e) => {
                if (e.key === ' ' || e.key === 'Enter') {
                  e.preventDefault();
                  stopMic();
                }
              }}
              aria-label="Hold to speak to GAGOS"
              title="Hold to speak"
            >
              <MicIcon />
            </button>
          ) : null}
          {voice.supported ? (
            <button
              type="button"
              className={`gagos-btn gagos-speaker ${voice.muted ? 'is-muted' : ''} ${voice.speaking ? 'is-speaking' : ''}`}
              onClick={() => {
                if (voice.speaking) interruptSpeech();
                else setVoiceSpeakMuted(!voice.muted);
              }}
              aria-pressed={voice.muted}
              aria-label={voice.speaking ? 'Interrupt speech' : voice.muted ? 'Unmute GAGOS voice' : 'Mute GAGOS voice'}
              title={voice.speaking ? 'Tap to interrupt' : voice.muted ? 'Unmute voice' : 'Mute voice'}
            >
              <SpeakerIcon muted={voice.muted} />
            </button>
          ) : null}
          {voiceSupported ? (
            <button
              type="button"
              className="gagos-btn gagos-lang"
              onClick={cycleVoiceLang}
              aria-label={`Voice language: ${voiceLang === 'en-IN' ? 'English' : 'Hindi'}. Click to switch.`}
              title={voiceLang === 'en-IN' ? 'Switch to Hindi' : 'Switch to English'}
            >
              {voiceLang === 'en-IN' ? 'EN' : 'HI'}
            </button>
          ) : null}
          {!guided ? (
            <>
              <button
                type="button"
                className="gagos-btn gagos-model gagos-expert-only"
                onClick={cycleChatModel}
                aria-label={`Chat model: ${chatModel.name}. Click to switch to ${nextChatModel.name}.`}
                title={`Switch chat to ${nextChatModel.name}.`}
              >
                Chat: {chatModel.label}
              </button>
              <button
                type="button"
                className={`gagos-btn gagos-swarm gagos-expert-only ${swarmOn ? 'is-on' : ''}`}
                onClick={() => {
                  setSwarmOn((prev) => {
                    const next = !prev;
                    setSwarmMode(next);
                    return next;
                  });
                }}
                aria-pressed={swarmOn}
                aria-label={
                  swarmOn
                    ? 'Swarm mode on: directives decompose across an ephemeral worker colony. Click to disable.'
                    : 'Swarm mode off. Click to run directives as an ephemeral worker swarm.'
                }
                title={swarmOn ? 'Swarm mode ON' : 'Run as swarm'}
              >
                SWARM
              </button>
            </>
          ) : null}
          </div>
          <button
            type="button"
            ref={sendButtonRef}
            className={`gagos-btn gagos-send ${busy ? 'is-busy' : ''}`}
            onClick={() => { if (busy) stopTurn(); else void submit(draft); }}
            disabled={Boolean(stopStatus) || (!canSend && !busy)}
            aria-disabled={Boolean(stopStatus) || (!canSend && !busy)}
            aria-busy={busy}
            aria-label={stopStatus === 'stopping' ? 'Stopping' : (busy ? 'Stop' : 'Send')}
            aria-describedby={showDraftRoute || waitingForWork ? draftRouteId : undefined}
          >
            {busy ? <StopIcon /> : <SendIcon />}
          </button>
        </div>

        {messages.length === 0 && !busy ? (
          <>
            {!onboarded ? (
              <div className="gagos-coach" role="dialog" aria-label="Getting started">
                {deriveCoachCards(milestones, guided).map((text, i) => (
                  <div key={i} className="gagos-coach__card">
                    <p>{text}</p>
                  </div>
                ))}
                <div className="gagos-coach__actions">
                  <span />
                  <button type="button" className="gagos-coach__primary" onClick={finishOnboarding}>
                    Got it
                  </button>
                </div>
              </div>
            ) : null}
            {showHint && !guided ? (
              <div className="gagos-hint" role="note" aria-label="Onboarding hint">
                <span className="gagos-hint__text">▣ ORGANS · forge (Ctrl+`)</span>
                <button
                  type="button"
                  className="gagos-hint__dismiss"
                  onClick={dismissHint}
                  aria-label="Dismiss onboarding hint"
                  title="Dismiss onboarding hint"
                >
                  ×
                </button>
              </div>
            ) : null}
          </>
        ) : null}
      </section>
    </div>
  );
}
