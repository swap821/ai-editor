import { render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import SettingsPanel from './SettingsPanel';

afterEach(() => {
  vi.unstubAllGlobals();
});

it('offers no theme choice, because there is only one face', () => {
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
  render(<SettingsPanel onClose={() => {}} />);
  expect(screen.queryByText('UI Theme')).toBeNull();
  expect(screen.queryByText('Classic Dashboard')).toBeNull();
});
