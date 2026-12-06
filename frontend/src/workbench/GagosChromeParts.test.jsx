import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HumanStateHint, SpeakerIcon } from './GagosChromeParts';

afterEach(cleanup);

describe('HumanStateHint', () => {
  it('renders nothing without a human state and acknowledges a correction', () => {
    const { container, rerender } = render(
      <HumanStateHint humanState={null} open={false} />,
    );
    expect(container.firstChild).toBeNull();

    rerender(<HumanStateHint humanState={{ corrected: true }} open={true} />);
    expect(screen.getByText('noted').getAttribute('aria-live')).toBe('polite');
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('opens the correction picker and reports the selected state', () => {
    const onToggle = vi.fn();
    const onCorrect = vi.fn();
    const humanState = { state: 'rushed' };
    const { rerender } = render(
      <HumanStateHint humanState={humanState} open={false} onToggle={onToggle} onCorrect={onCorrect} />,
    );

    const toggle = screen.getByRole('button', { name: 'Sensed: in a hurry. Correct this.' });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggle);
    expect(onToggle).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('group')).toBeNull();

    rerender(
      <HumanStateHint humanState={humanState} open={true} onToggle={onToggle} onCorrect={onCorrect} />,
    );
    expect(screen.getByRole('group', { name: 'Correct the sensed state' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'in a hurry' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'unsure' }));
    expect(onCorrect).toHaveBeenCalledWith('uncertain');
  });

  it('uses an unrecognized state as its displayed label', () => {
    render(<HumanStateHint humanState={{ state: 'curious' }} open={false} />);
    expect(screen.getByRole('button', { name: 'Sensed: curious. Correct this.' })).toBeTruthy();
  });
});

describe('SpeakerIcon', () => {
  it('switches between sound waves and the muted mark', () => {
    const { container, rerender } = render(<SpeakerIcon muted={false} />);
    expect(container.querySelector('svg').getAttribute('aria-hidden')).toBe('true');
    expect(container.querySelectorAll('path')).toHaveLength(1);
    expect(container.querySelectorAll('line')).toHaveLength(0);

    rerender(<SpeakerIcon muted={true} />);
    expect(container.querySelectorAll('path')).toHaveLength(0);
    expect(container.querySelectorAll('line')).toHaveLength(2);
  });
});
