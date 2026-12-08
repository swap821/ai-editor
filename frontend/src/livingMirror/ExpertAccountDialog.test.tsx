import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ExpertAccountDialog } from './ExpertAccountDialog';

// The real ceremony reaches the account backend; this stand-in offers the focus surface.
vi.mock('../superbrain/components/ui/SovereigntyPanel', () => ({
  default: ({ onClose, startAtSignIn }: { onClose: () => void; startAtSignIn?: boolean }) => (
    <div role="dialog" aria-label="ceremony">
      <div hidden><button>Hidden first</button></div>
      <button onClick={onClose}>Close</button>
      <input aria-label="Name" />
      <button>Continue</button>
      <button disabled>Disabled last</button>
      <div aria-hidden="true"><button>Concealed last</button></div>
      <output>{startAtSignIn ? 'sign-in' : 'start'}</output>
    </div>
  ),
}));

afterEach(cleanup);

const button = (name: string) => screen.getByRole('button', { name });

describe('ExpertAccountDialog', () => {
  it('passes onClose and startAtSignIn through to the ceremony', () => {
    const onClose = vi.fn();
    const { rerender } = render(<ExpertAccountDialog onClose={onClose} />);
    expect(screen.getByRole('status').textContent).toBe('start');

    rerender(<ExpertAccountDialog onClose={onClose} startAtSignIn />);
    expect(screen.getByRole('status').textContent).toBe('sign-in');

    fireEvent.click(button('Close'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('focuses the first available control on open, skipping hidden ones', () => {
    render(<ExpertAccountDialog onClose={vi.fn()} />);
    expect(document.activeElement).toBe(button('Close'));
  });

  it('wraps Tab and Shift+Tab between the first and last available controls', () => {
    render(<ExpertAccountDialog onClose={vi.fn()} />);

    // fireEvent returns false when the handler called preventDefault.
    expect(fireEvent.keyDown(button('Close'), { key: 'Tab', shiftKey: true })).toBe(false);
    expect(document.activeElement).toBe(button('Continue'));

    expect(fireEvent.keyDown(button('Continue'), { key: 'Tab' })).toBe(false);
    expect(document.activeElement).toBe(button('Close'));
  });

  it('pulls focus back into the dialog when Tab is pressed from outside it', () => {
    render(
      <>
        <button>Outside</button>
        <ExpertAccountDialog onClose={vi.fn()} />
      </>,
    );
    button('Outside').focus();

    expect(fireEvent.keyDown(button('Outside'), { key: 'Tab' })).toBe(false);
    expect(document.activeElement).toBe(button('Close'));
  });

  it('leaves mid-dialog Tab, Escape and already-handled events alone', () => {
    const onClose = vi.fn();
    render(<ExpertAccountDialog onClose={onClose} />);
    const name = screen.getByRole('textbox', { name: 'Name' });
    name.focus();
    expect(fireEvent.keyDown(name, { key: 'Tab' })).toBe(true);
    expect(document.activeElement).toBe(name);

    expect(fireEvent.keyDown(name, { key: 'Escape' })).toBe(true);
    expect(onClose).not.toHaveBeenCalled();

    const last = button('Continue');
    last.focus();
    const handled = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    handled.preventDefault();
    fireEvent(last, handled);
    expect(document.activeElement).toBe(last);
  });

  it('stops trapping Tab once unmounted', () => {
    const { unmount } = render(<ExpertAccountDialog onClose={vi.fn()} />);
    unmount();
    // A leftover listener would see focus outside its detached dialog and cancel this.
    expect(fireEvent.keyDown(window, { key: 'Tab' })).toBe(true);
  });
});
