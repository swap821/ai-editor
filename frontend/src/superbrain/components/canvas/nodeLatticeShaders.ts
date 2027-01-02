import { OPEN_GLSL } from '../../lib/openPlaces';

/**
 * NodeLattice's GLSL: the backbone and wire shaders, and the node point shaders.
 *
 * Moved verbatim out of NodeLattice.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. NodeLattice.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
/* ---------------------------------------------------------------------------
 * Shaders. The edge + backbone fragment is a VERBATIM copy of NervousSystem's
 * WIRE_FRAGMENT (plus the reduced-motion + arrival deltas required by THE LAW)
 * — a lattice packet and a nervous-bus packet MUST be the same visual language
 * (internal circuit + external spinal bundle = one nervous infrastructure).
 * KEEP IN SYNC if NervousSystem.tsx's WIRE_FRAGMENT changes. (Copied, not
 * imported, to avoid touching the frozen nerve component.)
 * ------------------------------------------------------------------------- */

// Edge + backbone vertex (TubeGeometry): the built-in uv.x runs along the tube, so it
// is the travel coordinate directly (same as NervousSystem's WIRE_VERTEX).
export const BACKBONE_VERTEX = /* glsl */ `
  attribute vec3 aWireColor;
  attribute float aPhase;
  attribute float aSpeed;

  varying vec2 vUv;
  varying vec3 vColor;
  varying float vPhase;
  varying float vSpeed;
  varying float vOpen;
  varying float vNear;
  ${OPEN_GLSL}

  void main() {
    vUv = uv;
    vColor = aWireColor;
    vPhase = aPhase;
    vSpeed = aSpeed;
    vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
    vOpen = openAt(mvPosition.xyz);
    vNear = openNear(mvPosition.xyz);
    gl_Position = projectionMatrix * mvPosition;
  }
`;

// Adapted from NervousSystem.tsx WIRE_FRAGMENT (same packet visual language).
// NervousSystem additionally multiplies flowTime by a directional uFlowDir
// (data-true I/O: knowledge up / directives down); the lattice keeps its flow
// one-directional, so this copy intentionally omits uFlowDir. Keep the packet
// math in sync if NervousSystem's changes.
//
// LAW deltas vs. the lab/NervousSystem copy:
//  • uReducedMotion freezes packet travel (settles to a static dim/bright
//    dither — the graph stays LIT and WIRED, it just stops flowing).
//  • uArrival wipes each cable in along its own length (edges snap into place
//    only after the nodes they join have ignited).
export const WIRE_FRAGMENT = /* glsl */ `
  uniform float uTime;
  uniform float uBurst;
  uniform float uHold;
  uniform float uSignalGain;
  uniform float uCarrierGain; // lifts the dim wire so the GRAPH reads even between packets
  uniform float uArrival;       // 0 settled .. 1 arriving (coalescence wipe)
  uniform float uReducedMotion; // 1 = no packet travel (a11y)

  varying float vOpen;          // the head is closed; only where it opens the network shows
  varying float vNear;          // 0 deep in the opening .. 1 near the eye

  varying vec2 vUv;
  varying vec3 vColor;
  varying float vPhase;
  varying float vSpeed;

  void main() {
    // FIBER-OPTIC identity: a near-black whispered carrier (the cable body) with
    // bright packets racing on top. uCarrierGain lifts the carrier just enough
    // that the connection itself is faintly ALWAYS visible — so the lattice
    // reads as a WIRED graph, not isolated dots.
    vec3 carrier = vColor * 0.08 * uCarrierGain;

    // Discrete light-bead (packet) racing root→tip. Flow time is gated by
    // (1.0 - uHold) AND (1.0 - uReducedMotion): when either is 1 the fract
    // freezes, packets stop mid-cable — the "waiting on you" hold + the a11y
    // calm both read as a still, lit graph.
    float motion = (1.0 - uHold) * (1.0 - uReducedMotion);
    float flowTime = uTime * vSpeed * motion;
    float flow = fract(vUv.x * 4.0 - flowTime + vPhase);

    // Hard sparse bead — tight window, NO wake term. ~90% of each wire is dark
    // at any frame → mitigates additive stack-up.
    float packet = smoothstep(0.86, 0.90, flow) * smoothstep(0.98, 0.94, flow);

    // Signal color: pure cyan at idle, shifts toward white on real burst. Gain
    // pushes peak luma >> 1.0 so the bead crosses the bloom knee.
    vec3 signal = mix(vec3(0.0, 1.0, 1.0), vec3(1.0), uBurst);
    vec3 finalColor = carrier + signal * packet * uSignalGain;

    // Burst surge: doubles intensity + whitens signal.
    finalColor *= (1.0 + uBurst * 2.5);

    // Hold dim: approval pause freezes packets (time gate above) AND dims the
    // residual carrier to near-zero — the bus goes dark while the mind defers.
    finalColor *= mix(1.0, 0.2, uHold);

    // ── COALESCENCE wipe (additive: uArrival==0 -> canon settled wire) ──
    // The cable draws in along its own length. progress runs 0..1 as arrival
    // sweeps 1 -> 0, but only after a 0.4 lead-in (so a wire appears AFTER the
    // nodes it joins have started igniting): visible front = step(vUv.x, front).
    float front = clamp(((1.0 - uArrival) - 0.4) / 0.6, 0.0, 1.0);
    float wipe = (uArrival <= 0.0) ? 1.0 : step(vUv.x, front);
    finalColor *= wipe;

    // Hard physical cut at the endpoints (no fading into the nodes).
    if (vUv.x < 0.005 || vUv.x > 0.995) discard;

    // Equally bright from front to back, the strands looked pasted across the opening.
    gl_FragColor = vec4(finalColor * vOpen * (0.15 + 1.35 * vNear * vNear), 1.0);
  }
`;

