import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { RoutingMaterial, THOUGHT_WAVE_GLSL } from './RoutingShader';

// A plain array, so that clearing mocks between tests cannot erase the
// registration the module makes once, at import time.
const registrations = vi.hoisted((): object[] => []);

vi.mock('@react-three/fiber', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  extend: (catalogue: object) => {
    registrations.push(catalogue);
  },
}));

describe('RoutingShader', () => {
  it('registers RoutingMaterial with react-three-fiber', () => {
    expect(registrations).toContainEqual({ RoutingMaterial });
  });

  it('starts at rest, with every thought-wave slot dormant', () => {
    const material = new RoutingMaterial();

    expect(material).toBeInstanceOf(THREE.ShaderMaterial);
    expect(material.uniforms.uTime.value).toBe(0);
    expect(material.uniforms.uActivity.value).toBe(0);
    expect(material.uniforms.uPixelRatio.value).toBe(1);
    expect(material.uniforms.uPostureTint.value).toBe(0);
    expect(material.uniforms.uWaveTimes.value).toEqual([-1000, -1000, -1000]);
    expect(material.uniforms.uWaveOrigins.value).toEqual([
      new THREE.Vector3(),
      new THREE.Vector3(),
      new THREE.Vector3(),
    ]);
  });

  it('supplies a value for every uniform its shaders declare', () => {
    const material = new RoutingMaterial();
    const source = `${material.vertexShader}\n${material.fragmentShader}`;
    const declared = Array.from(source.matchAll(/uniform\s+\w+\s+(\w+)/g), (match) => match[1]);

    expect(declared.sort()).toEqual(Object.keys(material.uniforms).sort());
  });

  it('builds the wave function into the vertex shader, sized to the wave slots', () => {
    const material = new RoutingMaterial();
    const slots = material.uniforms.uWaveTimes.value.length;

    expect(material.vertexShader).toContain(THOUGHT_WAVE_GLSL);
    expect(THOUGHT_WAVE_GLSL).toContain(`uniform vec3 uWaveOrigins[${slots}];`);
    expect(THOUGHT_WAVE_GLSL).toContain(`uniform float uWaveTimes[${slots}];`);
    expect(THOUGHT_WAVE_GLSL).toContain(`i < ${slots};`);
  });

  it('writes property updates through to the uniforms of that instance only', () => {
    const material = new RoutingMaterial();
    const other = new RoutingMaterial();

    material.uTime = 12.5;
    material.uActivity = 0.75;

    expect(material.uniforms.uTime.value).toBe(12.5);
    expect(material.uniforms.uActivity.value).toBe(0.75);
    expect(other.uniforms.uTime.value).toBe(0);
    expect(other.uniforms.uActivity.value).toBe(0);
  });
});
