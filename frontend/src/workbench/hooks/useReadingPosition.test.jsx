import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { useLayoutEffect, useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useReadingPosition } from './useReadingPosition';

const WINDOW = 300;
const GAP = 10;

function Conversation({ messages, shown }) {
  const { scrollerRef, onScroll } = useReadingPosition(messages, shown);
  return (
    <div className="scroller" ref={scrollerRef} onScroll={onScroll}>
      {messages.map(({ id, role, height }) => (
        <div key={id} className={`gagos-msg gagos-msg--${role}`} data-height={height} />
      ))}
    </div>
  );
}

/** The browser reports a scroll of its own as soon as a message is drawn (it holds in
 *  place what is on the screen), before an ordinary effect has its turn. */
function Browser({ messages, shown }) {
  const pageRef = useRef(null);
  useLayoutEffect(() => { fireEvent.scroll(pageRef.current.querySelector('.scroller')); }, [messages]);
  return <div ref={pageRef}><Conversation messages={messages} shown={shown} /></div>;
}

const heightOf = (node) => Number(node.dataset.height);
/** Where *node* begins in the conversation, laid out one below the other. */
const topOf = (node) => {
  let top = 0;
  for (let above = node.previousElementSibling; above; above = above.previousElementSibling) top += heightOf(above) + GAP;
  return top;
};
const isMessage = (node) => node.classList.contains('gagos-msg');
const contentOf = (scroller) => [...scroller.children].reduce((sum, node) => sum + heightOf(node) + GAP, 0);

/** jsdom has no layout: messages of a given height, a window over them, and a
 *  scroll position that ends where the content ends, as in a browser. */
let closed = false;
function layOut() {
  const at = new WeakMap();
  closed = false;
  const define = (name, get, set) => vi.spyOn(HTMLElement.prototype, name, 'get').mockImplementation(get)
    && set && vi.spyOn(HTMLElement.prototype, name, 'set').mockImplementation(set);
  define('offsetHeight', function height() { return isMessage(this) && !closed ? heightOf(this) : 0; });
  define('offsetTop', function top() { return isMessage(this) ? topOf(this) : 0; });
  define('offsetParent', function parent() { return isMessage(this) ? this.parentElement : null; });
  for (const [name, value] of [['clientHeight', () => (closed ? 0 : WINDOW)], ['scrollHeight', (el) => (closed ? 0 : contentOf(el))]]) {
    Object.defineProperty(HTMLElement.prototype, name, {
      configurable: true, get() { return this.className === 'scroller' ? value(this) : 0; },
    });
  }
  Object.defineProperty(HTMLElement.prototype, 'scrollTop', {
    configurable: true,
    get() { return at.get(this) ?? 0; },
    set(y) { at.set(this, closed ? 0 : Math.max(0, Math.min(y, contentOf(this) - WINDOW))); },
  });
}

const before = [{ id: 1, role: 'user', height: 20 }, { id: 2, role: 'gagos', height: 900 }];
const question = { id: 3, role: 'user', height: 20 };
const answer = (height, id = 4) => ({ id, role: 'gagos', height });
/** Where the question stands at the upper edge, with a little room above it. */
const AT_THE_QUESTION = 20 + GAP + 900 + GAP - 12;

let view;
let scroller;
let said;
const show = (messages) => {
  said = messages;
  const page = <Browser messages={messages} shown={!closed} />;
  if (view) view.rerender(page);
  else view = render(page);
  scroller = view.container.querySelector('.scroller');
};
/** A closed conversation is not drawn, and the browser forgets where it stood. */
const close = () => { scroller.scrollTop = 0; closed = true; show(said); };
const open = () => { closed = false; show(said); };
const atTheEnd = () => contentOf(scroller) - WINDOW;
const readerScrollsTo = (y) => act(() => { scroller.scrollTop = y; fireEvent.scroll(scroller); });

