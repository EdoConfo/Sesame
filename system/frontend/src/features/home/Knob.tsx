/**
 * Round button with a symbol: beside the door, under the text, or alone at the bottom of the home.
 */
import type { ReactNode } from 'react';

/** Props of {@link Knob}. */
export interface KnobProps {
  /** Where the button is; the one at the bottom shows its symbol alone. */
  readonly side: 'left' | 'middle' | 'right' | 'bottom';
  /** Name of the button, already translated. */
  readonly label: string;
  /** Whether this is the main thing to do now, shown in the strongest colours. */
  readonly strong?: boolean;
  /** Called when the button is pressed. */
  readonly onPress: () => void;
  /** The symbol. */
  readonly children: ReactNode;
}

/**
 * Shows a round button, with its name written beside it unless it is at the bottom.
 *
 * @param props - Place, name, symbol and action.
 */
export function Knob({ side, label, strong = false, onPress, children }: KnobProps) {
  const alone = side === 'bottom';
  return (
    <button
      type="button"
      className="knob"
      title={alone ? label : undefined}
      aria-label={alone ? label : undefined}
      data-side={side}
      data-strong={strong || undefined}
      onClick={(event) => {
        // After a click with the mouse the space bar must go back to the door.
        if (event.detail > 0) {
          event.currentTarget.blur();
        }
        onPress();
      }}
    >
      {children}
      {!alone && <span className="knob-label">{label}</span>}
    </button>
  );
}
