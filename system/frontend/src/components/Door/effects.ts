/**
 * What moves around the door: outside the ring while it listens, and while it checks a clip.
 */
import type { Look } from './look.ts';

/** A full turn, in radians. */
const fullTurn = Math.PI * 2;

/** Radius of the line of the voice when nobody speaks, just outside the ring. */
const voiceRadius = 107;

/** Radius of the middle of the ring. */
const ringMiddle = 93.5;

/** Number of bars from the bottom to the top of the door. */
const barCount = 31;

/** Life of a ripple, in seconds. */
const rippleSeconds = 1.1;

/** A ring that leaves the door. */
interface Ripple {
  /** Time of its start, in seconds. */
  readonly born: number;
  /** Loudness of the voice that made it, in [0, 1]. */
  readonly strength: number;
}

/** Returns the point at an angle in radians, clockwise from the top. */
function at(angle: number, radius: number): string {
  return `${(radius * Math.sin(angle)).toFixed(1)} ${(-radius * Math.cos(angle)).toFixed(1)}`;
}

function circle(radius: number): string {
  return `M${radius} 0A${radius} ${radius} 0 1 0 ${-radius} 0A${radius} ${radius} 0 1 0 ${radius} 0Z`;
}

/** Returns a closed line around the door, whose radius depends on the angle. */
function around(points: number, turn: number, radius: (angle: number) => number): string {
  let d = '';
  for (let i = 0; i < points; i++) {
    const angle = (i / points) * fullTurn;
    d += `${i === 0 ? 'M' : 'L'}${at(angle + turn, radius(angle))}`;
  }
  return `${d}Z`;
}

/** Returns the circle of the voice with a swell on one side, turned by an angle in radians. */
function swirl(turn: number, height: number): string {
  return around(180, turn, (angle) => {
    const crest = ((1 + Math.cos(angle)) / 2) ** 1.5;
    return voiceRadius + height * crest * (5 + 9 * Math.sin(8 * angle));
  });
}

/** The drawings around one door. */
export interface Effects {
  /**
   * Draws one frame of the voice.
   *
   * @param kind - The animation to draw.
   * @param time - Time of the frame, in seconds.
   * @param dt - Time since the last frame, in seconds.
   * @param loud - Loudness of the voice, in [0, 1].
   */
  speak(kind: Look['speaking'], time: number, dt: number, loud: number): void;
  /**
   * Draws one frame of the check, which never depends on what was said.
   *
   * @param kind - The animation to draw.
   * @param time - Time since the start of the check, in seconds.
   */
  check(kind: Look['checking'], time: number): void;
  /** Removes every drawing. */
  clear(): void;
}

/**
 * Creates the drawings around one door.
 *
 * @param behind - SVG behind the door, with two paths.
 * @param above - SVG above the ring, with one path.
 */
