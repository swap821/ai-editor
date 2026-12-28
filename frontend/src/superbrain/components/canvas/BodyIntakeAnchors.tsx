import { useLayoutEffect, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import { Matrix4, Vector3 } from 'three';
import { copyBodyGroupWorldMatrix, getBrainDockScale, getCaudaIntakePresence, getSpineFusion } from '@/lib/spineFusionBus';
import { CORD_Z, SEGMENT_BOTTOM_Y } from '@/lib/spineAnatomy';
import { readBeingMode } from '@/lib/beingMode';
import { getStemAnchor, setStemAnchor, type StemAnchor } from '@/lib/stemAnchorBus';
import { getFunnelAnchor, setFunnelAnchor, type FunnelAnchor } from '@/lib/funnelAnchorBus';
import { intakeNerveDrive } from '@/lib/intakeNerveDrive';
import { getConversationPhase, getEffectiveOrganismPhase } from '@/lib/conversationPhaseBus';
import { lifecyclePhaseForPhysicalProjection, type PhysicalBodyProjection } from '@/lib/bodyPosture';

/** Project AFTER the body and AmbientFloat, BEFORE its sibling command nerve.
 * Default frame priority preserves automatic/composer render ownership. These
 * are the existing authored sockets, not a new anatomical or semantic system.
 */
export default function BodyIntakeAnchors({ physical, listening = false }: {
  physical?: PhysicalBodyProjection;
  /** You are at the line: writing, or speaking into the microphone. */
  listening?: boolean;
}) {
  const points = readBeingMode() === 'points';
  const matrix = useRef(new Matrix4());
  const stemPoint = useRef(new Vector3());
  const funnelPoint = useRef(new Vector3());
  const stem = useRef<StemAnchor>({ x: 0, y: 0, visible: false });
  const funnel = useRef<FunnelAnchor>({ x: 0, y: 0, visible: false, world: [0, 0, 0], intake: 0 });

  useLayoutEffect(() => {
    const ownedStem = stem.current;
    const ownedFunnel = funnel.current;
    return () => {
      // A late old-root cleanup must not erase a replacement renderer's anchors.
      if (getStemAnchor() === ownedStem) setStemAnchor({ x: 0, y: 0, visible: false });
      if (getFunnelAnchor() === ownedFunnel) {
        setFunnelAnchor({ x: 0, y: 0, visible: false, world: [0, 0, 0], intake: 0 });
      }
    };
  }, []);

  useFrame(({ camera, size }) => {
    const dockScale = getBrainDockScale();
    const s = stem.current;
    const f = funnel.current;
    if (size.width <= 0 || size.height <= 0 || !Number.isFinite(dockScale) || dockScale <= 0 || !copyBodyGroupWorldMatrix(matrix.current)) {
      s.visible = f.visible = false;
      f.intake = 0;
      f.presence = 0;
      setStemAnchor(s); setFunnelAnchor(f);
      return;
    }
    camera.updateWorldMatrix(true, false);
    // The point cloud is inside the eased visual scale, not just the outer pose.
    stemPoint.current.set(0, -0.35 * dockScale, 0).applyMatrix4(matrix.current).project(camera);
    s.x = size.left + (stemPoint.current.x * 0.5 + 0.5) * size.width;
    s.y = size.top + (0.5 - stemPoint.current.y * 0.5) * size.height;
    s.visible = inView(stemPoint.current);
    setStemAnchor(s);

    const dial = typeof window !== 'undefined' ? (window as { __FUNNEL_Y?: number }).__FUNNEL_Y : undefined;
    const fusion = getSpineFusion();
    f.presence = 1;
    if (typeof dial === 'number' && Number.isFinite(dial)) {
      // Keep the explicit authoring dial's existing brain-local meaning.
      funnelPoint.current.set(0, dial, 0);
    } else if (points && fusion.ready) {
      // The visible lower cord is in fused point-field space, not the old
      // mesh's brain-local socket. Use the same cauda junction and weld as
      // its generated anatomy before applying dock, posture and voyage.
      funnelPoint.current.set(fusion.weld[0],
        SEGMENT_BOTTOM_Y * fusion.spineScale + fusion.weld[1],
        CORD_Z * fusion.spineScale + fusion.weld[2]);
      f.presence = getCaudaIntakePresence();
    } else {
      // Existing mesh/no-fusion authoring path; no fabricated point weld.
      funnelPoint.current.set(0, -0.85, 0);
    }
    funnelPoint.current.multiplyScalar(dockScale).applyMatrix4(matrix.current);
    f.world[0] = funnelPoint.current.x;
    f.world[1] = funnelPoint.current.y;
    f.world[2] = funnelPoint.current.z;
    funnelPoint.current.project(camera);
    f.x = size.left + (funnelPoint.current.x * 0.5 + 0.5) * size.width;
    f.y = size.top + (0.5 - funnelPoint.current.y * 0.5) * size.height;
    f.visible = inView(funnelPoint.current);
    const phase = physical ? lifecyclePhaseForPhysicalProjection(physical) : getEffectiveOrganismPhase();
    f.intake = intakeNerveDrive(phase, listening || getConversationPhase() === 'streaming');
    setFunnelAnchor(f);
  });
  return null;
}

function inView(point: Vector3): boolean {
  return Number.isFinite(point.x) && Number.isFinite(point.y) && Number.isFinite(point.z)
    && Math.abs(point.x) <= 1 && Math.abs(point.y) <= 1 && Math.abs(point.z) <= 1;
}
