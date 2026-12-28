import { readFileSync } from 'node:fs';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { NERVE_DOCK_MOVED } from '../livingMirror/being/workspaceConnection';
import JobsRoom from './JobsRoom';
import { answerGoal, fetchJobs, takeBack } from './jobs';
import { doorSays, lookAtJobs } from './jobsNow';

const QUESTION = { kind: 'goal', id: 'gt-q', text: 'May I work on proposing.py? Say it once.', detail: 'Say it once.\nThen test it.' };
const job = (station, more) => ({
  id: `gt-${station}`, job: 'Show five lines.', station, text: 'My council weighs it.', files: ['tools/health_watch.py'],
  asked: 'you', pr_url: null, over: ['ready', 'merged', 'failed', 'withdrawn'].includes(station), ...more,
});
const READY = job('ready', { job: 'Say why a job failed.', files: ['a/one.py', 'a/two.py', 'b/three.py'], pr_url: 'https://github.com/o/r/pull/991', text: 'Done: pull request #991.' });

const open = async (jobs = [], questions = []) => {
  fetchJobs.mockResolvedValue({ jobs, questions });
  const room = render(<JobsRoom />);
  await act(async () => {});
  return room;
};
const cards = () => screen.getAllByRole('listitem').filter((item) => item.classList.contains('job'));

beforeEach(() => {
  localStorage.clear();
  [fetchJobs, answerGoal, takeBack].forEach((mock) => mock.mockClear());
  answerGoal.mockResolvedValue({ said: 'You said yes. I begin on 8 January.' });
});
afterEach(cleanup);

it('begins with what waits for a word of the operator, then the job in work, then what is done', async () => {
  await open([READY, job('writer')], [QUESTION]);
  expect(screen.getAllByRole('status')[0]).toHaveTextContent("One question waits for you. One change waits for your merge. I'm working on one job.");
  const [question, working, ready] = cards();
  expect(question).toHaveTextContent('Waits for your yes');
  expect(within(question).getByRole('heading')).toHaveTextContent(QUESTION.text);
  expect(ready).toHaveTextContent('Done, waits for your merge');
  expect(ready).toHaveTextContent('In 3 files. It passed its tests and its review. Nothing in me changes before you merge it.');
  expect(within(ready).getByRole('link', { name: 'See the change: Say why a job failed.' })).toHaveAttribute('href', READY.pr_url);
  expect(working).toHaveTextContent("I'm working on it");
  expect(working).toHaveTextContent('In health_watch.py. My council weighs it.');
});

it('says the same words again to the same answer, and the keyboard goes on there again', async () => {
  answerGoal.mockResolvedValue({ said: 'I leave it.' });
  await open([], [QUESTION, { ...QUESTION, id: 'gt-r', text: 'May I work on brief.py?' }]);
  for (const button of screen.getAllByRole('button', { name: /^No, leave it/ })) {
    button.focus();
    await act(async () => fireEvent.click(button));
    expect(screen.getByText('I leave it.')).toHaveFocus();
  }
});

it('has plain words for a station it does not know', async () => {
  await open([job('somewhere_new')]);
  expect(cards()[0]).toHaveTextContent('On its way');
  expect(document.body).not.toHaveTextContent('somewhere_new');
});

it.each([
  ['council', 'Asked Weighing Write Test Review Deliver', 'Weighing'],
  ['tests', 'Asked Weighed Written Testing Review Deliver', 'Testing'],
  ['delivery', 'Asked Weighed Written Tested Reviewed Delivering', 'Delivering'],
])('says in words how far a job is (%s)', async (station, words, step) => {
  await open([job(station)]);
  const steps = within(screen.getByRole('list', { name: 'How far it is' })).getAllByRole('listitem');
  expect(steps.map((item) => item.textContent).join(' ')).toBe(words);
  expect(steps.filter((item) => item.getAttribute('aria-current') === 'step').map((item) => item.textContent)).toEqual([step]);
});

