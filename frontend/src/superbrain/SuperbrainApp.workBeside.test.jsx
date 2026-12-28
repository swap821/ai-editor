import { act, cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import SuperbrainApp from './SuperbrainApp';
import { BEING_REST_QUERY } from '../livingMirror/beingRest';
import { BESIDE_QUERY } from '../livingMirror/besideWork';
import { __resetTabStoreForTests, closeWorkspace, focusWorkspace, openWorkspacePanel, showContentSurface } from './lib/tabStore';

// Until 28 December 2026 open work took the conversation's place on every screen.
vi.mock('../workbench/GagosChrome', () => ({ default: () => <input aria-label="Talk to GAGOS" /> }));
vi.mock('../livingMirror/experienceMode', () => ({ readExperienceMode: () => 'expert', writeExperienceMode: () => {} }));
vi.mock('./lib/aiosMirror', () => ({ startMirrorClient: () => {}, stopMirrorClient: () => {} }));
vi.mock('../workbench/OrganismScene', () => ({ default: () => null }));

function page(...queries) {
  vi.stubGlobal('matchMedia', (query) => ({ media: query, matches: queries.includes(query), addEventListener() {}, removeEventListener() {} }));
  const { container } = render(<SuperbrainApp />);
  const root = container.querySelector('.lm-app');
  return () => ({ working: root.dataset.working, work: root.dataset.work, room: root.dataset.room,
    menu: Boolean(container.querySelector('.lm-rest-menu')) });
}

afterEach(() => {
  cleanup();
  __resetTabStoreForTests();
  vi.unstubAllGlobals();
});

describe('open work', () => {
  it('stands beside the conversation on a wide window: the page stays as it is at rest', () => {
    const now = page(BEING_REST_QUERY, BESIDE_QUERY);
    const rest = { working: 'false', work: undefined, room: undefined, menu: true };
    expect(now()).toEqual(rest);
    act(() => openWorkspacePanel('missions', 'Tasks', 'missions'));
    expect(now()).toEqual({ working: 'false', work: 'beside', room: 'calm', menu: true });
    act(() => closeWorkspace('missions'));
    expect(now()).toEqual(rest);
  });

  it('takes the place of the conversation in a narrower window, as before', () => {
    const now = page(BEING_REST_QUERY);
    act(() => openWorkspacePanel('missions', 'Tasks', 'missions'));
    expect(now()).toEqual({ working: 'true', work: undefined, room: undefined, menu: false });
  });

  it('gets more room when it is read or written in long lines, a result of GAGOS too', () => {
    const now = page(BEING_REST_QUERY, BESIDE_QUERY);
    act(() => openWorkspacePanel('files', 'Project files', 'files'));
    expect(now().room).toBe('wide');
    act(() => openWorkspacePanel('profile', 'Human preferences', 'profile'));
    expect(now().room).toBe('calm');
    let result;
    act(() => { result = showContentSurface({ filepath: 'hello.py', language: 'python', code: 'print(1)' }, { seatIndex: 4 }); });
    act(() => focusWorkspace(result.id));
    expect(now()).toMatchObject({ work: 'beside', room: 'wide' });
  });
});
