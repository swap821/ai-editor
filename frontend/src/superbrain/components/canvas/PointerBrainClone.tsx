/**
 * PointerBrainClone: a second copy of the brain, posed from the tab store's
 * attention and the presence layout. SuperbrainScene draws it outside points
 * mode, above the low quality tier.
 *
 * Moved verbatim out of SuperbrainScene.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. SuperbrainScene.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import type { CognitionUniforms } from './cognitionUniforms';
import { type QualityTier } from '@/components/QualityTierProvider';
import { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { useTabStore } from '@/lib/tabStore';
import { useFrame, useThree } from '@react-three/fiber';
import { deriveLivingOrchestration } from '@/lib/livingOrchestrator';
import { deriveBrainPresenceLayout } from '@/lib/livingWorkspaceLayout';
import { BEING_MODE, BRAIN_SCALE } from './BrainModel';
import { useBrainScene } from '@/lib/brainScene';
import { applyRegionVertexColors } from './brainRegionColors';
import { makeBrainMaterial } from '@/lib/brainMaterial';
import { deriveBrainAttentionPosture } from '@/lib/brainAttentionPosture';
import { SubsystemErrorBoundary } from './SubsystemErrorBoundary';
import DeliberationOverlay from '../../core/CorticalNerves/DeliberationOverlay';

export function PointerBrainClone({
  uniforms,
  tier,
  reducedMotion,
}: {
  uniforms: CognitionUniforms;
  tier: QualityTier;
  reducedMotion: boolean;
}) {
  const groupRef = useRef<THREE.Group>(null);
  const materialOpacityRef = useRef(0);
  const postureRef = useRef({ pitch: 0, roll: 0, offsetX: 0, offsetY: 0, offsetZ: 0, scaleBoost: 0 });
  const { tabs, focusId, attention, panels } = useTabStore();
  const { width: viewportWidth, height: viewportHeight } = useThree((state) => state.size);
  const orchestration = useMemo(
    () => deriveLivingOrchestration({ tabs, focusId, attention }),
    [tabs, focusId, attention],
  );
  const workspaceCount = orchestration.workspaceCount;
  const approvalHeld = tabs.some((t) => t.kind === 'approval' && t.lifecycle !== 'retracting');
  const brainPresence = useMemo(
    () =>
      deriveBrainPresenceLayout({
        workspaceCount,
        viewportWidth,
        viewportHeight,
        points: BEING_MODE === 'points',
        approvalHeld,
      }),
    [workspaceCount, viewportWidth, viewportHeight, approvalHeld],
  );
  const brainPresenceRef = useRef(brainPresence);
  // Plain manual loader (brainScene.ts), NOT drei's useGLTF — the latter hangs the
  // Suspense FOREVER under the strict CSP (its MeshoptDecoder WASM/blob-worker),
  // which left the whole being black. A direct GLTFLoader load of this uncompressed
  // GLB works; brainScene.ts wraps it in module-cached manual Suspense.
  const scene = useBrainScene();

  const brainClone = useMemo(() => {
    const clone = scene.clone(true);
    applyRegionVertexColors(clone);
    const material = makeBrainMaterial({ tier, uniforms, nodeBrain: false });
    material.transparent = true;
    material.opacity = 0;
    material.depthWrite = false;
    clone.traverse((object) => {
      if (object instanceof THREE.Mesh) {
        object.material = material;
        object.renderOrder = 18;
      }
    });
    return { object: clone, materials: [material] };
  }, [scene, tier, uniforms]);

  useEffect(() => {
    return () => {
      brainClone.materials.forEach((material) => material.dispose());
    };
  }, [brainClone]);

  useEffect(() => {
    brainPresenceRef.current = brainPresence;
  }, [brainPresence]);

  useEffect(() => {
    if (process.env.NODE_ENV === 'production') return undefined;
    const host = window as typeof window & {
      __getBrainPresenceLayout?: () => ReturnType<typeof deriveBrainPresenceLayout>;
    };
    host.__getBrainPresenceLayout = () => brainPresenceRef.current;
    return () => {
      delete host.__getBrainPresenceLayout;
    };
  }, []);

  useFrame((state, delta) => {
    if (!groupRef.current) return;
    const postureTarget = deriveBrainAttentionPosture({
      tabs,
      panels,
      focusId,
      attention: orchestration.attention,
      nowMs: typeof performance !== 'undefined' ? performance.now() : Date.now(),
    });
    const postureMotionScale = reducedMotion ? 0.38 : 1;
    const postureFollow = reducedMotion ? 9.5 : 5.4;
    const posture = postureRef.current;
    posture.pitch = THREE.MathUtils.damp(
      posture.pitch,
      postureTarget.pitch * 0.75 * postureMotionScale,
      postureFollow,
      delta,
    );
    posture.roll = THREE.MathUtils.damp(
      posture.roll,
      postureTarget.roll * 1.45 * postureMotionScale,
      postureFollow,
      delta,
    );
    posture.offsetX = THREE.MathUtils.damp(
      posture.offsetX,
      postureTarget.offsetX * 1.8 * postureMotionScale,
      postureFollow,
      delta,
    );
    posture.offsetY = THREE.MathUtils.damp(
      posture.offsetY,
      postureTarget.offsetY * 1.35 * postureMotionScale,
      postureFollow,
      delta,
    );
    posture.offsetZ = THREE.MathUtils.damp(
      posture.offsetZ,
      postureTarget.intensity * 0.12 * postureMotionScale,
      postureFollow,
      delta,
    );
    posture.scaleBoost = THREE.MathUtils.damp(
      posture.scaleBoost,
      postureTarget.scaleBoost * 1.5 * postureMotionScale,
      postureFollow,
      delta,
    );
    const [baseX, baseY, baseZ] = brainPresence.miniBrainPosition;
    const pointerInfluence = brainPresence.pointerInfluence * (reducedMotion ? 0.35 : 1);
    const dockPostureTravel = brainPresence.mode === 'docked' ? 0.24 : 1;
    const targetX = baseX + state.pointer.x * 1.46 * pointerInfluence + posture.offsetX * dockPostureTravel;
    const targetY = baseY + state.pointer.y * 0.8 * pointerInfluence + posture.offsetY * dockPostureTravel;
    const targetZ = baseZ + posture.offsetZ * dockPostureTravel;
    const follow = reducedMotion ? 9.5 : 4.8;
    groupRef.current.position.x = THREE.MathUtils.damp(groupRef.current.position.x, targetX, follow, delta);
    groupRef.current.position.y = THREE.MathUtils.damp(groupRef.current.position.y, targetY, follow, delta);
    groupRef.current.position.z = THREE.MathUtils.damp(groupRef.current.position.z, targetZ, follow, delta);
    groupRef.current.lookAt(state.camera.position);
    groupRef.current.rotation.x += posture.pitch;
    groupRef.current.rotation.z += state.pointer.x * 0.08 * pointerInfluence + posture.roll;
    const scale = BRAIN_SCALE * brainPresence.miniBrainScale * (1.04 + uniforms.uBreath.value * 0.022 + posture.scaleBoost);
    groupRef.current.scale.setScalar(scale);

    const opacityTarget = reducedMotion ? Math.min(0.58, brainPresence.miniBrainOpacity) : brainPresence.miniBrainOpacity;
    materialOpacityRef.current = THREE.MathUtils.damp(materialOpacityRef.current, opacityTarget, 3.6, delta);
    brainClone.materials.forEach((material) => {
      material.opacity = materialOpacityRef.current;
    });
  });

  return (
    <group ref={groupRef} position={brainPresence.miniBrainPosition} scale={BRAIN_SCALE * brainPresence.miniBrainScale}>
      <primitive object={brainClone.object} />
      <SubsystemErrorBoundary name="DeliberationOverlay">
        <DeliberationOverlay />
      </SubsystemErrorBoundary>
    </group>
  );
}
