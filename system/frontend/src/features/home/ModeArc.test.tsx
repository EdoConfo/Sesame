import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeBrowser, restoreBrowser } from '../../components/Door/fakeBrowser.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { ModeArc, type Mode } from './ModeArc.tsx';

/** Side of the door, in pixels. */
const door = 300;

/** Distance of the finger from the middle of the door, in pixels. */
const reach = 140;

const chosen = vi.fn<(mode: Mode) => void>();

function Slider() {
  const [mode, setMode] = useState<Mode>('verification');
  return (
    <ModeArc
      mode={mode}
      onChange={(next) => {
        chosen(next);
        setMode(next);
      }}
    />
  );
}

/** Shows the slider around a door already measured. */
function renderSlider(reducedMotion = false) {
  fakeBrowser({ reducedMotion });
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(private readonly tell: (entries: unknown[]) => void) {}
      observe(): void {
        this.tell([{ contentRect: { width: door } }]);
      }
      disconnect(): void {}
    },
  );
  render(
    <I18nProvider>
      <Slider />
    </I18nProvider>,
  );
}

function drawing(): SVGSVGElement {
  return document.querySelector('.mode svg') as SVGSVGElement;
}

/** Tells the slider about a finger at an angle in degrees, from the bottom to the right. */
function finger(type: 'Down' | 'Move' | 'Up' | 'Cancel', degrees: number, pointerId = 1) {
  const angle = (degrees * Math.PI) / 180;
  fireEvent[`pointer${type}`](drawing(), {
    pointerId,
    button: 0,
    // The drawing has no size in jsdom, so its middle is the origin.
    clientX: reach * Math.sin(angle),
    clientY: reach * Math.cos(angle),
  });
}

/** Ends of the thumb, as degrees from the bottom to the right. */
function thumb(): [number, number] {
  const path = document.querySelector('.mode-thumb')?.getAttribute('d') ?? '';
  const numbers = path.match(/-?\d+(\.\d+)?/g)?.map(Number) ?? [];
  const [x1 = 0, y1 = 0] = numbers;
  const [x2 = 0, y2 = 0] = numbers.slice(-2);
  const degrees = (x: number, y: number) => (Math.atan2(x, y) * 180) / Math.PI;
  return [degrees(x1, y1), degrees(x2, y2)];
}

function length(): number {
  const [from, to] = thumb();
  return to - from;
}

async function pass(milliseconds: number) {
  await act(() => vi.advanceTimersByTimeAsync(milliseconds));
}

function radio(key: 'home.verification' | 'home.enrollment'): HTMLInputElement {
  return screen.getByRole<HTMLInputElement>('radio', { name: enMessages[key] });
}

beforeEach(() => {
  chosen.mockClear();
});

afterEach(() => {
  cleanup();
  restoreBrowser();
});

describe('ModeArc', () => {
  it('follows the finger through every position', () => {
    renderSlider();
    const [start] = thumb();
    finger('Down', -20);
    let last = start;
    for (const degrees of [-10, 0, 10]) {
      finger('Move', degrees);
      const [from] = thumb();
      expect(from - last).toBeCloseTo(10, 0);
      last = from;
    }
    expect(chosen).not.toHaveBeenCalled();
  });

  it('goes to the nearest side when released', async () => {
    renderSlider();
    const [start] = thumb();
    finger('Down', -20);
    finger('Move', -15);
    await pass(200);
    finger('Up', -15);
    await pass(2000);
    expect(thumb()[0]).toBeCloseTo(start, 1);
    expect(chosen).not.toHaveBeenCalled();

    finger('Down', -20);
    finger('Move', 20);
    finger('Up', 20);
    expect(chosen).toHaveBeenCalledExactlyOnceWith('enrollment');
    await pass(2000);
    expect(thumb()[0]).toBeGreaterThan(0);
  });

  it('is squeezed against an end and takes its length back', async () => {
    renderSlider();
    const [start] = thumb();
    const whole = length();
    finger('Down', -20);
    finger('Move', -50);
    expect(thumb()[0]).toBeCloseTo(start, 1);
    expect(length()).toBeLessThan(whole * 0.95);

    finger('Up', -50);
    await pass(2000);
    expect(length()).toBeCloseTo(whole, 1);
    expect(chosen).not.toHaveBeenCalled();
  });

  it('takes the side that is tapped', () => {
    renderSlider();
    finger('Down', 20);
    finger('Up', 20);
    expect(chosen).toHaveBeenLastCalledWith('enrollment');
    finger('Down', 20);
    finger('Up', 20);
    expect(chosen).toHaveBeenCalledOnce();
    finger('Down', -20);
    finger('Up', -20);
    expect(chosen).toHaveBeenLastCalledWith('verification');
  });

  it('stays where it was when the drag is interrupted', async () => {
    renderSlider();
    const [start] = thumb();
    finger('Down', -20);
    finger('Move', 20);
    finger('Cancel', 20);
    await pass(2000);
    expect(chosen).not.toHaveBeenCalled();
    expect(thumb()[0]).toBeCloseTo(start, 1);
  });

  it('ignores a second finger', () => {
    renderSlider();
    const before = thumb();
    finger('Down', -20);
    finger('Down', 20, 2);
    finger('Move', 60, 2);
    finger('Up', 60, 2);
    expect(thumb()).toEqual(before);
    expect(chosen).not.toHaveBeenCalled();
  });

  it('moves at once for who wants less motion', () => {
    renderSlider(true);
    finger('Down', 20);
    finger('Up', 20);
    expect(thumb()[0]).toBeGreaterThan(0);
  });

  it('is a choice between two buttons for the keyboard', async () => {
    renderSlider();
    expect(screen.getByRole('radiogroup', { name: enMessages['home.mode'] })).toBeDefined();
    expect(radio('home.verification').checked).toBe(true);

    // What the arrows do in a browser.
    fireEvent.click(radio('home.enrollment'));
    expect(chosen).toHaveBeenCalledExactlyOnceWith('enrollment');
    expect(radio('home.enrollment').checked).toBe(true);
    await pass(2000);
    expect(thumb()[0]).toBeGreaterThan(0);
  });
});
