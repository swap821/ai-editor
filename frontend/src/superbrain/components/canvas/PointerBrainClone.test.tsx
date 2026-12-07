import { cleanup, render, screen, within } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CognitionUniforms } from './cognitionUniforms';
import { PointerBrainClone } from './PointerBrainClone';

type Frame = (state: unknown, delta: number) => void;

const mocks = vi.hoisted(() => ({
  useFrame: vi.fn(),
  useTabStore: vi.fn(),
  orchestrate: vi.fn(),
  layout: vi.fn(),
  posture: vi.fn(),
  useBrainScene: vi.fn(),
  colors: vi.fn(),
  makeMaterial: vi.fn(),
}));

vi.mock('@react-three/fiber', () => ({
  useFrame: mocks.useFrame,
  useThree: (select: (state: unknown) => unknown) => select({ size: { width: 1200, height: 800 } }),
}));
vi.mock('@/lib/tabStore', () => ({ useTabStore: mocks.useTabStore }));
vi.mock('@/lib/livingOrchestrator', () => ({ deriveLivingOrchestration: mocks.orchestrate }));
vi.mock('@/lib/livingWorkspaceLayout', () => ({ deriveBrainPresenceLayout: mocks.layout }));
vi.mock('./BrainModel', () => ({ BEING_MODE: 'points', BRAIN_SCALE: 2 }));
vi.mock('@/lib/brainScene', () => ({ useBrainScene: mocks.useBrainScene }));
vi.mock('./brainRegionColors', () => ({ applyRegionVertexColors: mocks.colors }));
vi.mock('@/lib/brainMaterial', () => ({ makeBrainMaterial: mocks.makeMaterial }));
vi.mock('@/lib/brainAttentionPosture', () => ({ deriveBrainAttentionPosture: mocks.posture }));
vi.mock('./SubsystemErrorBoundary', () => ({
  SubsystemErrorBoundary: ({ name, children }: { name: string; children: React.ReactNode }) => (
    <div data-testid={name}>{children}</div>
  ),
}));
vi.mock('../../core/CorticalNerves/DeliberationOverlay', () => ({ default: () => <span data-testid="overlay-body" /> }));

const uniforms = { uBreath: { value: 0 } } as unknown as CognitionUniforms;
const still = { pitch: 0, roll: 0, offsetX: 0, offsetY: 0, intensity: 0, scaleBoost: 0 };
const moved = { pitch: 1, roll: 1, offsetX: 1, offsetY: 1, intensity: 1, scaleBoost: 1 };
const baseLayout = {
  mode: 'center',
  miniBrainPosition: [1, 2, 3],
  miniBrainScale: 0.5,
  miniBrainOpacity: 0.9,
  pointerInfluence: 0.5,
};

let source: THREE.Group;
let material: THREE.MeshBasicMaterial;

function mount(reducedMotion = false) {
  return render(<PointerBrainClone uniforms={uniforms} tier={'high' as never} reducedMotion={reducedMotion} />);
}

function runFrame(container: HTMLElement, pointer: { x: number; y: number }) {
  const body = {
    position: new THREE.Vector3(),
    rotation: new THREE.Euler(),
    scale: new THREE.Vector3(1, 1, 1),
    lookAt: vi.fn(),
  };
  Object.assign(container.querySelector('group') as Element, body);
  const camera = { position: new THREE.Vector3(0, 0, 10) };
  const frame = mocks.useFrame.mock.lastCall?.[0] as Frame;
  // A very long step lets every damped value arrive at its target.
  frame({ pointer, camera }, 100);
  expect(body.lookAt).toHaveBeenCalledWith(camera.position);
  return body;
}

