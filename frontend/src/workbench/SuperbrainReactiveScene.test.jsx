// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SuperbrainReactiveScene } from './SuperbrainReactiveScene';

vi.mock('@react-three/drei', () => ({
  Line: ({ points, color, opacity, 'data-testid': testId }) => (
    <div data-testid={testId || 'plain-line'} data-points={points.length} data-color={color} data-opacity={opacity} />
  ),
}));
vi.mock('./superbrainReactiveHelpers', () => ({
  CONDUCTOR_COLORS: { held: '#aa5500' },
  beadPointsForProgress: () => [[0, 0, 0], [0, 1, 0]],
  sampleWorldPosition: () => [0, 0, 0],
  getStableRandom: () => 0.5,
}));
vi.mock('./SuperbrainReactiveParts', () => ({ CortexAttentionCurrent: () => null }));
vi.mock('../superbrain/lib/spineAnatomy', () => ({ SEGMENT_ANCHORS: [0, 1, 2] }));
vi.mock('../superbrain/lib/spineFusionBus', () => ({ getBrainDockScale: () => 2 }));

function sceneProps(overrides = {}) {
  const base = {
    actionPresentationStopped: false, attentionOnInput: false,
    aurora: { intensity: 0 }, auroraColor: '#ffffff', auroraMaterialRef: { current: null },
    auroraMeshRef: { current: null }, auroraScale: 1, bodyEffectsGroupRef: { current: null },
    branchLineNodesRef: { current: {} }, coherenceOpacity: 0.5,
    conductor: { trunkTint: '#123456' }, conductorHeld: false, conductorLineOpacity: 0.5,
    conductorLineWidth: 1, conductorPathPoints: [], conductorSeatSignals: [], conductorStopped: false,
    cortex: new THREE.Vector3(0, 0, 0), cortexCueGroupsRef: { current: [] },
    cortexCurrentColor: '#ffffff', cortexCurrentPaths: [], cortexPostureColor: '#ffffff',
    cortexPostureOpacity: 0.2, councilDissentPaths: [], focusSeatIndex: null, heldApprovalSeat: null,
    lightnings: [], membraneColor: '#ffffff', membraneOpacity: 0.4, membraneRef: { current: null },
    memoryFieldColor: '#ffffff', memoryFieldPosition: [0, 0, 0], memoryFieldScale: 1,
    moteNodesRef: { current: {} }, motes: {},
    physical: { cortex: { activity: 0, convergence: 0 }, memory: { layer: 'none' }, membrane: { state: 'clear' } },
    physicalSurfaceBySeat: new Map(), reducedMotion: true,
    semanticPulseMaterialRef: { current: null }, semanticPulseMeshRef: { current: null },
    spineFlash: { intensity: 0, progress: 0 }, spineFlashBeadRef: { current: null },
    spineFlashLineRef: { current: null }, stigmergyTrails: [], syncCortexAttachment: () => {},
    tier: 'high', verificationFieldColor: '#ffffff', verificationFieldOpacity: 0.2,
    verificationFieldScale: 1, verificationState: 'none',
  };
  return { ...base, ...overrides };
}

