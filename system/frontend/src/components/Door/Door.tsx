/**
 * The vault door as a button: hold it, or the space bar, to speak.
 */
import { useEffect, useRef } from 'react';
import { createDoor, type DoorEngine, type DoorMode } from './engine.ts';
import { loudness } from './loudness.ts';

/** Props of {@link Door}. */
export interface DoorProps {
  /** Name of the button for assistive technologies, already translated. */
  readonly label: string;
  /** What the door shows. */
  readonly mode: DoorMode;
  /**
   * Whether holding the door records. When false the button is only announced and shown as
   * disabled: `onPress` is still called, because the screen may answer to it in another way.
   */
  readonly enabled: boolean;
  /** Analyser of the microphone, whose loudness moves the door; null when nobody records. */
  readonly analyser: AnalyserNode | null;
  /** Called once when the door, or the space bar, starts to be held. */
  readonly onPress: () => void;
  /** Called once when it is released, or when the window is left while holding it. */
  readonly onRelease: () => void;
  /** Called when the leaves have shut, after the opening animation or an access. */
  readonly onReady?: () => void;
  /** Whether the `intro` mode plays the opening animation or shows the door already shut. */
  readonly opening?: boolean;
}

/** Tells whether a key was pressed in a field or on another button, where it has its own use. */
function isElsewhere(event: KeyboardEvent): boolean {
  return (
    event.target instanceof Element &&
    event.target.closest('input, select, textarea, a, button:not(.door)') !== null
  );
}

/**
 * Shows the vault door and tells when it is held and released.
 *
 * @param props - The mode to show, the voice to follow and the handlers of the presses.
 */
export function Door({
  label,
  mode,
  enabled,
  analyser,
  onPress,
  onRelease,
  onReady,
  opening = true,
}: DoorProps) {
  const host = useRef<HTMLSpanElement>(null);
  const engine = useRef<DoorEngine | null>(null);
  const held = useRef(false);
  // The door and the listeners of the window live as long as the component, so they read the
  // latest props from here instead of being created again at every render.
  const latest = useRef({ onPress, onRelease, onReady, opening });
  useEffect(() => {
    latest.current = { onPress, onRelease, onReady, opening };
  });

  useEffect(() => {
    if (host.current === null) {
      return;
    }
    const door = createDoor(host.current, {
      onReady: () => latest.current.onReady?.(),
      wantsOpening: () => latest.current.opening,
    });
    engine.current = door;
    return () => {
      door.destroy();
      engine.current = null;
    };
  }, []);

  useEffect(() => {
    engine.current?.setMode(mode);
  }, [mode]);

  useEffect(() => {
    engine.current?.setLevel(analyser === null ? null : loudness(analyser));
  }, [analyser]);

  // A finger and the space bar may be down together, and a release may be told by more than one
  // event: only the first of each counts.
  const press = () => {
    if (!held.current) {
      held.current = true;
      latest.current.onPress();
    }
  };
  const release = () => {
    if (held.current) {
      held.current = false;
      latest.current.onRelease();
    }
  };

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.code !== 'Space' || isElsewhere(event)) {
        return;
      }
      // Otherwise the page scrolls, and the focused door is also clicked.
      event.preventDefault();
      if (!event.repeat) {
        press();
      }
    };
    const handleKeyUp = (event: KeyboardEvent) => {
      if (event.code !== 'Space') {
        return;
      }
      if (!isElsewhere(event)) {
        event.preventDefault();
      }
      // The focus may have moved to a field in the meantime: the release counts anyway.
      release();
    };
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    // A key released in another window is never told to this one.
    window.addEventListener('blur', release);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
      window.removeEventListener('blur', release);
    };
  }, []);

  return (
    <button
      type="button"
      className="door"
      aria-label={label}
      aria-disabled={!enabled}
      data-mode={mode}
      // Holding a finger on the door must not open the menu of the phone.
      onContextMenu={(event) => event.preventDefault()}
      onPointerDown={(event) => {
        if (event.button !== 0) {
          return;
        }
        try {
          // The release must arrive even if the finger slides off the door.
          event.currentTarget.setPointerCapture(event.pointerId);
        } catch {
          // The pointer is already gone: its release arrives as a normal event.
        }
        press();
      }}
      onPointerUp={release}
      onPointerCancel={release}
      onLostPointerCapture={release}
    >
      <span ref={host} className="door-rig" />
    </button>
  );
}
