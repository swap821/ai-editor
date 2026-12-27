'use client';
import { subscribeCognition } from '@/lib/cognitionBus';

import { Suspense, useCallback, useState, useRef, useEffect, useMemo, type ReactNode, type MutableRefObject } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { POST_FX, CAMERA } from '@/lib/constants';
import { WebGLErrorBoundary, WebGLFallback } from './WebGLErrorBoundary';
import CortexEngine from '../../core/CortexEngine';
import type { PhysicalBodyProjection } from '../../lib/bodyPosture';
import type { WorkPlaneAttentionTarget } from '../../lib/brainAttentionPosture';
import { type BrainSurface, type SkyMode } from './SuperbrainScene';
import type { CognitiveMode } from '@/lib/cognitiveMode';
import {
  QualityTierBoundary,
  useQualityTier,
} from '@/components/QualityTierProvider';
import TierGovernor from './TierGovernor';
import RenderFrameLoop from './RenderFrameLoop';
import { useFeatureGate } from '../../core/Performance/FeatureGate';
import { TIER_DPR } from '@/lib/perfBudget';
import { startAiosPolling } from '@/lib/aiosAdapter';
import { installRendererShaderFailure } from '../../lib/rendererShaderFailure';
import '../../lib/cloudsIgnoreTheMouse';

import {
  notifyDirective,
  tickLifecycle,
} from '@/lib/lifecycleStateMachine';

/** Boot handoff: fire `gagos:ready` ONCE the scene is actually rendering (the
 *  first frame after Suspense resolves = shaders warming, GLB landed), so the
 *  index.html boot loader dismisses precisely when the being is up — not on a
 *  guessed timer that fires before the heavy 3D is ready. One extra rAF so the
 *  frame has painted before the crossfade. Pure additive signal: no render. */
function ReadySignal({ generation }: { generation: { active: boolean } }) {
  const fired = useRef(false);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);
  useFrame((state) => {
    if (fired.current || !generation.active) return;
    fired.current = true;
    if (typeof window !== 'undefined') {
      const canvas = state.gl.domElement;
      window.requestAnimationFrame(() => {
        // useFrame runs before shader compilation. A failed or retired canvas
        // must not publish the queued successful-first-frame notification.
        if (live.current && generation.active) window.dispatchEvent(new CustomEvent('gagos:ready', { detail: { canvas } }));
      });
    }
  });
  return null;
}

export default function WorkspaceCanvas({ children, booted = false, physical, inputAttentionActive = false, attentionTargetRef }: {
  children?: ReactNode;
  booted?: boolean;
  physical?: PhysicalBodyProjection;
  /** Local focus/capture only; never draft content or backend activity. */
  inputAttentionActive?: boolean;
  attentionTargetRef?: MutableRefObject<WorkPlaneAttentionTarget | null>;
}) {
  return (
    <QualityTierBoundary>
      <WorkspaceInner booted={booted} physical={physical} inputAttentionActive={inputAttentionActive} attentionTargetRef={attentionTargetRef}>{children}</WorkspaceInner>
    </QualityTierBoundary>
  );
}

/** Chrome restores a lost-but-recoverable context well under a second; past
 *  this grace the context is gone for good and only a remount brings the
 *  organism back. */
const CONTEXT_RESTORE_GRACE_MS = 4000;

/** Like the fidelity tier: only the operator's own click is ever stored.
 *  Voyage (his original moving field, canon) is the default. */
const SKY_STORAGE_KEY = 'gag-sky-mode-v1';

function readStoredSky(): SkyMode | null {
  if (typeof window === 'undefined') return null;
  try {
    const stored = window.localStorage.getItem(SKY_STORAGE_KEY);
    return stored === 'voyage' || stored === 'layered' ? stored : null;
  } catch {
    return null;
  }
}

/** Same sovereignty contract for the cortex surface; canon web is default. */
const SURFACE_STORAGE_KEY = 'gag-brain-surface-v1';

function readStoredSurface(): BrainSurface | null {
  if (typeof window === 'undefined') return null;
  try {
    const stored = window.localStorage.getItem(SURFACE_STORAGE_KEY);
    return stored === 'web' || stored === 'organ' ? stored : null;
  } catch {
    return null;
  }
}

