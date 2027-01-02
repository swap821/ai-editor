import { act } from 'react';
import { _roots, advance, createRoot, extend, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import BodyIntakeAnchors from '../../superbrain/components/canvas/BodyIntakeAnchors';
import BrainPointField from '../../superbrain/components/canvas/BrainPointField';
import CommandNerve3D from '../../superbrain/components/canvas/CommandNerve3D';
import { SCENE_UNIFORMS } from '../../superbrain/components/canvas/SuperbrainScene';
import type { PhysicalBodyProjection } from '../../superbrain/lib/bodyPosture';
import { __resetConversationPhaseForTests, setConversationPhase } from '../../superbrain/lib/conversationPhaseBus';
import { __resetFunnelAnchorForTests } from '../../superbrain/lib/funnelAnchorBus';
import { clearImpulses, IMPULSES, MAX_IMPULSES, sendImpulse, SPINE_MS } from '../../superbrain/lib/nerveImpulse';
import { __resetSpineFusionForTests, setBodyGroupWorldMatrix } from '../../superbrain/lib/spineFusionBus';
import { __resetTabStoreForTests, showContentSurface } from '../../superbrain/lib/tabStore';

vi.mock('../../superbrain/lib/brainScene', () => ({ preloadBrainScene() {} }));
extend({ Group: THREE.Group, Mesh: THREE.Mesh, Points: THREE.Points, BufferGeometry: THREE.BufferGeometry,
  SphereGeometry: THREE.SphereGeometry, MeshBasicMaterial: THREE.MeshBasicMaterial,
  MeshStandardMaterial: THREE.MeshStandardMaterial });

const quiet = { coherence: 'fresh', verification: { state: 'none' }, membrane: { state: 'clear' } };
/** What the stores make of it: nothing to do, thinking about your question, at work. */
const RESTING: PhysicalBodyProjection = { ...quiet, phase: 'resting', taskState: 'idle', motion: 'calm', cortex: { posture: 'rest' } };
const THINKING: PhysicalBodyProjection = { ...quiet, phase: 'understanding', taskState: 'understood', motion: 'attention', cortex: { posture: 'attention' } };
const WORKING: PhysicalBodyProjection = { ...quiet, phase: 'acting', taskState: 'working', motion: 'conduct', cortex: { posture: 'conduct' } };

let clock = 0;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  clock = 10_000;
  vi.spyOn(performance, 'now').mockImplementation(() => clock);
  const send = document.createElement('button'); send.className = 'gagos-send'; document.body.append(send);
  vi.spyOn(send, 'getBoundingClientRect').mockReturnValue(new DOMRect(120, 640, 44, 44));
});
afterEach(() => {
  document.querySelector('.gagos-send')?.remove();
  __resetSpineFusionForTests(); __resetFunnelAnchorForTests(); __resetTabStoreForTests();
  __resetConversationPhaseForTests(); clearImpulses();
  vi.restoreAllMocks(); vi.unstubAllGlobals();
});

/** The real points, nerve and frame loop on one clock; only WebGL is replaced. */
async function being(reduced = false) {
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: reduced }));
  const canvas = document.createElement('canvas'), root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const camera = new THREE.PerspectiveCamera(26, 1, 0.1, 100);
  camera.position.set(0, 0, 15); camera.updateMatrixWorld();
  const source = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial({ color: '#7bf5fb' }));
  const uniforms = { ...SCENE_UNIFORMS, uTime: { value: 0 }, uArrival: { value: 0 }, uIgnite: { value: 0 } };
  const gl = { domElement: canvas, getPixelRatio: () => 1, setSize() {}, setPixelRatio() {}, render() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), camera, frameloop: 'never', size: { width: 720, height: 720, left: 0, top: 0 } });
  setBodyGroupWorldMatrix(new THREE.Matrix4());
  const show = (physical: PhysicalBodyProjection, lineOpen = false) => act(async () => { root.render(<>
    <BrainPointField source={source} uniforms={uniforms} count={96} spineCount={256} spineScale={0.4} physical={physical}
      intakeAttentionActive={lineOpen} />
    <BodyIntakeAnchors physical={physical} />
    <CommandNerve3D reducedMotion={reduced} />
  </>); });
  await show(RESTING);
  const step = (ms: number) => { clock += ms; act(() => advance(clock / 1000, false, store.getState())); };
  step(16);
  const named = (name: string) => store.getState().scene.getObjectByName(name)!;
  const body = store.getState().scene.getObjectByProperty('type', 'Points') as THREE.Points;
  return {
    show, step, u: (body.material as THREE.ShaderMaterial).uniforms,
    /** For [ms, ...] of real time in pictures of 16 ms. */
    run: (ms: number) => { for (let left = ms; left > 0; left -= 16) step(Math.min(16, left)); },
    lights: () => (named('nerve-lights').children as THREE.Mesh[]).filter((core) => core.visible),
    words: named('nerve-words'), root: named('nerve-root'),
    balls: ['nerve-words', 'nerve-root', 'nerve-lights'].flatMap((name) => named(name).children as THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>[]),
    end: async () => { await act(async () => { root.unmount(); }); source.geometry.dispose(); (source.material as THREE.Material).dispose(); },
  };
}

