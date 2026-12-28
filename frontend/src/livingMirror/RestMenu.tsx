import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { REST_SLOTS, type RestSlotName, type RestSlots } from './restSlots';

/** These open or show something elsewhere: the menu makes way for it. */
const MAKES_WAY = '.gagos-focus-toggle, .gagos-transcript-toggle, .gagos-recent, .gagos-pill--bond, .lm-stop__details';

/**
 * The one button beside the resting face's bottom line (28 December: "one calm
 * bottom line"). Behind it wait the controls that stood around the intake as boxes
 * of their own; each moves in through a RestSlot. Closed, it is out of the
 * accessibility tree and the tab order.
 */
export function RestMenu({ onSlots }: { onSlots: (slots: RestSlots | null) => void }) {
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const places = useRef<Partial<Record<RestSlotName, HTMLDivElement | null>>>({});
  const [open, setOpen] = useState(false);
  const id = useId();

  // Before the first paint, so no control is ever seen in its old place.
  useLayoutEffect(() => {
    onSlots({ ...places.current } as RestSlots);
    return () => onSlots(null);
  }, [onSlots]);

  useEffect(() => {
    const element = root.current;
    if (!open || !element) return undefined;
    // The controls inside are portals: their events follow their React owners, so
    // the menu listens on the document itself.
    const outside = (event: Event) => {
      if (event.target instanceof Node && !element.contains(event.target)) setOpen(false);
    };
    const chosen = (event: MouseEvent) => {
      if (event.target instanceof Element && event.target.closest(MAKES_WAY)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      button.current?.focus({ preventScroll: true });
    };
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('focusin', outside);
    element.addEventListener('click', chosen);
    element.addEventListener('keydown', escape, true);
    return () => {
      document.removeEventListener('pointerdown', outside, true);
      document.removeEventListener('focusin', outside);
      element.removeEventListener('click', chosen);
      element.removeEventListener('keydown', escape, true);
    };
  }, [open]);

  return <div ref={root} className="lm-rest-menu">
    <button ref={button} type="button" className="lm-rest-menu__button" aria-label="More controls"
      aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
      <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <circle cx="5" cy="12" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="19" cy="12" r="2" />
      </svg>
      <span className="lm-rest-menu__signal" aria-hidden="true" />
    </button>
    <div id={id} className="lm-rest-menu__panel" role="group" aria-label="More controls" hidden={!open}>
      {REST_SLOTS.map((name) => <div key={name} ref={(element) => { places.current[name] = element; }} data-rest-slot={name} />)}
    </div>
  </div>;
}
