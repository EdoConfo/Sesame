/**
 * Slider bent around the door: its thumb follows the finger between verification and enrollment.
 */
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
} from 'react';
import { BOX, HOLE, RING, SEEDS } from '../../components/Door/geometry.ts';
import { useTranslation } from '../../i18n/context.ts';

/** What the door is used for, from the left to the right of the slider. */
const modes = ['verification', 'enrollment'] as const;

/** What the door is used for. */
export type Mode = (typeof modes)[number];

/** Thickness of the slider, as a share of the door. */
const thicknessShare = 0.125;

/** Limits of the thickness that keep the words readable, in pixels. */
const thinnest = 34;
const thickest = 44;

/** Length of half of the slider, which holds one word, for each pixel of thickness. */
const lengthRatio = 3.1;

/** Size of the words for each pixel of thickness. */
const fontRatio = 0.365;

/** Thickness of the thumb for each pixel of thickness of the slider. */
const thumbRatio = 0.82;

/** Thickness of the area that takes the touches, however thin the slider is drawn, in pixels. */
const touchThickness = 44;

/**
 * Inner edge of the slider, as a share of the door: as far from the ring as the ring is from the
 * leaves.
 */
const innerEdge = (RING + HOLE - SEEDS) / BOX;

/** Spring that brings the released thumb to its side. */
const stiffness = 420;
const damping = 30;

/** Longest step of the spring, in seconds: longer ones would make it shake when frames are late. */
const longestStep = 1 / 240;

/** How much the thumb shortens at most when it is pushed against an end, as a share of it. */
const deepestSqueeze = 0.34;

/** Movement that turns a tap into a drag, in pixels. */
const tapSlop = 5;

/** Fastest push that a drag leaves to the thumb, in sides per second. */
const topSpeed = 8;

/** Time without moving after which a drag leaves no push, in milliseconds. */
const restMilliseconds = 80;

/** How far ahead the push of a drag is looked at to pick the side, in seconds. */
const lookAhead = 0.08;

/** Where the thumb is and where it is going, in sides: 0 is the left one, 1 the right one. */
interface Motion {
  /** Outside [0, 1] while the thumb is pushed against an end. */
  at: number;
  /** In sides per second. */
  speed: number;
  goal: number;
  /** Next frame of the animation. */
  frame: number;
}

/** A finger on the slider. */
interface Drag {
  readonly pointerId: number;
  readonly x: number;
  readonly y: number;
  /** Last angle of the finger, in radians. */
  angle: number;
  /** Position of the thumb if the slider had no ends. */
  at: number;
  moved: boolean;
  /** When the finger last moved, in milliseconds. */
  time: number;
}

/** Props of {@link ModeArc}. */
export interface ModeArcProps {
  /** The side chosen. */
  readonly mode: Mode;
  /** Called with the other side when it is chosen. */
  readonly onChange: (mode: Mode) => void;
}

/** Returns a value kept between two limits. */
function clamp(value: number, lowest: number, highest: number): number {
  return Math.max(lowest, Math.min(highest, value));
}

/**
 * Returns an arc through the bottom of a circle, from left to right so that the words on it stand
 * upright.
 *
 * @param radius - Radius of the circle.
 * @param from - Start, in radians from the bottom, growing to the right.
 * @param to - End, in radians.
 */
function arc(radius: number, from: number, to: number): string {
  const at = (angle: number) =>
    `${(radius * Math.sin(angle)).toFixed(2)} ${(radius * Math.cos(angle)).toFixed(2)}`;
  return `M${at(from)}A${radius} ${radius} 0 0 0 ${at(to)}`;
}

/** Returns the angle of the finger around the door, in radians from the bottom to the right. */
function angleOf(event: PointerEvent<SVGSVGElement>): number {
  const { left, top, width, height } = event.currentTarget.getBoundingClientRect();
  return Math.atan2(event.clientX - left - width / 2, event.clientY - top - height / 2);
}