it('stays bright while it thinks about your question, and makes room only for open work', async () => {
  const { show, run, u, end } = await being();
  try {
    setConversationPhase('thinking'); await show(THINKING); run(3000);
    expect(u.uBodyOpacity.value).toBeGreaterThan(0.99);
    // Work somewhere behind the scenes, with nothing open beside it: still nothing to make room for.
    setConversationPhase('idle'); await show(WORKING); run(3000);
    expect(u.uBodyOpacity.value).toBeGreaterThan(0.99);
    showContentSurface({ filepath: 'fixture://work', language: '', code: 'A' }); run(4000);
    expect(u.uBodyOpacity.value).toBeLessThan(0.3);
  } finally { await end(); }
});

it('lets the lamp on its head go to your words while you write them, and back when you stop', async () => {
  const { show, run, u, end } = await being();
  try {
    await show(RESTING, true); run(2500);
    expect(u.uLamp.value.y).toBeGreaterThan(0.4); // the line is open, but nobody writes
    sendImpulse('word', clock); run(2500);
    expect(u.uLamp.value.y).toBeLessThan(0.3);
    run(6500);
    expect(u.uLamp.value.y).toBeGreaterThan(0.4);
    showContentSurface({ filepath: 'fixture://work', language: '', code: 'A' }); run(3000);
    expect(u.uLamp.value.x).toBeGreaterThan(0.5); // the open room stands at its other side
  } finally { await end(); }
});

it('runs waves over its head while it thinks; Stop holds them where they are', async () => {
  const { show, run, u, end } = await being();
  try {
    run(500);
    expect(u.uWave.value.y).toBe(0);
    setConversationPhase('thinking'); await show(THINKING); run(800);
    expect(u.uWave.value.y).toBeGreaterThan(1);
    const crest = u.uWave.value.x; run(200);
    expect(u.uWave.value.x).toBeGreaterThan(crest + 0.1); // what you sent is taken in from the back
    await show({ ...THINKING, phase: 'stopped', cortex: { posture: 'stopped' } });
    const held = [...u.uWave.value.toArray(), ...u.uLamp.value.toArray()]; run(800);
    expect([...u.uWave.value.toArray(), ...u.uLamp.value.toArray()]).toEqual(held);
  } finally { await end(); }
});

it('runs no wave with less motion', async () => {
  const { show, run, u, end } = await being(true);
  try {
    setConversationPhase('thinking'); await show(THINKING); run(800);
    expect(u.uWave.value.y).toBe(0);
    expect(u.uLamp.value.w).toBeCloseTo(0.65, 5);
  } finally { await end(); }
});

