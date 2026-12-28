import type { OrganismLifecyclePhase } from './organismLifecycle';

/**
 * intakeNerveDrive — how the command nerve (the being's INTAKE channel, dock → conus)
 * should behave in each lifecycle phase. The nerve is the mouth the operator speaks
 * into, so it BLAZES while the being is receiving you (attentive → intake) and QUIETS
 * as the being tucks its cauda tail and turns to the work surface (materializing →
 * working → conducting) — mirroring the uSprayHide tail-retract so the channel never
 * floats over the (now hidden) conus. It eases home through completion/reabsorbing to a
 * calm-but-present idle at rest. (Operator: "think how this adjusts in every phase.")
 */

/** 0..1 channel liveliness → nerve/node opacity + glow + pulse depth. */
const DRIVE: Record<OrganismLifecyclePhase, number> = {
  // not yet a being — no channel
  booting: 0,
  arrival: 0,
  // idle: present + calm, a quietly breathing mouth
  rest: 0.4,
  // it noticed you — the channel warms
  attentive: 0.72,
  // PEAK — your words pour down the nerve into the socket
  intake: 1.0,
  // panel forming → tail retracting → the channel starts to quiet
  materializing: 0.34,
  // work surface present → tail retracted → nerve nearly tucked away
  working: 0.12,
  // deep multi-surface orchestration → most receded
  conducting: 0.08,
  // waiting on YOUR approval → present + expectant (you may speak again)
  approval_hold: 0.46,
  // repairing a scar → subdued, holding
  error_repair: 0.3,
  // settling → a soft glow as the tail returns
  completion_settle: 0.5,
  // inhaling home → easing back toward the idle channel
  reabsorbing: 0.22,
};

/** @param talking you are at the line, or GAGOS answers you: then the nerve carries words
 *  and is awake, whatever else the body does. Before the being is there it stays dark. */
export function intakeNerveDrive(phase: OrganismLifecyclePhase, talking = false): number {
  const drive = DRIVE[phase] ?? DRIVE.rest;
  return talking && drive > 0 ? Math.max(drive, DRIVE.attentive) : drive;
}