/**
 * Lets the admin choose what the door is for, by dragging, by touching a side or with the arrows
 * of the keyboard.
 *
 * Two radio buttons that cannot be seen do the work for the keyboard and for the assistive
 * technologies; the drawing is only for who uses a finger or a mouse.
 *
 * @param props - The side chosen and what to do when it changes.
 */
export function ModeArc({ mode, onChange }: ModeArcProps) {
  const { t } = useTranslation();
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  /** Side of the door in pixels, zero until it is measured. */
  const [door, setDoor] = useState(0);
  const goal = modes.indexOf(mode);
  const thumb = useRef<SVGPathElement>(null);
  const cut = useRef<SVGPathElement>(null);
  const motion = useRef<Motion>({ at: goal, speed: 0, goal, frame: 0 });
  const drag = useRef<Drag | null>(null);

  useEffect(() => {
    if (box.current === null) {
      return;
    }
    const observer = new ResizeObserver(([entry]) => setDoor(entry?.contentRect.width ?? 0));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  const thickness = clamp(door * thicknessShare, thinnest, thickest);
  const fontSize = thickness * fontRatio;
  const radius = door * innerEdge + thickness / 2;
  /** Half of the slider, and its round ends, in radians. */
  const half = (thickness * lengthRatio) / radius;
  const cap = thickness / 2 / radius;
  /** Half of the side of the drawing. */
  const size = radius + thickness;

  const draw = useCallback(() => {
    const { at } = motion.current;
    const inside = clamp(at, 0, 1);
    // The outer end stops where the slider does while the inner one keeps coming.
    const squeeze = half * deepestSqueeze * (1 - Math.exp(-2.2 * Math.abs(at - inside)));
    const from = (inside - 1) * half + (at > 1 ? squeeze : 0);
    const to = inside * half - (at < 0 ? squeeze : 0);
    const path = arc(radius, from + cap, to - cap);
    thumb.current?.setAttribute('d', path);
    cut.current?.setAttribute('d', path);
  }, [cap, half, radius]);

  // The thumb is drawn by hand at every frame, so React does not know its shape.
  useLayoutEffect(draw, [draw, door]);

  const settle = useCallback(
    (to: number) => {
      const state = motion.current;
      state.goal = to;
      cancelAnimationFrame(state.frame);
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        state.at = to;
        state.speed = 0;
        draw();
        return;
      }
      let last = performance.now();
      const step = (now: number) => {
        let left = clamp((now - last) / 1000, 0, 0.1);
        last = now;
        while (left > 0) {
          const seconds = Math.min(left, longestStep);
          state.speed += ((state.goal - state.at) * stiffness - state.speed * damping) * seconds;
          state.at += state.speed * seconds;
          left -= seconds;
        }
        const still = Math.abs(state.goal - state.at) < 0.001 && Math.abs(state.speed) < 0.01;
        if (still) {
          state.at = state.goal;
          state.speed = 0;
        } else {
          state.frame = requestAnimationFrame(step);
        }
        draw();
      };
      state.frame = requestAnimationFrame(step);
    },
    [draw],
  );

  useEffect(() => {
    if (drag.current === null) {
      settle(goal);
    }
  }, [goal, settle]);

  useEffect(() => {
    const state = motion.current;
    return () => cancelAnimationFrame(state.frame);
  }, []);

  const handleDown = (event: PointerEvent<SVGSVGElement>) => {
    if (event.button !== 0 || drag.current !== null) {
      return;
    }
    try {
      // The slider follows the finger even far from it.
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // The pointer is already gone: its release arrives as a normal event.
    }
    cancelAnimationFrame(motion.current.frame);
    motion.current.speed = 0;
    drag.current = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      angle: angleOf(event),
      at: motion.current.at,
      moved: false,
      time: event.timeStamp,
    };
  };

  const handleMove = (event: PointerEvent<SVGSVGElement>) => {
    const finger = drag.current;
    if (finger === null || finger.pointerId !== event.pointerId) {
      return;
    }
    const distance = Math.hypot(event.clientX - finger.x, event.clientY - finger.y);
    if (!finger.moved && distance < tapSlop) {
      return;
    }
    finger.moved = true;
    const angle = angleOf(event);
    const turned = angle - finger.angle;
    // The shortest way round, or the angle would jump at the top of the door.
    const sides = Math.atan2(Math.sin(turned), Math.cos(turned)) / half;
    const seconds = Math.max(0.004, (event.timeStamp - finger.time) / 1000);
    // Averaged with the previous speed, because single movements are irregular.
    const speed = 0.6 * motion.current.speed + (0.4 * sides) / seconds;
    motion.current.speed = clamp(speed, -topSpeed, topSpeed);
    finger.angle = angle;
    finger.time = event.timeStamp;
    finger.at += sides;
    // However far the finger goes, the way back is short.
    motion.current.at = clamp(finger.at, -1, 2);
    draw();
  };

  const handleUp = (event: PointerEvent<SVGSVGElement>) => {
    const finger = drag.current;
    if (finger === null || finger.pointerId !== event.pointerId) {
      return;
    }
    drag.current = null;
    if (event.timeStamp - finger.time > restMilliseconds) {
      motion.current.speed = 0;
    }
    let right = finger.angle > 0;
    if (event.type === 'pointercancel') {
      right = goal === 1;
    } else if (finger.moved) {
      right = finger.at + motion.current.speed * lookAhead > 0.5;
    }
    settle(right ? 1 : 0);
    const chosen: Mode = right ? 'enrollment' : 'verification';
    if (chosen !== mode) {
      onChange(chosen);
    }
  };

  const words = (onThumb: boolean) =>
    modes.map((item, index) => {
      const from = (index - 1) * half;
      const path = `${id}${item}${onThumb ? 'on' : ''}`;
      return (
        <g key={item} className="mode-word" data-on={onThumb || undefined}>
          <path id={path} d={arc(radius + fontSize * 0.34, from, from + half)} />
          <text textAnchor="middle" fontSize={fontSize}>
            <textPath href={`#${path}`} startOffset="50%">
              {t(`home.${item}`)}
            </textPath>
          </text>
        </g>
      );
    });

  return (
    <div ref={box} className="mode" role="radiogroup" aria-label={t('home.mode')}>
      {modes.map((item) => (
        <input
          key={item}
          type="radio"
          name={id}
          aria-label={t(`home.${item}`)}
          checked={item === mode}
          onChange={() => onChange(item)}
        />
      ))}
      {door > 0 && (
        <svg
          viewBox={`${-size} ${-size} ${2 * size} ${2 * size}`}
          width={2 * size}
          height={2 * size}
          aria-hidden="true"
          onPointerDown={handleDown}
          onPointerMove={handleMove}
          onPointerUp={handleUp}
          onPointerCancel={handleUp}
        >
          <mask
            id={`${id}cut`}
            maskUnits="userSpaceOnUse"
            x={-size}
            y={-size}
            width={2 * size}
            height={2 * size}
          >
            <path ref={cut} className="mode-cut" strokeWidth={thickness * thumbRatio} />
          </mask>
          <path
            className="mode-reach"
            d={arc(radius + (touchThickness - thickness) / 2, -half + cap, half - cap)}
            strokeWidth={touchThickness}
          />
          <path
            className="mode-track"
            d={arc(radius, -half + cap, half - cap)}
            strokeWidth={thickness}
          />
          {words(false)}
          <path ref={thumb} className="mode-thumb" strokeWidth={thickness * thumbRatio} />
          {/* The same words in the colour that goes on the thumb, seen only through it. */}
          <g mask={`url(#${id}cut)`}>{words(true)}</g>
        </svg>
      )}
    </div>
  );
}
