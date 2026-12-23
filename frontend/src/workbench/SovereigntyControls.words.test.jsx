import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import SovereigntyControls from './SovereigntyControls';

it('says what hibernation and decay really do', () => {
  render(<SovereigntyControls />);
  expect(screen.queryByText(/pause background workers/)).toBeNull();
  expect(screen.getByText(/changes nothing and stops nothing/)).toBeInTheDocument();
  expect(screen.getByText(/Decay weakens every pheromone/)).toBeInTheDocument();
});
