import * as THREE from 'three';
import { MAX_IMPULSES } from './nerveImpulse';

/**
 * nerveGlow — the light of nerveImpulse, drawn inside the command nerve.
 *
 * The nerve keeps its tube, its standard material and its purple. This adds three things
 * to that material: a band of light where an impulse is, a small swelling and a small
 * bend of the tube at the same place (an impulse runs through a cord, it does not slide
 * over it), and a glow at the end that was reached.
 *
 * The nerve and the balls of light at its ends fade out towards their outlines by
 * themselves. A picture that saves on smooth edges (a hot graphics card) drew the nerve as
 * a staircase and its root as a flat disc.
 */

/** Yours is the pale violet the nerve's beads always had, GAGOS's is its cyan. */
export const YOUR_LIGHT = '#e6d4ff';
export const ITS_LIGHT = '#7bf5fb';

export interface NerveGlowUniforms {
  uLights: { value: Float32Array };
  uLightCount: { value: number };
  /** The glow at the words' end and at the being's end. */
  uEnds: { value: THREE.Vector2 };
  /** The tube's radius, and how far its soft edge reaches beyond it, in the scene's units. */
  uTube: { value: THREE.Vector2 };
  /** How far the tube swells, and which way it bends. */
  uSwell: { value: number };
  uBend: { value: THREE.Vector3 };
  uYours: { value: THREE.Color };
  uIts: { value: THREE.Color };
}

type PatchedShader = Pick<THREE.WebGLProgramParametersWithUniforms, 'uniforms' | 'vertexShader' | 'fragmentShader'>;

const HERE = /* glsl */ `
uniform vec4 uLights[${MAX_IMPULSES}];
uniform int uLightCount;
varying float vAlong;
float lightAt(vec4 one, float along) {
  float away = (along - one.x) / one.z;
  return one.y * exp(-away * away);
}
`;

const VERTEX_BODY = /* glsl */ `
vAlong = uv.x;
float passing = 0.0;
for (int i = 0; i < uLightCount; i++) passing += lightAt(uLights[i], uv.x);
passing = min(passing, 1.4);
transformed += normal * (uTube.y + uSwell * passing) + uBend * passing;
`;

const FRAGMENT_BODY = /* glsl */ `
vec3 running = vec3(0.0);
float lit = 0.0;
for (int i = 0; i < uLightCount; i++) {
  float here = lightAt(uLights[i], vAlong);
  running += here * mix(uYours, uIts, uLights[i].w);
  lit += here;
}
float ends = uEnds.x * (1.0 - smoothstep(0.0, 0.16, vAlong)) + uEnds.y * smoothstep(0.84, 1.0, vAlong);
totalEmissiveRadiance += running * 2.4 + emissive * ends * 1.5;
diffuseColor.a = min(1.0, diffuseColor.a + lit + ends * 0.5);
// 0 in the middle of the cord, 1 at its outline.
float facing = abs(dot(normal, normalize(vViewPosition)));
float aside = sqrt(max(0.0, 1.0 - facing * facing));
diffuseColor.a *= 1.0 - smoothstep(0.55 * uTube.x / (uTube.x + uTube.y), 1.0, aside);
`;

const after = (source: string, chunk: string, code: string) => {
  const include = `#include <${chunk}>`;
  if (!source.includes(include)) throw new Error(`three's standard shader has no ${chunk} any more`);
  return source.replace(include, `${include}\n${code}`);
};

export function nerveGlowUniforms(lights: Float32Array, radius = 0): NerveGlowUniforms {
  return {
    uLights: { value: lights },
    uLightCount: { value: 0 },
    uEnds: { value: new THREE.Vector2() },
    uTube: { value: new THREE.Vector2(radius, radius * 0.9) },
    uSwell: { value: 0 },
    uBend: { value: new THREE.Vector3() },
    uYours: { value: new THREE.Color(YOUR_LIGHT) },
    uIts: { value: new THREE.Color(ITS_LIGHT) },
  };
}

/** For `onBeforeCompile` of a MeshStandardMaterial on a TubeGeometry (uv.x runs along it). */
export function addNerveGlow(shader: PatchedShader, uniforms: NerveGlowUniforms): void {
  Object.assign(shader.uniforms, uniforms);
  shader.vertexShader = after(
    after(shader.vertexShader, 'common', `${HERE}uniform vec2 uTube;\nuniform float uSwell;\nuniform vec3 uBend;\n`),
    'begin_vertex', VERTEX_BODY,
  );
  shader.fragmentShader = after(
    after(shader.fragmentShader, 'common', `${HERE}uniform vec2 uTube;\nuniform vec2 uEnds;\nuniform vec3 uYours;\nuniform vec3 uIts;\n`),
    'emissivemap_fragment', FRAGMENT_BODY,
  );
}

/** For `onBeforeCompile` of a MeshBasicMaterial on a ball around its own centre: densest in
 *  the middle and without an outline. *depth* 1 is a ball with a soft edge, more is a glow. */
export function addBallOfLight(shader: PatchedShader, depth: number): void {
  const varyings = 'varying vec3 vOut;\nvarying vec3 vToEye;';
  shader.vertexShader = after(
    after(shader.vertexShader, 'common', varyings),
    'project_vertex', 'vOut = normalMatrix * position;\nvToEye = -mvPosition.xyz;',
  );
  shader.fragmentShader = after(
    after(shader.fragmentShader, 'common', varyings),
    'color_fragment', `diffuseColor.a *= pow(max(0.0, dot(normalize(vOut), normalize(vToEye))), ${depth.toFixed(1)});`,
  );
}
