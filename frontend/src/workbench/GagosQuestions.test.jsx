// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GagosQuestions } from './GagosQuestions';
import { lookAtJobs } from './jobsNow';

vi.unmock('./jobs');

const mocks = vi.hoisted(() => ({ send: vi.fn() }));
vi.mock('../livingMirror/commands', () => ({ sendGuardedCommand: mocks.send }));
vi.mock('./WaitingSentences', () => ({ WaitingSentences: () => <p>the sentences</p> }));

const GOAL = {
  kind: 'goal', id: 'gt-04787f2b62', text: 'May I work on proposing.py? Say it once.',
  detail: 'Say it once.\nThen test it.',
};

/** What GAGOS answers when the page asks what waits. */
const waits = (...questions) => vi.stubGlobal('fetch', async () => ({ ok: true, status: 200, json: async () => ({ jobs: [], questions }) }));

beforeEach(() => {
  waits(GOAL);
  // GAGOS says when it begins. Until 28 December 2026 this page promised it by itself.
  const data = { says: 'I begin on 8 January: until then my own work rests.' };
  mocks.send.mockReset().mockResolvedValue({ status: 'accepted', message: '', data, httpStatus: 200 });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('GagosQuestions', () => {
  it.each([['Yes', 'let', 'You said yes. I begin on 8 January: until then my own work rests.'], ['No', 'cancel', 'You said no. I leave it.']])(
    '"%s" answers that goal and says what follows',
    async (button, route, said) => {
      render(<GagosQuestions questions={[GOAL]} />);
      fireEvent.click(screen.getByRole('button', { name: `${button}: ${GOAL.text}` }));
      expect(await screen.findByRole('status')).toHaveTextContent(said);
      expect(mocks.send).toHaveBeenCalledExactlyOnceWith(`/api/gagos/tasks/gt-04787f2b62/${route}`, {});
      expect(screen.queryByRole('button')).toBeNull();
    },
  );

  it.each([
    [409, /already answered/], [404, /already answered/], [401, /signed out/], [403, /needs your key/], [500, /Unknown/],
  ])('keeps the question when an answer did not count (%s)', async (httpStatus, said) => {
    mocks.send.mockResolvedValue({ status: 'rejected', message: 'Unknown', data: null, httpStatus });
    render(<GagosQuestions questions={[GOAL]} />);
    fireEvent.click(screen.getByRole('button', { name: /^Yes/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(said);
    expect(screen.getByRole('button', { name: /^Yes/ })).toBeEnabled();
  });

  it('asks no more once the question was answered in the room Jobs', async () => {
    render(<GagosQuestions questions={[GOAL]} />);
    await act(async () => {});
    expect(screen.getByRole('button', { name: /^Yes/ })).toBeEnabled();
    waits();
    await act(async () => { await lookAtJobs(); });
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByRole('listitem')).toHaveTextContent('You have answered this.');
  });

  it('goes on asking while the page has not heard of the question yet', async () => {
    waits();
    render(<GagosQuestions questions={[GOAL]} />);
    await act(async () => { await lookAtJobs(); });
    expect(screen.getByRole('button', { name: /^Yes/ })).toBeEnabled();
  });

  it.each([['Yes', true, 'Thank you.'], ['No', false, 'What was missing?']])(
    'whether a day was useful is answered with %s and counted',
    async (button, useful, said) => {
      const line = 'Day 2 of 30: I was useful to you on 1 so far.';
      mocks.send.mockResolvedValue({ status: 'accepted', message: '', data: { line }, httpStatus: 200 });
      render(<GagosQuestions questions={[{ kind: 'useful', id: '2027-01-08', text: 'Was I useful to you yesterday?' }]} />);
      fireEvent.click(screen.getByRole('button', { name: `${button}: Was I useful to you yesterday?` }));
      expect(await screen.findByRole('status')).toHaveTextContent(said);
      expect(screen.getByRole('status')).toHaveTextContent(line);
      expect(mocks.send).toHaveBeenCalledExactlyOnceWith('/api/gagos/useful-day', { day: '2027-01-08', useful });
      expect(screen.queryByRole('button')).toBeNull();
    },
  );

  it('shows the whole goal only when there is more than the question says', () => {
    const { rerender } = render(<GagosQuestions questions={[GOAL]} />);
    expect(screen.getByText('All of it')).toBeInTheDocument();
    rerender(<GagosQuestions questions={[{ ...GOAL, detail: 'Say it once.' }]} />);
    expect(screen.queryByText('All of it')).toBeNull();
  });

  it('shows the sentences about the operator in place, and only the text of a kind it does not know', () => {
    render(<GagosQuestions questions={[
      { kind: 'sentences', id: 'sentences', text: 'May I remember this about you?', detail: '' },
      { kind: 'later', id: 'x', text: 'Something new?', detail: '' },
    ]} />);
    expect(screen.getAllByRole('button')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Show them' }));
    expect(screen.getByText('the sentences')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByText('Something new?')).toBeInTheDocument();
  });
});
