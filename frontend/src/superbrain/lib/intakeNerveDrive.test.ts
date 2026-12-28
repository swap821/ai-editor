import { describe, it, expect } from 'vitest';
import { intakeNerveDrive } from './intakeNerveDrive';
import type { OrganismLifecyclePhase } from './organismLifecycle';

describe('intakeNerveDrive', () => {
  it('blazes at intake — the peak of receiving the operator', () => {
    expect(intakeNerveDrive('intake')).toBe(1.0);
  });

  it('is awake while somebody talks, whatever else the body does', () => {
    for (const phase of ['rest', 'working', 'error_repair', 'completion_settle'] as OrganismLifecyclePhase[]) {
      expect(intakeNerveDrive(phase, true)).toBe(intakeNerveDrive('attentive'));
    }
    // It never turns the peak down, and there is no nerve before there is a being.
    expect(intakeNerveDrive('intake', true)).toBe(1.0);
    expect(intakeNerveDrive('booting', true)).toBe(0);
    expect(intakeNerveDrive('arrival', true)).toBe(0);
  });

  it('recedes while a work surface is up (mirrors the tail retract)', () => {
    // working/conducting must be quieter than rest, and quieter than intake
    expect(intakeNerveDrive('working')).toBeLessThan(intakeNerveDrive('rest'));
    expect(intakeNerveDrive('conducting')).toBeLessThan(intakeNerveDrive('working'));
    expect(intakeNerveDrive('working')).toBeLessThan(intakeNerveDrive('intake'));
  });

  it('is present but calm at rest, and dark before the being exists', () => {
    expect(intakeNerveDrive('rest')).toBeGreaterThan(0.2);
    expect(intakeNerveDrive('rest')).toBeLessThan(0.6);
    expect(intakeNerveDrive('booting')).toBe(0);
    expect(intakeNerveDrive('arrival')).toBe(0);
  });

  it('every drive stays within [0,1]', () => {
    const phases: OrganismLifecyclePhase[] = [
      'booting', 'arrival', 'rest', 'attentive', 'intake', 'materializing',
      'working', 'conducting', 'approval_hold', 'error_repair', 'completion_settle', 'reabsorbing',
    ];
    for (const p of phases) {
      expect(intakeNerveDrive(p)).toBeGreaterThanOrEqual(0);
      expect(intakeNerveDrive(p)).toBeLessThanOrEqual(1);
    }
  });
});
