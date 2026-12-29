import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createDoor, type DoorEngine } from './engine.ts';
import { fakeBrowser, restoreBrowser } from './fakeBrowser.ts';
import { choices, defaultLook, setLook, type Look, type Moment } from './look.ts';
import { timing } from './timing.ts';

const onReady = vi.fn<() => void>();
let host: HTMLElement;
let door: DoorEngine;

function openDoor(): void {
  host = document.createElement('span');
  door = createDoor(host, { onReady });
}

/** Attribute of a part of the door, as a number. */
function read(selector: string, attribute: string): number {
  return Number(host.querySelector(selector)?.getAttribute(attribute));
}

/** Outlines of the two waves around the door. */
function waves(): string[] {
  return [...host.querySelectorAll('.door-fx path')].map((path) => path.getAttribute('d') ?? '');
}

/** Angle in degrees, clockwise from the top, of the point of a wave farthest from the centre. */
function crest(outline: string): number {
  const points = [...outline.matchAll(/(-?[\d.]+) (-?[\d.]+)/g)].map(
    ([, x, y]) => [Number(x), Number(y)] as const,
  );
  const [x, y] = points.reduce((best, point) =>
    Math.hypot(...point) > Math.hypot(...best) ? point : best,
  );
  return (Math.atan2(x, -y) * 180) / Math.PI;
}

/** Plays the "received" animation and returns what the door looked like at each frame. */
function framesOfReceived(): string[] {
  const frames: string[] = [];
  door.setMode('received');
  for (let time = 0; time < timing.receivedMs; time += 16) {
    vi.advanceTimersByTime(16);
    // Left out what cannot be seen: the identifiers of each door and the style of empty paths.
    frames.push(host.outerHTML.replace(/door\d+/g, '').replace(/<path d=""[^>]*>/g, ''));
  }
  return frames;
}

beforeEach(() => {
  fakeBrowser();
  openDoor();
});

afterEach(() => {
  door.destroy();
  setLook(defaultLook);
  restoreBrowser();
  vi.clearAllMocks();
});

