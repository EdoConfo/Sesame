/**
 * Choice of the animations and of the shape of the logo, shown at once on a small door.
 */
import { useId, useState } from 'react';
import {
  choices,
  decorations,
  defaultLook,
  look,
  ranges,
  type Look,
  type Moment,
  type Range,
} from '../components/Door/look.ts';
import { currentTheme } from '../features/preferences/preferences.ts';
import { CopyButton } from './CopyButton.tsx';
import { DoorSample, type DoorSampleProps } from './DoorSample.tsx';
import { logoSvg } from './logoSvg.ts';
import { chooseLook, currentColours } from './storage.ts';
import { useTexts, type TextKey } from './texts.ts';

const moments = Object.keys(choices) as Moment[];
const measures = Object.keys(ranges) as Range[];

/** How the value of each measure is written. */
const written: Readonly<Record<Range, (value: number) => string>> = {
  bend: (value) => value.toFixed(2),
  rotation: (value) => `${value}°`,
  depth: (value) => `${Number((value * 100).toFixed(1))}%`,
};

/** Width and height of the copied logo, in pixels. */
const copiedSize = 512;

/** Draws the logo in the colours that the page has now. */
function currentLogo(): string {
  const { light, dark } = currentColours();
  return currentTheme() === 'light'
    ? logoSvg(copiedSize, dark, light)
    : logoSvg(copiedSize, light, dark);
}

/**
 * Shows the settings of the logo, which change every door on screen at once.
 */
export function LogoForm() {
  const t = useTexts();
  const id = useId();
  const [chosen, setChosen] = useState<Look>(() => ({ ...look }));
  const [play, setPlay] = useState<DoorSampleProps['play']>(null);

  const change = (next: Partial<Look>) => {
    chooseLook(next);
    setChosen({ ...look });
  };

  return (
    <section aria-labelledby={id}>
      <h2 id={id}>{t('logo.title')}</h2>
      <DoorSample play={play} />
      <h3>{t('animations.title')}</h3>
      {moments.map((moment) => (
        <div key={moment} className="setting">
          <label htmlFor={`${id}-${moment}`}>{t(`animations.${moment}`)}</label>
          <select
            id={`${id}-${moment}`}
            value={chosen[moment]}
            onChange={(event) => {
              change({ [moment]: event.target.value });
              setPlay({ moment });
            }}
          >
            {choices[moment].map((choice) => (
              <option key={choice} value={choice}>
                {t(`animations.${moment}.${choice}` as TextKey)}
              </option>
            ))}
          </select>
          <button
            type="button"
            aria-label={`${t('animations.play')}: ${t(`animations.${moment}`)}`}
            onClick={() => setPlay({ moment })}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M4 2l10 6-10 6z" />
            </svg>
          </button>
        </div>
      ))}
      <h3>{t('logo.shape')}</h3>
      {measures.map((name) => {
        const [smallest, largest, step] = ranges[name];
        return (
          <div key={name} className="setting">
            <label htmlFor={`${id}-${name}`}>{t(`logo.${name}`)}</label>
            <input
              id={`${id}-${name}`}
              type="range"
              min={smallest}
              max={largest}
              step={step}
              value={chosen[name]}
              onChange={(event) => change({ [name]: Number(event.target.value) })}
            />
            <output htmlFor={`${id}-${name}`}>{written[name](chosen[name])}</output>
          </div>
        );
      })}
      <div className="setting">
        <label htmlFor={`${id}-deco`}>{t('logo.deco')}</label>
        <select
          id={`${id}-deco`}
          value={chosen.deco}
          onChange={(event) => change({ deco: event.target.value as Look['deco'] })}
        >
          {decorations.map((deco) => (
            <option key={deco} value={deco}>
              {t(`logo.deco.${deco}`)}
            </option>
          ))}
        </select>
      </div>
      {(['solid', 'secondDoor'] as const).map((name) => (
        <label key={name} className="setting-check">
          <input
            type="checkbox"
            checked={chosen[name]}
            onChange={(event) => change({ [name]: event.target.checked })}
          />
          {t(`logo.${name}`)}
        </label>
      ))}
      <div className="setting-buttons">
        <CopyButton textKey="logo.copy" content={currentLogo} />
        <button type="button" onClick={() => change(defaultLook)}>
          {t('reset')}
        </button>
      </div>
    </section>
  );
}