// NODE shader — glowing energy-sphere: dim region-hued core + bright fresnel
// halo. Idle stays BELOW the bloom knee (uNodeGain lever); the scene burst
// lifts every node past it (per-node firing is live below). instanceColor +
// instanceMatrix are injected by three's instancing prefix on InstancedMesh.
export const NODE_VERTEX = /* glsl */ `
  attribute float aActivation;
  attribute float aIgniteDelay;

  varying vec3 vColor;
  varying vec3 vNormalV;
  varying vec3 vViewDirV;
  varying float vActivation;
  varying float vIgniteDelay;
  varying float vOpen;
  varying float vNear;
  ${OPEN_GLSL}

  void main() {
    #ifdef USE_INSTANCING_COLOR
      vColor = instanceColor;
    #else
      vColor = vec3(0.0, 1.0, 1.0);
    #endif
    vActivation = aActivation;
    vIgniteDelay = aIgniteDelay;
    vec4 middle = modelViewMatrix * instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0);
    vNear = openNear(middle.xyz);
    vec4 mvPosition = modelViewMatrix * instanceMatrix * vec4(position * (0.65 + 0.75 * vNear), 1.0);
    vNormalV = normalize(normalMatrix * mat3(instanceMatrix) * normal);
    vViewDirV = -mvPosition.xyz;
    vOpen = openAt(mvPosition.xyz);
    gl_Position = projectionMatrix * mvPosition;
  }
`;

export const NODE_FRAGMENT = /* glsl */ `
  uniform float uBurst;
  uniform float uHold;
  uniform float uNodeGain;
  uniform float uArrival; // 0 settled .. 1 arriving (coalescence ignite)

  varying float vOpen;
  varying float vNear;

  varying vec3 vColor;
  varying vec3 vNormalV;
  varying vec3 vViewDirV;
  varying float vActivation;
  varying float vIgniteDelay;

  void main() {
    vec3 N = normalize(vNormalV);
    vec3 V = normalize(vViewDirV);
    float fres = pow(1.0 - clamp(dot(N, V), 0.0, 1.0), 2.5);

    // Energy sphere: bright region-hued core + brighter fresnel halo (hue
    // UNCHANGED — only luminance is lifted, so the sacred palette holds).
    vec3 core = vColor * 0.72;
    vec3 rim = vColor * fres * 1.7;
    vec3 col = (core + rim) * uNodeGain * (0.2 + 1.15 * vNear); // stars: the near ones brighter

    // P2 — DATA-TRUE per-node firing: when this node's hub ran its kind of real
    // work, surge in the node's own hue (crossing the bloom knee) + whiten the
    // core. This is the lattice "thinking" region-by-region on live events.
    float act = clamp(vActivation, 0.0, 1.0);
    col += vColor * act * 1.1;
    col = mix(col, vec3(1.0), act * 0.15);

    // Whole-organism pulse on directive / synthesis / burst events.
    col = mix(col, vec3(1.0), uBurst * 0.5);
    col *= (1.0 + uBurst * 1.8);

    // Approval hold: defer to amber + dim, mirroring the cortex and the bus.
    vec3 amber = vec3(1.0, 0.62, 0.22);
    col = mix(col, col * amber + amber * 0.04, uHold * 0.85);
    col *= mix(1.0, 0.4, uHold);

    // ── COALESCENCE ignite (additive: uArrival==0 -> fully lit) ──
    // The computer powers on from the ROUTER core outward: each node fades up
    // over a 0.25 window starting at its own normalized distance-from-center,
    // measured against (1.0 - uArrival) so the wave sweeps as arrival -> 0.
    float ignite = (uArrival <= 0.0)
      ? 1.0
      : smoothstep(vIgniteDelay, vIgniteDelay + 0.25, 1.0 - uArrival);
    col *= ignite;
    // A small spark overshoot exactly at the ignition front.
    col += vColor * pow(ignite, 4.0) * (1.0 - ignite) * 3.0;

    gl_FragColor = vec4(col * vOpen, 1.0);
  }
`;