export function createEffects(behind: SVGElement, above: SVGElement): Effects {
  const [first, second] = [...behind.querySelectorAll('path')] as [SVGPathElement, SVGPathElement];
  const sweep = above.querySelector('path') as SVGPathElement;
  let clean = true;
  let phase = 0;
  /** Loudness of the last moments, the newest first: the bars show the real voice. */
  let history: number[] = new Array<number>(barCount).fill(0);
  let sampledAt = 0;
  let ripples: Ripple[] = [];
  let bornAt = 0;

  const paint = (
    path: SVGPathElement,
    d: string,
    style: 'line' | 'fill' | 'sweep',
    opacity: number,
    width = 0,
  ) => {
    path.setAttribute('d', d);
    path.setAttribute('class', `door-fx-${style}`);
    path.setAttribute('opacity', opacity.toFixed(3));
    path.setAttribute('stroke-width', width.toFixed(2));
    clean = false;
  };

  const clear = () => {
    // It is called at every frame of a door at rest, which must cost nothing.
    if (clean) {
      return;
    }
    for (const path of [first, second, sweep]) {
      path.setAttribute('d', '');
    }
    history = history.map(() => 0);
    ripples = [];
    clean = true;
  };

  /** Three waves with unrelated speeds, so that the line never seems to repeat. */
  const wave = (loud: number, shift: number) =>
    around(144, 0, (angle) => {
      const swell =
        0.5 * Math.sin(5 * angle + phase + shift) +
        0.32 * Math.sin(8 * angle - phase * 1.4 + shift) +
        0.18 * Math.sin(13 * angle + phase * 2.1);
      return voiceRadius + loud * (9 + 13 * swell);
    });

  const drawBars = (time: number, loud: number) => {
    if (time - sampledAt > 0.045) {
      sampledAt = time;
      history = [loud, ...history.slice(0, barCount - 1)];
    }
    let d = '';
    // The voice enters at the bottom and climbs both sides, up to the top.
    history.forEach((value, i) => {
      const angle = Math.PI - (i / (barCount - 1)) * Math.PI;
      const sides = i === 0 || i === barCount - 1 ? [1] : [1, -1];
      for (const side of sides) {
        d += `M${at(angle * side, voiceRadius)}L${at(angle * side, voiceRadius + 1 + value * 24)}`;
      }
    });
    paint(first, d, 'line', 0.95, 4.5);
    second.setAttribute('d', '');
  };

  const drawRipples = (time: number, loud: number) => {
    if (loud > 0.12 && time - bornAt > 0.34) {
      bornAt = time;
      ripples.push({ born: time, strength: loud });
    }
    ripples = ripples.filter((ripple) => time - ripple.born < rippleSeconds);
    const outline = ({ born, strength }: Ripple) => {
      const left = 1 - (time - born) / rippleSeconds;
      return circle(100 + (6 + 30 * strength) * (1 - left ** 2));
    };
    // New and fading ripples have different widths, so each kind has its own path.
    const isYoung = (ripple: Ripple) => time - ripple.born < 0.5;
    const young = ripples.filter(isYoung);
    const old = ripples.filter((ripple) => !isYoung(ripple));
    paint(first, young.map(outline).join(''), 'line', 0.85, 2 + loud * 4);
    paint(second, old.map(outline).join(''), 'line', 0.35, 1.6);
  };

  return {
    speak(kind, time, dt, loud) {
      phase += dt * (1.2 + loud * 7);
      switch (kind) {
        case 'wave':
          paint(first, wave(loud, 0), 'line', 0.95, 2 + loud * 2.5);
          paint(second, wave(loud * 0.8, 2.2), 'line', 0.35, 2);
          break;
        case 'bars':
          drawBars(time, loud);
          break;
        case 'ripple':
          drawRipples(time, loud);
          break;
        case 'halo':
          paint(first, circle(100 + loud * 29), 'fill', 0.14);
          paint(second, circle(100 + loud * 15), 'fill', 0.24);
          break;
        case 'seam':
          // The voice opens the cut between the leaves: there is nothing to draw around them.
          first.setAttribute('d', '');
          second.setAttribute('d', '');
          break;
      }
    },
    check(kind, time) {
      if (kind === 'orbit') {
        // Two waves turning in opposite directions, always of the same height: a height taken
        // from the voice would say something about it.
        const height = Math.min(1, time * 3);
        paint(first, swirl(time * 3.2, height), 'line', 0.95, 3.5);
        paint(second, swirl(Math.PI - time * 3.2, height), 'line', 0.4, 2.5);
      } else if (kind === 'scan') {
        // A light running round the ring, with a tail.
        const head = time * 4.4;
        const tail = 1.9;
        const arc = `M${at(head - tail, ringMiddle)}A${ringMiddle} ${ringMiddle} 0 0 1 ${at(head, ringMiddle)}`;
        paint(sweep, arc, 'sweep', 1, 7);
      } else if (kind === 'absorb') {
        // Rings drawn into the door, half a period apart: the voice goes in.
        const drawRing = (path: SVGPathElement, offset: number) => {
          const progress = ((time + offset) % 1.2) / 1.2;
          const opacity = Math.min(1, progress * 1.6) * 0.8;
          paint(path, circle(130 - 30 * progress ** 2), 'line', opacity, 1.5 + 3 * progress);
        };
        drawRing(first, 0);
        drawRing(second, 0.6);
      }
    },
    clear,
  };
}
