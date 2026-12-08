import { cleanup, fireEvent, render } from '@testing-library/react';
import type { ComponentProps } from 'react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LivingMembraneSkin, OrganPointFieldSkin, OutcomeImprintSkin, ReabsorbNode } from './MaterializedTabSkins';

const frame = vi.hoisted(() => ({ run: (state: { clock: { elapsedTime: number } }): void => void state }));

vi.mock('@react-three/fiber', () => ({
  useFrame: (callback: typeof frame.run) => {
    frame.run = callback;
  },
}));

type Membrane = ComponentProps<typeof LivingMembraneSkin>;
type PointField = ComponentProps<typeof OrganPointFieldSkin>;
type Imprint = ComponentProps<typeof OutcomeImprintSkin>;

const dimensions = { width: 2, height: 1, thickness: 0.1 } as Membrane['dimensions'];
const tick = () => frame.run({ clock: { elapsedTime: 0 } });
const numbers = (element: Element, name: string) => String(element.getAttribute(name)).split(',').map(Number);
const opacityOf = (element: Element) => Number(element.querySelector('[opacity]')?.getAttribute('opacity'));

/** The DOM stands in for the scene graph, so give each node what a three.js object would carry. */
function giveThreeParts(element: Element) {
  const parts = { material: new THREE.MeshBasicMaterial({ opacity: 0 }), scale: new THREE.Vector3(1, 1, 1) };
  Object.assign(element, parts);
  return parts;
}

beforeEach(() => {
  // react-dom complains about three.js element names; they are expected here.
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('ReabsorbNode', () => {
  it('swells on hover and activates on click', () => {
    const onActivate = vi.fn();
    const { container } = render(<ReabsorbNode position={[0, 0, 0]} color="white" disabled={false} onActivate={onActivate} />);
    const group = container.querySelector('group') as Element;

    fireEvent.pointerOver(group);
    expect(group.getAttribute('scale')).toBe('1.16');
    fireEvent.pointerOut(group);
    expect(group.getAttribute('scale')).toBe('1');
    fireEvent.click(group);
    expect(onActivate).toHaveBeenCalledTimes(1);
  });

  it('neither swells nor activates while disabled', () => {
    const onActivate = vi.fn();
    const { container } = render(<ReabsorbNode position={[0, 0, 0]} color="white" disabled onActivate={onActivate} />);
    const group = container.querySelector('group') as Element;

    fireEvent.pointerOver(group);
    fireEvent.click(group);
    expect(group.getAttribute('scale')).toBe('1');
    expect(onActivate).not.toHaveBeenCalled();
  });
});

describe('OutcomeImprintSkin', () => {
  const outcome = { kind: 'scar', intensity: 1, tint: 'white', ringOpacity: 0.5, scarOpacity: 1 } as Imprint['outcome'];

  it('draws nothing without an outcome to imprint', () => {
    for (const faded of [{ ...outcome, kind: 'none' as const }, { ...outcome, intensity: 0 }]) {
      const { container } = render(<OutcomeImprintSkin dimensions={dimensions} focused outcome={faded} reducedMotion />);
      expect(container.innerHTML).toBe('');
    }
  });

  it('lights the halo, scar and four nodes on each frame, capped', () => {
    const { container } = render(<OutcomeImprintSkin dimensions={dimensions} focused outcome={outcome} reducedMotion />);
    const meshes = Array.from(container.querySelectorAll('mesh'));
    expect(meshes).toHaveLength(5);
    const [halo, ...nodes] = meshes.map(giveThreeParts);
    const scar = giveThreeParts(container.querySelector('linesegments, lineSegments') as Element);
    tick();

    expect(halo.material.opacity).toBeCloseTo(0.36);
    expect(scar.material.opacity).toBeCloseTo(0.56);
    for (const node of nodes) {
      expect(node.material.opacity).toBeCloseTo(0.612);
      expect(node.scale.x).toBeCloseTo(0.966);
    }
  });
});

describe('OrganPointFieldSkin', () => {
  it('places one point per puncta and lights the border above the interior', () => {
    const { container } = render(
      <OrganPointFieldSkin
        dimensions={dimensions}
        focused
        kind="input"
        material={{ tissue: { pointFieldOpacity: 0.2, pointFieldScale: 1 }, palette: { point: 'white', live: 'white' } } as PointField['material']}
        reducedMotion
        shapeGrammar={{ puncta: { count: 10, disruption: 0, freeDensity: 0.28, attachmentDensity: 0.5 } } as PointField['shapeGrammar']}
        skin={{ nodeOpacity: 0.8 } as PointField['skin']}
      />,
    );
    const meshes = Array.from(container.querySelectorAll('mesh'));
    expect(meshes).toHaveLength(10);
    // First point rides the top edge, inset 6% of the height.
    expect(numbers(meshes[0], 'position')[1]).toBeCloseTo(0.44);
    const points = meshes.map(giveThreeParts);
    tick();

    expect(points[0].material.opacity).toBeCloseTo(0.211584);
    expect(points[9].material.opacity).toBeCloseTo(0.160001);
  });
});

describe('LivingMembraneSkin', () => {
  it('applies the operator dials and sets bands and grips against their edges', () => {
    const color = new THREE.Color('white');
    const { container } = render(
      <LivingMembraneSkin
        dimensions={dimensions}
        kind="input"
        material={{ tissue: { membraneOpacityScale: 0.8, signalOpacityScale: 0.5, rootGripGain: 1, pointFieldOpacity: 0.1 } } as Membrane['material']}
        metabolism={{ tint: 'white', surfaceExcitation: 0 } as Membrane['metabolism']}
        outcome={{ tint: 'white', surfaceGlow: 0, rootGlow: 0 } as Membrane['outcome']}
        shapeGrammar={{
          attachment: { edges: ['left'], freeEdges: ['top'] },
          thickness: { attachmentDepth: 0.2, freeDepth: 0.1, opacity: 0.5 },
          gripMarks: [{ edge: 'left', u: 0.5, indentScene: 0.1, radiusScene: 0.2, intensity: 1 }],
        } as unknown as Membrane['shapeGrammar']}
        skin={{ membraneOpacity: 0.5, veinOpacity: 0.6, nodeOpacity: 0.4 } as Membrane['skin']}
        surfaceGeometry={new THREE.ShapeGeometry()}
        theme={{ frame: color, reach: color, point: color, outline: color } as unknown as Membrane['theme']}
        membraneScale={0.5}
        veinScale={0.5}
        nodeScale={2}
      />,
    );

    expect(opacityOf(container.querySelector('mesh') as Element)).toBeCloseTo(0.2);
    expect(opacityOf(container.querySelector('linesegments, lineSegments') as Element)).toBeCloseTo(0.15);
    const nodes = Array.from(container.querySelectorAll('mesh')).filter((mesh) => mesh.querySelector('[args="0.0095,10,8"]'));
    expect(nodes).toHaveLength(6);
    expect(opacityOf(nodes[0])).toBeCloseTo(0.4);
    const bands = Array.from(container.querySelectorAll('planegeometry, planeGeometry')).map((plane) => numbers(plane, 'args'));
    expect(bands).toEqual([[0.2, 0.86], [1.64, 0.1]]);
    const [x, y] = numbers(container.querySelector('group') as Element, 'position');
    expect(x).toBeCloseTo(-0.948);
    expect(y).toBeCloseTo(0);
  });
});
