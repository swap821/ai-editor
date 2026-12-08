import { useFrame } from '@react-three/fiber';
import { render } from '@testing-library/react';
import type { ComponentProps } from 'react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AnatomicalConductorOverlay from './AnatomicalConductorOverlay';

vi.mock('@react-three/fiber', () => ({
  useFrame: vi.fn(),
}));

type Props = ComponentProps<typeof AnatomicalConductorOverlay>;

function seat(seatIndex: number, role: string) {
  return {
    seatIndex,
    role,
    anchorLocal: [0, -seatIndex * 0.2, 0],
    intensity: 0.5,
    tint: '#66ccff',
    rootOpacity: 0.5,
    socketOpacity: 0.5,
    ringScale: 2,
    flowDelay: 0,
  };
}

function makeAnatomy(roles: string[], conductingSeatIndexes: number[]): Props['anatomy'] {
  return {
    vertebrae: roles.map((role, index) => seat(index, role)),
    conductingSeatIndexes,
    trunkTint: '#66ccff',
    trunkIntensity: 0.5,
  } as unknown as Props['anatomy'];
}

// One straight strand and one cauda trace, so positions along them are easy to predict.
const rootSystem = {
  strands: [
    {
      id: 'strand-a',
      role: 'error',
      flow: 'outbound',
      opacity: 0.1,
      tension: 0.5,
      beadSpeed: 0.2,
      pulseRate: 2,
      tint: '#66ccff',
      secondaryTint: '#66ccff',
      memoryTrace: 0,
      flowDelay: 0,
      side: 'left',
      channel: 'upper',
      radius: 0.004,
      startLocal: [0, 0, 0],
      midALocal: [1, 0, 0],
      midBLocal: [2, 0, 0],
      endLocal: [3, 0, 0],
    },
  ],
  caudaTraces: [
    {
      id: 'trace-a',
      flow: 'return',
      opacity: 0.2,
      memoryStrength: 0.5,
      beadSpeed: 0.2,
      flowDelay: 0,
      tint: '#66ccff',
      radius: 0.004,
      startLocal: [0, 0, 0],
      midLocal: [1, 0, 0],
      endLocal: [2, 0, 0],
    },
  ],
} as unknown as NonNullable<Props['rootSystem']>;

describe('AnatomicalConductorOverlay', () => {
  beforeEach(() => {
    // R3F elements are unknown DOM tags under jsdom; silence React's warnings about them.
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.mocked(useFrame).mockClear();
  });

  it('renders nothing when every vertebra is idle', () => {
    const { container } = render(
      <AnatomicalConductorOverlay anatomy={makeAnatomy(['idle', 'idle'], [0, 1])} reducedMotion />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('grows four fallback root fans per active vertebra, plus a trunk and beads', () => {
    const anatomy = makeAnatomy(['held', 'idle', 'active'], [0, 2]);
    const { container } = render(<AnatomicalConductorOverlay anatomy={anatomy} reducedMotion />);

    expect(container.querySelectorAll('torusGeometry')).toHaveLength(2);
    // trunk 1 + beads 3 + fans 8 + fan puncta 32 + vertebra meshes 8
    expect(container.querySelectorAll('mesh')).toHaveLength(52);
  });

  it('uses the supplied root system instead of the fallback, with no trunk for one seat', () => {
    const { container } = render(
      <AnatomicalConductorOverlay anatomy={makeAnatomy(['active'], [0])} rootSystem={rootSystem} reducedMotion />,
    );
    // strand 1 + cauda 1 + puncta 4 + 3 + vertebra meshes 4
    expect(container.querySelectorAll('mesh')).toHaveLength(13);
  });

  it('drives opacity, scale, trunk draw range and puncta positions on each frame', () => {
    const { container } = render(
      <AnatomicalConductorOverlay
        anatomy={makeAnatomy(['held', 'active'], [0, 1])}
        rootSystem={rootSystem}
        reducedMotion
      />,
    );
    // The DOM stand-ins get the three.js fields the frame callback writes to.
    const meshes = Array.from(container.querySelectorAll('mesh'), (element) =>
      Object.assign(element, {
        scale: new THREE.Vector3(1, 1, 1),
        position: new THREE.Vector3(),
        material: new THREE.MeshBasicMaterial(),
        geometry: new THREE.BoxGeometry(),
      }),
    );
    const frame = vi.mocked(useFrame).mock.calls[0][0] as (state: { clock: { elapsedTime: number } }) => void;
    frame({ clock: { elapsedTime: 4 } });

    // Order: trunk, 3 beads, fan, cauda, 4 fan puncta, 3 cauda puncta, then 4 per vertebra.
    const [trunk, , , , fan, , firstPunctum] = meshes;
    expect(trunk.geometry.drawRange.count).toBe(18);
    expect(fan.material.opacity).toBeCloseTo(0.1 * 1.34 * 0.8);
    expect(firstPunctum.position.x).toBeCloseTo(0.6);
    expect(firstPunctum.position.z).toBeCloseTo(0.09);

    const socket = meshes[13];
    expect(socket.material.opacity).toBeCloseTo(0.5 * 0.86);
    expect(socket.scale.x).toBeCloseTo(2 * (0.92 + 0.5 * 0.18 * 0.86));
  });

  it('disposes the trunk, strand and cauda geometries on unmount', () => {
    const dispose = vi.spyOn(THREE.BufferGeometry.prototype, 'dispose');
    const { unmount } = render(
      <AnatomicalConductorOverlay
        anatomy={makeAnatomy(['held', 'active'], [0, 1])}
        rootSystem={rootSystem}
        reducedMotion={false}
      />,
    );
    expect(dispose).not.toHaveBeenCalled();
    unmount();
    expect(dispose).toHaveBeenCalledTimes(3);
  });
});
