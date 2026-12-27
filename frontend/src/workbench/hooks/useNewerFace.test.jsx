import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useMirrorStore } from '../../superbrain/lib/mirrorStore';
import { __resetTabStoreForTests, openWorkspacePanel, showContentSurface, showReplySurface } from '../../superbrain/lib/tabStore';
import { useNewerFace } from './useNewerFace';

/** GAGOS updates itself after the operator's merge. Until 2026-12-27 pieces of the open page were
 *  exchanged while they looked at it; now the page finds the newer face by itself. */
const pageOf = (n) => `<script type="module" src="/assets/index-${n}.js"></script><link rel="stylesheet" href="/assets/index-${n}.css">`;
let served;
let reload;

beforeEach(() => {
  vi.useFakeTimers();
  sessionStorage.clear();
  document.head.innerHTML = pageOf(1);
  served = async () => new Response(`<!doctype html><html><head>${pageOf(2)}</head></html>`);
  vi.stubGlobal('fetch', vi.fn(() => served()));
  reload = vi.fn();
  useMirrorStore.getState().setConnection('connected');
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.head.innerHTML = '';
  document.body.innerHTML = '';
  __resetTabStoreForTests();
});

const opened = (busy = false) => renderHook((props) => useNewerFace(props.busy, reload), { initialProps: { busy } });
const theBackendComesBack = () => act(async () => {
  useMirrorStore.getState().setConnection('connecting');
  useMirrorStore.getState().setConnection('connected');
  await vi.advanceTimersByTimeAsync(0);
});
const later = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it('loads the page anew when the connection is back and the server has a newer face', async () => {
  opened();
  expect(reload).not.toHaveBeenCalled();
  await theBackendComesBack();
  expect(fetch).toHaveBeenCalledWith('/', expect.objectContaining({ cache: 'no-store' }));
  expect(reload).toHaveBeenCalledTimes(1);
});

it('stays as it is when the face is the same, whatever parts it loaded since', async () => {
  document.head.innerHTML = `${pageOf(2)}<link rel="stylesheet" href="/assets/editor-9.css">`;
  opened();
  await theBackendComesBack();
  await later(10 * 60_000);
  expect(reload).not.toHaveBeenCalled();
});

it('waits until nobody has touched the page for a minute', async () => {
  opened();
  act(() => { window.dispatchEvent(new Event('keydown')); });
  await theBackendComesBack();
  await later(50_000);
  expect(reload).not.toHaveBeenCalled();
  await later(30_000);
  expect(reload).toHaveBeenCalledTimes(1);
});

it('waits while GAGOS answers', async () => {
  const { rerender } = opened(true);
  await theBackendComesBack();
  await later(5 * 60_000);
  expect(reload).not.toHaveBeenCalled();
  rerender({ busy: false });
  await later(30_000);
  expect(reload).toHaveBeenCalledTimes(1);
});

it('waits while a window is open', async () => {
  document.body.innerHTML = '<div role="dialog"></div>';
  opened();
  await theBackendComesBack();
  await later(5 * 60_000);
  expect(reload).not.toHaveBeenCalled();
});

it.each([
  ['a result', () => { showContentSurface({ filepath: 'work/story.md', code: 'Once', language: 'markdown' }); }],
  ['a workspace', () => { openWorkspacePanel('history', 'Recent activity', 'history'); }],
])('waits while %s is open: it lives in this page only', async (_, open) => {
  open();
  opened();
  await theBackendComesBack();
  await later(5 * 60_000);
  expect(reload).not.toHaveBeenCalled();
});

it('the last words of GAGOS at the being are no reason to wait: the conversation has them', async () => {
  showReplySurface('Well. And you?');
  opened();
  await theBackendComesBack();
  expect(reload).toHaveBeenCalledTimes(1);
});

it.each([
  ['does not answer', async () => { throw new TypeError('Failed to fetch'); }],
  ['answers with an error', async () => new Response('Bad gateway', { status: 502 })],
])('a server that %s is no news', async (_, answer) => {
  served = answer;
  opened();
  await theBackendComesBack();
  await later(5 * 60_000);
  expect(reload).not.toHaveBeenCalled();
});

it('loads itself once for the same newer face, not again and again', async () => {
  opened().unmount();
  opened();
  await theBackendComesBack();
  expect(reload).toHaveBeenCalledTimes(1);
  // Loaded anew, and for some reason still the old face.
  opened();
  await theBackendComesBack();
  await later(5 * 60_000);
  expect(reload).toHaveBeenCalledTimes(1);
});
