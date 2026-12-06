import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Vector3 } from 'three';
import { CortexAttentionCurrent } from './SuperbrainReactiveParts';

vi.mock('@react-three/fiber', () => ({ useFrame: vi.fn() }));

vi.mock('@react-three/drei', () => ({
  Line: ({ points, lineWidth, opacity, depthTest, renderOrder }) => (
    <div
      data-testid="cortex-current"
      data-points={JSON.stringify(points.map((point) => point.toArray()))}
      data-width={lineWidth}
      data-opacity={opacity}
      data-depth-test={String(depthTest)}
      data-render-order={renderOrder}
    />
  ),
}));

const makePoints = () => [
  new Vector3(0, 0, 0),
  new Vector3(1, 2, 3),
  new Vector3(4, 5, 6),
];

const baseProps = {
  color: '#ffffff',
  lineWidth: 1,
  opacity: 0.3,
  reducedMotion: false,
  attachment: () => null,
  cortexOrigin: new Vector3(),
  focusSeatIndex: null,
  activity: 0,
  convergence: 0,
  pathIndex: 0,
  pathCount: 1,
};

describe('CortexAttentionCurrent', () => {
  it('renders a calm current with its supplied line settings', () => {
    render(<CortexAttentionCurrent {...baseProps} points={makePoints()} />);

    const line = screen.getByTestId('cortex-current');
    expect(line.getAttribute('data-width')).toBe('1');
    expect(line.getAttribute('data-opacity')).toBe('0.3');
    expect(line.getAttribute('data-depth-test')).toBe('true');
    expect(line.getAttribute('data-render-order')).toBe('0');
    expect(line.getAttribute('data-points')).toBe('[[0,0,0],[1,2,3],[4,5,6]]');
  });

  it('applies minimum width and opacity and draws input attention above the scene', () => {
    render(
      <CortexAttentionCurrent {...baseProps} points={makePoints()} inputAttention />,
    );

    const line = screen.getByTestId('cortex-current');
    expect(line.getAttribute('data-width')).toBe('2');
    expect(line.getAttribute('data-opacity')).toBe('0.64');
    expect(line.getAttribute('data-depth-test')).toBe('false');
    expect(line.getAttribute('data-render-order')).toBe('10');
  });

  it('preserves input attention width and opacity when they exceed the minimums', () => {
    render(
      <CortexAttentionCurrent
        {...baseProps}
        points={makePoints()}
        inputAttention
        lineWidth={3}
        opacity={0.8}
      />,
    );

    const line = screen.getByTestId('cortex-current');
    expect(line.getAttribute('data-width')).toBe('3');
    expect(line.getAttribute('data-opacity')).toBe('0.8');
  });
});
