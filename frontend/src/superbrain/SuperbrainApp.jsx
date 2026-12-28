/** One operational shell, one conversation owner, and the preserved connected organism. */
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import GagosChrome from '../workbench/GagosChrome';
import { LivingWorkspaceShell } from '../livingMirror/LivingWorkspaceShell';
import { installKeyboardViewportTracking } from '../livingMirror/keyboardViewport';
import { installWorkspaceDockTracking } from '../livingMirror/workspaceDock';
import { captureCompactControlFocus, restoreCompactControlFocus } from '../livingMirror/compactChromeFocus';
import { readExperienceMode, writeExperienceMode } from '../livingMirror/experienceMode';
import { isWorkspacePanelVisible } from '../livingMirror/experience/workspaceVisibility';
import { useBeingPresentation } from '../livingMirror/being/useBeingPresentation';
import { beingStatusText } from '../livingMirror/being/presentationFromStores';
import { derivePhysicalSnapshot } from '../livingMirror/being/physicalSnapshot';
import { WorkspaceConnectionOverlay } from '../livingMirror/being/WorkspaceConnectionOverlay';
import { createContextRecoveryTracker } from '../livingMirror/observability/contextRecovery';
import { createMirrorReconnectTracker, recordFrontendMetric, startRafIntervalSampler } from '../livingMirror/observability/frontendMetrics';
import { useBeingRestViewport, useBesideViewport } from '../livingMirror/beingRest';
import { WorkBesideContext, roomWidth } from '../livingMirror/besideWork';
import { RestMenu } from '../livingMirror/RestMenu';
import { RestSlotsContext } from '../livingMirror/restSlots';
import { RendererFallbackNotice } from '../livingMirror/RendererFallbackNotice';
import { RendererFailureBoundary } from '../livingMirror/RendererFailureBoundary';
import { SceneReadinessNotice } from '../livingMirror/SceneReadinessNotice';
import {
  rendererFallbackVisible,
  setRendererFallbackPresentation,
  useRendererFallbackPresentation,
} from '../livingMirror/rendererFallbackPresentation';
import { startMirrorClient, stopMirrorClient } from './lib/aiosMirror';
import { useTabStore } from './lib/tabStore';
import { useMirrorStore } from './lib/mirrorStore';
import { subscribeSovereignStatus } from './lib/sovereignIdentity';
import { QualityTierProvider } from './components/QualityTierProvider';
import './superbrain.css';
import './superbrain.panels.css';
import '../livingMirror/compactWorkingChrome.css';

function createOrganismScene() {
  return lazy(() => import('../workbench/OrganismScene'));
}

/** A lost picture is drawn anew after this long: soon at first, then less and less often. */
const RETURNS_AFTER_MS = [1500, 5000, 15000, 30000];
/** A picture that held this long was not lost for the same reason as the one before. */
const HELD_MS = 120000;

export default function SuperbrainApp({ isolatedFixture = false } = {}) {
  // Preference lifetime belongs to the app, not a replaceable GL context.
  return <QualityTierProvider><SuperbrainAppContent isolatedFixture={import.meta.env.DEV && isolatedFixture} /></QualityTierProvider>;
}

