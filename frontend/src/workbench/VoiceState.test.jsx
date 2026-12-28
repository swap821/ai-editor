import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { RestSlotsContext } from '../livingMirror/restSlots';
import { VoiceState } from './VoiceState';

let menu;
const page = (props, resting = true) => {
  menu = document.createElement('div');
  menu.id = 'menu';
  document.body.append(menu);
  return render(
    <RestSlotsContext.Provider value={resting ? { talk: menu } : null}>
      <div id="words"><VoiceState status="Voice input unavailable" {...props} /></div>
    </RestSlotsContext.Provider>,
  );
};
const place = () => screen.getByRole('status').closest('#menu, #words').id;

afterEach(() => { cleanup(); menu.remove(); });

describe('what the microphone is doing', () => {
  it('waits in the menu at rest, under its own name', () => {
    page();
    expect(place()).toBe('menu');
    expect(menu.textContent).toBe('Voice inputunavailable');
  });

  it('stands beside the words as soon as it listens or needs you', () => {
    page({ needsYou: true, status: 'Listening', error: 'the microphone is blocked' });
    expect(place()).toBe('words');
    expect(screen.getByRole('status')).toHaveTextContent('Listening · the microphone is blocked');
  });

  it('stays beside the words where there is no menu', () => {
    page({ noLocalVoice: true }, false);
    expect(place()).toBe('words');
    expect(screen.getByRole('status')).toHaveTextContent('Voice input unavailable');
    expect(screen.getByRole('status')).toHaveTextContent('The reply is still readable.');
  });
});
