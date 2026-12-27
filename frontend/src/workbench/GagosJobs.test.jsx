import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { GagosJobs } from './GagosJobs';
import { useWorkMaterialization } from './hooks/useWorkMaterialization';

const { sendGuardedCommand, sendDirective, sendVoiceTurn } = vi.hoisted(() => ({
  sendGuardedCommand: vi.fn(),
  sendDirective: vi.fn(),
  sendVoiceTurn: vi.fn(),
}));

vi.unmock('./jobs');
vi.mock('../livingMirror/commands', () => ({ sendGuardedCommand }));
vi.mock('../superbrain/lib/aiosAdapter', async (original) => ({
  ...(await original()),
  sendDirective,
  sendVoiceTurn,
  fetchOnboardingState: vi.fn(async () => ({})),
}));

const accepted = (data) => ({ status: 'accepted', message: '', data, httpStatus: 200 });
const JOB = {
  id: 'gt-1', job: 'Show five lines.', station: 'council', text: 'My council weighs it.', pr_url: null, over: false,
};

let told;
beforeEach(() => {
  vi.useFakeTimers();
  told = [];
  vi.stubGlobal('fetch', vi.fn(async () => (told
    ? { ok: true, json: async () => ({ jobs: told }) }
    : { ok: false, json: async () => ({}) })));
  sendGuardedCommand.mockReset();
  sendDirective.mockReset();
  sendVoiceTurn.mockReset();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const later = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it('shows how far each job is, and looks often only while one runs', async () => {
  told = [JOB];
  render(<GagosJobs asked={0} />);
  await later(0);
  expect(screen.getByRole('list', { name: 'Your jobs' })).toHaveTextContent('Show five lines.My council weighs it.');

  told = null; // the backend starts anew: what is known stays, and the next look comes soon
  await later(5_000);
  expect(screen.getByText('My council weighs it.')).toBeInTheDocument();

  told = [{ ...JOB, station: 'ready', over: true, text: 'Done: pull request #991.', pr_url: 'https://github.com/o/r/pull/991' }];
  await later(5_000);
  expect(screen.getByRole('link', { name: 'See the change' })).toHaveAttribute('href', 'https://github.com/o/r/pull/991');
  expect(screen.queryByRole('button', { name: /Take it back/ })).toBeNull();

  const looked = fetch.mock.calls.length;
  await later(55_000);
  expect(fetch.mock.calls.length).toBe(looked);
  await later(5_000);
  expect(fetch.mock.calls.length).toBe(looked + 1);
});

it('takes a job back that no writer has yet', async () => {
  told = [JOB];
  sendGuardedCommand.mockResolvedValue(accepted({}));
  render(<GagosJobs asked={0} />);
  await later(0);
  told = [{ ...JOB, station: 'withdrawn', over: true, text: 'You withdrew it.' }];
  fireEvent.click(screen.getByRole('button', { name: 'Take it back: Show five lines.' }));
  await later(0);
  expect(sendGuardedCommand).toHaveBeenCalledWith('/api/gagos/tasks/gt-1/cancel', {});
  expect(screen.getByText('You withdrew it.')).toBeInTheDocument();
});

it('says that it cannot tell while nobody is signed in, and nothing without a job', async () => {
  told = [JOB];
  render(<GagosJobs asked={0} />);
  await later(0);
  fetch.mockResolvedValue({ ok: false, status: 401, json: async () => ({}) });
  await later(5_000);
  expect(screen.getByRole('list')).toHaveTextContent(/^Sign in to see how far your jobs are\.$/);
  cleanup();
  const { container } = render(<GagosJobs asked={0} />);
  await later(0);
  expect(container).toBeEmptyDOMElement();
});

it('is not there while there is no job', async () => {
  const { container } = render(<GagosJobs asked={0} />);
  await later(0);
  expect(container).toBeEmptyDOMElement();
});

// ------------------------------------------------------------ what becomes of the words

const face = () => renderHook(() => useWorkMaterialization({
  setOnline: () => {}, setMilestones: () => {}, chatModelId: undefined,
})).result;
const press = (turn, words, retry = { work: true }) => act(async () => { await turn.current.submit(words, retry); });
/** Written and sent with Enter, no button. */
const enter = (turn, words) => act(async () => { await turn.current.submit(words); });
const said = (turn) => turn.current.messages.map(({ role, text }) => `${role}: ${text}`);

it('begins a job and says how it understood the words', async () => {
  sendGuardedCommand.mockResolvedValue(accepted({ kind: 'job', text: 'Show five lines.', id: 'gt-1' }));
  const turn = face();
  await press(turn, 'doorbell 5 lines not 3');
  expect(sendGuardedCommand).toHaveBeenCalledWith('/api/gagos/jobs', { words: 'doorbell 5 lines not 3' }, expect.any(Number));
  expect(said(turn)).toEqual(['user: doorbell 5 lines not 3', 'gagos: I do it: Show five lines.']);
  expect(sendDirective).not.toHaveBeenCalled();
  expect(turn.current.busy).toBe(false);
});

it('asks back, and the next words answer without a button', async () => {
  sendGuardedCommand
    .mockResolvedValueOnce(accepted({ kind: 'question', text: 'The bell or the list?' }))
    .mockResolvedValue(accepted({ kind: 'job', text: 'Show five lines.', id: 'gt-1' }));
  const turn = face();
  await press(turn, '5 lines');
  await enter(turn, 'the bell');
  expect(sendGuardedCommand).toHaveBeenLastCalledWith('/api/gagos/jobs', {
    words: '5 lines\n(You asked: The bell or the list?\nMy answer: the bell)',
  }, expect.any(Number));
  expect(said(turn).slice(1)).toEqual(['gagos: The bell or the list?', 'user: the bell', 'gagos: I do it: Show five lines.']);
});

it('takes the next words for an answer only while its question says so', async () => {
  sendGuardedCommand.mockResolvedValue(accepted({ kind: 'question', text: 'The bell or the list?' }));
  sendVoiceTurn.mockResolvedValue('Half full.');
  const turn = face();
  await press(turn, '5 lines');
  expect(turn.current.messages.at(-1).asksAboutJob).toBe(true);
  act(() => turn.current.dropJobQuestion());
  expect(turn.current.messages.at(-1).asksAboutJob).toBe(false);
  await enter(turn, 'how full is my disk');
  expect(sendGuardedCommand).toHaveBeenCalledTimes(1);
  expect(turn.current.messages.at(-1).text).toBe('Half full.');
});

it('gives a message that was no answer to the chat, never to the work', async () => {
  sendGuardedCommand
    .mockResolvedValueOnce(accepted({ kind: 'question', text: 'The bell or the list?' }))
    .mockResolvedValue(accepted({ kind: 'outside', text: '' }));
  sendVoiceTurn.mockResolvedValue('Half full.');
  const turn = face();
  await press(turn, '5 lines');
  await enter(turn, 'how full is my disk');
  expect(sendDirective).not.toHaveBeenCalled();
  expect(sendVoiceTurn).toHaveBeenCalledWith('how full is my disk', expect.anything());
  expect(turn.current.messages.at(-1).text).toBe('Half full.');
});

it('repeats an answer that got lost with the question it answers, in their own words', async () => {
  sendGuardedCommand
    .mockResolvedValueOnce(accepted({ kind: 'question', text: 'The bell or the list?' }))
    .mockResolvedValueOnce({ status: 'rejected', httpStatus: 401, data: null })
    .mockResolvedValue(accepted({ kind: 'job', text: 'Show five lines.', id: 'gt-1' }));
  const turn = face();
  await press(turn, '5 lines');
  await enter(turn, 'the bell');
  const failed = turn.current.messages.at(-1);
  expect(failed).toMatchObject({ retry: 'the bell', operatorSessionRequired: true });
  await press(turn, failed.retry, { work: true, jobQuestion: failed.retryJobQuestion });
  expect(sendGuardedCommand.mock.calls[2]).toEqual(sendGuardedCommand.mock.calls[1]);
  expect(said(turn).at(-2)).toBe('user: the bell');
});

it('leaves what is not about GAGOS to the model that did it before', async () => {
  sendGuardedCommand.mockResolvedValue(accepted({ kind: 'outside', text: '' }));
  sendDirective.mockResolvedValue({ ok: true, paused: false, answer: 'Here it is.' });
  const turn = face();
  await press(turn, 'write a python script that renames my photos');
  expect(sendDirective).toHaveBeenCalledTimes(1);
  expect(said(turn)).toEqual(['user: write a python script that renames my photos', 'gagos: Here it is.']);
});

it.each([
  [{ status: 'accepted', httpStatus: 200, data: { kind: 'refused', text: 'I may not touch that myself.' } }, 'I may not touch that myself.', {}],
  [{ status: 'outcome_unknown', httpStatus: 503, data: { detail: 'Your Claude plan has reached its limit.' } }, 'Your Claude plan has reached its limit.', { retryWork: true }],
  [{ status: 'rejected', httpStatus: 401, data: null }, 'You are signed out, so I did not begin.', { retryWork: true, operatorSessionRequired: true }],
  [{ status: 'rejected', httpStatus: 403, data: null }, 'This needs your key first, so I did not begin.', { retryWork: true, reauthenticationRequired: true }],
  [{ status: 'outcome_unknown', httpStatus: null, data: null }, 'I could not find out whether your job began. If it did, it stands above the line you write in.', { retryWork: true }],
])('says plainly why nothing began', async (result, text, extra) => {
  sendGuardedCommand.mockResolvedValue({ message: 'Request rejected.', ...result });
  const turn = face();
  await press(turn, 'allow 60');
  expect(turn.current.messages.at(-1)).toMatchObject({ role: 'gagos', text, ...extra });
  expect(sendDirective).not.toHaveBeenCalled();
});

it('takes a job back that began while Stop was pressed', async () => {
  let answer;
  sendGuardedCommand.mockImplementation((path) => (path.endsWith('/cancel')
    ? Promise.resolve(accepted({}))
    : new Promise((resolve) => { answer = resolve; })));
  const turn = face();
  await act(async () => { void turn.current.submit('doorbell 5 lines', { work: true }); });
  expect(turn.current.lookingIntoItself).toBe(true);
  act(() => turn.current.stopTurn());
  expect(turn.current.busy).toBe(false);
  expect(turn.current.messages.at(-1).text).toBe('Stopped. Should your job begin all the same, I take it back.');
  await act(async () => { answer(accepted({ kind: 'job', text: 'Show five lines.', id: 'gt-1' })); });
  expect(sendGuardedCommand).toHaveBeenLastCalledWith('/api/gagos/tasks/gt-1/cancel', {});
  expect(turn.current.messages.at(-1).text).toBe('Your job had just begun. I took it back.');
});
