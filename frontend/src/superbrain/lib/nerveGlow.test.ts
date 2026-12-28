import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { addBallOfLight, addNerveGlow, nerveGlowUniforms } from './nerveGlow';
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

  it('ends softly at its outline, whatever the picture saves on edges', () => {
    const shader = standard();
    const uniforms = nerveGlowUniforms(nerveLight().lights, 0.013);
    addNerveGlow(shader, uniforms);
    // Wider than the cord, or the soft edge would eat it.
    expect(uniforms.uTube.value.y).toBeGreaterThan(0.5 * uniforms.uTube.value.x);
    expect(shader.vertexShader).toContain('normal * (uTube.y');
    const fades = shader.fragmentShader.indexOf('diffuseColor.a *= 1.0 - smoothstep(');
    expect(fades, 'after the lights, or their outline would be hard').toBeGreaterThan(shader.fragmentShader.indexOf('diffuseColor.a = min'));
    expect(fades).toBeGreaterThan(shader.fragmentShader.indexOf('#include <normal_fragment_begin>'));
  });

  it('has balls of light at its ends, without an outline', () => {
    const shader = { uniforms: {}, vertexShader: THREE.ShaderLib.basic.vertexShader, fragmentShader: THREE.ShaderLib.basic.fragmentShader };
    addBallOfLight(shader, 2.4);
    expect(shader.vertexShader.indexOf('vToEye = -mvPosition')).toBeGreaterThan(shader.vertexShader.indexOf('#include <project_vertex>'));
    expect(shader.fragmentShader).toContain('vToEye))), 2.4);');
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