function SuperbrainAppContent({ isolatedFixture }) {
  const [booted, setBooted] = useState(false);
  const [experienceMode, setExperienceMode] = useState(() => readExperienceMode());
  const [inputAttentionActive, setInputAttentionActive] = useState(false);
  const [beingFocused, setBeingFocused] = useState(false);
  const [canvasContextLost, setCanvasContextLost] = useState(false);
  const [rendererRestartKey, setRendererRestartKey] = useState(0);
  const [OrganismScene, setOrganismScene] = useState(createOrganismScene);
  const [sceneHost, setSceneHost] = useState(null);
  const stageRef = useRef(null);
  const [compactViewport, setCompactViewport] = useState(() => typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 767px)').matches);
  const [compactControlsHost, setCompactControlsHost] = useState(null);
  const [accountControlsHost, setAccountControlsHost] = useState(null);
  const snapshot = useTabStore();
  const being = useBeingPresentation();
  const physical = useMemo(() => derivePhysicalSnapshot(being), [being]);
  const rendererFallback = useRendererFallbackPresentation();
  const measuredAttentionRef = useRef(null);
  const canvasContextLostRef = useRef(false);
  const appRootRef = useRef(null);
  const compactControlFocusRef = useRef(null);
  const lastCompactControlFocusRef = useRef(null);
  const conversationInputRef = useRef(null);
  const workspaceConnectionRef = useRef(null);
  // One renderer-local measured target shared with its existing connection.
  // It carries no user text, task activity, capability or authority.
  const attentionTargetRef = useRef(null);
  const working = snapshot.panels?.some((p) => p.id === snapshot.focusId && p.open && isWorkspacePanelVisible(p, experienceMode))
    || snapshot.tabs.some((t) => t.id === snapshot.focusId && t.kind === 'content' && t.lifecycle !== 'retracting');
  const compactWorking = compactViewport && working;
  // At rest the bottom is one line; its other controls wait in one menu (RestMenu).
  // Beside the conversation there is room for work on a wide window: the page stays as it
  // is at rest, and only the being moves over (livingMirror.beside.css).
  const beside = useBesideViewport() && working;
  const inItsPlace = working && !beside;
  const restingFace = useBeingRestViewport() && !inItsPlace;
  const [restSlots, setRestSlots] = useState(null);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const query = window.matchMedia('(max-width: 767px)');
    let previous = query.matches;
    const sync = () => {
      if (query.matches !== previous) compactControlFocusRef.current = captureCompactControlFocus(appRootRef.current, lastCompactControlFocusRef.current);
      previous = query.matches;
      setCompactViewport(query.matches);
    };
    const clearLastFocus = () => { lastCompactControlFocusRef.current = null; };
    const ownerDocument = appRootRef.current?.ownerDocument;
    // CSS can move focus to BODY before the media callback. Preserve only
    // the still-owned, now-hidden control; explicit other focus clears it.
    const rememberFocus = () => { lastCompactControlFocusRef.current = captureCompactControlFocus(appRootRef.current, lastCompactControlFocusRef.current); };
    const clearPointerAway = (event) => {
      if (!(event.target instanceof Node) || !lastCompactControlFocusRef.current?.previous.contains(event.target)) clearLastFocus();
    };
    sync(); query.addEventListener('change', sync);
    window.addEventListener('blur', clearLastFocus);
    ownerDocument?.addEventListener('pointerdown', clearPointerAway, true);
    ownerDocument?.addEventListener('focusin', rememberFocus, true);
    return () => {
      query.removeEventListener('change', sync);
      window.removeEventListener('blur', clearLastFocus);
      ownerDocument?.removeEventListener('pointerdown', clearPointerAway, true);
      ownerDocument?.removeEventListener('focusin', rememberFocus, true);
      clearLastFocus();
    };
  }, []);
  useLayoutEffect(() => {
    // Portal destinations settle in a second commit on folding. Wait for the
    // actual slot; otherwise diagnostics would be focused before moving again.
    if (!compactControlFocusRef.current || (compactWorking && !compactControlsHost)
      || (compactViewport && compactControlFocusRef.current.key === 'account' && !accountControlsHost)) return;
    restoreCompactControlFocus(appRootRef.current, compactControlFocusRef.current);
    compactControlFocusRef.current = null;
  }, [compactWorking, compactControlsHost, compactViewport, accountControlsHost]);
  const handleBootComplete = useCallback(() => setBooted(true), []);
  const handleExperienceModeChange = useCallback((nextMode) => {
    writeExperienceMode(nextMode);
    setExperienceMode(nextMode);
  }, []);
  const handleInputAttentionChange = useCallback((active) => {
    setInputAttentionActive(active === true);
    // Do not replay an arrival overlay over a person already using controls.
    if (active === true) setBooted(true);
  }, []);
  const handleReturnToConversation = useCallback(() => {
    conversationInputRef.current?.focus({ preventScroll: true });
  }, []);
  const handleSceneRetry = useCallback(() => {
    // React.lazy retains a rejected import. Replace only that resource and
    // its visual boundary; the shell, draft, decisions and quality owner stay.
    setOrganismScene(createOrganismScene);
    setRendererRestartKey((key) => key + 1);
  }, []);
  const handleRendererRetry = useCallback(() => {
    if (canvasContextLostRef.current) {
      // A lost context can make the managed post-processing boundary fail
      // before the browser emits restoration. Unmount the old canvas before
      // remounting a fresh one; the shell remains usable throughout.
      canvasContextLostRef.current = false;
      setCanvasContextLost(false);
      setRendererRestartKey((key) => key + 1);
      setRendererFallbackPresentation(false);
      return;
    }
    const managedRetry = document.querySelector('.webgl-fallback button');
    if (managedRetry instanceof HTMLButtonElement) {
      managedRetry.click();
      return;
    }
    // A fresh visual mount re-probes capability without discarding a draft.
    // Continued failure stays an honest fallback, never a recovery claim.
    handleSceneRetry();
  }, [handleSceneRetry]);
  // A lost picture comes back by itself. The canvas had a healing of its own, but this
  // app takes the whole scene away at the first sign of a loss, so it never got its turn
  // and the being stayed gone until somebody pressed Retry (2026-12-27).
  const lossesRef = useRef({ count: 0, at: 0 });
  useEffect(() => {
    if (!rendererFallback) return undefined;
    const losses = lossesRef.current;
    const now = performance.now();
    losses.count = losses.count > 0 && now - losses.at < HELD_MS ? losses.count + 1 : 1;
    losses.at = now;
    // Lost again and again it is not a passing thing: the button stays, the page rests.
    if (losses.count > RETURNS_AFTER_MS.length) return undefined;
    const timer = window.setTimeout(handleRendererRetry, RETURNS_AFTER_MS[losses.count - 1]);
    return () => window.clearTimeout(timer);
  }, [rendererFallback, handleRendererRetry]);
  useEffect(() => {
    const root = appRootRef.current;
    if (!root) return undefined;
    const stopKeyboardTracking = installKeyboardViewportTracking(root);
    const stopWorkspaceDockTracking = installWorkspaceDockTracking(root);
    return () => {
      stopKeyboardTracking();
      stopWorkspaceDockTracking();
    };
  }, []);
  useEffect(() => {
    const startedAt = performance.now();
    let inputReady = false;
    let frame = 0;
    const findInput = () => {
      if (inputReady) return;
      const input = document.querySelector('[aria-label="Talk to GAGOS"]');
      const stop = appRootRef.current?.querySelector('.lm-stop__engage');
      if (input && stop) {
        inputReady = true;
        recordFrontendMetric('boot-to-input-ready', performance.now() - startedAt);
        // Local DOM readiness is independent of a rendered being or backend
        // status. The external loader also reads this marker if installed late.
        appRootRef.current?.setAttribute('data-controls-ready', 'true');
        window.dispatchEvent(new CustomEvent('gagos:controls-ready'));
        return;
      }
      frame = window.requestAnimationFrame(findInput);
    };
    frame = window.requestAnimationFrame(findInput);
    const organismReady = () => recordFrontendMetric('3d-initialization', performance.now() - startedAt);
    window.addEventListener('gagos:ready', organismReady, { once: true });
    const stopRafIntervalSampler = startRafIntervalSampler();
    const trackMirrorReconnect = createMirrorReconnectTracker();
    const unsubscribeMirror = useMirrorStore.subscribe((state, previous) => {
      trackMirrorReconnect(state, previous);
    });
    const contextTracker = createContextRecoveryTracker();
    let boundCanvas = null;
    let lostCanvas = null;
    const syncRendererFallback = () => {
      setRendererFallbackPresentation(canvasContextLostRef.current || rendererFallbackVisible());
    };
    const handleCanvasContextLost = () => {
      lostCanvas = boundCanvas;
      canvasContextLostRef.current = true;
      setCanvasContextLost(true);
      contextTracker.handleLost();
      syncRendererFallback();
    };
    const handleCanvasContextRestored = () => {
      lostCanvas = null;
      canvasContextLostRef.current = false;
      setCanvasContextLost(false);
      contextTracker.handleRestored();
      syncRendererFallback();
    };
    const handleOrganismCanvasReady = (event) => {
      const readyCanvas = event.detail?.canvas;
      if (lostCanvas && readyCanvas instanceof HTMLCanvasElement && readyCanvas !== lostCanvas) {
        contextTracker.handleRestored();
        lostCanvas = null;
      }
    };
    window.addEventListener('gagos:ready', handleOrganismCanvasReady);
    const bindCanvas = () => {
      const canvas = document.querySelector('.scene-layer canvas');
      if (!(canvas instanceof HTMLCanvasElement) || canvas === boundCanvas) return;
      if (boundCanvas) {
        boundCanvas.removeEventListener('webglcontextlost', handleCanvasContextLost);
        boundCanvas.removeEventListener('webglcontextrestored', handleCanvasContextRestored);
      }
      boundCanvas = canvas;
      boundCanvas.addEventListener('webglcontextlost', handleCanvasContextLost);
      boundCanvas.addEventListener('webglcontextrestored', handleCanvasContextRestored);
    };
    syncRendererFallback();
    bindCanvas();
    const canvasObserver = typeof MutationObserver === 'function'
      ? new MutationObserver(() => {
        syncRendererFallback();
        bindCanvas();
      })
      : null;
    canvasObserver?.observe(document.body, { childList: true, subtree: true });
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener('gagos:ready', organismReady);
      window.removeEventListener('gagos:ready', handleOrganismCanvasReady);
      stopRafIntervalSampler();
      unsubscribeMirror();
      canvasObserver?.disconnect();
      if (boundCanvas) {
        boundCanvas.removeEventListener('webglcontextlost', handleCanvasContextLost);
        boundCanvas.removeEventListener('webglcontextrestored', handleCanvasContextRestored);
      }
      canvasContextLostRef.current = false;
      setRendererFallbackPresentation(false);
    };
  }, []);
  useEffect(() => {
    const attention = snapshot.attention;
    if (!working || !attention || measuredAttentionRef.current === attention.startedAt) return;
    measuredAttentionRef.current = attention.startedAt;
    recordFrontendMetric('workspace-materialization', Math.max(0, performance.now() - attention.startedAt));
  }, [snapshot.attention, working]);
  useEffect(() => {
    if (isolatedFixture) {
      // The development journey owns a fenced, synthetic transport with no operator identity.
      void startMirrorClient();
      return stopMirrorClient;
    }
    /** @type {string | null | undefined} */
    let operatorId;
    const unsubscribe = subscribeSovereignStatus((identity) => {
      if (identity.measured !== 'measured' && !operatorId) return;
      const nextOperator = identity.measured === 'measured' && identity.sessionActive ? identity.operatorId : null;
      if (nextOperator === operatorId) return;
      if (operatorId) stopMirrorClient();
      operatorId = nextOperator;
      useMirrorStore.setState({
        ...useMirrorStore.getInitialState(),
        projection: operatorId ? 'unknown' : 'unavailable',
      }, true);
      if (operatorId) void startMirrorClient();
    });
    return () => {
      unsubscribe();
      stopMirrorClient();
    };
  }, [isolatedFixture]);
  return <WorkBesideContext.Provider value={beside}><RestSlotsContext.Provider value={restSlots}><div
    ref={appRootRef}
    className={`lm-app${compactWorking ? ' lm-compact-working-chrome' : ''}`}
    style={compactWorking ? { '--lm-active-presence-top': 'calc(64px + var(--lm-safe-area-top))' } : undefined}
    data-working={inItsPlace ? 'true' : 'false'}
    data-work={beside ? 'beside' : undefined}
    data-room={beside ? roomWidth(snapshot.panels?.find((p) => p.id === snapshot.focusId)?.kind) : undefined}
    data-experience-mode={experienceMode}
    data-being-phase={being.phase}
    data-being-task-state={being.taskState}
    data-being-coherence={being.coherence}
    data-being-motion={being.motion}
    data-being-attention={being.attention}
    data-being-focus={beingFocused ? 'true' : 'false'}
  >
    <div className="lm-being-status" role="status" aria-live="polite" aria-atomic="true">{beingStatusText(being)}</div>
    <RendererFallbackNotice visible={rendererFallback} onRetry={handleRendererRetry} />
    <div className="lm-scene" ref={setSceneHost} aria-hidden="true" />
    <div className="lm-stage" ref={stageRef}>{canvasContextLost ? null : (
      <RendererFailureBoundary key={rendererRestartKey} onRetry={handleSceneRetry}>
        <Suspense fallback={<SceneReadinessNotice host={sceneHost} stageRef={stageRef} />}>
          <OrganismScene booted={booted} onBootComplete={handleBootComplete}
            physical={physical} being={being} snapshot={snapshot} inputAttentionActive={inputAttentionActive}
            attentionTargetRef={attentionTargetRef} workspaceConnectionRef={workspaceConnectionRef} />
          <SceneReadinessNotice host={sceneHost} stageRef={stageRef} />
        </Suspense>
      </RendererFailureBoundary>
    )}</div>
    <WorkspaceConnectionOverlay overlayRef={workspaceConnectionRef} />
    <main aria-label="GAGOS conversation"><GagosChrome
      integrated
      experienceMode={experienceMode}
      onExperienceModeChange={handleExperienceModeChange}
      onInputAttentionChange={handleInputAttentionChange}
      conversationInputRef={conversationInputRef}
      beingFocused={beingFocused}
      onBeingFocusChange={setBeingFocused}
      compactWorkingChrome={compactWorking}
      onCompactControlsHost={setCompactControlsHost}
      accountControlsHost={compactViewport ? accountControlsHost : null}
    /></main>
    <LivingWorkspaceShell experienceMode={experienceMode} onReturnToConversation={handleReturnToConversation}
      compactWorkingChrome
      onPhoneAccountHost={compactViewport ? setAccountControlsHost : undefined}
      compactControlsHost={compactWorking ? compactControlsHost : null} />
    {restingFace ? <RestMenu onSlots={setRestSlots} /> : null}
  </div></RestSlotsContext.Provider></WorkBesideContext.Provider>;
}
