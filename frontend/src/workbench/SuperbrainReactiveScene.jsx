import { Line } from '@react-three/drei';
import { CONDUCTOR_COLORS, anchorWorldPosition, beadPointsForProgress, getStableRandom, sampleWorldPosition } from './superbrainReactiveHelpers';
import { SEGMENT_ANCHORS } from '../superbrain/lib/spineAnatomy';
import * as THREE from 'three';
import { CortexAttentionCurrent } from './SuperbrainReactiveParts';
import { getBrainDockScale } from '../superbrain/lib/spineFusionBus';

export function SuperbrainReactiveScene({
  actionPresentationStopped,
  attentionOnInput,
  aurora,
  auroraColor,
  auroraMaterialRef,
  auroraMeshRef,
  auroraScale,
  bodyEffectsGroupRef,
  branchLineNodesRef,
  coherenceOpacity,
  conductor,
  conductorHeld,
  conductorLineOpacity,
  conductorLineWidth,
  conductorPathPoints,
  conductorSeatSignals,
  conductorStopped,
  cortex,
  cortexCueGroupsRef,
  cortexCurrentColor,
  cortexCurrentPaths,
  cortexPostureColor,
  cortexPostureOpacity,
  councilDissentPaths,
  focusSeatIndex,
  heldApprovalSeat,
  lightnings,
  membraneColor,
  membraneOpacity,
  membraneRef,
  memoryFieldColor,
  memoryFieldPosition,
  memoryFieldScale,
  moteNodesRef,
  motes,
  physical,
  physicalSurfaceBySeat,
  reducedMotion,
  semanticPulseMaterialRef,
  semanticPulseMeshRef,
  spineFlash,
  spineFlashBeadRef,
  spineFlashLineRef,
  stigmergyTrails,
  syncCortexAttachment,
  tier,
  verificationFieldColor,
  verificationFieldOpacity,
  verificationFieldScale,
  verificationState,
}) {
  return (
    <group ref={bodyEffectsGroupRef} matrixAutoUpdate={false} name="superbrain-reactive-effects">
      {!actionPresentationStopped && lightnings.map((l) => (
        <Line
          key={l.id}
          points={l.points}
          color={l.color}
          lineWidth={l.thickness}
          transparent
          opacity={0.9 * coherenceOpacity}
        />
      ))}
    
      {/* First-cloud-route spine flash: a bright bead travelling down the spine. */}
      {!actionPresentationStopped && spineFlash.intensity > 0.01 && (
        <group name="spine-flash">
          <Line
            ref={spineFlashLineRef}
            data-testid="spine-flash"
            points={beadPointsForProgress(spineFlash.progress)}
            color="#e0ffff"
            lineWidth={5}
            frustumCulled={false}
            transparent
            opacity={spineFlash.intensity * 0.85 * coherenceOpacity}
          />
          <mesh
            ref={spineFlashBeadRef}
            data-testid="spine-flash-bead"
            position={sampleWorldPosition(spineFlash.progress * (SEGMENT_ANCHORS.length - 1))}
            scale={[
              0.07 + spineFlash.intensity * 0.05,
              0.07 + spineFlash.intensity * 0.05,
              0.07 + spineFlash.intensity * 0.05,
            ]}
          >
            <sphereGeometry args={[1, 16, 16]} />
            <meshBasicMaterial
              color="#e0ffff"
              transparent
              opacity={spineFlash.intensity * 0.45 * coherenceOpacity}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>
        </group>
      )}
    
      {/* Verify-pass aurora: a soft, transient bloom around the cortex. */}
      <group ref={group => { cortexCueGroupsRef.current[0] = group; }} name="cortex-aurora-attachment">
      {!actionPresentationStopped && aurora.intensity > 0.01 && (
        <mesh
          ref={auroraMeshRef}
          data-testid="verify-aurora"
          position={cortex}
          scale={[auroraScale, auroraScale, auroraScale]}
        >
          <sphereGeometry args={[1, 32, 32]} />
          <meshBasicMaterial
            ref={auroraMaterialRef}
            color={auroraColor}
            transparent
            opacity={aurora.intensity * 0.14 * coherenceOpacity}
            depthWrite={false}
            side={THREE.DoubleSide}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      )}
      </group>
    
      {!conductorStopped && conductorPathPoints.length > 1 && (
        <Line
          data-testid="physical-conductor-path"
          points={conductorPathPoints}
          color={conductorHeld ? CONDUCTOR_COLORS.held : conductor.trunkTint}
          lineWidth={conductorLineWidth}
          frustumCulled={false}
          transparent
          opacity={conductorLineOpacity}
        />
      )}
    
      <group ref={group => { cortexCueGroupsRef.current[1] = group; }} name="cortex-current-attachment">
      {cortexCurrentPaths.map((points, index) => (
        <CortexAttentionCurrent
          key={`cortex-current-${index}`}
          points={points}
          color={cortexCurrentColor}
          lineWidth={attentionOnInput ? 2.8 : tier === 'high' ? 1.3 : tier === 'medium' ? 1 : 0.8}
          opacity={attentionOnInput ? 0.88 : Math.min(0.32, (0.06 + physical.cortex.activity * 0.12) * coherenceOpacity)}
          reducedMotion={reducedMotion}
          inputAttention={attentionOnInput}
          attachment={syncCortexAttachment}
          cortexOrigin={cortex}
          focusSeatIndex={focusSeatIndex}
          activity={physical.cortex.activity}
          convergence={physical.cortex.convergence}
          pathIndex={index}
          pathCount={cortexCurrentPaths.length}
        />
      ))}
    
      {councilDissentPaths.map((points, index) => (
        <Line
          key={`council-dissent-${index}`}
          data-testid="council-dissent"
          points={points}
          color="#c9b6ff"
          lineWidth={tier === 'high' ? 1.05 : tier === 'medium' ? 0.85 : 0.7}
          frustumCulled={false}
          transparent
          opacity={0.16 * coherenceOpacity}
        />
      ))}
      </group>
    
      {conductorSeatSignals.map((signal) => {
        const color = CONDUCTOR_COLORS[signal.role];
        const seat = anchorWorldPosition(signal.seatIndex);
        const isActive = signal.role === 'active';
        const surface = physicalSurfaceBySeat.get(signal.seatIndex);
        return (
          <mesh
            key={`physical-conductor-seat-${signal.seatIndex}`}
            data-testid="physical-conductor-seat"
            position={seat}
            scale={(0.72 + signal.intensity * 0.38) * (surface?.focused ? 1.08 : 1)}
          >
            <sphereGeometry args={[isActive ? 0.035 : 0.025, tier === 'high' ? 12 : 8, tier === 'high' ? 10 : 6]} />
            <meshBasicMaterial
              color={color}
              transparent
              opacity={Math.min(0.72, signal.socketOpacity * (conductorStopped ? 0.48 : 1) * coherenceOpacity)}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>
        );
      })}
    
      {heldApprovalSeat !== null && (
        <group
          data-testid="approval-seat-boundary"
          name={`approval-seat-boundary-${heldApprovalSeat}`}
          position={anchorWorldPosition(heldApprovalSeat).add(new THREE.Vector3(0, 0, 0.06))}
        >
          {/* Orthogonal loops keep the held seat boundary readable as the camera drifts. */}
          {[
            { key: 'front', rotation: [0, 0, 0] },
            { key: 'meridian', rotation: [0, Math.PI / 2, 0] },
          ].map(({ key, rotation }) => (
            <mesh
              key={key}
              data-testid="approval-seat-boundary-loop"
              name={`approval-seat-boundary-${key}`}
              rotation={rotation}
              renderOrder={8}
            >
              <torusGeometry args={[
                0.2,
                0.014,
                tier === 'high' ? 8 : 6,
                tier === 'high' ? 48 : tier === 'medium' ? 40 : 32,
              ]} />
              <meshBasicMaterial
                color={CONDUCTOR_COLORS.held}
                toneMapped={false}
                transparent
                opacity={0.68 * coherenceOpacity}
                depthTest={false}
                depthWrite={false}
              />
            </mesh>
          ))}
        </group>
      )}
    
      {/* Conduct pulse: a bounded semantic cue around the cortex. */}
      <group ref={group => { cortexCueGroupsRef.current[2] = group; }} name="cortex-field-attachment">
      {!conductorStopped && <mesh
        ref={semanticPulseMeshRef}
        data-testid="cortex-posture-field"
        position={cortex}
        scale={[0.24, 0.24, 0.24]}
      >
        <sphereGeometry args={[1, 20, 20]} />
        <meshBasicMaterial
          ref={semanticPulseMaterialRef}
          color={cortexPostureColor}
          transparent
          opacity={cortexPostureOpacity}
          depthWrite={false}
          side={THREE.DoubleSide}
          blending={THREE.AdditiveBlending}
        />
      </mesh>}
    
      {physical.memory.layer !== 'none' && (
        <mesh
          data-testid="memory-cerebellar-field"
          position={memoryFieldPosition}
          scale={[memoryFieldScale, memoryFieldScale, memoryFieldScale]}
          rotation={physical.memory.pulse === 'inward' ? [0, Math.PI / 2, 0] : [Math.PI / 2, 0, 0]}
        >
          <torusGeometry args={[0.16, 0.012, tier === 'high' ? 8 : 6, tier === 'high' ? 24 : 14]} />
          <meshBasicMaterial
            color={memoryFieldColor}
            transparent
            opacity={Math.min(0.38, (physical.memory.layer === 'promoted' ? 0.34 : 0.26) * coherenceOpacity)}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      )}
    
      {physical.membrane.state !== 'clear' && (
        <group
          ref={membraneRef}
          data-testid="sovereign-membrane"
          position={cortex}
        >
          {/* Static shape redundantly carries the existing admitted state:
              separated brackets for hold, barred ring for refusal, octagon
              for observed Stop. No new clock, action or authority is inferred. */}
          {(physical.membrane.state === 'held' ? [Math.PI / 8, Math.PI * 9 / 8]
            : [physical.membrane.state === 'stopped' ? Math.PI / 8 : 0]).map(angle => (
            <mesh key={angle} rotation={[0, 0, angle]}>
              <torusGeometry args={[0.42, 0.012, 8,
                physical.membrane.state === 'stopped' ? 8 : 64,
                physical.membrane.state === 'held' ? Math.PI * 0.75 : Math.PI * 2]} />
              <meshBasicMaterial color={membraneColor} transparent opacity={membraneOpacity * coherenceOpacity}
                depthWrite={false} blending={THREE.AdditiveBlending} />
            </mesh>
          ))}
          {physical.membrane.state === 'refused' && (
            <mesh rotation={[0, 0, Math.PI / 4]}>
              <boxGeometry args={[0.78, 0.024, 0.024]} />
              <meshBasicMaterial color={membraneColor} transparent opacity={membraneOpacity * coherenceOpacity}
                depthWrite={false} blending={THREE.AdditiveBlending} />
            </mesh>
          )}
        </group>
      )}
    
      {verificationState !== 'none' && (
        <mesh
          data-testid="verification-field"
          position={[cortex.x, cortex.y, cortex.z + 0.02]}
          rotation={[Math.PI / 2, 0, verificationState === 'fail' ? 0.22 : 0]}
          scale={[verificationFieldScale, verificationFieldScale, verificationFieldScale]}
        >
          <torusGeometry args={[0.3, 0.014, tier === 'high' ? 8 : 6, tier === 'high' ? 32 : 20]} />
          <meshBasicMaterial
            color={verificationFieldColor}
            transparent
            opacity={verificationFieldOpacity * coherenceOpacity}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      )}
      </group>
    
      {/* Temporary worker postures derived from the semantic kernel. */}
      {Object.entries(motes).map(([workerId, m]) => {
        const angle = m.angle;
        const scale = getBrainDockScale();
        const pos = [
          (m.origin.x + Math.cos(angle) * m.radius) * scale,
          m.origin.y * scale,
          (m.origin.z + Math.sin(angle) * m.radius) * scale,
        ];
        
        const WORKER_COLORS = {
          bud: '#b9a7ff',
          branch: '#cf9cff',
          conduct: '#50e8ff',
          held: '#ffb36b',
          returning: '#82f0b5',
          dissolved: '#71809d',
        };
        const color = WORKER_COLORS[m.visualState] || WORKER_COLORS.bud;
        const opacity = (m.visualState === 'dissolved' ? 0.32 : m.visualState === 'held' ? 0.64 : 0.85)
          * coherenceOpacity;
        
        const branchStart = m.origin.clone().multiplyScalar(scale);
        const branchTip = new THREE.Vector3(...pos);
        const branchMid = branchStart.clone().lerp(branchTip, 0.5);
        return (
          <group key={workerId} name={`worker-seat-${m.seat}`}>
            <Line
              ref={(line) => {
                if (line) branchLineNodesRef.current[workerId] = line;
                else delete branchLineNodesRef.current[workerId];
              }}
              data-testid="worker-branch"
              points={[branchStart, branchMid, branchTip]}
              color={color}
              lineWidth={1.5}
              frustumCulled={false}
              transparent
              opacity={(m.visualState === 'dissolved' ? 0.14 : m.visualState === 'held' ? 0.4 : 0.58) * coherenceOpacity}
            />
            <mesh
              data-testid="worker-mote"
              position={pos}
              ref={(node) => {
                if (node) moteNodesRef.current[workerId] = node;
                else delete moteNodesRef.current[workerId];
              }}
            >
              <sphereGeometry args={[0.04, 8, 8]} />
              <meshBasicMaterial color={color} transparent opacity={opacity} />
            </mesh>
          </group>
        );
      })}
    
      {/* Trails and Scars (Stigmergy pheromones and mistakes) */}
      <group ref={group => { cortexCueGroupsRef.current[3] = group; }} name="cortex-trail-attachment">
      {stigmergyTrails.map((t, i) => {
        const seed = t.skill_id ?? i;
        const rand1 = getStableRandom(seed);
        const rand2 = getStableRandom(seed + 9999);
        const radius = 3.25; // float slightly above brain
        const phi = Math.acos(2 * rand1 - 1);
        const theta = 2 * Math.PI * rand2;
        
        const pos = new THREE.Vector3(
          radius * Math.sin(phi) * Math.cos(theta),
          radius * Math.sin(phi) * Math.sin(theta),
          radius * Math.cos(phi)
        ).add(cortex);
    
        const isScar = t.failure_count > 0 || t.status === 'failed';
        const color = isScar ? '#ff2a2a' : (t.status === 'verified' ? '#00e5ff' : '#aefeff');
        const opacity = Math.max(0.15, (t.strength ?? 0.5) * (isScar ? 0.8 : 1.0));
    
        if (isScar) {
          return (
            <mesh key={`scar-${seed}`} position={pos}>
              <boxGeometry args={[0.07, 0.07, 0.07]} />
              <meshBasicMaterial color={color} transparent opacity={opacity} depthWrite={false} blending={THREE.AdditiveBlending} />
            </mesh>
          );
        } else {
          // generate short arc along the sphere
          const phi2 = phi + (getStableRandom(seed + 1) - 0.5) * 0.4;
          const theta2 = theta + (getStableRandom(seed + 2) - 0.5) * 0.4;
          const pos2 = new THREE.Vector3(
            radius * Math.sin(phi2) * Math.cos(theta2),
            radius * Math.sin(phi2) * Math.sin(theta2),
            radius * Math.cos(phi2)
          ).add(cortex);
          
          const arcPoints = [];
          for (let s = 0; s <= 5; s++) {
             const t_val = s / 5;
             const p = new THREE.Vector3()
               .lerpVectors(pos, pos2, t_val)
               .sub(cortex)
               .normalize()
               .multiplyScalar(radius)
               .add(cortex);
             arcPoints.push(p);
          }
          return (
            <Line 
              key={`trail-${seed}`} 
              points={arcPoints} 
              color={color} 
              lineWidth={2} 
              transparent 
              opacity={opacity} 
              blending={THREE.AdditiveBlending} 
              depthWrite={false} 
            />
          );
        }
      })}
      </group>
    </group>
  );
}