function isWebGLAvailable(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

function WorkspaceInner({ children, booted, physical, inputAttentionActive, attentionTargetRef }: {
  children?: ReactNode;
  booted: boolean;
  physical?: PhysicalBodyProjection;
  inputAttentionActive: boolean;
  attentionTargetRef?: MutableRefObject<WorkPlaneAttentionTarget | null>;
}) {
  const [webglAvailable] = useState(() => isWebGLAvailable());
  const { tier, perfTier, preference, autoProfile } = useQualityTier();
  const sleeping = useFeatureGate();
  const mode: CognitiveMode = 'orchestrate';
  const activity = 0.72;
  // GPU context-loss resilience: a lost context first gets a grace window to
  // restore in place (preventDefault opts in); if it never comes back, bumping
  // this key remounts the Canvas — a black dead screen is never acceptable on
  // a machine where Ollama can evict the GPU at any moment.
  const [glEpoch, setGlEpoch] = useState(0);
  const restoreTimerRef = useRef<number | null>(null);
  const [shaderFailed, setShaderFailed] = useState(false);
  // Each replacement owns a different token. Retry cannot revive an old
  // queued ready event while R3F's separate-root cleanup is still pending.
  const generation = useMemo(() => ({ active: false, epoch: glEpoch }), [glEpoch]);
  const releaseRendererRef = useRef<(() => void) | null>(null);
  // The operator's sovereign sky/surface choices still load from storage so
  // the being renders the chosen look; the topbar that wrote them lived in the
  // removed 2D HUD, so there are no setters here.
  const skyMode: SkyMode = readStoredSky() ?? 'voyage';
  const surface: BrainSurface = readStoredSurface() ?? 'web';

  useEffect(() => {
    return () => {
      releaseRendererRef.current?.();
      releaseRendererRef.current = null;
      if (restoreTimerRef.current) {
        window.clearTimeout(restoreTimerRef.current);
      }
    };
  }, []);

  const retireGraphics = useCallback(() => {
    generation.active = false;
    const release = releaseRendererRef.current;
    releaseRendererRef.current = null;
    release?.();
  }, [generation]);

  const handleCreated = useCallback(({ gl }: { gl: THREE.WebGLRenderer }) => {
    releaseRendererRef.current?.();
    generation.active = true;
    // WebGPURenderer (the ?gpu=webgpu spike) has no `.capabilities` — guard so the
    // WebGL2 probe never throws and aborts the whole scene mount under WebGPU.
    if (gl.capabilities && !gl.capabilities.isWebGL2) {
      console.warn('WebGL 2 is not available. Falling back to lower quality rendering or failing.');
    }
    // Callbacks/timers belong to this canvas, not whichever canvas is current
    // when an old driver notification eventually arrives.
    const el = gl.domElement;
    const clearRestoreTimer = () => {
      if (restoreTimerRef.current !== null) window.clearTimeout(restoreTimerRef.current);
      restoreTimerRef.current = null;
    };
    const handleLost = (event: Event) => {
      event.preventDefault(); // opt in to in-place restoration
      clearRestoreTimer();
      restoreTimerRef.current = window.setTimeout(() => {
        restoreTimerRef.current = null;
        generation.active = false;
        setGlEpoch((epoch) => epoch + 1);
      }, CONTEXT_RESTORE_GRACE_MS);
    };
    const handleRestored = () => clearRestoreTimer();
    el.addEventListener('webglcontextlost', handleLost);
    el.addEventListener('webglcontextrestored', handleRestored);
    const releaseShaderFailure = installRendererShaderFailure(gl, () => {
      retireGraphics();
      setShaderFailed(true);
    });
    releaseRendererRef.current = () => {
      generation.active = false;
      releaseShaderFailure();
      el.removeEventListener('webglcontextlost', handleLost);
      el.removeEventListener('webglcontextrestored', handleRestored);
      clearRestoreTimer();
    };
  }, [generation, retireGraphics]);

  const retryGraphics = useCallback(() => {
    retireGraphics();
    setShaderFailed(false);
    setGlEpoch(epoch => epoch + 1);
  }, [retireGraphics]);

  // Once booted, the organism listens to GAGOS: trail/metric polling
  // feeds the intake channels and fires knowledge events when actual skill
  // trails are reinforced. Honest fallback: offline, the demo imagination
  // carries on and the bus says so.
  useEffect(() => {
    if (!booted) return;
    return startAiosPolling();
  }, [booted]);

  // Dev-only escape hatch: probes and look-dev sessions can drive the
  // nervous system directly (e.g. trigger the approval hold on demand).
  useEffect(() => {
    if (process.env.NODE_ENV === 'production') return;
    const host = window as unknown as Record<string, unknown>;
    
    return () => {
      delete host.__gagCognition;
    };
  }, []);

  // THE SIGNAL bridge: a user directive (typed or voice) wakes the being.
  // A light heartbeat advances the posture machine's decay timers. The scene
  // subscribes to the machine directly; this component only feeds it.
  useEffect(() => {
    const unsub = subscribeCognition((event) => {
      if (event.type === 'directive') notifyDirective();
    });
    const heartbeat = window.setInterval(() => tickLifecycle(), 50);
    return () => {
      unsub();
      window.clearInterval(heartbeat);
    };
  }, []);

  if (!webglAvailable || shaderFailed) {
    return (
      <div className={`superbrain-experience ${booted ? 'is-booted' : 'is-booting'}`}>
        {/* R3F children use Canvas hooks and must not be mounted outside a
            renderer. The accessible fallback owns the 2D presence instead. */}
        <WebGLFallback onRetry={shaderFailed ? retryGraphics : undefined} />
      </div>
    );
  }

  return (
      <div className={`superbrain-experience ${booted ? 'is-booted' : 'is-booting'}`}>
        <WebGLErrorBoundary onError={retireGraphics} onRetry={retryGraphics}>
          <div className="scene-layer" aria-hidden="true">
            <Canvas
              key={glEpoch}
              tabIndex={-1}
              aria-hidden="true"
              camera={{ position: [0, 0.25, 8.5], fov: CAMERA.fov, near: CAMERA.near, far: CAMERA.far }}
              dpr={preference === 'auto' ? autoProfile.dpr : TIER_DPR[perfTier]}
              onCreated={handleCreated}
              gl={{
                // The composer owns AA (4x MSAA on its input buffer at high
                // tier — PostFX.tsx): the canvas backbuffer only ever shows
                // the final fullscreen quad, so its own MSAA bought nothing.
                antialias: false,
                alpha: false,
                powerPreference: 'high-performance',
                // EffectComposer forces renderer.toneMapping = NoToneMapping, so
                // tone mapping happens in PostFX (AgX effect). The prop below is
                // inert while the composer is mounted; toneMappingExposure IS
                // consumed by AgX (three uploads it to every program).
                toneMapping: THREE.ACESFilmicToneMapping,
                toneMappingExposure: POST_FX.toneMappingExposure,
              }}
            >
              <RenderFrameLoop sleeping={sleeping} physical={physical} />
              {/* operator call (2026-06-23): pure-black void — was the blue-black
                  #010307; the brain's own bloom/aura is additive WebGL light and
                  is unaffected, only the empty space goes true black. */}
              <color attach="background" args={['#000000']} />
              <fog attach="fog" args={['#000000', 50, 150]} />
              <TierGovernor densityChangesAllowed={!inputAttentionActive && physical?.membrane.state !== 'held'
                && physical?.phase !== 'stopped' && physical?.cortex.posture !== 'stopped'} />
              <Suspense fallback={null}>
                <CortexEngine mode={mode} activity={activity} tier={tier} sky={skyMode} surface={surface} physical={physical} inputAttentionActive={inputAttentionActive} attentionTargetRef={attentionTargetRef} />
                <ReadySignal generation={generation} />
                {/* Product-side forge ports (editor/preview) mount here, INSIDE the
                    one canvas, so the canon nerves plug into them. Renders nothing
                    when no children are passed (home/?ui=superbrain unchanged). */}
                {children}
              </Suspense>
            </Canvas>
          </div>
        </WebGLErrorBoundary>
      </div>
  );
}
