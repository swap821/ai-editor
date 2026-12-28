import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { addNerveGlow, nerveGlowUniforms } from './nerveGlow';
import { MAX_IMPULSES, nerveLight } from './nerveImpulse';

const standard = () => ({
  uniforms: {} as Record<string, THREE.IUniform>,
  vertexShader: THREE.ShaderLib.standard.vertexShader,
  fragmentShader: THREE.ShaderLib.standard.fragmentShader,
});

describe('the light drawn inside the nerve', () => {
  it('finds its places in the standard shader of the three.js that is installed', () => {
    const shader = standard();
    addNerveGlow(shader, nerveGlowUniforms(nerveLight().lights));
    expect(shader.vertexShader.indexOf('vAlong = uv.x')).toBeGreaterThan(shader.vertexShader.indexOf('#include <begin_vertex>'));
    expect(shader.fragmentShader.indexOf('totalEmissiveRadiance += running'))
      .toBeGreaterThan(shader.fragmentShader.indexOf('#include <emissivemap_fragment>'));
    // Before the picture is put together, or the light would never be seen.
    expect(shader.fragmentShader.indexOf('diffuseColor.a = min')).toBeLessThan(shader.fragmentShader.indexOf('#include <opaque_fragment>'));
  });

  it('says so when a place is gone, instead of drawing a dark nerve', () => {
    const shader = { ...standard(), fragmentShader: 'void main() {}' };
    expect(() => addNerveGlow(shader, nerveGlowUniforms(nerveLight().lights))).toThrow(/common/);
  });

  it('reads the very numbers the lights are written into', () => {
    const { lights } = nerveLight();
    const shader = standard();
    addNerveGlow(shader, nerveGlowUniforms(lights));
    expect(shader.uniforms.uLights.value).toBe(lights);
    expect(lights).toHaveLength(MAX_IMPULSES * 4);
    expect(shader.fragmentShader).toContain(`uLights[${MAX_IMPULSES}]`);
  });

  it('adds nothing while no light runs', () => {
    const uniforms = nerveGlowUniforms(nerveLight().lights);
    expect(uniforms.uLightCount.value).toBe(0);
    expect(uniforms.uEnds.value.toArray()).toEqual([0, 0]);
  });
});
