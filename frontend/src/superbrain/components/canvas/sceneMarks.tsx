/**
 * The body's state marks: supervised, wonder, error scar and auto-orbit.
 *
 * Moved verbatim out of SuperbrainScene.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. SuperbrainScene.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { createSupervisedHaloMaterial, updateSupervisedHaloFrame } from '@/lib/supervisedHalo';
import { useFrame } from '@react-three/fiber';
import { WONDER_CHORD, installWeather, subscribeWeather, wonderChordEnvelope } from '@/lib/phaseWeather';
import { getCortexAnchor } from '@/lib/spineFusionBus';
import { getConversationPhase } from '@/lib/conversationPhaseBus';
import { getOrganismPhase } from '@/lib/organismPhaseBus';

/** Status FROM the body (poster #6): a calm green pulse at the brainstem marking the
 *  SUPERVISED / overseen mind — a human approval gate guards risky actions. Subtle +
 *  slow so it reads as ambient assurance, not noise; reduced-motion holds it steady.
 *  Additive green (#54f0a0 = the bible's supervised hue). Rides the brain group. */
export function SupervisedMark({ reducedMotion }: { reducedMotion: boolean }) {
  const ringMat = useRef<THREE.MeshBasicMaterial>(null);
  const coreMat = useRef<THREE.MeshBasicMaterial>(null);
  const haloMaterial = useMemo(createSupervisedHaloMaterial, []);
  useEffect(() => () => haloMaterial.dispose(), [haloMaterial]);
  useFrame((state) => {
    const pulse = reducedMotion ? 0.5 : 0.5 + 0.5 * Math.sin(state.clock.elapsedTime * 1.1);
    // BEAUTIFIED (operator: "beautification polish") — an IRIS-RING seal instead of a
    // solid green blob: a crisp green ring + a soft inner glow (the pupil) + a faint
    // outer bloom, breathing slowly. Reads as a deliberate "supervised" aperture on
    // the brainstem, not a stray dot. Still sacred green.
    if (ringMat.current) ringMat.current.opacity = 0.34 + pulse * 0.26;
    if (coreMat.current) coreMat.current.opacity = 0.1 + pulse * 0.1;
    updateSupervisedHaloFrame(haloMaterial, state.clock.elapsedTime, reducedMotion);
  });
  return (
    <group position={[0, -0.35, 0]}>
      {/* faint outer bloom */}
      <mesh renderOrder={5}>
        <sphereGeometry args={[0.12, 16, 16]} />
        <primitive object={haloMaterial} attach="material" />
      </mesh>
      {/* soft inner glow — the pupil */}
      <mesh renderOrder={6}>
        <sphereGeometry args={[0.04, 14, 14]} />
        <meshBasicMaterial ref={coreMat} color="#9bffce" transparent opacity={0.16} blending={THREE.AdditiveBlending} depthWrite={false} toneMapped={false} />
      </mesh>
      {/* the crisp iris RING — the elegant seal */}
      <mesh renderOrder={7}>
        <torusGeometry args={[0.062, 0.007, 12, 48]} />
        <meshBasicMaterial ref={ringMat} color="#54f0a0" transparent opacity={0.5} blending={THREE.AdditiveBlending} depthWrite={false} toneMapped={false} />
      </mesh>
    </group>
  );
}

/** DORMANT WONDER (B6): the council's four seats as anatomy — a tight diamond
 *  of four barely-lit points at the crown, breathing faintly while the wonder
 *  organs stay caged (earned autonomy, council reasoning/origination, cloud
 *  burst — pinned opt-in by the backend's aliveness contract test). Dormancy
 *  is snow-dust: NO tetrad hue leaks while caged. The day the operator opens
 *  the wonder phase, each seat takes its tetrad hue and the four-hue UNISON
 *  CHORD plays once (the hue combination phaseWeather reserves for exactly
 *  this moment), then settles to a soft steady glow — the being remembers its
 *  first wonder. Anticipation as anatomy. */
