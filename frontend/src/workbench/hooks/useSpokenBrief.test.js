import { act, cleanup, fireEvent, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchGagosBrief } from '../../superbrain/lib/aiosAdapter';
import { speakAsGagos } from '../voiceSpeak';
import { useSpokenBrief } from './useSpokenBrief';

vi.mock('../../superbrain/lib/aiosAdapter', () => ({
  fetchGagosBrief: vi.fn(),
}));

vi.mock('../voiceSpeak', () => ({
  speakAsGagos: vi.fn(),
}));

// The operator's sign-in, as the face measures it.
const sign = vi.hoisted(() => ({ status: null, listeners: new Set() }));
const signedIn = { measured: 'measured', sessionActive: true, operatorId: 'operator:1' };
const signedOut = { measured: 'measured', sessionActive: false, operatorId: null };
vi.mock('../../superbrain/lib/sovereignIdentity', () => ({
  subscribeSovereignStatus: (listener) => {
    sign.listeners.add(listener);
    listener(sign.status);
    return () => sign.listeners.delete(listener);
  },
}));
const measure = (status) => {
  sign.status = status;
  for (const listener of sign.listeners) listener(status);
};
beforeEach(() => { sign.status = signedIn; });

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

const QUESTION = { kind: 'goal', id: 'gt-1', text: 'May I work on day.py?', detail: '' };

