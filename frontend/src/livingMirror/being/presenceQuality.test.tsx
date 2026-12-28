import { act } from 'react';
import { _roots, advance, createRoot, useFrame, useThree, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import PresenceViewport from '../../superbrain/components/canvas/PresenceViewport';

// Seen on 28 December in a film of the real page: when a hot graphics card makes the
// picture quality step down, the library gives the camera the shape of the whole canvas.
// The picture drawn right then showed the being squeezed to 70%, its nerve torn off the line.
const box = (left: number, top: number, width: number, height: number) => ({
  left, top, width, height, x: left, y: top, right: left + width, bottom: top + height, toJSON: () => ({}) }) as DOMRect;

beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('draws no squeezed picture when the quality steps down in the middle of a frame', async () => {
  const host = document.createElement('div');
  host.className = 'lm-app';
  host.setAttribute('data-working', 'false');
  const pane = host.appendChild(document.createElement('div'));
  pane.className = 'lm-scene';
  const canvas = host.appendChild(document.createElement('canvas'));
  document.body.append(host);
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue(box(300, 50, 700, 500));
  vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(box(0, 0, 1000, 600));

  const root = createRoot(canvas);
  const store = _roots.get(canvas)!.store;
  const camera = new THREE.PerspectiveCamera(26, 1, 0.1, 200);
  const renderer = { domElement: canvas, render() {}, setSize() {}, setPixelRatio() {}, getPixelRatio: () => 1 } as unknown as RootState['gl'];
  await root.configure({ gl: renderer, scene: new THREE.Scene(), camera, frameloop: 'never', dpr: 1.5, size: { width: 1000, height: 600, top: 0, left: 0 } });

  let quality = 1.5;
  const drawn: number[] = [];
  const Governor = () => { const setDpr = useThree((state) => state.setDpr); useFrame(() => { setDpr(quality); }); return null; };
  const Picture = () => { useFrame((state) => { drawn.push(state.camera.projectionMatrix.elements[0] / state.camera.projectionMatrix.elements[5]); }, 1); return null; };
  try {
    await act(async () => { root.render(<><PresenceViewport /><Governor /><Picture /></>); });
    act(() => advance(1, false, store.getState()));
    quality = 1.1;
    act(() => advance(2, false, store.getState()));
    expect(store.getState().viewport.dpr, 'the quality did step down').toBe(1.1);
    // A pixel is as wide as it is high: both scales follow from the canvas, 600 to 1000.
    expect(drawn).toHaveLength(2);
    for (const shape of drawn) expect(shape).toBeCloseTo(600 / 1000, 6);
  } finally {
    await act(async () => { root.unmount(); });
    host.remove();
  }
});