export function WonderMark({ reducedMotion }: { reducedMotion: boolean }) {
  const groupRef = useRef<THREE.Group>(null);
  const seatMats = useRef<(THREE.MeshBasicMaterial | null)[]>([null, null, null, null]);
  const wokePendingRef = useRef(false);
  const wokeAtRef = useRef(-1);

  useEffect(() => {
    installWeather();
    return subscribeWeather((weather) => {
      if (weather.phase === 'wonder' && wokeAtRef.current < 0) wokePendingRef.current = true;
    });
  }, []);

  useFrame((state) => {
    const g = groupRef.current;
    if (!g) return;
    const t = state.clock.elapsedTime;
    const anchor = getCortexAnchor();
    g.position.set(anchor[0], anchor[1] + 0.34, anchor[2]);
    if (wokePendingRef.current) {
      wokeAtRef.current = t;
      wokePendingRef.current = false;
    }
    const since = wokeAtRef.current >= 0 ? t - wokeAtRef.current : -1;
    const chord = wonderChordEnvelope(since, reducedMotion);
    const breath = reducedMotion ? 0.5 : 0.5 + 0.5 * Math.sin(t * 0.45);
    for (let i = 0; i < 4; i += 1) {
      const mat = seatMats.current[i];
      if (!mat) continue;
      if (chord > 0) {
        mat.color.set(WONDER_CHORD[i]);
        mat.opacity = 0.1 + chord * 0.85;
      } else {
        mat.color.set('#aacde1');
        mat.opacity = 0.04 + breath * 0.05;
      }
    }
  });

  const seats: [number, number, number][] = [
    [0, 0.055, 0],
    [0.055, 0, 0],
    [0, -0.055, 0],
    [-0.055, 0, 0],
  ];
  return (
    <group ref={groupRef}>
      {seats.map((position, i) => (
        <mesh key={i} position={position} renderOrder={6}>
          <sphereGeometry args={[0.014, 10, 10]} />
          <meshBasicMaterial
            ref={(mat) => {
              seatMats.current[i] = mat;
            }}
            color="#aacde1"
            transparent
            opacity={0.05}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
            toneMapped={false}
          />
        </mesh>
      ))}
    </group>
  );
}

/** Status FROM the body (poster #6): a restrained magenta SCAR on a vertebra when the
 *  being hits an error — "error returns as scar/hold for correction," NOT a full red
 *  panel. Ramps in on error (conversation phase 'error', which self-clears) with an
 *  agitated pulse, then fades. Sacred magenta-red (#ff5f7a = the scar tint). */
export function ErrorScarMark({ reducedMotion }: { reducedMotion: boolean }) {
  const meshRef = useRef<THREE.Mesh>(null);
  const matRef = useRef<THREE.MeshBasicMaterial>(null);
  const intensity = useRef(0);
  useFrame((state, delta) => {
    const m = meshRef.current;
    const mat = matRef.current;
    if (!m || !mat) return;
    const target = getConversationPhase() === 'error' ? 1 : 0;
    intensity.current = reducedMotion
      ? target
      : THREE.MathUtils.damp(intensity.current, target, 4, delta);
    const pulse = reducedMotion ? 0.6 : 0.55 + 0.45 * Math.sin(state.clock.elapsedTime * 3.4); // agitated
    mat.opacity = intensity.current * (0.18 + pulse * 0.26); // restrained — never a full panel
    m.scale.setScalar(intensity.current * (0.05 + pulse * 0.022) + 1e-4);
    m.visible = intensity.current > 0.01;
  });
  return (
    <mesh ref={meshRef} position={[0.05, -0.78, 0.04]} renderOrder={6} visible={false}>
      <sphereGeometry args={[1, 12, 12]} />
      <meshBasicMaterial
        ref={matRef}
        color="#ff5f7a"
        transparent
        opacity={0}
        blending={THREE.AdditiveBlending}
        depthWrite={false}
        toneMapped={false}
      />
    </mesh>
  );
}

/** Status FROM the body (poster #6): an "auto" signal — a small gold mote ORBITING an
 *  upper vertebra while the being autonomously works (orchestrating phases). Ramps in
 *  with the work, then settles. Sacred gold (POSTURE_GOLD signal accent). */
export function AutoOrbitMark({ reducedMotion }: { reducedMotion: boolean }) {
  const meshRef = useRef<THREE.Mesh>(null);
  const matRef = useRef<THREE.MeshBasicMaterial>(null);
  const intensity = useRef(0);
  useFrame((state, delta) => {
    const m = meshRef.current;
    const mat = matRef.current;
    if (!m || !mat) return;
    const phase = getOrganismPhase();
    const orchestrating = phase === 'working' || phase === 'conducting' || phase === 'materializing';
    intensity.current = reducedMotion
      ? orchestrating
        ? 1
        : 0
      : THREE.MathUtils.damp(intensity.current, orchestrating ? 1 : 0, 3.5, delta);
    // orbit a small ring around an upper vertebra (the active seat region)
    const a = reducedMotion ? 0.6 : state.clock.elapsedTime * 1.6;
    const r = 0.09;
    m.position.set(Math.cos(a) * r, -0.55 + Math.sin(a) * r * 0.5, Math.sin(a) * r * 0.4 + 0.03);
    mat.opacity = intensity.current * 0.6;
    m.scale.setScalar(0.022);
    m.visible = intensity.current > 0.01;
  });
  return (
    <mesh ref={meshRef} renderOrder={6} visible={false}>
      <sphereGeometry args={[1, 10, 10]} />
      <meshBasicMaterial
        ref={matRef}
        color="#ffd27a"
        transparent
        opacity={0}
        blending={THREE.AdditiveBlending}
        depthWrite={false}
        toneMapped={false}
      />
    </mesh>
  );
}