it('carries a word from the line into the root, and there a ring spreads over the ground', async () => {
  const { run, step, u, lights, words, root, end } = await being();
  try {
    expect(lights()).toHaveLength(0);
    sendImpulse('word'); step(IMPULSES.word.travelMs * 0.2);
    const [light] = lights();
    expect(light.position.distanceTo(words.position)).toBeLessThan(light.position.distanceTo(root.position));
    step(IMPULSES.word.travelMs * 0.6);
    expect(light.position.distanceTo(root.position)).toBeLessThan(light.position.distanceTo(words.position));
    expect(u.uDrops.value.y).toBe(0);
    const calm = root.scale.x;
    step(IMPULSES.word.travelMs * 0.3);
    expect(lights()).toHaveLength(0);
    expect(root.scale.x).toBeGreaterThan(calm + 0.1);
    expect(u.uDrops.value.y).toBeGreaterThan(0.2);
    const near = u.uDrops.value.x;
    run(300);
    expect(u.uDrops.value.x).toBeGreaterThan(near + 0.3);
    // The ground it spreads over is the fused cord's own, not the scene's middle.
    expect(u.uGround.value.z).toBeCloseTo(1.33 * 0.4, 5);
  } finally { await end(); }
});

it('answers what you sent when it arrives, not when you press the key', async () => {
  const { show, run, step, u, end } = await being();
  try {
    sendImpulse('send', clock + 120); setConversationPhase('thinking'); await show(THINKING);
    step(16); run(120 + IMPULSES.send.travelMs - 60);
    expect(u.uWakeWave.value).toBeLessThan(0.01);
    run(150);
    expect(u.uWakeWave.value).toBeGreaterThan(0.1);
    run(1500);
    expect(u.uWakeWave.value).toBe(1);
    expect(u.uAwaken.value).toBeGreaterThan(0.9);
  } finally { await end(); }
});

it('sends what it says down the spine, through the nerve, to the words', async () => {
  const { show, run, step, u, lights, words, root, end } = await being();
  try {
    setConversationPhase('streaming'); await show(WORKING); run(800);
    expect(u.uVoiceAt.value).toBe(-1);
    sendImpulse('voice', clock + SPINE_MS); step(SPINE_MS * 0.3);
    const high = u.uVoiceAt.value;
    step(SPINE_MS * 0.5);
    expect(high).toBeGreaterThan(u.uVoiceAt.value);
    expect(u.uVoiceAt.value).toBeGreaterThan(0);
    expect(u.uReplyRise.value).toBeGreaterThan(0.95);
    expect(lights()).toHaveLength(0);
    step(SPINE_MS * 0.2 + IMPULSES.voice.travelMs * 0.2);
    expect(u.uVoiceAt.value).toBe(-1);
    const [light] = lights();
    expect(light.position.distanceTo(root.position)).toBeLessThan(light.position.distanceTo(words.position));
    expect((light.material as THREE.MeshBasicMaterial).color.getHexString()).toBe('7bf5fb');
    step(IMPULSES.voice.travelMs * 0.6);
    expect(light.position.distanceTo(words.position)).toBeLessThan(light.position.distanceTo(root.position));
    expect(u.uBodyOpacity.value).toBeGreaterThan(0.99);
  } finally { await end(); }
});

it('has no ball of light with a hard outline', async () => {
  const { balls, end } = await being();
  try {
    expect(balls).toHaveLength(5 + MAX_IMPULSES);
    for (const { material } of balls) {
      const shader = { uniforms: {}, vertexShader: THREE.ShaderLib.basic.vertexShader, fragmentShader: THREE.ShaderLib.basic.fragmentShader };
      material.onBeforeCompile(shader as THREE.WebGLProgramParametersWithUniforms, null!);
      expect(shader.fragmentShader).toContain('diffuseColor.a *= pow(');
      // Two looks, two programs: with one key the second would be drawn like the first.
      expect(material.customProgramCacheKey()).toBe(shader.fragmentShader.includes(', 0.7)') ? 'nerve_ball_round_v1' : 'nerve_ball_glow_v1');
    }
  } finally { await end(); }
});

it('moves nothing when motion is paused: the end that was reached brightens, that is all', async () => {
  const { step, run, u, lights, root, end } = await being(true);
  try {
    sendImpulse('word'); step(IMPULSES.word.travelMs / 2);
    expect(lights()).toHaveLength(0);
    run(IMPULSES.word.travelMs / 2 + 20);
    expect(root.scale.x).toBeGreaterThan(1.1);
    expect(u.uDrops.value.toArray()).toEqual([0, 0, 0, 0]);
    sendImpulse('voice', clock + SPINE_MS); step(SPINE_MS / 2);
    expect(u.uVoiceAt.value).toBe(-1);
  } finally { await end(); }
});
