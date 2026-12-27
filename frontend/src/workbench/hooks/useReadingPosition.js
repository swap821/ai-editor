import { useCallback, useLayoutEffect, useRef } from 'react';

/** Room above the question when it stands at the upper edge. */
const ABOVE = 12;
/** A reader this near the end is at the end. */
const NEAR_THE_END = 32;

const fromTheTopOfThePage = (node) => {
  let top = 0;
  for (let at = node; at; at = at.offsetParent) top += at.offsetTop;
  return top;
};

/** Where the operator's newest message begins inside *scroller*. Its place in the
 *  layout, not where it is drawn: a message slides in when it comes. */
function topOfTheQuestion(scroller) {
  const question = [...scroller.querySelectorAll('.gagos-msg--user')].at(-1);
  if (!question?.offsetHeight) return Infinity; // not laid out: a closed conversation
  return fromTheTopOfThePage(question) - fromTheTopOfThePage(scroller) - ABOVE;
}

/**
 * Where the conversation stands while it grows.
 *
 * After the operator's own message the newest words are followed, but only until
 * that message has reached the upper edge: an answer longer than the window is read
 * from its beginning. A reader who scrolls is left where they are; at the very end
 * they follow the newest words again.
 *
 * The browser moves the text a little by itself, when older messages shrink, and it
 * reports that before an ordinary effect has run. Taken for the reader's, that
 * report stopped the following, and a whole answer arrived below the window. So the
 * place is set in the layout effect, before anything is drawn or reported, and only
 * a move away from the end counts as the reader's.
 *
 * *shownAgain* changes when the conversation comes back into view.
 */
export function useReadingPosition(messages, shownAgain) {
  const scrollerRef = useRef(null);
  const followRef = useRef('question'); // up to the 'question', to the 'end', or null
  const questionIdRef = useRef(null);
  const placedAtRef = useRef(null);

  const onScroll = useCallback(() => {
    const el = scrollerRef.current;
    if (!el || el.clientHeight === 0 || el.scrollTop === placedAtRef.current) return;
    const atTheEnd = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_THE_END;
    if (!atTheEnd) followRef.current = null;
    else followRef.current ??= 'end';
  }, []);

  useLayoutEffect(() => {
    const el = scrollerRef.current;
    if (!el || messages.length === 0) return;
    const newest = messages.filter(({ role }) => role === 'user').at(-1);
    if (newest && newest.id !== questionIdRef.current) {
      questionIdRef.current = newest.id;
      followRef.current = 'question';
    }
    if (!followRef.current) return;
    const question = topOfTheQuestion(el);
    // Well past the question: the reader went on to the end by themselves.
    if (el.scrollTop > question + NEAR_THE_END) followRef.current = 'end';
    const before = el.scrollTop;
    el.scrollTop = followRef.current === 'end' ? el.scrollHeight : Math.min(el.scrollHeight, question);
    if (el.scrollTop !== before) placedAtRef.current = el.scrollTop;
  }, [messages, shownAgain]);

  return { scrollerRef, onScroll };
}
