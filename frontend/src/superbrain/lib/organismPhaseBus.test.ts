import { describe, expect, it } from 'vitest';
import type { OrganismLifecyclePhase } from './organismLifecycle';
import { getOrganismPhase, setOrganismPhase } from './organismPhaseBus';

describe('organismPhaseBus', () => {
  // Must stay first: it reads the module state before anything has published.
  it('reads as rest before any phase is published', () => {
    expect(getOrganismPhase()).toBe('rest');
  });

  it('hands every published phase to the reader', () => {
    const phases: OrganismLifecyclePhase[] = [
      'booting',
      'arrival',
      'rest',
      'attentive',
      'intake',
      'materializing',
      'working',
      'conducting',
      'approval_hold',
      'error_repair',
      'completion_settle',
      'reabsorbing',
    ];

    for (const phase of phases) {
      setOrganismPhase(phase);
      expect(getOrganismPhase()).toBe(phase);
    }
  });

  it('keeps only the latest phase, and reading does not consume it', () => {
    setOrganismPhase('working');
    setOrganismPhase('error_repair');

    expect(getOrganismPhase()).toBe('error_repair');
    expect(getOrganismPhase()).toBe('error_repair');
  });
});
