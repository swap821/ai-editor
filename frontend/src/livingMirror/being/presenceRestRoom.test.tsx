import { act } from 'react';
import { _roots, createRoot, type RootState } from '@react-three/fiber';
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import PresenceViewport from '../../superbrain/components/canvas/PresenceViewport';

// From 2026-12-08 to 12-27 the operator's GAGOS showed a black screen. #851 had moved
// the Guided/Expert switch from the top of the face to the input field, and the being
// was still given only what lies below that switch: a strip as high as a thumb. Every
// test kept the switch at the top. These rectangles were measured on their laptop
// (1920x1080 at 125 percent) in a normal browser window.
const STAGE = new DOMRect(0, 0, 1536, 778);
const PANE = new DOMRect(450, 0, 1086, 778);

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }));
});
afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

function put(host: HTMLElement, tag: string, className: string, rect: DOMRect) {
  const element = document.createElement(tag);
  element.className = className;
  vi.spyOn(element, 'getBoundingClientRect').mockReturnValue(rect);
  host.append(element);
  return element;
}

it.each([
  { where: 'at the input field, as it stands since #851', mode: new DOMRect(1023, 626, 174, 60), height: 778 },
  { where: 'at the top, as it stood before', mode: new DOMRect(700, 12, 240, 54), height: 778 - 66 - 12 },
])('gives the being at rest the whole pane with the switch $where', async ({ mode, height }) => {
  const host = document.createElement('div');
  host.className = 'lm-app';
  host.dataset.working = 'false';
  document.body.append(host);
  put(host, 'div', 'lm-scene', PANE);
  put(host, 'header', 'lm-header', new DOMRect(0, 0, 0, 0));
  put(host, 'div', 'gagos-experience-mode', mode);
  put(host, 'div', 'gagos-chat', new DOMRect(709, 694, 560, 68));
  const canvas = put(host, 'canvas', '', STAGE) as HTMLCanvasElement;
  const root = createRoot(canvas);
  const renderer = {
    domElement: canvas, getPixelRatio: () => 1.25, render() {}, setSize() {}, setPixelRatio() {},
  } as unknown as RootState['gl'];
  await root.configure({
    gl: renderer, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(),
    frameloop: 'never', size: { width: STAGE.width, height: STAGE.height, left: 0, top: 0 },
  });
  try {
    await act(async () => { root.render(<PresenceViewport />); });
    const { view } = _roots.get(canvas)!.store.getState().camera as THREE.PerspectiveCamera;
    expect(view).toMatchObject({ enabled: true, fullWidth: PANE.width, fullHeight: height });
  } finally {
    await act(async () => { root.unmount(); });
  }
});
