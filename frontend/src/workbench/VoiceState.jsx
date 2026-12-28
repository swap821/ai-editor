import { RestSlot } from '../livingMirror/RestSlot';
import { useInRestMenu } from '../livingMirror/restSlots';

/**
 * What your microphone is doing. At rest that waits in the menu, like the other settings
 * of the voice; it stands beside the words as soon as it listens or needs you.
 */
export function VoiceState({ status, error, needsYou, noLocalVoice }) {
  const inRestMenu = useInRestMenu() && !needsYou;
  return (
    <RestSlot name="talk" label="Voice input" when={!needsYou}>
      <div className="gagos-voice-state" role="status">
        {inRestMenu ? status.replace(/^Voice input /u, '') : status}{error ? ` · ${error}` : ''}
        {noLocalVoice ? <div>Speech needs a local voice. The reply is still readable.</div> : null}
      </div>
    </RestSlot>
  );
}
