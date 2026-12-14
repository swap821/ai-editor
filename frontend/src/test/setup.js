// Vitest global setup: register @testing-library/jest-dom matchers
// (toBeInTheDocument, etc.) on every test file.
// The `/vitest` subpath is the entry point jest-dom documents for vitest;
// it registers the matchers AND is the declaration file that
// src/test/jest-dom.d.ts pulls in for the type side.
import '@testing-library/jest-dom/vitest';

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
