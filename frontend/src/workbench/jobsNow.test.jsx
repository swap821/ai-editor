import { act, cleanup, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchJobs } from './jobs';
import { doorSays, inOrder, lookAtJobs, rememberJobs, roomSays, useJobs } from './jobsNow';
import { __resetSovereignIdentityForTests, refreshSovereignStatus } from '../superbrain/lib/sovereignIdentity';

const job = (station, more) => ({ id: `gt-${station}`, station, asked: 'you', over: ['ready', 'merged', 'failed', 'withdrawn'].includes(station), ...more });
const QUESTION = { kind: 'goal', id: 'gt-q', text: 'May I?' };
const at = (jobs = [], questions = []) => ({ jobs, questions });
const later = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); fetchJobs.mockReset().mockResolvedValue(at()); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); __resetSovereignIdentityForTests(); });

describe('one look for the whole page', () => {
  it('asks once, however many tell of the jobs, and stops with the last of them', async () => {
    fetchJobs.mockResolvedValue(at([job('council')]));
    const Tells = () => <p>{useJobs().jobs.length}</p>;
    const page = render(<><Tells /><Tells /></>);
    await later(0);
    expect(screen.getAllByText('1')).toHaveLength(2);
    expect(fetchJobs).toHaveBeenCalledTimes(1);
    page.unmount();
    await later(120_000);
    expect(fetchJobs).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['a job is on its way', at([job('council')]), 5_000],
    ['a job of theirs waits for its turn', at([job('waiting')]), 5_000],
    ['GAGOS could not be asked', null, 5_000],
    ['a goal waits for January', at([job('waiting', { asked: 'me' })]), 60_000],
    ['all is over', at([job('ready')]), 60_000],
    ['nobody is signed in', 'signed out', 60_000],
  ])('looks again in time when %s', async (_, told, wait) => {
    fetchJobs.mockResolvedValue(told);
    renderHook(useJobs);
    await later(wait - 1);
    expect(fetchJobs).toHaveBeenCalledTimes(1);
    await later(1);
    expect(fetchJobs).toHaveBeenCalledTimes(2);
  });

  it('keeps what it knows while GAGOS starts anew', async () => {
    fetchJobs.mockResolvedValue(at([job('writer')]));
    const { result } = renderHook(useJobs);
    await later(0);
    fetchJobs.mockResolvedValue(null);
    await later(5_000);
    expect(result.current.jobs).toHaveLength(1);
  });

  it('looks at once when somebody signs in', async () => {
    fetchJobs.mockResolvedValue('signed out');
    const { result } = renderHook(useJobs);
    await later(0);
    expect(result.current.signedOut).toBe(true);
    fetchJobs.mockResolvedValue(at([], [QUESTION]));
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ authenticated: true, operatorId: 'operator:x' }) })));
    await act(async () => { await refreshSovereignStatus(); });
    await later(0);
    expect(result.current).toEqual({ known: true, signedOut: false, jobs: [], questions: [QUESTION] });
  });

  it('lets only the newest answer count', async () => {
    const answers = [];
    fetchJobs.mockImplementation(() => new Promise((resolve) => { answers.push(resolve); }));
    const { result } = renderHook(useJobs);
    act(() => { void lookAtJobs(); });
    await act(async () => { answers[1](at([job('ready')])); });
    await act(async () => { answers[0](at([job('council')])); });
    expect(result.current.jobs[0].station).toBe('ready');
  });
});

describe('the one thing that matters now', () => {
  it.each([
    [at([job('council'), job('ready')], [QUESTION]), 'yours', '2 wait for you'],
    [at([], [QUESTION]), 'yours', '1 waits for you'],
    [at([job('council'), job('ready')]), 'done', '1 waits for your merge'],
    [at([job('council'), job('failed')]), 'yours', "1 didn't work"],
    [at([job('council'), job('writer', { id: 'b' }), job('waiting')]), 'works', "I'm working on 2"],
    [at([job('merged'), job('waiting')]), 'done', '1 is part of me now'],
    [at([job('waiting', { id: 'a' }), job('waiting', { id: 'b' })]), 'later', '2 begin later'],
  ])('is told at the door (%#)', (now, tone, text) => {
    expect(doorSays(now)).toEqual({ tone, text });
  });

  it('is nothing when there is nothing, and what they have seen is no news', () => {
    expect(doorSays(at())).toBeNull();
    expect(doorSays(at([job('withdrawn')]))).toBeNull();
    const over = [job('failed'), job('merged')];
    expect(doorSays(at(over))).toMatchObject({ text: "1 didn't work" });
    rememberJobs(over);
    expect(doorSays(at(over))).toBeNull();
    expect(doorSays(at([job('failed', { id: 'another' }), ...over]))).toMatchObject({ text: "1 didn't work" });
    // What waits for them is said until they have done it.
    rememberJobs([job('ready')]);
    expect(doorSays(at([job('ready')]))).toMatchObject({ text: '1 waits for your merge' });
  });

  it.each([
    [at([job('writer'), job('ready')], [QUESTION]), "One question waits for you. One change waits for your merge. I'm working on one job."],
    [at([job('writer'), job('council')]), "Nothing waits for you. I'm working on 2 jobs."],
    [at([job('waiting')]), 'Nothing waits for you.'],
    [at(), 'No open jobs.'],
  ])('is the first sentence of the room (%#)', (now, says) => {
    expect(roomSays(now)).toBe(says);
  });

  it('comes first in the list, and what is over comes last', () => {
    const jobs = ['merged', 'waiting', 'council', 'failed', 'ready', 'tests'].map((station) => job(station));
    expect(inOrder(jobs).map(({ station }) => station)).toEqual(['tests', 'council', 'ready', 'waiting', 'failed', 'merged']);
    expect(jobs[0].station).toBe('merged');
  });
});