describe('createDoor', () => {
  it('draws two leaves joined by the same curve', () => {
    const faces = [...host.querySelectorAll('.door-leaf')].map(
      (leaf) => leaf.querySelector('.door-face')?.getAttribute('d') ?? '',
    );

    expect(faces).toHaveLength(2);
    // After the outer arc, which is the only different part, both follow the S.
    const [left, right] = faces.map((d) => d.split('A').slice(2).join('A'));
    expect(left).not.toBe('');
    expect(left).toBe(right);
  });

  it('removes everything when destroyed', () => {
    door.destroy();

    expect(host.childElementCount).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('recording', () => {
  it('moves the wave away from the door as the voice grows, and back in the silence', () => {
    let loud = 0;
    door.setLevel(() => loud);
    door.setMode('recording');
    vi.advanceTimersByTime(300);
    const [silence] = waves();
    const width = read('.door-fx path', 'stroke-width');

    loud = 1;
    vi.advanceTimersByTime(300);
    expect(waves()[0]).not.toBe(silence);
    expect(read('.door-fx path', 'stroke-width')).toBeGreaterThan(width + 1);

    loud = 0;
    vi.advanceTimersByTime(1500);
    expect(read('.door-fx path', 'stroke-width')).toBeCloseTo(width, 1);
  });

  it('removes the wave at the end', () => {
    door.setMode('recording');
    vi.advanceTimersByTime(100);

    door.setMode('idle');
    vi.advanceTimersByTime(100);

    expect(waves()).toEqual(['', '']);
  });
});

describe('received and waiting', () => {
  it('looks the same whatever was recorded before', () => {
    // Both doors start at the same moment of the clock, which also moves the animations.
    const start = () => {
      door.destroy();
      vi.useRealTimers();
      vi.useFakeTimers();
      openDoor();
    };
    start();
    door.setLevel(() => 0);
    door.setMode('recording');
    vi.advanceTimersByTime(960);
    const quiet = framesOfReceived();

    start();
    door.setLevel(() => 1);
    door.setMode('recording');
    vi.advanceTimersByTime(960);
    const loud = framesOfReceived();

    expect(loud.length).toBeGreaterThan(50);
    expect(loud.findIndex((frame, i) => frame !== quiet[i])).toBe(-1);
  });

  it('turns two waves in opposite directions until the answer comes', () => {
    door.setMode('received');
    vi.advanceTimersByTime(timing.receivedMs);
    door.setMode('waiting');
    vi.advanceTimersByTime(16);
    const before = waves().map(crest);

    vi.advanceTimersByTime(96);
    const after = waves().map(crest);

    // The difference is brought to [-180, 180), because the angles start again after a turn.
    const [first = 0, second = 0] = after.map(
      (angle, i) => ((angle - (before[i] ?? 0) + 540) % 360) - 180,
    );
    expect(first).toBeGreaterThan(5);
    expect(second).toBeLessThan(-5);
  });
});

describe('outcome', () => {
  it('opens on the check mark after an access and is ready again once shut', () => {
    door.setMode('granted');
    vi.advanceTimersByTime(3000);
    expect(read('.door-check', 'opacity')).toBe(1);
    expect(read('.door-light', 'opacity')).toBe(1);
    expect(onReady).not.toHaveBeenCalled();

    door.setMode('idle');
    vi.advanceTimersByTime(3000);
    expect(read('.door-check', 'opacity')).toBe(0);
    expect(read('.door-light', 'opacity')).toBe(0);
    expect(onReady).toHaveBeenCalledTimes(1);
  });

  it('stays shut after a refusal', () => {
    door.setMode('denied');
    vi.advanceTimersByTime(100);
    expect(host.style.transform).not.toContain('translateX(0%)');

    vi.advanceTimersByTime(2000);
    expect(host.style.transform).toContain('translateX(0%)');
    expect(read('.door-light', 'opacity')).toBe(0);
  });
});

describe('settings', () => {
  const every = (Object.keys(choices) as Moment[]).flatMap((moment) =>
    choices[moment].map((choice) => [moment, choice] as const),
  );

  it.each(every)('plays the animation for %s called %s to the end', (moment, choice) => {
    setLook({ [moment]: choice } as Partial<Look>);

    door.setMode('intro');
    vi.advanceTimersByTime(5000);
    expect(onReady).toHaveBeenCalledTimes(1);
    for (const mode of ['idle', 'recording', 'received', 'waiting', 'granted'] as const) {
      door.setMode(mode);
      vi.advanceTimersByTime(800);
    }
    door.setMode('idle');
    vi.advanceTimersByTime(4000);
    expect(onReady).toHaveBeenCalledTimes(2);
    door.setMode('denied');
    vi.advanceTimersByTime(3000);

    expect(host.outerHTML).not.toMatch(/NaN|undefined/);
  });

  it('redraws a door on screen when its shape changes', () => {
    const outline = () => host.querySelector('.door-face')?.getAttribute('d');
    const before = outline();

    setLook({ bend: 0.5 });
    vi.advanceTimersByTime(20);

    expect(outline()).not.toBe(before);
  });
});

describe('reduced motion', () => {
  beforeEach(() => {
    door.destroy();
    restoreBrowser();
    fakeBrowser({ reducedMotion: true });
    openDoor();
  });

  it('skips the opening animation', () => {
    door.setMode('intro');
    vi.advanceTimersByTime(20);

    expect(onReady).toHaveBeenCalledTimes(1);
  });

  it('shows the voice as a halo instead of a wave', () => {
    door.setLevel(() => 0.5);
    door.setMode('recording');
    vi.advanceTimersByTime(50);

    expect(host.querySelector('.door-fx path')?.getAttribute('class')).toBe('door-fx-fill');
  });

  it('stays still while a clip is checked', () => {
    door.setMode('received');
    vi.advanceTimersByTime(100);
    const still = host.outerHTML;

    vi.advanceTimersByTime(1000);

    expect(host.outerHTML).toBe(still);
    expect(waves()).toEqual(['', '']);
  });

  it('refuses without shaking and opens at once', () => {
    door.setMode('denied');
    vi.advanceTimersByTime(100);
    expect(host.style.transform).toContain('translateX(0%)');

    door.setMode('granted');
    vi.advanceTimersByTime(50);
    expect(read('.door-check', 'stroke-dashoffset')).toBe(0);
  });
});
