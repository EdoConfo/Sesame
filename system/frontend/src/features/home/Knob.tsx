/**
 * Round button with a symbol: beside the door, under the text, or alone at the bottom or in a corner of
 * the home.
 */
import type { ReactNode, Ref } from 'react';

/** Props of {@link Knob}. */
export interface KnobProps {
  /** Where the button is; those at the bottom and in the corner show their symbol alone. */
  readonly side: 'left' | 'middle' | 'right' | 'bottom' | 'corner';
  /** Name of the button, already translated. */
  readonly label: string;
  /** Whether this is the main thing to do now, shown in the strongest colours. */
  readonly strong?: boolean;
  /** Whether what the button opens is open; omitted if it opens nothing that stays beside it. */
  readonly expanded?: boolean;
  readonly ref?: Ref<HTMLButtonElement>;
  /** Called when the button is pressed. */
  readonly onPress: () => void;
  /** The symbol. */
  readonly children: ReactNode;
}

/**
 * Shows a round button, with its name written beside it unless its symbol is
 * alone.
 *
 * @param props - Place, name, symbol and action.
 */
export function Knob({ side, label, strong = false, expanded, ref, onPress, children }: KnobProps) {
  const alone = side === 'bottom' || side === 'corner';
  return (
    <button
      ref={ref}
      type="button"
      className="knob"
      title={alone ? label : undefined}
      aria-label={alone ? label : undefined}
      aria-expanded={expanded}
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
