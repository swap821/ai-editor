/**
 * SuperbrainReactiveEffects's small parts: the cortex attention current and the scene pieces it draws.
 *
 * Moved verbatim out of SuperbrainReactiveEffects.jsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound and GAGOS can work on its
 * own face. Product only, like SuperbrainReactiveEffects.jsx: not mirrored to the lab.
 */
import { useLayoutEffect, useRef, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import { Line } from '@react-three/drei';
import * as THREE from 'three';
import { getCaudaIntakePresence } from '../superbrain/lib/spineFusionBus';
import { updateLineGeometryPoints } from './lineGeometry';
import {
  advanceCortexAttentionPulse,
  advanceCortexAttentionSpring,
  createCortexAttentionPulseState,
  createCortexAttentionSpring,
  retargetCortexAttentionPulse,
  retargetCortexAttentionSpring,
  writeCortexAttentionPathTarget,
} from './cortexAttentionPaths';
import { copyCortexEffectTarget } from './bodyEffectsFrame';

/** @param {THREE.Vector3[]} points @returns {import('./cortexAttentionPaths').CortexCurrentPath} */
function toCortexAttentionPath(points) {
  return /** @type {import('./cortexAttentionPaths').CortexCurrentPath} */ (
    points.map(({ x, y, z }) => [x, y, z])
  );
}

function syncCortexAttentionGeometry(spring, scratchPoints, geometry) {
  for (let index = 0; index < scratchPoints.length; index += 1) {
    const offset = index * 3;
    scratchPoints[index].set(
      spring.positions[offset],
      spring.positions[offset + 1],
      spring.positions[offset + 2],
    );
  }
  updateLineGeometryPoints(geometry, scratchPoints);
}

/**
 * @param {{ points: THREE.Vector3[], color: string | THREE.Color, lineWidth: number,
 *   opacity: number, reducedMotion: boolean, inputAttention?: boolean,
 *   attachment: () => import('./bodyEffectsFrame').CortexEffectFrame | null,
 *   cortexOrigin: THREE.Vector3, focusSeatIndex: number | null, activity: number,
 *   convergence: number, pathIndex: number, pathCount: number }} props
 */
export function CortexAttentionCurrent({ points, color, lineWidth, opacity, reducedMotion, inputAttention = false,
  attachment, cortexOrigin, focusSeatIndex, activity, convergence, pathIndex, pathCount }) {
  const lineRef = useRef(null);
  const pulseMeshRef = useRef(null);
  const pulsePositionRef = useRef(new THREE.Vector3());
  const [pulseState] = useState(() => createCortexAttentionPulseState());
  const pulsePathRef = useRef(new THREE.LineCurve3(points[0].clone(), points[points.length - 1].clone()));
  const [initialPoints] = useState(() => points.map((point) => point.clone()));
  const bufferRef = useRef(null);
  if (bufferRef.current === null) {
    const initialPath = toCortexAttentionPath(points);
    bufferRef.current = {
      spring: createCortexAttentionSpring([initialPath]),
      scratchPoints: points.map((point) => point.clone()),
      pulseTargets: new Float64Array(9),
    };
  }
  const frameInputRef = useRef({ origin: /** @type {[number, number, number]} */ ([0, 0, 0]),
    target: /** @type {[number, number, number] | null} */ (null), activity: 0, convergence: 0, count: 1, contactTarget: false });
  const frameTargetRef = useRef(/** @type {[number, number, number]} */ ([0, 0, 0]));
  useLayoutEffect(() => {
    const buffer = bufferRef.current;
    const { spring } = buffer;
    retargetCortexAttentionSpring(spring, [toCortexAttentionPath(points)], reducedMotion);
    if (inputAttention) {
      pulsePathRef.current.v1.copy(points[0]);
      pulsePathRef.current.v2.copy(points[points.length - 1]);
    }
    retargetCortexAttentionPulse(pulseState, inputAttention, reducedMotion);
    if (pulseMeshRef.current) pulseMeshRef.current.visible = pulseState.direction !== 'hidden';
    if (reducedMotion && lineRef.current?.geometry) {
      syncCortexAttentionGeometry(spring, buffer.scratchPoints, lineRef.current.geometry);
    }
  }, [inputAttention, points, pulseState, reducedMotion]);
  useFrame((_, delta) => {
    const buffer = bufferRef.current;
    const line = lineRef.current;
    const frame = attachment();
    if (frame) {
      const target = copyCortexEffectTarget(frame, inputAttention, focusSeatIndex);
      const input = frameInputRef.current;
      input.origin[0] = cortexOrigin.x; input.origin[1] = cortexOrigin.y; input.origin[2] = cortexOrigin.z;
      input.target = target ? frameTargetRef.current : null;
      if (target) { frameTargetRef.current[0] = target.x; frameTargetRef.current[1] = target.y; frameTargetRef.current[2] = target.z; }
      input.activity = activity; input.convergence = convergence; input.count = pathCount; input.contactTarget = inputAttention;
      writeCortexAttentionPathTarget(input, pathIndex, buffer.spring.targets);
      if (reducedMotion) { buffer.spring.positions.set(buffer.spring.targets); buffer.spring.velocities.fill(0); }
    }
    const moved = advanceCortexAttentionSpring(buffer.spring, delta);
    // Contact is anatomy, not an eased control point. Keep the curve's other
    // points on their existing spring, but never leave the intake endpoint
    // behind its live junction, including a zero-delta first paint.
    let contactMoved = false;
    if (inputAttention && frame) {
      for (let dimension = 6; dimension < 9; dimension++) {
        contactMoved ||= buffer.spring.positions[dimension] !== buffer.spring.targets[dimension];
        buffer.spring.positions[dimension] = buffer.spring.targets[dimension];
        buffer.spring.velocities[dimension] = 0;
      }
    }
    if (line?.geometry && (moved || contactMoved || (frame && reducedMotion))) {
      syncCortexAttentionGeometry(buffer.spring, buffer.scratchPoints, line.geometry);
    }
    const caudaAvailable = !frame || getCaudaIntakePresence() > 0.02;
    const hasIntake = !inputAttention || caudaAvailable;
    if (line) line.visible = hasIntake;
    if (inputAttention && frame) {
      // Both transit directions use the same live physical path. Re-entering
      // input must not jump onto the independently easing calm curve.
      pulsePathRef.current.v1.set(buffer.spring.targets[0], buffer.spring.targets[1], buffer.spring.targets[2]);
      pulsePathRef.current.v2.set(buffer.spring.targets[6], buffer.spring.targets[7], buffer.spring.targets[8]);
    } else if (frame && pulseState.direction === 'outbound') {
      // Calm currents can resume after blur while this same bead returns.
      // Retarget only its path, not its progress or the calm curve's spring.
      const target = copyCortexEffectTarget(frame, true, null);
      if (target) {
        const input = frameInputRef.current;
        input.target = frameTargetRef.current;
        frameTargetRef.current[0] = target.x; frameTargetRef.current[1] = target.y; frameTargetRef.current[2] = target.z;
        input.contactTarget = true; input.count = 1;
        writeCortexAttentionPathTarget(input, 0, buffer.pulseTargets);
        pulsePathRef.current.v1.set(buffer.pulseTargets[0], buffer.pulseTargets[1], buffer.pulseTargets[2]);
        pulsePathRef.current.v2.set(buffer.pulseTargets[6], buffer.pulseTargets[7], buffer.pulseTargets[8]);
      }
    }
    const pulse = pulseMeshRef.current;
    if (!pulse) return;
    const progress = advanceCortexAttentionPulse(pulseState, delta, reducedMotion);
    if (progress === null || !caudaAvailable) {
      pulse.visible = false;
      return;
    }
    pulse.visible = true;
    pulsePathRef.current.getPoint(THREE.MathUtils.smoothstep(progress, 0, 1), pulsePositionRef.current);
    pulse.position.copy(pulsePositionRef.current);
    const returning = pulseState.direction === 'outbound';
    pulse.scale.setScalar(returning ? 0.024 + progress * 0.028 : 0.036 + progress * 0.034);
    if (pulse.material instanceof THREE.MeshBasicMaterial) {
      pulse.material.opacity = returning ? 0.48 * progress : 0.82 + progress * 0.14;
    }
  });
  return (
    <>
    <Line
      ref={lineRef}
      data-testid="cortex-current"
      points={initialPoints}
      color={color}
      // While you are at the line, the live nerve says so, and what you both say runs
      // through the spine as light (nerveImpulse). A still rod over it hid just that.
      visible={!inputAttention}
      lineWidth={inputAttention ? Math.max(2, lineWidth) : lineWidth}
      frustumCulled={false}
      depthTest={!inputAttention}
      renderOrder={inputAttention ? 10 : 0}
      transparent
      opacity={inputAttention ? Math.max(0.64, opacity) : opacity}
    />
      <mesh
        ref={pulseMeshRef}
        data-testid="cortex-attention-pulse"
        name="cortex-attention-pulse"
        position={points[0].toArray()}
        scale={0.036}
        renderOrder={11}
        frustumCulled={false}
      >
        <sphereGeometry args={[1, 16, 16]} />
        <meshBasicMaterial
          color={color}
          transparent
          opacity={0.9}
          depthTest={false}
          depthWrite={false}
          toneMapped={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>
    </>
  );
}
