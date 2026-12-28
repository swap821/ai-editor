import { useCallback, useLayoutEffect, useRef } from 'react';

/** Room above the question when it stands at the upper edge. Where the upper edge
 *  dissolves, the style sheet asks for more (`scroll-padding-top`). */
const ABOVE = 12;
/** A reader who came down this near the end, about three lines, is at the end. */
const NEAR_THE_END = 64;
/** Positions are fractions of a pixel on a scaled screen. */
const ROUNDING = 2;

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
  const above = parseFloat(getComputedStyle(scroller).scrollPaddingTop) || ABOVE;
  return fromTheTopOfThePage(question) - fromTheTopOfThePage(scroller) - above;
}

/**
 * Where the conversation stands while it grows.
 *
 * After the operator's own message the newest words are followed, but only until
 * that message has reached the upper edge: an answer longer than the window is read
 * from its beginning. A reader who scrolls is left where they are; at the very end
 * they follow the newest words again. Nobody is ever moved up.
 *
 * The browser moves the text by itself too, to hold in place what is on the screen, and
 * it reports that before an ordinary effect has run. Taken for the reader's, that report
 * stopped the following, and a whole answer arrived below the window. So the place is
 * set in the layout effect, before anything is drawn or reported.
 *
 * *shownAgain* changes when the conversation is hidden or comes back into view. The
 * browser forgets the place of what it does not draw, so it is kept here.
 */
export function useReadingPosition(messages, shownAgain) {
  const scrollerRef = useRef(null);
  const followRef = useRef('question'); // up to the 'question', to the 'end', or null
  const questionIdRef = useRef(null);
  const placedAtRef = useRef(null);
  const seenAtRef = useRef(0);
  const hiddenRef = useRef(false);

  const onScroll = useCallback(() => {
    const el = scrollerRef.current;
    if (!el || el.clientHeight === 0) return;
    const wentUp = el.scrollTop < seenAtRef.current;
    seenAtRef.current = el.scrollTop;
    if (el.scrollTop === placedAtRef.current) return;
    // A finger on the touch pad goes up a few pixels at a time: any of them leaves the end.
    const toTheEnd = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (toTheEnd > (wentUp ? ROUNDING : NEAR_THE_END)) followRef.current = null;
    else followRef.current = el.scrollTop > topOfTheQuestion(el) + NEAR_THE_END ? 'end' : 'question';
  }, []);

  useLayoutEffect(() => {
    const el = scrollerRef.current;
    if (!el || messages.length === 0) return;
    const newest = messages.filter(({ role }) => role === 'user').at(-1);
    if (newest && newest.id !== questionIdRef.current) {
      questionIdRef.current = newest.id;
      followRef.current = 'question';
    }
    const hidden = el.clientHeight === 0;
    let to = hiddenRef.current && !hidden ? seenAtRef.current : 0;
    hiddenRef.current = hidden;
    if (followRef.current === 'end') to = el.scrollHeight;
    if (followRef.current === 'question') to = Math.max(to, Math.min(el.scrollHeight, topOfTheQuestion(el)));
    if (to <= el.scrollTop) return;
    el.scrollTop = to;
    placedAtRef.current = el.scrollTop;
    if (!hidden) seenAtRef.current = el.scrollTop;
  }, [messages, shownAgain]);

  return { scrollerRef, onScroll };
}
