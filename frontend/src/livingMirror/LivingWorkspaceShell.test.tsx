import { Suspense } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { __resetTabStoreForTests, getTabStoreSnapshot, openWorkspacePanel } from '../superbrain/lib/tabStore';
import { FileWorkspace, LivingWorkspaceShell } from './LivingWorkspaceShell';

vi.mock('../workbench/CodeEditor', () => ({
  default: ({ file }: { file: { path: string; content: string } }) => (
    <pre data-testid="editor">{`${file.path}|${file.content}`}</pre>
  ),
}));

vi.mock('../workbench/TerminalPanel', () => ({ default: () => <p>Terminal stand-in</p> }));

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  __resetTabStoreForTests();
  fetchMock.mockReset();
  // Requests stay pending unless a test answers them.
  fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  __resetTabStoreForTests();
  vi.unstubAllGlobals();
});

function openFilePanel() {
  openWorkspacePanel('file:src/a.ts', 'a.ts', 'file', { path: 'src/a.ts', name: 'a.ts', content: '' });
  const panel = getTabStoreSnapshot().panels?.find((candidate) => candidate.id === 'file:src/a.ts');
  if (!panel) throw new Error('The file panel was not opened.');
  return panel;
}

describe('LivingWorkspaceShell', () => {
  it('offers only the guided surfaces by default and opens, pins and closes one', () => {
    render(<LivingWorkspaceShell />);
    const navigation = screen.getByRole('navigation', { name: 'Workspaces' });

    expect(within(navigation).getByRole('button', { name: 'Tasks' })).toBeInTheDocument();
    expect(within(navigation).queryByRole('button', { name: 'Terminal' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Selected workspace' })).not.toBeInTheDocument();

    fireEvent.click(within(navigation).getByRole('button', { name: 'Recent activity' }));
    const workspace = screen.getByRole('region', { name: 'Selected workspace' });
    expect(within(workspace).getByText('No closed work in this session.')).toBeInTheDocument();
    expect(within(workspace).getByText('No events received in this session.')).toBeInTheDocument();

    fireEvent.click(within(workspace).getByRole('button', { name: 'Pin' }));
    expect(within(workspace).getByRole('button', { name: 'Unpin' })).toBeInTheDocument();

    fireEvent.click(within(workspace).getByRole('button', { name: 'Close workspace' }));
    expect(screen.queryByRole('region', { name: 'Selected workspace' })).not.toBeInTheDocument();
  });

  it('opens the terminal with Ctrl+backquote in expert mode only', async () => {
    const { rerender } = render(<LivingWorkspaceShell experienceMode="beginner" />);

    fireEvent.keyDown(window, { key: '`', ctrlKey: true });
    expect(getTabStoreSnapshot().focusId).not.toBe('terminal');

    rerender(<LivingWorkspaceShell experienceMode="expert" />);
    fireEvent.keyDown(window, { key: '`', ctrlKey: true });

    expect(getTabStoreSnapshot().focusId).toBe('terminal');
    expect(await screen.findByText('Terminal stand-in')).toBeInTheDocument();
  });
});

describe('FileWorkspace', () => {
  it('requests the panel path and hands the returned content to the editor', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ content: 'const a = 1;' })));

    render(<Suspense fallback={null}><FileWorkspace panel={openFilePanel()} /></Suspense>);

    expect(await screen.findByTestId('editor')).toHaveTextContent('src/a.ts|const a = 1;');
    const init = fetchMock.mock.calls[0][1];
    expect(init?.method).toBe('POST');
    expect(init?.body).toBe(JSON.stringify({ path: 'src/a.ts' }));
  });

  it('reports a response without text content and shows no editor', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ content: 42 })));

    render(<FileWorkspace panel={openFilePanel()} />);

    expect(await screen.findByText('File content unavailable.')).toBeInTheDocument();
    expect(screen.queryByTestId('editor')).not.toBeInTheDocument();
  });
});