describe('SuperbrainReactiveScene', () => {
  beforeEach(() => {
    // React DOM warns about the three.js element names; they are expected here.
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('removes lightning, spine flash and aurora when action presentation stops', () => {
    const effects = {
      lightnings: [{ id: 'bolt', points: [[0, 0, 0], [1, 1, 1]], color: '#fff', thickness: 1 }],
      spineFlash: { intensity: 1, progress: 0.5 },
      aurora: { intensity: 1 },
    };
    const view = render(<SuperbrainReactiveScene {...sceneProps(effects)} />);
    expect(Number(view.getByTestId('plain-line').getAttribute('data-opacity'))).toBeCloseTo(0.45);
    expect(view.queryByTestId('spine-flash')).not.toBeNull();
    expect(view.queryByTestId('verify-aurora')).not.toBeNull();

    view.rerender(<SuperbrainReactiveScene {...sceneProps({ ...effects, actionPresentationStopped: true })} />);
    expect(view.queryByTestId('plain-line')).toBeNull();
    expect(view.queryByTestId('spine-flash')).toBeNull();
    expect(view.queryByTestId('verify-aurora')).toBeNull();
  });

  it('tints a held conductor path, and drops the path and posture field when the conductor stops', () => {
    const path = { conductorPathPoints: [[0, 0, 0], [1, 0, 0]] };
    const view = render(<SuperbrainReactiveScene {...sceneProps(path)} />);
    expect(view.getByTestId('physical-conductor-path').getAttribute('data-color')).toBe('#123456');

    view.rerender(<SuperbrainReactiveScene {...sceneProps({ ...path, conductorHeld: true })} />);
    expect(view.getByTestId('physical-conductor-path').getAttribute('data-color')).toBe('#aa5500');
    expect(view.queryByTestId('cortex-posture-field')).not.toBeNull();

    view.rerender(<SuperbrainReactiveScene {...sceneProps({ ...path, conductorStopped: true })} />);
    expect(view.queryByTestId('physical-conductor-path')).toBeNull();
    expect(view.queryByTestId('cortex-posture-field')).toBeNull();
  });

  it('gives each membrane state its own shape', () => {
    const membrane = (state) => sceneProps({
      physical: { cortex: { activity: 0, convergence: 0 }, memory: { layer: 'none' }, membrane: { state } },
    });
    const view = render(<SuperbrainReactiveScene {...membrane('clear')} />);
    expect(view.queryByTestId('sovereign-membrane')).toBeNull();

    [['held', 2, 0], ['refused', 1, 1], ['stopped', 1, 0]].forEach(([state, rings, bars]) => {
      view.rerender(<SuperbrainReactiveScene {...membrane(state)} />);
      const shape = view.getByTestId('sovereign-membrane');
      expect(shape.querySelectorAll('torusgeometry')).toHaveLength(Number(rings));
      expect(shape.querySelectorAll('boxgeometry')).toHaveLength(Number(bars));
    });
  });

  it('places and colours a held worker mote and registers its node until it leaves', () => {
    const moteNodesRef = { current: {} };
    const motes = {
      'worker-one': { angle: 0, radius: 1, origin: new THREE.Vector3(1, 2, 3), visualState: 'held', seat: 4 },
    };
    const view = render(<SuperbrainReactiveScene {...sceneProps({ motes, moteNodesRef })} />);
    const mote = view.getByTestId('worker-mote');
    const material = mote.querySelector('meshbasicmaterial');
    expect(mote.getAttribute('position')).toBe('4,4,6');
    expect(material?.getAttribute('color')).toBe('#ffb36b');
    expect(Number(material?.getAttribute('opacity'))).toBeCloseTo(0.32);
    expect(Number(view.getByTestId('worker-branch').getAttribute('data-opacity'))).toBeCloseTo(0.2);
    expect(Object.keys(moteNodesRef.current)).toEqual(['worker-one']);
    expect(Object.values(moteNodesRef.current)[0]).toBe(mote);

    view.rerender(<SuperbrainReactiveScene {...sceneProps({ moteNodesRef })} />);
    expect(Object.keys(moteNodesRef.current)).toEqual([]);
  });

  it('draws a failed trail as a scar block and a verified trail as an arc', () => {
    const stigmergyTrails = [
      { skill_id: 1, failure_count: 1, strength: 0.5 },
      { skill_id: 2, failure_count: 0, status: 'verified', strength: 0.7 },
    ];
    const view = render(<SuperbrainReactiveScene {...sceneProps({ stigmergyTrails })} />);
    const group = view.container.querySelector('[name="cortex-trail-attachment"]');
    const scar = group?.querySelector('mesh meshbasicmaterial');
    expect(group?.querySelectorAll('boxgeometry')).toHaveLength(1);
    expect(scar?.getAttribute('color')).toBe('#ff2a2a');
    expect(Number(scar?.getAttribute('opacity'))).toBeCloseTo(0.4);
    const arc = view.getByTestId('plain-line');
    expect(arc.getAttribute('data-color')).toBe('#00e5ff');
    expect(arc.getAttribute('data-points')).toBe('6');
  });
});
