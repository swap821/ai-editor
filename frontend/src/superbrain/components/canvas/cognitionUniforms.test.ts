import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { createCognitionUniforms } from './cognitionUniforms';

describe('createCognitionUniforms', () => {
  it('initializes the shared numeric uniforms in their settled state', () => {
    const uniforms = createCognitionUniforms();

    expect({
      time: uniforms.uTime.value,
      breath: uniforms.uBreath.value,
      rimGain: uniforms.uRimGain.value,
      sssScale: uniforms.uSssScale.value,
      coreGain: uniforms.uCoreGain.value,
      burst: uniforms.uBurst.value,
      hold: uniforms.uHold.value,
      arrival: uniforms.uArrival.value,
      ignite: uniforms.uIgnite.value,
      awaken: uniforms.uAwaken.value,
      postureTint: uniforms.uPostureTint.value,
      flow: uniforms.uFlow.value,
      postureCommit: uniforms.uPostureCommit.value,
    }).toEqual({
      time: 0,
      breath: 0.5,
      rimGain: 1.4,
      sssScale: 0.9,
      coreGain: 0.18,
      burst: 0,
      hold: 0,
      arrival: 0,
      ignite: 0,
      awaken: 0,
      postureTint: 0,
      flow: 0.16,
      postureCommit: 0,
    });
  });

  it('initializes the light direction, colors, and dormant wave slots', () => {
    const uniforms = createCognitionUniforms();
    const direction = uniforms.uBackLightDir.value;

    expect(direction.length()).toBeCloseTo(1);
    expect(direction.x).toBe(0);
    expect(direction.y).toBeCloseTo(0.1 / Math.sqrt(1.01));
    expect(direction.z).toBeCloseTo(-1 / Math.sqrt(1.01));
    expect(uniforms.uModeTint.value.equals(new THREE.Color('#10164a'))).toBe(true);
    expect(
      uniforms.uPosture.value.equals(new THREE.Color(150 / 255, 120 / 255, 1)),
    ).toBe(true);
    expect(uniforms.uWaveOrigins.value.map((origin) => origin.toArray())).toEqual([
      [0, 10, 0],
      [0, 10, 0],
      [0, 10, 0],
    ]);
    expect(uniforms.uWaveTimes.value).toEqual([-10, -10, -10]);
  });

  it('creates independent mutable uniforms and wave origins', () => {
    const first = createCognitionUniforms();
    const second = createCognitionUniforms();

    first.uTime.value = 5;
    first.uBackLightDir.value.set(1, 0, 0);
    first.uModeTint.value.setRGB(1, 1, 1);
    first.uPosture.value.setRGB(0, 0, 0);
    first.uWaveOrigins.value[0].set(1, 2, 3);
    first.uWaveTimes.value[0] = 5;

    expect(first.uWaveOrigins.value[1].toArray()).toEqual([0, 10, 0]);
    expect(second.uTime.value).toBe(0);
    expect(second.uBackLightDir.value.z).toBeCloseTo(-1 / Math.sqrt(1.01));
    expect(second.uModeTint.value.equals(new THREE.Color('#10164a'))).toBe(true);
    expect(second.uPosture.value.equals(new THREE.Color(150 / 255, 120 / 255, 1))).toBe(true);
    expect(second.uWaveOrigins.value[0].toArray()).toEqual([0, 10, 0]);
    expect(second.uWaveTimes.value).toEqual([-10, -10, -10]);
  });
});