it.each([['Yes, do it', 'let'], ['No, leave it', 'cancel']])('takes "%s" and says what follows, where the keyboard goes on', async (button, choice) => {
  await open([], [QUESTION]);
  fetchJobs.mockResolvedValue({ jobs: [job('waiting', { id: 'gt-q', asked: 'me', text: 'I begin on 8 January.' })], questions: [] });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: `${button}: ${QUESTION.text}` })); });
  expect(answerGoal).toHaveBeenCalledExactlyOnceWith('gt-q', choice);
  expect(screen.getByText('You said yes. I begin on 8 January.')).toHaveFocus();
  expect(screen.queryByRole('button', { name: /^Yes, do it/ })).toBeNull();
  expect(cards()).toHaveLength(1);
  expect(cards()[0]).toHaveTextContent('You said yesShow five lines.In health_watch.py. I begin on 8 January.');
});

it('keeps the question when the answer did not count, and says why', async () => {
  answerGoal.mockResolvedValue({ refused: 'You are signed out. Sign in, then answer again.' });
  await open([], [QUESTION]);
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Yes, do it/ })); });
  expect(screen.getByRole('alert')).toHaveTextContent('Sign in, then answer again.');
  expect(screen.getByRole('button', { name: /^Yes, do it/ })).toBeEnabled();
});

it('takes one answer: until the question is gone, a second press says nothing', async () => {
  await open([job('council')], [QUESTION]);
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Yes, do it/ })); });
  // The page still shows the question: its next look has not come back without it yet.
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^No, leave it/ })); });
  expect(answerGoal).toHaveBeenCalledExactlyOnceWith('gt-q', 'let');
  const back = screen.getByRole('button', { name: /^Take it back/ });
  let done;
  takeBack.mockReturnValueOnce(new Promise((resolve) => { done = resolve; }));
  fireEvent.click(back);
  fireEvent.click(back); // a double click
  await act(async () => done(true));
  fireEvent.click(back);
  expect(takeBack).toHaveBeenCalledTimes(1);
  expect(screen.getByText('I leave it.')).toHaveFocus();
});

it('lets a job be taken back again when it did not work', async () => {
  takeBack.mockResolvedValueOnce(false);
  await open([job('council')]);
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Take it back/ })); });
  expect(screen.getByText(/^I have begun on it already, or I could not be reached\./)).toHaveFocus();
  expect(screen.getByRole('button', { name: /^Take it back/ })).toBeEnabled();
});

it('takes a job back that no writer has yet, and no other', async () => {
  await open([job('writer'), job('council', { job: 'Ring once.' })]);
  expect(screen.getAllByRole('button', { name: /^Take it back/ })).toHaveLength(1);
  fetchJobs.mockResolvedValue({ jobs: [job('withdrawn', { id: 'gt-council', job: 'Ring once.' })], questions: [] });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Take it back: Ring once.' })); });
  expect(takeBack).toHaveBeenCalledExactlyOnceWith('gt-council');
  expect(screen.getByText('I leave it.')).toHaveFocus();
  expect(cards()[0]).toHaveTextContent('You took it back');
});

it('shows a whole goal only when there is more of it than its first sentence', async () => {
  await open([job('waiting', { job: 'Read long files. Then say how long health_watch.py is.' })], [{ ...QUESTION, detail: 'Say it once.' }]);
  const [question, waiting] = cards();
  expect(within(question).queryByText('All of it')).toBeNull();
  expect(within(waiting).getByRole('heading')).toHaveTextContent(/^Read long files\.$/);
  const all = within(waiting).getByRole('button', { name: 'All of it: Read long files.' });
  // It stands beside what can be done, and stays under the hand that pressed it.
  expect(all.parentElement).toBe(within(waiting).getByRole('button', { name: /^Take it back/ }).parentElement);
  expect(all).toHaveAttribute('aria-expanded', 'false');
  expect(waiting).not.toHaveTextContent('Then say how long');
  fireEvent.click(all);
  expect(all).toHaveAttribute('aria-expanded', 'true');
  expect(waiting).toHaveTextContent('Then say how long health_watch.py is.tools/health_watch.py');
  fireEvent.click(all);
  expect(waiting).not.toHaveTextContent('Then say how long');
});

