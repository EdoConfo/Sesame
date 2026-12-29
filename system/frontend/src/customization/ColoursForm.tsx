/**
 * Choice of the four colours, applied at once to the whole app.
 */
import { useId, useState } from 'react';
import {
  colourNames,
  contrast,
  defaultColours,
  goodContrast,
  isColour,
  isReadable,
  presets,
  type ColourName,
  type Colours,
} from './colours.ts';
import { CopyButton } from './CopyButton.tsx';
import { chooseColours, currentColours } from './storage.ts';
import { useTexts } from './texts.ts';

/**
 * Shows the ready palettes, the code of each colour and the contrast between them.
 *
 * A light and a dark colour too similar are refused, because these settings could not be read any
 * more to put them right.
 */
export function ColoursForm() {
  const t = useTexts();
  const id = useId();
  const [colours, setColours] = useState<Colours>(currentColours);
  /** Codes being typed that are not in use: incomplete, or refused. */
  const [typed, setTyped] = useState<Partial<Colours>>({});
  const [refused, setRefused] = useState(false);

  /** Applies some colours and tells whether they were accepted. */
  const change = (next: Partial<Colours>): boolean => {
    const all = { ...colours, ...next };
    const accepted = isReadable(all);
    setRefused(!accepted);
    if (accepted) {
      setColours(all);
      chooseColours(all);
    }
    return accepted;
  };

  const write = (name: ColourName, text: string) => {
    const code = `#${text.trim().replace(/^#/, '')}`.toUpperCase();
    const accepted = isColour(code) && change({ [name]: code });
    setTyped({ ...typed, [name]: accepted ? undefined : text });
  };

  const forgetTyped = () => {
    setTyped({});
    setRefused(false);
  };

  const preset = presets.find((one) =>
    (['light', 'dark', 'accent'] as const).every((name) => one.colours[name] === colours[name]),
  );
  const pairs = [
    ['colours.text', colours.light],
    ['colours.marks', colours.accent],
  ] as const;

  return (
    <section aria-labelledby={id}>
      <h2 id={id}>{t('colours.title')}</h2>
      <div className="setting">
        <label htmlFor={`${id}-preset`}>{t('colours.preset')}</label>
        <select
          id={`${id}-preset`}
          value={preset?.id ?? ''}
          onChange={(event) => {
            const chosen = presets.find((one) => one.id === event.target.value);
            if (chosen !== undefined) {
              setTyped({});
              change(chosen.colours);
            }
          }}
        >
          {preset === undefined && <option value="">{t('colours.custom')}</option>}
          {presets.map((one) => (
            <option key={one.id} value={one.id}>
              {t(`colours.preset.${one.id}`)}
            </option>
          ))}
        </select>
      </div>
      <div className="colours">
        {colourNames.map((name) => (
          <div key={name}>
            <input
              type="color"
              aria-label={t(`colours.${name}`)}
              value={colours[name].toLowerCase()}
              onChange={(event) => write(name, event.target.value)}
              onBlur={forgetTyped}
            />
            <label htmlFor={`${id}-${name}`}>{t(`colours.${name}`)}</label>
            <input
              id={`${id}-${name}`}
              type="text"
              maxLength={7}
              spellCheck={false}
              value={typed[name] ?? colours[name]}
              aria-invalid={typed[name] !== undefined}
              onChange={(event) => write(name, event.target.value)}
              onBlur={forgetTyped}
            />
          </div>
        ))}
      </div>
      {refused && <p role="alert">{t('colours.refused')}</p>}
      <dl>
        {pairs.map(([key, colour]) => {
          const value = contrast(colour, colours.dark);
          const verdict = t(value >= goodContrast ? 'colours.good' : 'colours.low');
          return (
            <div key={key}>
              <dt>{t(key)}</dt>
              <dd>{`${value.toFixed(1)}:1 ${verdict}`}</dd>
            </div>
          );
        })}
      </dl>
      <div className="setting-buttons">
        <CopyButton
          textKey="colours.copy"
          content={() =>
            colourNames.map((name) => `${t(`colours.${name}`)}: ${colours[name]}`).join('\n')
          }
        />
        <button
          type="button"
          onClick={() => {
            setTyped({});
            change(defaultColours);
          }}
        >
          {t('reset')}
        </button>
      </div>
    </section>
  );
}
