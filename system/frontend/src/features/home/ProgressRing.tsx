/**
 * Ring around the door with one mark for each recording of the enrollment.
 */

/** Radius of the ring in the units of the drawing; the style sheet gives its real size. */
const radius = 100;

/** Empty space on each side of a mark, in degrees, unless the marks are too short for it. */
const widestGap = 3;

/** Props of {@link ProgressRing}. */
export interface ProgressRingProps {
  /** Number of recordings of the enrollment. */
  readonly total: number;
  /** Recordings already sent. */
  readonly completed: number;
  /** The recording on the screen, counted from zero. */
  readonly current: number;
}

/** Returns the point of the ring at an angle in degrees, clockwise from the top. */
function pointAt(degrees: number): string {
  const angle = (degrees * Math.PI) / 180;
  return `${radius * Math.sin(angle)} ${-radius * Math.cos(angle)}`;
}

/**
 * Shows how much of the enrollment is done.
 *
 * It is only a drawing: the same is written in words under the door.
 *
 * @param props - How many recordings there are, are done, and which one is on the screen.
 */
export function ProgressRing({ total, completed, current }: ProgressRingProps) {
  const step = 360 / total;
  const gap = Math.min(widestGap, step / 4);
  return (
    <svg className="ring" viewBox="-102 -102 204 204" aria-hidden="true">
      {Array.from({ length: total }, (_, index) => (
        <path
          key={index}
          data-done={index < completed || undefined}
          data-now={index === current || undefined}
          d={`M${pointAt(index * step + gap)}A${radius} ${radius} 0 0 1 ${pointAt((index + 1) * step - gap)}`}
        />
      ))}
    </svg>
  );
}
