import { cleanup, render } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { Spoken } from './Spoken';

afterEach(cleanup);

it.each([
  ['one line', 0],
  ['two\nlines', 0],
  ['a paragraph\n\nand the next', 1],
  ['three\n \n\nempty lines with a space, then\n\nthe end\n\n', 3],
  ['```\nif a:\n    b()\n\n    c()\n```', 1],
])('keeps %j letter for letter, and marks each empty stretch', (text, gaps) => {
  const { container } = render(<p><Spoken text={text} /></p>);
  expect(container.textContent).toBe(text);
  expect(container.querySelectorAll('.gagos-msg__gap')).toHaveLength(gaps);
});

it('still covers what was withheld, in every paragraph', () => {
  const { container } = render(<p><Spoken text={'first [CREDENTIAL REDACTED]\n\nsecond [PATH REDACTED]'} /></p>);
  expect(container.querySelectorAll('.gagos-redaction')).toHaveLength(2);
});
