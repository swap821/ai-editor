import { describe, expect, it } from 'vitest';
import { isPhrase, wordsFinished } from './nerveOfWords';

describe('the words you finish', () => {
  it.each([
    ['', 'h', 0], ['hell', 'hello', 0], ['hello', 'hello ', 1], ['hello ', 'hello  ', 0],
    ['hello w', 'hello ', 0], ['hello ', 'hello', 0], ['hello world ', '', 0],
    ['', 'hello', 1], ['', 'one two', 2], ['', 'a whole sentence that was pasted', 3],
  ])('%j to %j sends %i', (before, after, sent) => {
    expect(wordsFinished(before, after)).toBe(sent);
  });
});

describe('the phrases GAGOS finishes', () => {
  it.each([
    ['Good morning', false], ['Good morning.', false], ['Good morning. ', true], ['Yes, ', true],
    ['one\n', true], ['it is a rather', false], ['it is a rather long ', true], ['3.5', false], ['', false],
  ])('%j: %s', (said, phrase) => { expect(isPhrase(said)).toBe(phrase); });
});
