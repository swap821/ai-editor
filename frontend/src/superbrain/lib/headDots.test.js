import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HEAD_LOW, HEAD_WIDE, loadHead, readHead } from './headDots';

const bytes = readFileSync(resolve(process.cwd(), 'public/textures/being/head.bin'));
const file = () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
const answers = (body, status = 200) => vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status })));
afterEach(() => vi.unstubAllGlobals());

describe('the dots baked from the painted head', () => {
  const head = readHead(file());
  const at = (i) => [0, 1, 2].map((axis) => HEAD_LOW + (head.place[i * 3 + axis] * HEAD_WIDE) / 65535);

  it('are threads first and then skin, all of them on the head', () => {
    expect(head.count).toBeGreaterThan(50_000);
    expect(head.threads).toBeGreaterThan(10_000);
    expect(head.lane.subarray(0, head.threads).every((lane) => lane > 0)).toBe(true);
    expect(head.lane.subarray(head.threads).every((lane) => lane === 0)).toBe(true);
    for (let i = 0; i < head.count; i += 97) {
      const [x, y, z] = at(i);
      expect(Math.abs(x)).toBeLessThan(0.42);
      expect(y).toBeGreaterThan(-0.26); expect(y).toBeLessThan(0.67);
      expect(Math.abs(z)).toBeLessThan(0.6);
    }
  });

  it('say how the light meets them: one long each, and a thread runs along the skin', () => {
    const three = (from, i) => Array.from(from.subarray(i * 3, i * 3 + 3), (value) => value / 127);
    for (let i = 0; i < head.count; i += 211) {
      const [out, relief, along] = [head.out, head.relief, head.along].map((from) => three(from, i));
      expect(Math.hypot(...out)).toBeCloseTo(1, 1);
      expect(Math.hypot(...relief)).toBeCloseTo(1, 1);
      if (i < head.threads) expect(Math.abs(out.reduce((sum, value, axis) => sum + value * along[axis], 0))).toBeLessThan(0.05);
    }
  });

  it('lie apart: chance would put every tenth one on another', () => {
    const apart = 0.0045, cells = new Map();
    const cell = (i, [x, y, z] = [0, 0, 0]) => at(i).map((v, axis) => Math.floor(v / apart) + [x, y, z][axis]).join();
    for (let i = head.threads; i < head.count; i++) cells.set(cell(i), [...(cells.get(cell(i)) ?? []), i]);
    const around = [-1, 0, 1].flatMap((x) => [-1, 0, 1].flatMap((y) => [-1, 0, 1].map((z) => [x, y, z])));
    let close = 0, asked = 0;
    for (let i = head.threads; i < head.count; i += 23, asked++) {
      const here = at(i);
      if (around.some((step) => (cells.get(cell(i, step)) ?? []).some((j) => j !== i
        && Math.hypot(...at(j).map((v, axis) => v - here[axis])) < apart))) close++;
    }
    expect(asked).toBeGreaterThan(1000);
    expect(close / asked).toBeLessThan(0.02);
  });

  it('are read from the file, and only when it is whole', async () => {
    answers(file());
    expect((await loadHead())?.count).toBe(head.count);
    expect(readHead(file().slice(0, 1000))).toBeNull();
    expect(readHead(new ArrayBuffer(0))).toBeNull();
  });

  it('are left out when they do not come: the head is smooth, never missing', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('no way'); }));
    expect(await loadHead()).toBeNull();
    answers('not here', 404);
    expect(await loadHead()).toBeNull();
    // A missing file is answered with the page itself.
    answers('<!doctype html><title>GAGOS</title>');
    expect(await loadHead()).toBeNull();
  });
});
