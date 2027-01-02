import { act } from 'react';
import { _roots, advance, createRoot, extend, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { deriveBeingPresentation } from '../../../livingMirror/being/semanticKernel';
import { derivePhysicalSnapshot } from '../../../livingMirror/being/physicalSnapshot';
import { setConversationPhase } from '../../lib/conversationPhaseBus';
import { openPlaces } from '../../lib/openPlaces';
import { BrainOccluder } from './BrainOccluder';

extend({ Group: THREE.Group, Mesh: THREE.Mesh });
beforeEach(() => vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true));
afterEach(() => { setConversationPhase('idle'); vi.unstubAllGlobals(); });

const physical = (approvalPending: boolean) => derivePhysicalSnapshot(deriveBeingPresentation({
  lifecycle: 'rest', transport: 'connected', projection: 'current', mirrorStatus: 'live', hasSnapshot: true,
  taskActivity: 'thinking', approvalPending,
} as unknown as Parameters<typeof deriveBeingPresentation>[0]));

async function head() {
  const canvas = document.createElement('canvas');
  const root = createRoot(canvas), store = _roots.get(canvas)!.store;
  const gl = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {} } as unknown as RootState['gl'];
  await root.configure({ gl, scene: new THREE.Scene(), frameloop: 'never', size: { width: 400, height: 400, left: 0, top: 0 } });
  const source = new THREE.Group();
  source.scale.setScalar(0.01);
  source.add(new THREE.Mesh(new THREE.SphereGeometry(40, 8, 6), new THREE.MeshBasicMaterial()));
  const arrival = { value: 1 };
  let time = 0;
  return {
    arrival,
    show: (held: boolean) => act(async () => { root.render(<BrainOccluder source={source} arrival={arrival} physical={physical(held)} />); }),
    run: (seconds: number) => { for (let t = 0; t < seconds; t += 1 / 60) act(() => advance(time += 1 / 60, false, store.getState())); },
    surface: () => store.getState().scene.getObjectByName('head-surface')!,
    end: () => act(async () => { root.unmount(); }),
  };
}

it('hides nothing while the being streams in, and then hides its own far side', async () => {
  const { arrival, show, run, surface, end } = await head();
  await show(false); run(0.1);
  expect(surface().visible).toBe(false);
  arrival.value = 0; run(0.1);
  expect(surface().visible).toBe(true);
  const solid = surface().children[0] as THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>;
  expect(solid.material.colorWrite).toBe(false);
  expect(solid.material.depthWrite).toBe(true);
  // 0.032 of the head's own size, in a model a hundred times as large.
  expect(solid.material.uniforms.uInside.value).toBeCloseTo(3.2, 5);
  await end();
});

it('has a light inside only while it is open, and stays closed while it waits for you', async () => {
  const { arrival, show, run, surface, end } = await head();
  arrival.value = 0;
  await show(false); run(1);
  const light = () => surface().children[1];
  expect(light().visible).toBe(false);
  setConversationPhase('thinking'); run(1);
  expect(light().visible).toBe(true);
  await show(true); run(4);
  expect(openPlaces.anyOpen).toBe(false);
  expect(light().visible).toBe(false);
  await end();
});
