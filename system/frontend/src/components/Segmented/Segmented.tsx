/**
 * Choice between a few options, with a thumb that runs under the chosen one.
 */
import { useId, type CSSProperties } from 'react';

/** Props of {@link Segmented}. */
export interface SegmentedProps<T extends string> {
  /** Name of the choice, already translated. */
  readonly label: string;
  /** Hides the label from sight, when the text around already says it. */
  readonly quiet?: boolean;
  /** Option chosen now. */
  readonly value: T;
  /** Every option, in the order shown, with its translated text. */
  readonly options: readonly { readonly value: T; readonly label: string }[];
  /** Called with the option just chosen. */
  readonly onChange: (value: T) => void;
}

/**
 * Shows the options side by side. They are radio buttons, so the arrow keys work as usual.
 *
 * @param props - The options, the chosen one and the handler of a new choice.
 */
export function Segmented<T extends string>({
  label,
  quiet = false,
  value,
  options,
  onChange,
}: SegmentedProps<T>) {
  const groupName = useId();
  // Read by the style sheet to place the thumb.
  const thumb = {
    '--count': options.length,
    '--index': options.findIndex((option) => option.value === value),
  } as CSSProperties;

  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {!quiet && <span aria-hidden="true">{label}</span>}
      <div style={thumb}>
        {options.map((option) => (
          <label key={option.value}>
            <input
              type="radio"
              name={groupName}
              checked={option.value === value}
              onChange={() => onChange(option.value)}
            />
            <span>{option.label}</span>
          </label>
        ))}
      </div>
    </div>
  );
}
