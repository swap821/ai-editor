import { describe, expect, it } from 'vitest';
import {
  BACKBONE_VERTEX,
  NODE_FRAGMENT,
  NODE_VERTEX,
  WIRE_FRAGMENT,
} from './nodeLatticeShaders';

// Comments are removed so that prose in a shader can never satisfy an assertion.
const code = (shader: string): string =>
  shader
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/\/\/.*$/gm, '')
    .replace(/\s+/g, ' ')
    .trim();

const declared = (shader: string, qualifier: 'attribute' | 'uniform' | 'varying'): string[] =>
  Array.from(
    code(shader).matchAll(new RegExp(`\\b${qualifier} (\\w+) (\\w+) ?;`, 'g')),
    (match) => `${match[1]} ${match[2]}`,
  ).sort();

describe.each([
  ['wire', BACKBONE_VERTEX, WIRE_FRAGMENT],
  ['node', NODE_VERTEX, NODE_FRAGMENT],
])('%s shader pair', (_label, vertex, fragment) => {
  it('hands the fragment stage exactly the varyings the vertex stage declares and writes', () => {
    const varyings = declared(vertex, 'varying');

    expect(varyings.length).toBeGreaterThan(0);
    expect(declared(fragment, 'varying')).toEqual(varyings);
    for (const varying of varyings) {
      const name = varying.split(' ')[1];
      expect(code(vertex)).toMatch(new RegExp(`\\b${name} = `));
    }
  });
});

describe('shader inputs', () => {
  it('declares the per-wire and per-node attributes the geometry has to supply', () => {
    expect(declared(BACKBONE_VERTEX, 'attribute')).toEqual([
      'float aPhase',
      'float aSpeed',
      'vec3 aWireColor',
    ]);
    expect(declared(NODE_VERTEX, 'attribute')).toEqual([
      'float aActivation',
      'float aIgniteDelay',
    ]);
  });

  it('declares the uniforms each fragment shader needs from the material', () => {
    expect(declared(WIRE_FRAGMENT, 'uniform')).toEqual([
      'float uArrival',
      'float uBurst',
      'float uCarrierGain',
      'float uHold',
      'float uReducedMotion',
      'float uSignalGain',
      'float uTime',
    ]);
    expect(declared(NODE_FRAGMENT, 'uniform')).toEqual([
      'float uArrival',
      'float uBurst',
      'float uHold',
      'float uNodeGain',
    ]);
  });
});

describe('WIRE_FRAGMENT', () => {
  it('stops packet travel under either hold or reduced motion', () => {
    const wire = code(WIRE_FRAGMENT);

    expect(wire).toContain('float motion = (1.0 - uHold) * (1.0 - uReducedMotion);');
    expect(wire).toContain('float flowTime = uTime * vSpeed * motion;');
    // Only the declaration and the gated flow time may read the clock.
    expect(wire.match(/\buTime\b/g)).toHaveLength(2);
  });

  it('wipes the cable in on arrival and is fully drawn once settled', () => {
    const wire = code(WIRE_FRAGMENT);

    expect(wire).toContain('float front = clamp(((1.0 - uArrival) - 0.4) / 0.6, 0.0, 1.0);');
    expect(wire).toContain('float wipe = (uArrival <= 0.0) ? 1.0 : step(vUv.x, front);');
    expect(wire).toContain('finalColor *= wipe;');
  });
});

describe('node shaders', () => {
  it('falls back to cyan when the mesh has no instance colours', () => {
    expect(code(NODE_VERTEX)).toContain(
      '#ifdef USE_INSTANCING_COLOR vColor = instanceColor; #else vColor = vec3(0.0, 1.0, 1.0); #endif',
    );
  });

  it('ignites each node after its own delay and leaves settled nodes lit', () => {
    const node = code(NODE_FRAGMENT);

    expect(node).toContain(
      'float ignite = (uArrival <= 0.0) ? 1.0 : smoothstep(vIgniteDelay, vIgniteDelay + 0.25, 1.0 - uArrival);',
    );
    expect(node).toContain('col *= ignite;');
  });
});
