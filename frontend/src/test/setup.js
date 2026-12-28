// Vitest global setup: register @testing-library/jest-dom matchers
// (toBeInTheDocument, etc.) on every test file.
// The `/vitest` subpath is the entry point jest-dom documents for vitest;
// it registers the matchers AND is the declaration file that
// src/test/jest-dom.d.ts pulls in for the type side.
import '@testing-library/jest-dom/vitest';
import { beforeEach, vi } from 'vitest';

// "Make it a job" asks GAGOS's scout first whether the words are about GAGOS itself. In
// every test they are not, and the work route takes them, unless the test says otherwise.
vi.mock('../workbench/jobs', () => ({
  askForJob: vi.fn(async () => null),
  fetchJobs: vi.fn(async () => null),
  takeBack: vi.fn(async () => true),
  answerGoal: vi.fn(async () => ({ said: 'You said yes.' })),
  whyNot: ({ message }) => message,
  SIGNED_OUT: 'signed out',
  withTheQuestion: ({ words, question }, answer) => `${words} | ${question} | ${answer}`,
}));

// The browser keeps the conversation for its tab, over a reload. A test begins in a new tab.
beforeEach(() => {
  if (typeof window !== 'undefined') window.sessionStorage.removeItem('gagos.conversation.v1');
});

// Monaco editor relies on this DOM API which jsdom doesn't provide
if (typeof document !== 'undefined') {
  document.queryCommandSupported = () => false;
}

// jsdom 31.1.0 added window.matchMedia, answering media queries for its
// 1024 x 768 viewport. That viewport matches BEING_REST_QUERY, so every test
// rendered the face's resting layout (Phase B), and three tests written for
// the layout without matchMedia failed (#891). Every query answers "no match"
// here, the layout the tests were written against; a test that means a
// viewport sets its own window.matchMedia, as 72 test files already do.
if (typeof window !== 'undefined') {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query) => ({
      matches: false,
      media: String(query),
      onchange: null,
      addListener() {},
      removeListener() {},
      addEventListener() {},
      removeEventListener() {},
      dispatchEvent() {
        return false;
      },
    }),
  });
}
