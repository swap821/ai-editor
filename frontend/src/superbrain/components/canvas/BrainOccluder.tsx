// The being's head is solid. This unseen surface lies a little inside its dots and hides
// what is behind it. Where the head opens (openPlaces) it has a hole, and through the hole
// one sees the network, in a soft light of its own colour, and the head's inner wall.
import { useEffect, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { bodyHoldForProjection, type PhysicalBodyProjection } from '@/lib/bodyPosture';
import { subscribeCognition } from '@/lib/cognitionBus';
import { getConversationPhase } from '@/lib/conversationPhaseBus';
import { OPEN_GLSL, openPlaces } from '@/lib/openPlaces';
import { useReducedMotion } from '@/lib/reducedMotion';
import { HUBS } from './nodeLatticeData';

/** Deeper than the deepest furrow, in the head's own size. */
const INSIDE = 0.032;

const VERTEX = /* glsl */ `
  uniform float uInside; varying vec3 vPlace;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position - normal * uInside, 1.0);
    vPlace = mv.xyz;
    gl_Position = projectionMatrix * mv;
  }`;
const HIDES = /* glsl */ `
  varying vec3 vPlace; ${OPEN_GLSL}
  void main() { if (openAt(vPlace) > 0.5) discard; gl_FragColor = vec4(0.0); }`;
/** One soft light per place, in its own colour: a square before the eye, over the whole opening.
 *  Faint: inside the head it is night, and the network are its stars. */
const LIGHT_VERTEX = /* glsl */ `
  attribute float aPlace; attribute vec3 aHue;
  uniform vec4 uOpen[${HUBS.length}]; varying vec2 vAt; varying vec3 vHue;
  void main() {
    vec4 open = uOpen[int(aPlace + 0.5)];
    vAt = position.xy; vHue = aHue;
    gl_Position = open.w > 0.0 ? projectionMatrix * vec4(open.xyz + vec3(position.xy * open.w * 1.5, 0.0), 1.0) : vec4(2.0, 2.0, 2.0, 1.0);
  }`;
const LIGHT_FRAGMENT = /* glsl */ `
  varying vec2 vAt; varying vec3 vHue;
  void main() {
    float away = length(vAt); if (away > 1.0) discard;
    float soft = 1.0 - away;
    gl_FragColor = vec4(vHue * (0.04 * soft * soft * soft + 0.02 * pow(soft, 7.0)), 1.0);
  }`;

function lightsShape(): THREE.BufferGeometry {
  const at: number[] = [], place: number[] = [], hue: number[] = [], index: number[] = [];
  HUBS.forEach(({ color }, i) => {
    const { r, g, b } = new THREE.Color(color);
    for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { at.push(x, y, 0); place.push(i); hue.push(r, g, b); }
    index.push(...[0, 1, 2, 0, 2, 3].map((corner) => i * 4 + corner));
  });
  const shape = new THREE.BufferGeometry().setIndex(index);
  shape.setAttribute('position', new THREE.Float32BufferAttribute(at, 3));
  shape.setAttribute('aPlace', new THREE.Float32BufferAttribute(place, 1));
  shape.setAttribute('aHue', new THREE.Float32BufferAttribute(hue, 3));
  return shape;
}

export function BrainOccluder({ source, arrival, physical }: {
  source: THREE.Object3D;
  /** 1 while the being streams in, 0 when it stands. */
  arrival: { value: number };
  physical?: PhysicalBodyProjection;
}) {
  const head = useRef<THREE.Group>(null);
  const lights = useRef<THREE.Mesh>(null);
  const reduced = useReducedMotion();

  const made = useMemo(() => {
    source.updateMatrixWorld(true);
    const parts: { geometry: THREE.BufferGeometry; matrix: THREE.Matrix4 }[] = [];
    source.traverse((object) => {
      if (object instanceof THREE.Mesh) parts.push({ geometry: object.geometry, matrix: object.matrixWorld.clone() });
    });
    // The model is a hundred times as large as the head it becomes.
    const size = parts.length ? new THREE.Vector3().setFromMatrixScale(parts[0].matrix).x : 1;
    return {
      parts,
      hides: new THREE.ShaderMaterial({
        vertexShader: VERTEX, fragmentShader: HIDES, colorWrite: false,
        uniforms: { uOpen: openPlaces.uOpen, uAlong: openPlaces.uAlong, uInside: { value: INSIDE / size } },
      }),
      shape: lightsShape(),
      shines: new THREE.ShaderMaterial({
        vertexShader: LIGHT_VERTEX, fragmentShader: LIGHT_FRAGMENT, uniforms: { uOpen: openPlaces.uOpen },
        transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false,
      }),
    };
  }, [source]);
  useEffect(() => () => { made.hides.dispose(); made.shines.dispose(); made.shape.dispose(); }, [made]);

  useEffect(() => subscribeCognition((event) => openPlaces.worksAt(event, performance.now() / 1000)), []);

  useFrame((_state, delta) => {
    const awake = !bodyHoldForProjection(physical, false) && physical?.cortex.posture !== 'stopped' && physical?.phase !== 'stopped';
    openPlaces.tick(delta, performance.now() / 1000, {
      awake,
      thinking: getConversationPhase() === 'thinking' || physical?.phase === 'planning',
      checking: physical?.cortex.posture === 'verify',
    }, reduced);
    // While the dots still fly there is no head that could hide anything.
    if (head.current) head.current.visible = arrival.value < 0.25;
    if (lights.current) lights.current.visible = openPlaces.anyOpen;
  });

  // Set at the draw itself, when head and eye stand where this picture shows them. The
  // surface is drawn first, so the dots and the network read the same places.
  const follow: THREE.Mesh['onBeforeRender'] = (_renderer, _scene, camera) => {
    if (head.current) openPlaces.follow(head.current, camera);
  };

  return (
    <group ref={head} name="head-surface">
      {made.parts.map(({ geometry, matrix }, i) => (
        <mesh key={i} geometry={geometry} material={made.hides} matrix={matrix} matrixAutoUpdate={false}
          renderOrder={-10} frustumCulled={false} onBeforeRender={follow} />
      ))}
      <mesh ref={lights} geometry={made.shape} material={made.shines} renderOrder={2} frustumCulled={false} />
    </group>
  );
}
