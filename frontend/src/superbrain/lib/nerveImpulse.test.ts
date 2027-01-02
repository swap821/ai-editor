import { afterEach, describe, expect, it } from 'vitest';
import {
  IMPULSES, LIGHT_SIZE, MAX_IMPULSES, SPINE_MS, bodyLight, clearImpulses, nerveLight, readBody, readNerve,
  sendArrivesAt, sendImpulse, writesNow,
} from './nerveImpulse';

const light = nerveLight();
const body = bodyLight();
/** The running lights at *now*: [place, brightness, whose], 0 is the words' end. */
const running = (now: number) => {
  const { count, lights } = readNerve(now, light);
  return Array.from({ length: count }, (_, i) => {
    const at = i * LIGHT_SIZE;
    return [lights[at], lights[at + 1], lights[at + 3]];
  });
};
const arrives = (kind: 'word' | 'send' | 'voice') => IMPULSES[kind].travelMs;

afterEach(clearImpulses);

describe('light on the nerve between the words and the being', () => {
  it('carries a finished word from the words to the being, once', () => {
    sendImpulse('word', 1000);
    expect(running(990)).toEqual([]);
    const [[early]] = running(1000 + arrives('word') * 0.25);
    const [[late, bright]] = running(1000 + arrives('word') * 0.75);
    expect(early).toBeCloseTo(0.25, 5);
    expect(late).toBeCloseTo(0.75, 5);
    expect(bright).toBeGreaterThan(0.3);
    expect(running(1000 + arrives('word') + 1)).toEqual([]);
    expect(running(1000 + arrives('word') * 5)).toEqual([]);
  });

  it('brings what GAGOS says the other way, and says whose light it is', () => {
    sendImpulse('voice', 0);
    const [[place, , its]] = running(arrives('voice') * 0.25);
    expect(place).toBeCloseTo(0.75, 5);
    expect(its).toBe(1);
    clearImpulses();
    sendImpulse('word', 0);
    expect(running(arrives('word') / 2)[0][2]).toBe(0);
  });

  it('makes Send stronger, longer and faster than a word', () => {
    expect(IMPULSES.send.brightness).toBeGreaterThan(IMPULSES.word.brightness);
    expect(IMPULSES.send.halfLength).toBeGreaterThan(IMPULSES.word.halfLength);
    expect(IMPULSES.send.travelMs).toBeLessThan(IMPULSES.word.travelMs);
  });

  it('does not jump in or out: a light is born and dies dark', () => {
    sendImpulse('send', 0);
    expect(running(1)[0][1]).toBeLessThan(0.1);
    expect(running(arrives('send') - 1)[0][1]).toBeLessThan(0.1);
  });

  it('lights the end it reached, and only that one, and fades', () => {
    sendImpulse('send', 0);
    readNerve(arrives('send') - 5, light);
    expect(light.being).toBe(0);
    readNerve(arrives('send') + 10, light);
    const fresh = light.being;
    expect(fresh).toBeGreaterThan(0.6);
    expect(light.words).toBe(0);
    readNerve(arrives('send') + 250, light);
    expect(light.being).toBeLessThan(fresh / 2);
    readNerve(arrives('send') + 2000, light);
    expect(light.being).toBe(0);

    sendImpulse('voice', 5000);
    readNerve(5000 + arrives('voice') + 10, light);
    expect(light.words).toBeGreaterThan(0.2);
    expect(light.being).toBe(0);
  });

  it('knows when what you sent reaches the being, so the wave up the spine can begin there', () => {
    expect(sendArrivesAt()).toBeNull();
    sendImpulse('word', 0);
    expect(sendArrivesAt()).toBeNull();
    sendImpulse('send', 100);
    expect(sendArrivesAt()).toBe(100 + arrives('send'));
  });

  it('stays calm under a flood, and never loses what you sent', () => {
    sendImpulse('send', 0);
    for (let i = 0; i < 40; i += 1) sendImpulse('word', i);
    const lights = running(arrives('send') / 2);
    expect(lights.length).toBeLessThanOrEqual(MAX_IMPULSES);
    expect(Math.max(...lights.map(([, bright]) => bright))).toBeCloseTo(IMPULSES.send.brightness, 1);
  });

  it('goes dark at once when it is cleared', () => {
    sendImpulse('send', 0);
    clearImpulses();
    readNerve(arrives('send') + 5, light);
    readBody(arrives('send') + 5, body);
    expect(light.count).toBe(0);
    expect(light.being).toBe(0);
    expect(body.drops[1]).toBe(0);
    expect(sendArrivesAt()).toBeNull();
  });
});

describe('what the body shows of it', () => {
  it('lets a word fall into the root like a drop: one ring that grows and fades', () => {
    sendImpulse('word', 0);
    readBody(arrives('word') - 5, body);
    expect(body.drops[1]).toBe(0);
    readBody(arrives('word') + 80, body);
    const [near, strong] = body.drops;
    readBody(arrives('word') + 500, body);
    const [far, weak] = body.drops;
    expect(near).toBeLessThan(far);
    expect(strong).toBeGreaterThan(weak);
    expect(weak).toBeGreaterThan(0);
    readBody(arrives('word') + 3000, body);
    expect(body.drops[1]).toBe(0);
  });

  it('shows the two newest drops when words come quickly', () => {
    for (const at of [0, 150, 300]) sendImpulse('word', at);
    readBody(300 + arrives('word') + 50, body);
    const [newest, , before] = body.drops;
    expect(newest).toBeLessThan(before);
    expect(body.drops[3]).toBeGreaterThan(0);
  });

  it('brings a phrase down the spine before it enters the nerve', () => {
    sendImpulse('voice', SPINE_MS);
    readBody(SPINE_MS * 0.25, body);
    const high = body.voiceAt;
    readBody(SPINE_MS * 0.75, body);
    expect(high).toBeGreaterThan(body.voiceAt);
    expect(body.voiceAt).toBeGreaterThan(0);
    readBody(SPINE_MS + 40, body);
    expect(body.voiceAt).toBe(-1);
    readBody(SPINE_MS * 0.5, body);
    expect(running(SPINE_MS * 0.5)).toEqual([]);
  });

  it('knows that you write as long as your last word is fresh, and only from words', () => {
    sendImpulse('send', 1000); sendImpulse('voice', 1000);
    expect(writesNow(1000)).toBe(false);
    sendImpulse('word', 1000);
    expect(writesNow(1000)).toBe(true);
    expect(writesNow(5900)).toBe(true);
    expect(writesNow(6100)).toBe(false);
    sendImpulse('word', 7000); clearImpulses();
    expect(writesNow(7000)).toBe(false);
  });

  it('says nothing about a phrase as a drop: it leaves the root, it does not fall in', () => {
    sendImpulse('voice', 0);
    readBody(arrives('voice') + 50, body);
    expect(body.drops[1]).toBe(0);
  });
});