it('shows a point on the nerve for each job: the scrolling frame begins left of it', () => {
  const sheet = readFileSync('src/workbench/JobsRoom.css', 'utf8');
  const of = (selector) => sheet.slice(sheet.indexOf(selector), sheet.indexOf('}', sheet.indexOf(selector)));
  const frame = /margin-left: -(\d+)px;\s*padding-left: (\d+)px/.exec(of('.lm-app[data-work="beside"] .lm-surface__body:has(.jobs-room)'));
  const nerve = Number(/--in: (\d+)px/.exec(of('.lm-app[data-work="beside"] .jobs-room {'))[1]);
  expect(frame[1]).toBe(frame[2]); // the words do not move
  expect(Number(frame[1])).toBeGreaterThan(nerve + 3.75 + 5); // the point and its dark ring
});

it('cuts a very long first sentence, and has all of it behind the button', async () => {
  const long = `Change ${'every one of them '.repeat(12)}at last.`;
  await open([job('writer', { job: long })]);
  const [card] = cards();
  const title = within(card).getByRole('heading').textContent;
  expect(title.length).toBeLessThanOrEqual(180);
  expect(title.endsWith('\u2026')).toBe(true);
  fireEvent.click(within(card).getByRole('button', { name: /^All of it/ }));
  expect(card).toHaveTextContent(long);
});

it('keeps its own distances where the shell gives every list item 20 pixels more', () => {
  expect(readFileSync('src/livingMirror/livingMirror.css', 'utf8')).toContain('.lm-surface__body li { margin-bottom: 20px; }');
  const sheet = readFileSync('src/workbench/JobsRoom.css', 'utf8');
  // Two classes, so that it does not matter which sheet the page loads first.
  expect(sheet).toMatch(/\.jobs-room \.job,\s*\.jobs-room \.job__way li \{ margin: 0; \}/);
});

it("lets the being's nerve end in the job it works on, or else in the question", async () => {
  const docks = (room) => [...room.container.querySelectorAll('[data-nerve-dock]')].map((dock) => dock.closest('.job').dataset.tone);
  expect(docks(await open([READY, job('writer'), job('council')], [QUESTION]))).toEqual(['works']);
  cleanup();
  expect(docks(await open([READY], [QUESTION, { ...QUESTION, id: 'gt-r' }]))).toEqual(['yours']);
  cleanup();
  expect(docks(await open([READY]))).toEqual([]);
});

it('tells the nerve when what it leads to may have moved', async () => {
  const moved = vi.fn();
  window.addEventListener(NERVE_DOCK_MOVED, moved);
  await open([job('council')]);
  const before = moved.mock.calls.length;
  fetchJobs.mockResolvedValue({ jobs: [READY, job('writer', { id: 'gt-council' })], questions: [QUESTION] });
  await act(async () => { await lookAtJobs(); });
  window.removeEventListener(NERVE_DOCK_MOVED, moved);
  expect(moved.mock.calls.length).toBeGreaterThan(before);
});

it('says how to give a job when there is none, and puts the keyboard into the writing line', async () => {
  render(<input aria-label="Talk to GAGOS" />);
  await open();
  expect(screen.getAllByRole('status')[0]).toHaveTextContent('No open jobs.');
  expect(screen.getByText(/in your own words/)).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Give me a job' }));
  expect(screen.getByLabelText('Talk to GAGOS')).toHaveFocus();
});

it('says so while it does not know, and shows nothing of the jobs to nobody', async () => {
  fetchJobs.mockResolvedValue(null);
  render(<JobsRoom />);
  await act(async () => {});
  expect(screen.getAllByRole('status')[0]).toHaveTextContent("I'm looking at my jobs.");
  expect(screen.queryByRole('button')).toBeNull();
  cleanup();
  fetchJobs.mockResolvedValue('signed out');
  render(<JobsRoom />);
  await act(async () => {});
  expect(screen.getAllByRole('status')[0]).toHaveTextContent('Sign in, and I show you your jobs.');
  expect(screen.queryByRole('list')).toBeNull();
});

it('knows afterwards what the operator has seen here', async () => {
  const failed = [job('failed', { text: 'The tests did not hold.' })];
  expect(doorSays({ jobs: failed, questions: [] })).toMatchObject({ text: "1 didn't work" });
  await open(failed);
  expect(doorSays({ jobs: failed, questions: [] })).toBeNull();
});
