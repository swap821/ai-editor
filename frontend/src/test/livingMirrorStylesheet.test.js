import { describe, it, expect, vi, beforeEach } from 'vitest';

const { readFileSyncMock } = vi.hoisted(() => ({
  readFileSyncMock: vi.fn(),
}));

vi.mock('node:fs', () => ({
  readFileSync: readFileSyncMock,
  default: { readFileSync: readFileSyncMock },
}));

import { readLivingMirrorStylesheet } from './livingMirrorStylesheet';

describe('readLivingMirrorStylesheet', () => {
  beforeEach(() => {
    readFileSyncMock.mockReset();
  });

  it('returns every part of the stylesheet, in import order, joined', () => {
    readFileSyncMock.mockImplementation((path) => `/* ${path} */`);

    expect(readLivingMirrorStylesheet()).toBe(
      '/* src/livingMirror/livingMirror.css */'
        + '/* src/livingMirror/livingMirror.phone.css */'
        + '/* src/livingMirror/livingMirror.wide.css */'
        + '/* src/livingMirror/livingMirror.working.css */'
        + '/* src/livingMirror/livingMirror.being.css */'
        + '/* src/livingMirror/livingMirror.words.css */'
        + '/* src/livingMirror/livingMirror.beside.css */',
    );
    expect(readFileSyncMock).toHaveBeenCalledTimes(7);
  });

  it('reads a src-relative path as utf8 text', () => {
    readFileSyncMock.mockReturnValue('');

    readLivingMirrorStylesheet();

    expect(readFileSyncMock).toHaveBeenCalledWith(
      expect.stringMatching(/^src/),
      'utf8',
    );
  });

  it('propagates read failures instead of swallowing them', () => {
    readFileSyncMock.mockImplementation(() => {
      throw new Error('ENOENT: no such file');
    });

    expect(() => readLivingMirrorStylesheet()).toThrow('ENOENT: no such file');
  });
});
