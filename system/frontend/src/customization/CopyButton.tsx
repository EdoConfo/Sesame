/**
 * Button that copies a text and says for a moment whether it worked.
 */
import { useEffect, useState } from 'react';
import { useTexts, type TextKey } from './texts.ts';

/** How long the outcome stays on the button, in milliseconds. */
const outcomeMs = 1500;

/** Props of {@link CopyButton}. */
export interface CopyButtonProps {
  /** Name of the text on the button. */
  readonly textKey: TextKey;
  /** Returns what to copy, when the button is pressed. */
  readonly content: () => string;
}

/**
 * Shows the button.
 *
 * @param props - Text of the button and what it copies.
 */
export function CopyButton({ textKey, content }: CopyButtonProps) {
  const t = useTexts();
  const [outcome, setOutcome] = useState<TextKey | null>(null);

  useEffect(() => {
    if (outcome === null) {
      return;
    }
    const timer = setTimeout(() => setOutcome(null), outcomeMs);
    return () => clearTimeout(timer);
  }, [outcome]);

  const copy = async () => {
    try {
      // Refused without permission, and missing when the page is not served from a safe address.
      await navigator.clipboard.writeText(content());
      setOutcome('copied');
    } catch {
      setOutcome('copy.failed');
    }
  };

  return (
    <button type="button" onClick={() => void copy()}>
      {t(outcome ?? textKey)}
    </button>
  );
}
