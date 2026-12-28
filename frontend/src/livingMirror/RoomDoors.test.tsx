import { readFileSync } from 'node:fs';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { closeWorkspace } from '../superbrain/lib/tabStore';
import { fetchJobs } from '../workbench/jobs';
import { BESIDE_QUERY } from './besideWork';
import { LivingWorkspaceShell } from './LivingWorkspaceShell';
import { RoomDoors } from './RoomDoors';

const told = vi.mocked(fetchJobs) as unknown as { mockResolvedValue: (value: unknown) => void };
const QUESTION = { kind: 'goal', id: 'gt-q', text: 'May I?' };
const media = (wide: boolean) => vi.stubGlobal('matchMedia', (query: string) => ({
  matches: wide && query === BESIDE_QUERY, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
}));

beforeEach(() => { media(true); told.mockResolvedValue({ jobs: [], questions: [QUESTION] }); });
afterEach(() => { act(() => closeWorkspace('jobs')); cleanup(); vi.unstubAllGlobals(); });

it('names each room, and says under Jobs what waits', async () => {
  const onOpen = vi.fn();
  render(<RoomDoors onOpen={onOpen} />);
  await act(async () => {});
  expect(screen.getByRole('navigation', { name: 'Rooms' })).toHaveTextContent('Jobs1 waits for youFiles');
  const jobs = screen.getByRole('button', { name: /^Jobs/ });
  expect(jobs).toHaveAttribute('data-tone', 'yours');
  expect(screen.getByRole('button', { name: 'Files' })).not.toHaveAttribute('data-tone');
  fireEvent.click(jobs);
  expect(onOpen).toHaveBeenCalledExactlyOnceWith('jobs', 'Jobs', jobs);
});

it('is not there where work has no room beside the conversation', () => {
  media(false);
  render(<RoomDoors onOpen={() => {}} />);
  expect(screen.queryByRole('navigation')).toBeNull();
});

it.each(['beginner', 'expert'] as const)('opens the room Jobs, makes room for it and comes back (%s)', async (mode) => {
  render(<LivingWorkspaceShell experienceMode={mode} />);
  await act(async () => {});
  fireEvent.click(screen.getByRole('button', { name: /^Jobs1/ }));
  expect(screen.getByRole('heading', { name: 'Jobs', level: 2 })).toHaveFocus();
  expect(await screen.findByText('One question waits for you.')).toBeVisible();
  expect(screen.queryByRole('navigation', { name: 'Rooms' })).toBeNull();
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Close workspace' })); });
  expect(screen.getByRole('navigation', { name: 'Rooms' })).toBeInTheDocument();
});

it('and the card above the line never tell the same twice', () => {
  const css = readFileSync('src/livingMirror/RoomDoors.css', 'utf8');
  const hidden = /\n([^{}]*)\.gagos-jobs \{ display: none; \}/.exec(css)?.[1] ?? '';
  expect(hidden).toContain('.lm-app:not([data-being-focus="true"]):has(.lm-doors)');
  expect(hidden).toContain('.lm-app[data-work="beside"]:has(.lm-surface[data-workspace-id="jobs"])');
});

it('steps aside for what opens at the right, and stands below the list of open rooms', () => {
  const css = readFileSync('src/livingMirror/RoomDoors.css', 'utf8');
  const gone = /\n([^{}]*)\.lm-doors \{ display: none; \}/.exec(css)?.[1] ?? '';
  for (const taken of ['[data-being-focus="true"]', '.gagos-account-panel', '.bond-panel', '.lm-stop__detail', '.lm-workspace-list']) expect(gone).toContain(taken);
  // A question of GAGOS's stands at the left: you may look into a file before you answer.
  expect(gone).not.toContain('approval');
  expect(css).toMatch(/\.lm-shell\[data-experience-mode="expert"\]:has\(\.lm-workspace-rail > button\) \.lm-doors \{ top: auto; bottom: 104px; translate: none; \}/);
});
