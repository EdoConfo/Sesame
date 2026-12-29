import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ScrollArea } from './ScrollArea.tsx';

/** Called by the fake observer when the layout changes. */
let layoutChanged: () => void;

/** jsdom has no layout: gives an element the measures that the bar reads. */
function measure(element: Element, client: number, scroll: number) {
  Object.defineProperty(element, 'clientHeight', { configurable: true, value: client });
  Object.defineProperty(element, 'scrollHeight', { configurable: true, value: scroll });
}

function renderArea() {
  const { container } = render(<ScrollArea className="box">{null}</ScrollArea>);
  const find = (selector: string) => container.querySelector(selector) as HTMLElement;
  return { view: find('.scroll-view'), track: find('.scroll-track'), thumb: find('.scroll-thumb') };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        layoutChanged = callback;
      }
      observe(): void {}
      disconnect(): void {}
    },
  );
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('ScrollArea', () => {
  it('shows no bar when everything fits', () => {
    const { view, track } = renderArea();
    measure(view, 200, 200);
    act(() => layoutChanged());
    expect(track.hidden).toBe(true);
  });

  it('places the thumb where the content is and hides the bar after a while', () => {
    const { view, track, thumb } = renderArea();
    measure(view, 200, 800);
    measure(track, 200, 200);
    view.scrollTop = 300;
    fireEvent.scroll(view);

    expect(track.hidden).toBe(false);
    expect(thumb.style.height).toBe('50px');
    expect(thumb.style.transform).toBe('translateY(75px)');
    expect(track.dataset.active).toBe('');

    vi.advanceTimersByTime(1000);
    expect(track.dataset.active).toBeUndefined();
  });

  it('scrolls the content when the thumb is dragged', () => {
    const { view, track, thumb } = renderArea();
    measure(view, 200, 800);
    measure(track, 200, 200);
    Object.defineProperty(thumb, 'offsetHeight', { value: 50 });
    thumb.setPointerCapture = () => undefined;

    fireEvent.pointerDown(thumb, { clientY: 10, pointerId: 1 });
    fireEvent.pointerMove(thumb, { clientY: 85, pointerId: 1 });
    expect(view.scrollTop).toBe(300);

    fireEvent.lostPointerCapture(thumb);
    fireEvent.pointerMove(thumb, { clientY: 160, pointerId: 1 });
    expect(view.scrollTop).toBe(300);
  });
});
