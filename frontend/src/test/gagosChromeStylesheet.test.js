import { beforeEach, describe, expect, it, vi } from 'vitest';
import { readGagosChromeStylesheet } from './gagosChromeStylesheet';

const { readFileSyncMock } = vi.hoisted(() => ({ readFileSyncMock: vi.fn() }));

vi.mock('node:fs', () => ({
  readFileSync: readFileSyncMock,
  default: { readFileSync: readFileSyncMock },
}));

const FIRST_PART = 'src/workbench/GagosChrome.css';
const SECOND_PART = 'src/workbench/GagosChrome.conversation.css';

function serveParts(parts) {
  readFileSyncMock.mockImplementation((path) => {
    if (!(path in parts)) throw new Error(`unexpected read: ${path}`);
    return parts[path];
  });
}

describe('readGagosChromeStylesheet', () => {
  beforeEach(() => {
    readFileSyncMock.mockReset();
  });

  it('joins both parts in import order with nothing added between them', () => {
    serveParts({
      [FIRST_PART]: '.chrome { color: red; }',
      [SECOND_PART]: '.chrome { color: blue; }',
    });

    expect(readGagosChromeStylesheet()).toBe(
      '.chrome { color: red; }.chrome { color: blue; }',
    );
  });

  it('reads each part once, in order, as UTF-8 text', () => {
    serveParts({ [FIRST_PART]: 'a {}', [SECOND_PART]: 'b {}' });

    readGagosChromeStylesheet();

    expect(readFileSyncMock.mock.calls).toEqual([
      [FIRST_PART, 'utf8'],
      [SECOND_PART, 'utf8'],
    ]);
  });

  it('reflects the current file contents on every call', () => {
    serveParts({ [FIRST_PART]: 'old {}', [SECOND_PART]: 'tail {}' });
    expect(readGagosChromeStylesheet()).toBe('old {}tail {}');

    serveParts({ [FIRST_PART]: 'new {}', [SECOND_PART]: 'tail {}' });
    expect(readGagosChromeStylesheet()).toBe('new {}tail {}');
  });

  it('throws instead of returning half a stylesheet when the second part cannot be read', () => {
    serveParts({ [FIRST_PART]: 'a {}' });

    expect(() => readGagosChromeStylesheet()).toThrow(`unexpected read: ${SECOND_PART}`);
  });
});
