import { act, cleanup, render } from '@testing-library/react';
import { useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clearImpulses, IMPULSES, nerveLight, readNerve, SPINE_MS } from '../../superbrain/lib/nerveImpulse';
import { useLineAtTheWords } from './useLineAtTheWords';
import { useNerveSignals } from './useNerveSignals';

let now;
let moves;
let places;
beforeEach(() => {
  now = 10_000;
  moves = [];
  // The line under the being: Send at its right end. At the words it stands at the left.
  places = { free: new DOMRect(700, 600, 560, 60), words: new DOMRect(28, 586, 500, 60) };
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  Element.prototype.animate = function animate(steps, timing) {
    const move = { on: this.className, steps, ...timing, cancel: vi.fn() };
    move.finished = new Promise((resolve) => { move.arrive = resolve; });
    moves.push(move);
    return move;
  };
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function rect() {
    const line = this.closest('.gagos-chat')?.dataset.line === 'words' ? places.words : places.free;
    if (this.matches('.gagos-send')) return new DOMRect(line.right - 44, line.top + 8, 44, 44);
    if (this.matches('.gagos-msg__node')) return new DOMRect(28, 300, 8, 8);
    return this.matches('.gagos-nerve, .gagos-intake, .gagos-input') ? line : new DOMRect();
  });
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(480);
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ measureText: (text) => ({ width: text.length * 10 }) });
});
afterEach(() => { cleanup(); clearImpulses(); delete Element.prototype.animate; vi.restoreAllMocks(); });

function Conversation({ draft = '', messages = [], atTheWords = false, still = false, stopped = false, grows = false }) {
  const nerveRef = useRef(null);
  const inputRef = useRef(null);
  const intakeRef = useRef(null);
  useLineAtTheWords(intakeRef, atTheWords, still);
  useNerveSignals({ nerveRef, inputRef, draft, messages, atTheWords, still, stopped });
  return (
    <section className="gagos-chat">
      {messages.filter(({ role }) => role === 'gagos').map(({ id }) => (
        <div key={id} className="gagos-msg gagos-msg--gagos"><span className="gagos-msg__node" /></div>))}
      <div className="gagos-intake" ref={intakeRef}>
        <textarea className="gagos-input" ref={inputRef} value={draft} readOnly style={{ padding: 0, whiteSpace: grows ? 'pre-wrap' : 'pre' }} />
        <button type="button" className="gagos-send" />
        <span className="gagos-nerve" ref={nerveRef} />
      </div>
    </section>
  );
}
/** The lights on the live nerve at *at* ms from now: [place, brightness] of each, of whom. */
function onTheNerve(at) {
  const light = readNerve(now + at, nerveLight());
  return Array.from({ length: light.count }, (_, i) => ({ place: light.lights[i * 4], gagos: light.lights[i * 4 + 3] === 1 }));
}
const lights = (kind) => moves.filter(({ on }) => on.includes(`light--${kind}`));
const user = (id) => ({ id, role: 'user', text: 'What did you learn?' });
const says = (id, text, streaming = true) => ({ id, role: 'gagos', text, streaming });

describe('your words', () => {
  it('run along the line to Send, and on into the being without a break', () => {
    const { rerender, container } = render(<Conversation draft="hello" />);
    expect(moves).toHaveLength(0);
    rerender(<Conversation draft="hello " />);
    const [word] = lights('word');
    // From the caret (6 letters of 10 px) to the middle of Send.
    // Dark until it is its turn: a second word must not wait beside the first, already lit.
    expect(word.steps).toEqual([{ translate: '60px', opacity: 0 }, { opacity: 1, offset: 0.06 }, { translate: '538px', opacity: 1 }]);
    expect(word.fill).toBe('both');
    expect(onTheNerve(word.duration - 5)).toHaveLength(0);
    expect(onTheNerve(word.duration + 20)[0].place).toBeLessThan(0.1);
    expect(onTheNerve(word.duration + IMPULSES.word.travelMs - 20)[0].place).toBeGreaterThan(0.9);
    expect(container.querySelectorAll('.gagos-nerve__light')).toHaveLength(1);
  });

  it('leave nothing behind when they have arrived', async () => {
    const { rerender, container } = render(<Conversation />);
    rerender(<Conversation draft="hello " />);
    await act(async () => { lights('word')[0].arrive(); });
    expect(container.querySelectorAll('.gagos-nerve__light')).toHaveLength(0);
  });

  it('run for no draft that was only kept, and for none you delete', () => {
    const { rerender } = render(<Conversation draft="kept from yesterday " />);
    rerender(<Conversation draft="kept from " />);
    rerender(<Conversation draft="" />);
    expect(moves).toHaveLength(0);
    expect(onTheNerve(300)).toHaveLength(0);
  });

  it('go straight into the live nerve where the line is not drawn, and move nothing when motion is paused', () => {
    places.free = new DOMRect();
    const { rerender } = render(<Conversation />);
    rerender(<Conversation draft="hello " />);
    expect(moves).toHaveLength(0);
    expect(onTheNerve(20)).toHaveLength(1);
    clearImpulses();
    places.free = places.words;
    rerender(<Conversation draft="hello you " still />);
    expect(moves).toHaveLength(0);
    expect(onTheNerve(20)).toHaveLength(1); // the nerve itself shows only its ends then
  });
});

