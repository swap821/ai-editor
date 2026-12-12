import { describe, expect, it } from 'vitest';
import { envelopeText, executorSummary, executorTone } from './sovereignEnvelope';

describe('envelopeText', () => {
  it('formats a measured value and reports unavailable for an unmeasured value', () => {
    expect(envelopeText({ value: 12, status: 'measured' }, (value) => `${value} ms`)).toBe('12 ms');
    expect(envelopeText({ value: 12, status: 'unavailable' })).toBe('unavailable');
  });
});

describe('executor badge', () => {
  it('distinguishes configured reachability states', () => {
    const reachable = {
      configured: { value: true, status: 'measured' },
      reachable: { value: true, status: 'measured' },
    };
    const unreachable = {
      configured: { value: true, status: 'measured' },
      reachable: { value: false, status: 'measured' },
    };

    expect(executorSummary(reachable)).toBe('reachable');
    expect(executorTone(reachable)).toBe('ok');
    expect(executorSummary(unreachable)).toBe('unreachable');
    expect(executorTone(unreachable)).toBe('danger');
  });

  it('keeps unknown configuration, absent configuration, and unknown reachability distinct', () => {
    expect(executorSummary({ configured: { status: 'unavailable' } })).toBe('unavailable');
    expect(executorTone({ configured: { status: 'unavailable' } })).toBe('warn');

    expect(executorSummary({ configured: { value: false, status: 'measured' } })).toBe('not configured');
    expect(executorSummary({
      configured: { value: true, status: 'measured' },
      reachable: { status: 'unavailable' },
    })).toBe('reachability unknown');
  });
});
