import { Fragment } from 'react';
import { renderWithRedactionChips } from './gagosChromeHelpers';

/**
 * A message as it was written, code included. The empty lines between two paragraphs stay
 * in the text, for whoever copies it, and carry a class of their own: at rest they are
 * drawn as a small gap (livingMirror.words.css), not as a whole empty line.
 */
export function Spoken({ text }) {
  return text.split(/(\n[^\S\n]*(?:\n[^\S\n]*)+)/u).map((part, i) => (i % 2
    ? <span key={i} className="gagos-msg__gap">{part}</span>
    : <Fragment key={i}>{renderWithRedactionChips(part)}</Fragment>));
}