describe('PointerBrainClone', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubEnv('NODE_ENV', 'test');
    vi.spyOn(console, 'error').mockImplementation(() => {});
    source = new THREE.Group();
    source.add(new THREE.Mesh());
    material = new THREE.MeshBasicMaterial();
    mocks.useBrainScene.mockReturnValue(source);
    mocks.makeMaterial.mockReturnValue(material);
    mocks.useTabStore.mockReturnValue({ tabs: [], focusId: null, attention: null, panels: [] });
    mocks.orchestrate.mockReturnValue({ workspaceCount: 2, attention: null });
    mocks.layout.mockReturnValue(baseLayout);
    mocks.posture.mockReturnValue(still);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it('dresses a clone of the scene, mounts the overlay and disposes its material', () => {
    const dispose = vi.spyOn(material, 'dispose');
    const view = mount();
    const clone = mocks.colors.mock.lastCall?.[0] as THREE.Group;
    const mesh = clone.children[0] as THREE.Mesh;

    expect(clone).not.toBe(source);
    expect(mesh.material).toBe(material);
    expect(mesh.renderOrder).toBe(18);
    expect((source.children[0] as THREE.Mesh).material).not.toBe(material);
    expect(material).toMatchObject({ transparent: true, opacity: 0, depthWrite: false });
    expect(mocks.makeMaterial).toHaveBeenCalledWith({ tier: 'high', uniforms, nodeBrain: false });
    expect(within(screen.getByTestId('DeliberationOverlay')).getByTestId('overlay-body')).toBeInTheDocument();
    expect(dispose).not.toHaveBeenCalled();
    view.unmount();
    expect(dispose).toHaveBeenCalledOnce();
  });

  it.each([
    ['active', true],
    ['retracting', false],
  ])('derives the layout with an %s approval tab and exposes it on the dev hook', (lifecycle, approvalHeld) => {
    mocks.useTabStore.mockReturnValue({ tabs: [{ kind: 'approval', lifecycle }], panels: [] });
    const host = window as typeof window & { __getBrainPresenceLayout?: () => unknown };
    const view = mount();

    expect(mocks.layout).toHaveBeenLastCalledWith({
      workspaceCount: 2,
      viewportWidth: 1200,
      viewportHeight: 800,
      points: true,
      approvalHeld,
    });
    expect(host.__getBrainPresenceLayout?.()).toBe(baseLayout);
    view.unmount();
    expect(host.__getBrainPresenceLayout).toBeUndefined();
  });

  it('follows the pointer and fades in to the layout opacity', () => {
    const body = runFrame(mount().container, { x: 1, y: 1 });

    expect(body.position.x).toBeCloseTo(1.73);
    expect(body.position.y).toBeCloseTo(2.4);
    expect(body.position.z).toBeCloseTo(3);
    expect(body.rotation.z).toBeCloseTo(0.04);
    expect(body.scale.x).toBeCloseTo(1.04);
    expect(material.opacity).toBeCloseTo(0.9);
  });

  it('softens pointer, posture and opacity under reduced motion', () => {
    mocks.posture.mockReturnValue({ ...still, pitch: 1 });
    const body = runFrame(mount(true).container, { x: 1, y: 1 });

    expect(body.position.x).toBeCloseTo(1.2555);
    expect(body.position.y).toBeCloseTo(2.14);
    expect(body.rotation.x).toBeCloseTo(0.285);
    expect(material.opacity).toBeCloseTo(0.58);
  });

  it('shortens posture travel when docked but keeps its tilt and swell', () => {
    mocks.layout.mockReturnValue({ ...baseLayout, mode: 'docked' });
    mocks.posture.mockReturnValue(moved);
    const body = runFrame(mount().container, { x: 0, y: 0 });

    expect(body.position.x).toBeCloseTo(1.432);
    expect(body.position.y).toBeCloseTo(2.324);
    expect(body.position.z).toBeCloseTo(3.0288);
    expect(body.rotation.x).toBeCloseTo(0.75);
    expect(body.rotation.z).toBeCloseTo(1.45);
    expect(body.scale.x).toBeCloseTo(2.54);
  });
});
