import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { presentVoiceStatus, voiceStatusNeedsAttention } from './voicePresentation';

describe('presentVoiceStatus', () => {
  it('knows every state the voice input really reports', () => {
    const hook = readFileSync('src/workbench/hooks/useVoiceInput.js', 'utf8');
    const states = [...hook.matchAll(/setVoiceState\(([^;]*?)\);/g)].flatMap(([, given]) => [...given.matchAll(/'([^']+)'/g)].map(([, state]) => state));
    expect(states.length).toBeGreaterThan(10);
    for (const state of [...states, 'checking local voice']) {
      expect([state, presentVoiceStatus({ state, error: null, guided: true }).status]).not.toEqual([state, 'Voice input status unavailable']);
    }
    expect(presentVoiceStatus({ state: 'transcription failed', error: 'Local transcription failed. Your previous draft is retained.', guided: true }).error)
      .toBe('Voice input failed. Your previous draft is kept. You can type your message.');
  });

  it('uses human Guided copy for unavailable local voice input', () => {
    const result = presentVoiceStatus({
      state: 'local transcription unavailable',
      error: null,
      guided: true,
    });

    expect(result.status).toBe('Voice input unavailable');
    expect(result.error).toBeNull();
    expect(result.status).not.toContain('transcription');
  });

  it('keeps technical voice evidence visible in Expert mode', () => {
    const result = presentVoiceStatus({
      state: 'ready · local transcription',
      error: 'Local transcription is unavailable. Choose the browser route explicitly, or type your message.',
      guided: false,
    });

    expect(result).toEqual({
      status: 'ready · local transcription',
      error: 'Local transcription is unavailable. Choose the browser route explicitly, or type your message.',
    });
  });

  it('maps a measured Guided voice error without exposing route terminology', () => {
    const result = presentVoiceStatus({
      state: 'capture failed',
      error: 'Browser recognition failed: network',
      guided: true,
    });

    expect(result.status).toBe('Voice input failed');
    expect(result.error).toBe('Voice input failed. You can type your message.');
    expect(result.error).not.toContain('Browser recognition');
  });

  it('keeps unknown Guided states unavailable instead of inventing activity', () => {
    const result = presentVoiceStatus({
      state: 'unseen backend voice state',
      error: null,
      guided: true,
    });

    expect(result.status).toBe('Voice input status unavailable');
    expect(result.status).not.toContain('ready');
    expect(result.status).not.toContain('listening');
  });

  it('treats settled availability states as secondary to the Guided welcome', async () => {
    expect(voiceStatusNeedsAttention({ state: 'local transcription unavailable', error: null })).toBe(false);
    expect(voiceStatusNeedsAttention({ state: 'ready · local transcription', error: null })).toBe(false);
    expect(voiceStatusNeedsAttention({ state: 'checking local voice', error: null })).toBe(false);
  });

  it('keeps active, failed, and unknown voice states ahead of onboarding', async () => {
    expect(voiceStatusNeedsAttention({ state: 'capturing · browser recognition', error: null })).toBe(true);
    expect(voiceStatusNeedsAttention({ state: 'capture failed', error: 'Browser recognition failed: network' })).toBe(true);
    expect(voiceStatusNeedsAttention({ state: 'unseen backend voice state', error: null })).toBe(true);
  });
});
