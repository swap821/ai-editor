import { createRef } from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { WorkspaceConnectionOverlay } from './WorkspaceConnectionOverlay';

afterEach(cleanup);

function renderOverlay() {
  const overlayRef = createRef<SVGSVGElement>();
  const view = render(<WorkspaceConnectionOverlay overlayRef={overlayRef} />);
  return { overlayRef, ...view };
}

describe('WorkspaceConnectionOverlay', () => {
  it('hands the rendered svg to the caller through overlayRef, and releases it on unmount', () => {
    const { overlayRef, container, unmount } = renderOverlay();

    expect(overlayRef.current).toBeInstanceOf(SVGSVGElement);
    expect(overlayRef.current).toBe(container.querySelector('svg.lm-workspace-connection'));

    unmount();
    expect(overlayRef.current).toBeNull();
  });

  it('starts hidden, and out of reach of assistive technology and keyboard focus', () => {
    const { overlayRef } = renderOverlay();
    const svg = overlayRef.current!;

    expect(svg.style.visibility).toBe('hidden');
    expect(svg.getAttribute('aria-hidden')).toBe('true');
    expect(svg.getAttribute('focusable')).toBe('false');
  });

  it('provides an empty, fully drawable path and a hidden dot for the caller to position', () => {
    const { overlayRef } = renderOverlay();
    const path = overlayRef.current!.querySelector('path')!;
    const dot = overlayRef.current!.querySelector('circle')!;

    expect(path.getAttribute('d')).toBe('');
    expect(path.getAttribute('pathLength')).toBe('1');
    expect(path.getAttribute('stroke-dasharray')).toBe('1');
    expect(path.getAttribute('stroke-dashoffset')).toBe('0');
    expect(dot.getAttribute('r')).toBe('3');
    expect(dot.style.visibility).toBe('hidden');
  });
});
