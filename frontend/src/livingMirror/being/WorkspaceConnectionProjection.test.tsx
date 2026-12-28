import { act, cleanup, render } from '@testing-library/react';
import { PerspectiveCamera, type Matrix4 } from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TabSnapshot } from '../../superbrain/lib/tabStore';
import type { WorkPlaneAttentionTarget } from '../../superbrain/lib/brainAttentionPosture';
import { NERVE_DOCK_MOVED } from './workspaceConnection';
import { WorkspaceConnectionProjection } from './WorkspaceConnectionProjection';

const scene = vi.hoisted(() => ({
  frame: undefined as undefined | ((state: unknown) => void),
  bodyAvailable: true,
  rim: undefined as undefined | { rect: { z: number } },
}));

// The renderer, GPU objects and live body publication are outside this test.
vi.mock('@react-three/fiber', () => ({
  useFrame: (callback: (state: unknown) => void) => { scene.frame = callback; },
  useThree: (selector: (state: unknown) => unknown) =>
    selector({ gl: { domElement: document.querySelector('canvas') } }),
}));
vi.mock('./WorkspaceRimPoints', () => ({ WorkspaceRimPoints: ({ state }: { state: { rect: { z: number } } }) => { scene.rim = state; return null; } }));
vi.mock('./WorkspaceNerve', () => ({ WorkspaceNerve: () => null }));
vi.mock('./workspaceNerveState', () => ({
  createWorkspaceNerve: () => ({ mesh: null, points: null, material: null, dustMaterial: null }),
}));
vi.mock('../../superbrain/lib/beingMode', () => ({ readBeingMode: () => 'points' }));
vi.mock('../../superbrain/lib/spineFusionBus', () => ({
  copyBodyGroupWorldMatrix: (target: Matrix4) => { target.identity(); return scene.bodyAvailable; },
  getBrainDockScale: () => 1,
  getCortexAnchor: () => [0, 0, 0],
  getSpineFusion: () => ({ ready: true, spineScale: 1, weld: [0, 0, 0] }),
}));
vi.mock('../../superbrain/lib/reducedMotion', () => ({ useReducedMotion: () => false }));

const camera = new PerspectiveCamera(90, 1, 0.1, 100);
camera.position.set(0, 0, 10);
camera.updateMatrixWorld();

const snapshot = {
  focusId: 'history',
  tabs: [],
  panels: [{ id: 'history', open: true, seatIndex: 2 }],
} as unknown as TabSnapshot;

let dockTop = 0;
function mount(surfaceId: string, shown = snapshot, page = '', work = '') {
  document.body.innerHTML = `<div class="lm-app" ${page}><canvas></canvas>
    <section class="lm-surface" data-workspace-id="${surfaceId}">${work}</section>
    <svg style="visibility: hidden"><path></path><circle></circle></svg><div id="host"></div></div>`;
  const svg = document.querySelector('svg') as SVGSVGElement;
  const attention: { current: WorkPlaneAttentionTarget | null } = { current: null };
  const view = render(
    <WorkspaceConnectionProjection overlayRef={{ current: svg }} snapshot={shown} attentionTargetRef={attention} />,
    { container: document.getElementById('host')! },
  );
  return { svg, path: svg.querySelector('path')!, contact: svg.querySelector('circle')!, attention, view };
}

function step() {
  act(() => scene.frame!({ camera, gl: { getPixelRatio: () => 1 } }));
}

beforeEach(() => {
  scene.frame = undefined;
  scene.bodyAvailable = true;
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const box = this.matches('canvas') ? { x: 100, y: 50, width: 400, height: 400 }
      : this.matches('.lm-surface') ? { x: 600, y: 100, width: 600, height: 600 }
      : this.matches('[data-nerve-dock]') ? { x: 600, y: dockTop, width: 1, height: 20 }
        : { x: 20, y: 10, width: 1200, height: 800 };
    return { ...box, left: box.x, top: box.y, right: box.x + box.width, bottom: box.y + box.height, toJSON: () => box };
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

it('draws the points of a result as an outline, and along the nerve when work stands beside the conversation', () => {
  const result = { focusId: 'result-1', panels: [], tabs: [{ id: 'result-1', kind: 'content', lifecycle: 'live', phaseStartedAt: 0, seatIndex: 2 }] } as unknown as TabSnapshot;
  mount('result-1', result);
  step();
  expect(scene.rim!.rect.z).toBe(604);
  cleanup();
  mount('result-1', result, 'data-work="beside"');
  step();
  expect(scene.rim!.rect.z).toBeLessThan(8);
});

describe('WorkspaceConnectionProjection', () => {
  it('connects the body to the focused panel and publishes where attention should turn', () => {
    const { svg, path, contact, attention } = mount('history');
    step();
    expect(svg.style.visibility).toBe('visible');
    expect(svg.getAttribute('viewBox')).toBe('0 0 1200 800');
    expect(svg.getAttribute('data-connection-kind')).toBe('workspace');
    expect(path.getAttribute('d')).toMatch(/^M/);
    expect(path.getAttribute('stroke-dashoffset')).toBe('0');
    expect(contact.style.visibility).toBe('visible');
    expect(contact.getAttribute('cx')).not.toBeNull();
    // The cortex projects to the canvas centre (300, 250); the panel centre is (900, 400).
    expect(attention.current).toEqual({ targetId: 'history', lateral: 1, vertical: 0.75 });
  });

  it('leads to the job the room points out, also when the room changes or is scrolled', () => {
    dockTop = 340;
    const { contact } = mount('history', snapshot, '', '<div><i data-nerve-dock></i></div>');
    const led = () => { step(); return Number(contact.getAttribute('cy')); };
    expect(led()).toBe(350 - 10);
    dockTop = 440;
    expect(led()).toBe(340);
    window.dispatchEvent(new Event(NERVE_DOCK_MOVED));
    expect(led()).toBe(440);
    dockTop = 240;
    document.querySelector('.lm-surface > div')!.dispatchEvent(new Event('scroll'));
    expect(led()).toBe(240);
  });

  it('paints nothing when the readable surface belongs to another workspace', () => {
    const { svg, path, attention } = mount('someone-else');
    step();
    expect(svg.style.visibility).toBe('hidden');
    expect(path.getAttribute('d')).toBeFalsy();
    expect(attention.current).toBeNull();
  });

  it('retracts the paint and attention when the body is lost, and again on unmount', () => {
    const { svg, path, contact, attention, view } = mount('history');
    const expectCleared = () => {
      expect(svg.style.visibility).toBe('hidden');
      expect(contact.style.visibility).toBe('hidden');
      expect(path.getAttribute('d')).toBe('');
      expect(attention.current).toBeNull();
    };
    step();
    scene.bodyAvailable = false;
    step();
    expectCleared();
    scene.bodyAvailable = true;
    step();
    expect(svg.style.visibility).toBe('visible');
    view.unmount();
    expectCleared();
  });
});
