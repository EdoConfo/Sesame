import { cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Door, type DoorProps } from './Door.tsx';
import { fakeBrowser, restoreBrowser } from './fakeBrowser.ts';

const onPress = vi.fn<() => void>();
const onRelease = vi.fn<() => void>();
const onReady = vi.fn<() => void>();

function renderDoor(change: Partial<DoorProps> = {}) {
  const element = (props: Partial<DoorProps>) => (
    <>
      <input aria-label="field" />
      <button type="button">other</button>
      <Door
        label="Speak"
        mode="idle"
        enabled
        analyser={null}
        onPress={onPress}
        onRelease={onRelease}
        onReady={onReady}
        {...props}
      />
    </>
  );
  const view = render(element(change));
  return { ...view, update: (props: Partial<DoorProps>) => view.rerender(element(props)) };
}

function door(): HTMLElement {
  return screen.getByRole('button', { name: 'Speak' });
}

/** Analyser of a microphone that hears a constant sound, with samples in [-1, 1]. */
function fakeAnalyser(sample: number): AnalyserNode {
  return {
    fftSize: 32,
    getFloatTimeDomainData: (samples: Float32Array) => samples.fill(sample),
  } as unknown as AnalyserNode;
}

beforeEach(() => fakeBrowser());

afterEach(() => {
  cleanup();
  restoreBrowser();
  vi.clearAllMocks();
});

describe('holding the door', () => {
  it('calls onPress when pressed and onRelease when released', () => {
    renderDoor();

    fireEvent.pointerDown(door(), { button: 0 });
    expect(onPress).toHaveBeenCalledTimes(1);
    expect(onRelease).not.toHaveBeenCalled();

    fireEvent.pointerUp(door());
    // The browser also tells that the pointer is no longer captured.
    fireEvent.lostPointerCapture(door());
    expect(onPress).toHaveBeenCalledTimes(1);
    expect(onRelease).toHaveBeenCalledTimes(1);
  });

  it('is released when the browser takes the pointer away', () => {
    renderDoor();

    fireEvent.pointerDown(door(), { button: 0 });
    fireEvent.pointerCancel(door());

    expect(onRelease).toHaveBeenCalledTimes(1);
  });

  it('ignores the other buttons of the mouse', () => {
    renderDoor();

    fireEvent.pointerDown(door(), { button: 2 });
    fireEvent.pointerUp(door(), { button: 2 });

    expect(onPress).not.toHaveBeenCalled();
    expect(onRelease).not.toHaveBeenCalled();
  });

  it('does not open the menu of the browser', () => {
    renderDoor();
    const event = createEvent.contextMenu(door());

    fireEvent(door(), event);

    expect(event.defaultPrevented).toBe(true);
  });

  it('is announced as disabled but still tells the presses', () => {
    renderDoor({ enabled: false });

    expect(door().getAttribute('aria-disabled')).toBe('true');
    fireEvent.pointerDown(door(), { button: 0 });
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});

describe('holding the space bar', () => {
  it('calls onPress once, whatever the keyboard repeats, and onRelease at the end', () => {
    renderDoor();

    fireEvent.keyDown(document.body, { code: 'Space' });
    fireEvent.keyDown(document.body, { code: 'Space', repeat: true });
    fireEvent.keyDown(document.body, { code: 'Space', repeat: true });
    expect(onPress).toHaveBeenCalledTimes(1);
    expect(onRelease).not.toHaveBeenCalled();

    fireEvent.keyUp(document.body, { code: 'Space' });
    expect(onRelease).toHaveBeenCalledTimes(1);
  });

  it('works on the focused door without clicking it too', () => {
    renderDoor();
    const event = createEvent.keyDown(door(), { code: 'Space' });

    fireEvent(door(), event);

    expect(onPress).toHaveBeenCalledTimes(1);
    expect(event.defaultPrevented).toBe(true);
  });

  it.each([
    ['a field', () => screen.getByRole('textbox')],
    ['another button', () => screen.getByRole('button', { name: 'other' })],
  ])('keeps its usual meaning in %s', (_, target) => {
    renderDoor();
    const event = createEvent.keyDown(target(), { code: 'Space' });

    fireEvent(target(), event);
    fireEvent.keyUp(target(), { code: 'Space' });

    expect(event.defaultPrevented).toBe(false);
    expect(onPress).not.toHaveBeenCalled();
    expect(onRelease).not.toHaveBeenCalled();
  });

  it('ignores the other keys', () => {
    renderDoor();

    fireEvent.keyDown(document.body, { code: 'KeyA' });

    expect(onPress).not.toHaveBeenCalled();
  });

  it('counts as one press together with the pointer', () => {
    renderDoor();

    fireEvent.pointerDown(door(), { button: 0 });
    fireEvent.keyDown(document.body, { code: 'Space' });
    fireEvent.keyUp(document.body, { code: 'Space' });
    fireEvent.pointerUp(door());

    expect(onPress).toHaveBeenCalledTimes(1);
    expect(onRelease).toHaveBeenCalledTimes(1);
  });

  it('is released when the window is left, and can be pressed again', () => {
    renderDoor();

    fireEvent.keyDown(document.body, { code: 'Space' });
    fireEvent.blur(window);
    fireEvent.blur(window);
    expect(onRelease).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document.body, { code: 'Space' });
    expect(onPress).toHaveBeenCalledTimes(2);
  });

  it('no longer listens once the door is gone', () => {
    renderDoor().unmount();

    fireEvent.keyDown(document.body, { code: 'Space' });

    expect(onPress).not.toHaveBeenCalled();
  });
});

describe('modes', () => {
  it('shows the mode, for the colour of the ring', () => {
    const { update } = renderDoor();
    expect(door().dataset.mode).toBe('idle');

    update({ mode: 'recording' });
    expect(door().dataset.mode).toBe('recording');
  });

  it('calls onReady only when the opening animation has ended', () => {
    renderDoor({ mode: 'intro' });

    vi.advanceTimersByTime(2000);
    expect(onReady).not.toHaveBeenCalled();
    vi.advanceTimersByTime(2500);
    expect(onReady).toHaveBeenCalledTimes(1);
  });

  it('is ready at once without the opening animation', () => {
    renderDoor({ mode: 'intro', opening: false });

    vi.advanceTimersByTime(20);

    expect(onReady).toHaveBeenCalledTimes(1);
  });

  it('draws a larger wave for a louder voice', () => {
    const { container, update } = renderDoor({ mode: 'recording', analyser: fakeAnalyser(0) });
    const width = () =>
      Number(container.querySelector('.door-fx path')?.getAttribute('stroke-width'));
    vi.advanceTimersByTime(500);
    const silent = width();

    update({ mode: 'recording', analyser: fakeAnalyser(0.2) });
    vi.advanceTimersByTime(500);

    expect(width()).toBeGreaterThan(silent);
  });
});