it('leaves from the row you are writing in, when the line has grown', () => {
  // 480 px hold 48 letters of 10 px: "sentence" no longer fits behind the first 45.
  const first = 'A sentence that is too long for only one row ';
  const { rerender } = render(<Conversation grows draft={`${first}sentence`} />);
  rerender(<Conversation grows draft={`${first}sentence `} />);
  expect(lights('word')[0].steps[0].translate).toBe('90px');
  rerender(<Conversation grows draft={`${first}sentence \nand`} />);
  expect(lights('word')[1].steps[0].translate).toBe('30px');
});

describe('what you send', () => {
  it('sweeps the whole line once, and never for a conversation that was already there', () => {
    const { rerender } = render(<Conversation messages={[user(1), says(2, 'That.', false)]} />);
    expect(moves).toHaveLength(0);
    rerender(<Conversation messages={[user(1), says(2, 'That.', false), user(3)]} />);
    const [send] = lights('send');
    expect(send.steps[2]).toEqual({ translate: '538px', opacity: 1 });
    expect(onTheNerve(send.duration - 5)).toHaveLength(0);
    expect(onTheNerve(send.duration + 100)).toEqual([expect.objectContaining({ gagos: false })]);
    rerender(<Conversation messages={[user(1), says(2, 'That.', false), user(3), says(4, 'So')]} />);
    expect(lights('send')).toHaveLength(1);
  });
});

describe('what GAGOS says', () => {
  const asked = [user(1)];
  it('leaves its spine, comes through the nerve and runs up to its words, phrase by phrase', () => {
    const { rerender } = render(<Conversation messages={asked} atTheWords />);
    rerender(<Conversation messages={[...asked, says(2, 'That the page')]} atTheWords />);
    expect(lights('voice')).toHaveLength(0);
    rerender(<Conversation messages={[...asked, says(2, 'That the page stood still, not every time')]} atTheWords />);
    const [phrase] = lights('voice');
    expect(onTheNerve(SPINE_MS - 5)).toHaveLength(0);
    expect(onTheNerve(SPINE_MS + 30)[0].gagos).toBe(true);
    expect(onTheNerve(SPINE_MS + 30)[0].place).toBeGreaterThan(0.9); // it starts at the being
    expect(phrase.delay).toBe(SPINE_MS + IMPULSES.voice.travelMs);
    expect(document.querySelector('.gagos-nerve__light--voice')).not.toBeNull();
    expect(moves.at(-1).on).toBe('gagos-msg__node');
  });

  it('never sends two phrases down the spine at once, and still sends the last one', () => {
    const { rerender } = render(<Conversation messages={asked} atTheWords />);
    rerender(<Conversation messages={[...asked, says(2, 'One, ')]} atTheWords />);
    now += 100;
    rerender(<Conversation messages={[...asked, says(2, 'One, two, ')]} atTheWords />);
    expect(lights('voice')).toHaveLength(1);
    now += 100;
    rerender(<Conversation messages={[...asked, says(2, 'One, two, three', false)]} atTheWords />);
    expect(lights('voice')).toHaveLength(2);
    expect(now + lights('voice')[1].delay - (now - 200 + lights('voice')[0].delay)).toBeGreaterThanOrEqual(460);
    rerender(<Conversation messages={[...asked, says(2, 'One, two, three', false)]} atTheWords />);
    expect(lights('voice')).toHaveLength(2);
  });

  it('is silent for words that were there before, that the page wrote, or that you do not see', () => {
    const { rerender } = render(<Conversation messages={[...asked, says(2, 'Here from before. ', false)]} atTheWords />);
    rerender(<Conversation messages={[...asked, says(3, 'The connection was lost. ', false)]} atTheWords />);
    rerender(<Conversation messages={[...asked, says(4, 'Hidden words, ')]} />);
    expect(lights('voice')).toHaveLength(0);
    rerender(<Conversation messages={[...asked, says(5, 'Seen words, ')]} atTheWords />);
    rerender(<Conversation messages={[...asked, says(5, 'Generation was stopped. ', false)]} atTheWords />);
    expect(lights('voice')).toHaveLength(1);
  });

  it('goes dark at once with Emergency stop', () => {
    const { rerender, container } = render(<Conversation messages={asked} atTheWords />);
    rerender(<Conversation messages={[...asked, says(2, 'One, ')]} atTheWords />);
    rerender(<Conversation messages={[...asked, says(2, 'One, ')]} atTheWords stopped />);
    expect(onTheNerve(SPINE_MS + 100)).toHaveLength(0);
    expect(container.querySelector('.gagos-nerve__light')).toBeNull();
  });
});

describe('the place of the line', () => {
  const line = () => document.querySelector('.gagos-chat').dataset.line;
  const glides = () => moves.filter(({ on }) => on === 'gagos-intake');
  it('glides to the words once, held at Send, and back when you hide them', () => {
    const { rerender } = render(<Conversation />);
    expect([line(), glides()]).toEqual([undefined, []]);
    rerender(<Conversation atTheWords />);
    expect(line()).toBe('words');
    expect(glides()[0].steps[0]).toEqual({ translate: '732px 14px' });
    expect(glides()[0].steps[2]).toEqual({ translate: '0px 0px' });
    rerender(<Conversation atTheWords draft="more" />);
    expect(glides()).toHaveLength(1);
    rerender(<Conversation />);
    expect(line()).toBeUndefined();
    expect(glides()[0].cancel).toHaveBeenCalled();
    expect(glides()[1].steps[0]).toEqual({ translate: '-732px -14px' });
  });

  it.each([['a conversation that was already there', false], ['a page without motion', true]])('simply shows it for %s', (_, still) => {
    const { rerender } = render(<Conversation atTheWords={!still} still={still} />);
    rerender(<Conversation atTheWords still={still} />);
    expect([line(), glides()]).toEqual(['words', []]);
  });
});