describe('useReadingPosition', () => {
  beforeEach(() => { view = null; layOut(); });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    for (const name of ['clientHeight', 'scrollHeight', 'scrollTop']) delete HTMLElement.prototype[name];
  });

  it('shows an answer longer than the window from its beginning, the question above it', () => {
    show([...before, question]);
    show([...before, question, answer(1200)]);
    expect(scroller.scrollTop).toBe(AT_THE_QUESTION);
  });

  it('shows a short answer whole, at the end', () => {
    show([...before, question]);
    show([...before, question, answer(100)]);
    expect(scroller.scrollTop).toBe(atTheEnd());
  });

  it('follows the newest words until the question has reached the upper edge, and stays there', () => {
    show([...before, question]);
    for (const height of [40, 120, 200]) {
      show([...before, question, answer(height)]);
      expect(scroller.scrollTop).toBe(atTheEnd());
    }
    for (const height of [320, 700, 1200]) {
      show([...before, question, answer(height)]);
      expect(scroller.scrollTop).toBe(AT_THE_QUESTION);
    }
  });

  it("does not take the browser's late report of its own move for the reader's", () => {
    show([...before, question]);
    show([...before, question, answer(60)]);
    // The report comes now, when more words have made the conversation longer.
    scroller.lastElementChild.dataset.height = 180;
    act(() => { fireEvent.scroll(scroller); });
    show([...before, question, answer(180)]);
    expect(scroller.scrollTop).toBe(atTheEnd());
  });

  it("does not take the browser's own small moves for a reader who went to the end", () => {
    show([...before, question]);
    // Older messages shrink a little; the browser holds the end in view.
    scroller.firstElementChild.nextElementSibling.dataset.height = 896;
    act(() => { scroller.scrollTop = atTheEnd(); fireEvent.scroll(scroller); });
    show([...before.slice(0, 1), { ...before[1], height: 896 }, question, answer(1200)]);
    expect(scroller.scrollTop).toBe(AT_THE_QUESTION - 4);
  });

  it('leaves a reader who scrolled in place while the answer grows', () => {
    show([...before, question]);
    show([...before, question, answer(200)]);
    readerScrollsTo(400);
    show([...before, question, answer(1200)]);
    expect(scroller.scrollTop).toBe(400);
  });

  it('follows to the very end a reader who went there, and never throws them back to the question', () => {
    show([...before, question]);
    show([...before, question, answer(800)]);
    readerScrollsTo(atTheEnd());
    show([...before, question, answer(1200)]);
    expect(scroller.scrollTop).toBe(atTheEnd());
    expect(scroller.scrollTop).toBeGreaterThan(AT_THE_QUESTION);
  });

  it('lets the reader leave the end with the smallest move up, while words keep coming', () => {
    show([...before, question]);
    show([...before, question, answer(100)]);
    readerScrollsTo(atTheEnd() - 5);
    const here = scroller.scrollTop;
    show([...before, question, answer(200)]);
    expect(scroller.scrollTop).toBe(here);
    // ... and follow again once they came back down near the end.
    readerScrollsTo(atTheEnd() - 40);
    show([...before, question, answer(220)]);
    expect(scroller.scrollTop).toBe(atTheEnd());
  });

  it('does not undo a scroll of the reader that the browser has not reported yet', () => {
    show([...before, question]);
    show([...before, question, answer(800)]);
    scroller.scrollTop = AT_THE_QUESTION + 60;
    show([...before, question, answer(1000)]);
    expect(scroller.scrollTop).toBe(AT_THE_QUESTION + 60);
    show([...before, question, answer(1200)]);
    expect(scroller.scrollTop).toBe(AT_THE_QUESTION + 60);
  });

  it('stands where it was when it is closed and opened again', () => {
    show([...before, question]);
    show([...before, question, answer(1200)]);
    close();
    open();
    expect(scroller.scrollTop).toBe(AT_THE_QUESTION);
    readerScrollsTo(500);
    close();
    open();
    expect(scroller.scrollTop).toBe(500);
  });

  it('shows what came while it was closed', () => {
    show([...before, question]);
    close();
    show([...before, question, answer(1200)]);
    open();
    expect(scroller.scrollTop).toBe(AT_THE_QUESTION);
  });

  it('keeps the line beside the messages out of what the browser holds in place', () => {
    // It begins at 8 percent of the conversation's height. Chrome held it still and moved
    // the text by 8 percent of everything that was written, under the reader's eyes.
    const css = readFileSync('src/workbench/GagosChrome.css', 'utf8');
    const rule = css.slice(css.indexOf('.gagos-thread::before {')).split('}')[0];
    expect(rule).toContain('top: 8%');
    expect(rule).toContain('overflow-anchor: none');
  });

  it("comes back with the reader's own next message", () => {
    show([...before, question]);
    show([...before, question, answer(1200)]);
    readerScrollsTo(100);
    show([...before, question, answer(1200), { id: 5, role: 'user', height: 20 }]);
    expect(scroller.scrollTop).toBe(atTheEnd());
  });
});
