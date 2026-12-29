/**
 * Small door that plays one of its animations, to choose between them.
 */
import { useEffect, useRef } from 'react';
import { createDoor, type DoorEngine, type DoorMode } from '../components/Door/engine.ts';
import type { Moment } from '../components/Door/look.ts';

/** State of the door that shows each animation, and for how long, in milliseconds. */
const scenes: Readonly<Record<Moment, readonly [DoorMode, number]>> = {
  // The opening ends by itself.
  intro: ['intro', 0],
  speaking: ['recording', 4200],
  checking: ['received', 3600],
  granted: ['granted', 2600],
  denied: ['denied', 1200],
};

/** Returns the loudness of an invented voice, from soft to loud and back, after some seconds. */
function voice(seconds: number): number {
  return Math.sin(Math.min(1, seconds / 4) * Math.PI) * (0.65 + 0.35 * Math.sin(seconds * 17));
}

/** Props of {@link DoorSample}. */
export interface DoorSampleProps {
  /** Animation to play, or null for none; a new object plays the same one again. */
  readonly play: { readonly moment: Moment } | null;
}

/**
 * Shows the door, which cannot be pressed and says nothing to assistive technologies.
 *
 * @param props - The animation to play.
 */
export function DoorSample({ play }: DoorSampleProps) {
  const host = useRef<HTMLSpanElement>(null);
  const engine = useRef<DoorEngine | null>(null);

  useEffect(() => {
    if (host.current === null) {
      return;
    }
    const door = createDoor(host.current, { onReady: () => door.setMode('idle') });
    engine.current = door;
    return () => {
      door.destroy();
      engine.current = null;
    };
  }, []);

  useEffect(() => {
    const door = engine.current;
    if (play === null || door === null) {
      return;
    }
    const [mode, duration] = scenes[play.moment];
    const start = performance.now();
    door.reset();
    door.setLevel(() => voice((performance.now() - start) / 1000));
    door.setMode(mode);
    if (duration === 0) {
      return;
    }
    const timer = setTimeout(() => door.setMode('idle'), duration);
    return () => clearTimeout(timer);
  }, [play]);

  return (
    <div className="door-sample" aria-hidden="true">
      <div className="door">
        <span ref={host} className="door-rig" />
      </div>
    </div>
  );
}
