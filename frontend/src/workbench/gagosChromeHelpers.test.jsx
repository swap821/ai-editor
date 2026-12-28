import { describe, expect, it, vi } from 'vitest';
import {
  chatModelEntry,
  deriveCoachCards,
  renderWithRedactionChips,
  revealAccessoryFocus,
} from './gagosChromeHelpers';

describe('deriveCoachCards', () => {
  it('returns the first incomplete milestone in the selected tone', () => {
    expect(deriveCoachCards(null)).toEqual([]);
    expect(deriveCoachCards({}, true)).toEqual([
      'GAGOS explains first and asks before it acts.',
      'Ask me anything and press Enter. To have it done, press "Make it a job".',
    ]);
    expect(deriveCoachCards({ firstDirective: true })).toEqual([
      'I pause for your approval on writes, commands, and fetches.',
    ]);
    expect(deriveCoachCards({
      firstDirective: true,
      firstApproval: true,
      firstVerify: true,
      firstCloudRoute: true,
      firstAutonomy: true,
    })).toEqual(["You're fully underway. Keep building."]);
  });
});

describe('revealAccessoryFocus', () => {
  it('scrolls only enough to reveal an accessory beyond either edge', () => {
    const row = document.createElement('div');
    const target = document.createElement('button');
    Object.defineProperties(row, {
      clientWidth: { value: 100 },
      scrollWidth: { value: 300 },
      clientLeft: { value: 2 },
    });
    row.getBoundingClientRect = vi.fn(() => ({ left: 10 }));
    target.getBoundingClientRect = vi.fn(() => ({ left: 4, right: 30 }));
    row.scrollLeft = 50;

    revealAccessoryFocus({ currentTarget: row, target });
    expect(row.scrollLeft).toBe(42);

    target.getBoundingClientRect = vi.fn(() => ({ left: 90, right: 125 }));
    revealAccessoryFocus({ currentTarget: row, target });
    expect(row.scrollLeft).toBe(55);

    target.getBoundingClientRect = vi.fn(() => ({ left: 20, right: 80 }));
    revealAccessoryFocus({ currentTarget: row, target });
    expect(row.scrollLeft).toBe(55);
  });
});

describe('chatModelEntry', () => {
  it('returns the selected model and falls back to local for unknown IDs', () => {
    expect(chatModelEntry('auto')).toEqual({
      id: 'auto',
      label: 'AUTO',
      name: 'Auto (your routing rules)',
      goes: 'Goes where your routing rules send it.',
    });
    expect(chatModelEntry('unknown')).toEqual({
      id: undefined,
      label: 'LOCAL',
      name: 'Local (Ollama)',
      goes: 'Stays on this laptop.',
    });
  });
});

describe('renderWithRedactionChips', () => {
  it('preserves ordinary text and converts nullish values to empty text', () => {
    expect(renderWithRedactionChips('Hello, world.')).toBe('Hello, world.');
    expect(renderWithRedactionChips(null)).toBe('');
  });
});
