import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import OrganismScene from './OrganismScene';

vi.mock('@/components/ui/BodyArrival', () => ({
  default: ({ onComplete }) => <button data-testid="body-arrival" onClick={onComplete}>Arrive</button>,
}));

vi.mock('@/components/canvas/WorkspaceCanvas', () => ({
  default: ({ booted, physical, attentionTargetRef }) => (
    <div
      data-testid="workspace"
      data-booted={String(booted)}
      data-travel={physical?.conductor?.travel}
      data-has-target-ref={String(Boolean(attentionTargetRef))}
    />
  ),
}));

vi.mock('@/components/canvas/SuperbrainScene', () => ({
  SCENE_UNIFORMS: { uBreath: {} },
}));

vi.mock('./SuperbrainReactiveEffects', () => ({
  default: () => null,
}));

afterEach(cleanup);

describe('OrganismScene', () => {
  it('has no boot overlay: the body arrives on its own, booted or not (Phase R)', () => {
    const onBootComplete = vi.fn();
    const { rerender } = render(
      <OrganismScene booted={false} onBootComplete={onBootComplete} />,
    );

    fireEvent.click(screen.getByTestId('body-arrival'));
    expect(onBootComplete).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('status', { name: 'GAGOS boot sequence' })).toBeNull();

    // It stays mounted once booted: a person already using the controls
    // marks the app booted, and that must not cancel the body's arrival.
    rerender(<OrganismScene booted onBootComplete={onBootComplete} />);
    expect(screen.getByTestId('body-arrival')).toBeInTheDocument();
    expect(screen.getByTestId('workspace').getAttribute('data-booted')).toBe('true');
  });

  it('passes physical state and the attention target ref to the workspace', () => {
    const attentionTargetRef = { current: null };

    render(
      <OrganismScene
        booted
        physical={{ conductor: { travel: 'frozen' } }}
        attentionTargetRef={attentionTargetRef}
      />,
    );

    const workspace = screen.getByTestId('workspace');
    expect(workspace.getAttribute('data-travel')).toBe('frozen');
    expect(workspace.getAttribute('data-has-target-ref')).toBe('true');
  });
});
