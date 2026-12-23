export type VoicePresentationInput = {
  state: string | null | undefined;
  error: string | null | undefined;
  guided: boolean;
};

export type VoicePresentation = {
  status: string;
  error: string | null;
};

const GUIDED_STATUS: Readonly<Record<string, string>> = {
  'ready · local transcription': 'Voice input ready',
  'local transcription unavailable': 'Voice input unavailable',
  'capturing · browser recognition': 'Listening',
  'transcript ready · review before sending': 'Ready to review',
  'capture failed': 'Voice input failed',
  'requesting microphone permission': 'Microphone permission needed',
  'checking local voice': 'Checking voice input',
  'capturing · local microphone': 'Listening',
  'transcribing locally': 'Writing down what you said',
  'no speech detected': 'No speech heard',
  'transcription failed': 'Voice input failed',
  'microphone unavailable': 'Microphone unavailable',
};

const SETTLED_VOICE_STATES = new Set([
  'checking local voice',
  'ready · local transcription',
  'local transcription unavailable',
]);

/** Keep active, failed, or unfamiliar voice states ahead of onboarding. */
export function voiceStatusNeedsAttention({
  state,
  error,
}: Pick<VoicePresentationInput, 'state' | 'error'>): boolean {
  if (error) return true;
  return !SETTLED_VOICE_STATES.has(state || 'local transcription unavailable');
}

function guidedErrorCopy(error: string): string {
  const normalized = error.toLowerCase();
  if (normalized.includes('local transcription is unavailable')) {
    return 'Voice input unavailable. You can choose browser voice or type your message.';
  }
  if (normalized.includes('local transcription failed')) {
    return 'Voice input failed. Your previous draft is kept. You can type your message.';
  }
  if (normalized.includes('browser recognition') || normalized.includes('capture failed')) {
    return 'Voice input failed. You can type your message.';
  }
  if (normalized.includes('microphone')) {
    return 'Microphone input unavailable. You can type your message.';
  }
  return 'Voice input needs attention. You can type your message.';
}

export function presentVoiceStatus({ state, error, guided }: VoicePresentationInput): VoicePresentation {
  const rawStatus = state || 'local transcription unavailable';
  if (!guided) {
    return { status: rawStatus, error: error || null };
  }

  return {
    status: GUIDED_STATUS[rawStatus] || 'Voice input status unavailable',
    error: error ? guidedErrorCopy(error) : null,
  };
}