describe('useSpokenBrief', () => {
  it('does not tell again what still stands on the page, and tells what is new', async () => {
    const brief = { did: [], waiting: ['Review it'], broke: [], questions: [QUESTION], now: 'current' };
    fetchGagosBrief.mockResolvedValue(brief);
    const before = { text: 'Yesterday:\n- Nothing broke that I know of.\nWaiting on you:\n- Review it\nI have a question for you:' };
    const pushMessage = vi.fn();
    await act(async () => { renderHook(() => useSpokenBrief(pushMessage, [before])); });
    fireEvent.keyDown(window, { key: 'Enter' });
    expect(pushMessage).not.toHaveBeenCalled();
    expect(speakAsGagos).not.toHaveBeenCalled();
    cleanup();

    fetchGagosBrief.mockResolvedValue({ ...brief, broke: ['The backup'] });
    await act(async () => { renderHook(() => useSpokenBrief(pushMessage, [before])); });
    expect(pushMessage).toHaveBeenCalledTimes(1);
  });

  it('posts the brief, records it, and speaks once on the first interaction', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue('previous');
    const store = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {});
    fetchGagosBrief.mockResolvedValue({
      did: ['Built the page'],
      waiting: ['Review it'],
      broke: ['A check'],
      questions: [QUESTION],
      now: 'current',
    });
    const pushMessage = vi.fn();

    await act(async () => {
      renderHook(() => useSpokenBrief(pushMessage));
    });

    expect(fetchGagosBrief).toHaveBeenCalledWith('previous');
    expect(pushMessage).toHaveBeenCalledWith(
      'gagos',
      'Since you last looked:\n- Built the page\nWaiting on you:\n- Review it\nBroken:\n- A check\nI have a question for you:',
      { questions: [QUESTION], proofs: [], fromRecords: true },
    );
    expect(store).toHaveBeenCalledWith('gagos-brief-seen', 'current');
    expect(speakAsGagos).not.toHaveBeenCalled();

    fireEvent.keyDown(window, { key: 'Enter' });
    fireEvent.pointerDown(window);

    expect(speakAsGagos).toHaveBeenCalledTimes(1);
    expect(speakAsGagos).toHaveBeenCalledWith(
      'Since you last looked: Built the page Waiting on you: Review it Broken: A check I have a question for you: May I work on day.py?',
    );
  });

  it('uses the latest message callback when the brief arrives', async () => {
    let resolveBrief;
    fetchGagosBrief.mockReturnValue(new Promise((resolve) => {
      resolveBrief = resolve;
    }));
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue(null);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {});
    const first = vi.fn();
    const latest = vi.fn();
    const { rerender } = renderHook(({ push }) => useSpokenBrief(push), {
      initialProps: { push: first },
    });

    rerender({ push: latest });
    await act(async () => {
      resolveBrief({ did: [], waiting: ['Decide'], broke: [], now: 'current' });
    });

    expect(first).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledWith('gagos', 'Waiting on you:\n- Decide', { questions: [], proofs: [], fromRecords: true });
    expect(fetchGagosBrief).toHaveBeenCalledTimes(1);
  });

  it('ignores a brief that arrives after unmount', async () => {
    let resolveBrief;
    fetchGagosBrief.mockReturnValue(new Promise((resolve) => {
      resolveBrief = resolve;
    }));
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue(null);
    const store = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {});
    const pushMessage = vi.fn();
    const { unmount } = renderHook(() => useSpokenBrief(pushMessage));

    unmount();
    await act(async () => {
      resolveBrief({ did: ['Finished'], waiting: [], broke: [], now: 'current' });
    });
    fireEvent.pointerDown(window);

    expect(pushMessage).not.toHaveBeenCalled();
    expect(store).not.toHaveBeenCalled();
    expect(speakAsGagos).not.toHaveBeenCalled();
  });

  it('does nothing when the brief is quiet', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue(null);
    const store = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {});
    fetchGagosBrief.mockResolvedValue({ quiet: true });
    const pushMessage = vi.fn();

    await act(async () => {
      renderHook(() => useSpokenBrief(pushMessage));
    });
    fireEvent.keyDown(window, { key: 'Enter' });

    expect(pushMessage).not.toHaveBeenCalled();
    expect(store).not.toHaveBeenCalled();
    expect(speakAsGagos).not.toHaveBeenCalled();
  });

  it('tells the operator who signs in after opening the face, once for each sign-in', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue(null);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {});
    fetchGagosBrief.mockResolvedValue({ did: ['Built the page'], waiting: [], broke: [], now: 'n' });
    sign.status = { measured: 'unknown', sessionActive: false, operatorId: null };
    const pushMessage = vi.fn();
    const { unmount } = renderHook(() => useSpokenBrief(pushMessage));

    await act(async () => { measure(signedOut); });
    expect(fetchGagosBrief).not.toHaveBeenCalled();
    await act(async () => { measure(signedIn); });
    expect(pushMessage).toHaveBeenCalledTimes(1);

    // The status is measured again and again, and once it could not be.
    await act(async () => {
      measure({ ...signedIn });
      measure({ measured: 'unknown', sessionActive: false, operatorId: null });
      measure({ ...signedIn });
    });
    expect(fetchGagosBrief).toHaveBeenCalledTimes(1);
    await act(async () => { measure(signedOut); measure(signedIn); });
    expect(fetchGagosBrief).toHaveBeenCalledTimes(2);

    unmount();
    expect(sign.listeners.size).toBe(0);
  });

  it.each([[7, 'Good morning. Yesterday:'], [15, 'Yesterday:']])(
    'opens the first look of a day with yesterday and its proofs (at %s)',
    async (hour, greeting) => {
      vi.spyOn(Storage.prototype, 'getItem').mockReturnValue(null);
      vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {});
      vi.spyOn(Date.prototype, 'getHours').mockReturnValue(hour);
      fetchGagosBrief.mockResolvedValue({
        did: ['Took 1 goal.'], waiting: [], broke: [], now: 'n',
        yesterday: [{ text: 'My hour ran 2 times.', proof: ['01:20, 02:20'] }, { text: 'You did not talk to me.', proof: ['No receipt.'] }],
      });
      const pushMessage = vi.fn();
      await act(async () => { renderHook(() => useSpokenBrief(pushMessage)); });
      expect(pushMessage).toHaveBeenCalledExactlyOnceWith(
        'gagos',
        `${greeting}\n- My hour ran 2 times.\n- You did not talk to me.\nSince you last looked:\n- Took 1 goal.`,
        { questions: [], proofs: ['01:20, 02:20', 'No receipt.'], fromRecords: true },
      );
    },
  );
});
