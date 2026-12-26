import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

const { answerFactProposal, fetchOperatorModel, fetchPendingFacts } = vi.hoisted(() => ({
  answerFactProposal: vi.fn(),
  fetchOperatorModel: vi.fn(),
  fetchPendingFacts: vi.fn(),
}));

vi.mock('../superbrain/lib/aiosAdapter', async () => {
  const actual = await vi.importActual<typeof import('../superbrain/lib/aiosAdapter')>(
    '../superbrain/lib/aiosAdapter',
  );
  return {
    ...actual,
    answerFactProposal,
    fetchOperatorModel,
    fetchPendingFacts,
  };
});

import OperatorProfileCard from './OperatorProfileCard';

describe('OperatorProfileCard', () => {
  beforeEach(() => {
    fetchOperatorModel.mockReset();
    answerFactProposal.mockReset();
    fetchPendingFacts.mockReset().mockResolvedValue([]);
  });

  it('renders an empty state when the operator model is empty', async () => {
    fetchOperatorModel.mockResolvedValue({ preferences: [], attributes: {}, projectContext: [] });

    render(<OperatorProfileCard />);

    await waitFor(() => {
      expect(screen.getByText('No operator model yet')).toBeInTheDocument();
    });
  });

  it('renders preferences, attributes, and project context when present', async () => {
    fetchOperatorModel.mockResolvedValue({
      preferences: [{ predicate: 'prefers', object: 'dark mode' }],
      attributes: { role: 'engineer' },
      projectContext: [{ predicate: 'uses', object: 'FastAPI' }],
    });

    render(<OperatorProfileCard />);

    await waitFor(() => {
      expect(screen.getByText('Preferences')).toBeInTheDocument();
    });
    expect(screen.getByText('dark mode')).toBeInTheDocument();
    expect(screen.getByText('About You')).toBeInTheDocument();
    expect(screen.getByText('engineer')).toBeInTheDocument();
    expect(screen.getByText('Project')).toBeInTheDocument();
    expect(screen.getByText('FastAPI')).toBeInTheDocument();
    expect(screen.queryByText('No operator model yet')).not.toBeInTheDocument();
  });

  it('shows approved sentences whole and in their order, without the number that orders them', async () => {
    fetchOperatorModel.mockResolvedValue({
      preferences: [], projectContext: [],
      attributes: { '02-work': 'They build GAGOS alone.', '01-language': 'They want plain English.' },
    });
    render(<OperatorProfileCard />);
    await screen.findByText('They want plain English.');
    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'They want plain English.', 'They build GAGOS alone.',
    ]);
  });

  it('keeps an unavailable operator model distinct from a confirmed empty model', async () => {
    fetchOperatorModel.mockRejectedValue(new Error('Local operator records are unavailable.'));

    render(<OperatorProfileCard />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Local operator records are unavailable.');
    });
    expect(screen.queryByText('No operator model yet')).not.toBeInTheDocument();
  });

  const SENTENCE = { id: 3, subject: 'operator', predicate: 'memory_core_1', object: 'My daily work is building GAGOS.', source: 'claude' };
  const NOTICED = { id: 4, subject: 'GAGOS', predicate: 'runs_on', object: 'one laptop', source: 'chat' };
  const list = () => within(screen.getByRole('region', { name: 'Sentences waiting for your yes' }));

  it('lists every sentence that waits, each with yes and no', async () => {
    fetchOperatorModel.mockResolvedValue({ preferences: [], attributes: {}, projectContext: [] });
    fetchPendingFacts.mockResolvedValue([NOTICED, SENTENCE]);
    render(<OperatorProfileCard />);

    expect(await screen.findByText('Waiting for your yes (2)')).toBeInTheDocument();
    expect(list().getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^My daily work is building GAGOS\./), expect.stringMatching(/^GAGOS runs on one laptop/),
    ]);
    expect(list().getByText('My daily work is building GAGOS.')).toBeInTheDocument();
    expect(list().getByText('GAGOS runs on one laptop')).toBeInTheDocument();
    expect(list().getAllByRole('button')).toHaveLength(4);
  });

  it.each([
    ['operator', 'May go along when you ask Claude or Codex.'],
    ['operator-private', 'Never leaves this laptop.'],
  ])('says before the yes who may ever read it (%s)', async (subject, said) => {
    fetchOperatorModel.mockResolvedValue({ preferences: [], attributes: {}, projectContext: [] });
    fetchPendingFacts.mockResolvedValue([{ ...SENTENCE, subject }]);
    render(<OperatorProfileCard />);
    expect(await screen.findByText(said)).toBeInTheDocument();
  });

  it.each([['Yes', 'approve'], ['No', 'reject']])('"%s" answers that one sentence and it leaves the list', async (button, answer) => {
    fetchOperatorModel.mockResolvedValue({ preferences: [], attributes: {}, projectContext: [] });
    fetchPendingFacts.mockResolvedValueOnce([SENTENCE, NOTICED]).mockResolvedValue([NOTICED]);
    answerFactProposal.mockResolvedValue({ status: 'accepted', message: '', data: {}, httpStatus: 200 });
    render(<OperatorProfileCard />);

    fireEvent.click(await screen.findByRole('button', { name: `${button}: My daily work is building GAGOS.` }));
    expect(await screen.findByText('Waiting for your yes (1)')).toBeInTheDocument();
    expect(answerFactProposal).toHaveBeenCalledExactlyOnceWith(3, answer);
    await waitFor(() => expect(fetchOperatorModel).toHaveBeenCalledTimes(2));
  });

  it.each([[403, /needs your key/], [409, /contradicts something/]])('says what an answer that did not count needs (%s)', async (httpStatus, said) => {
    fetchOperatorModel.mockResolvedValue({ preferences: [], attributes: {}, projectContext: [] });
    fetchPendingFacts.mockResolvedValue([SENTENCE]);
    answerFactProposal.mockResolvedValue({ status: 'rejected', message: 'Request rejected', data: null, httpStatus });
    render(<OperatorProfileCard />);

    fireEvent.click(await screen.findByRole('button', { name: /^Yes: / }));
    expect(await screen.findByRole('alert')).toHaveTextContent(said);
    expect(list().getByText('My daily work is building GAGOS.')).toBeInTheDocument();
  });
});
