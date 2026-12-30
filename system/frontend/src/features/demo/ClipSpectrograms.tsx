/**
 * Section of the demo analysis with the spectrogram of every clip of an access.
 */
import { useTranslation } from '../../i18n/context.ts';
import { ClipSpectrogram } from './ClipSpectrogram.tsx';
import { fill } from './format.ts';

/** A clip and the step of the verification it was recorded for. */
export interface StepClip {
  readonly step: 'name' | 'question' | 'digits';
  readonly clip: Blob;
}

/** Props of {@link ClipSpectrograms}. */
export interface ClipSpectrogramsProps {
  /** Clips of the access, in the order they were recorded. */
  readonly clips: readonly StepClip[];
}

/**
 * Shows one spectrogram for each clip, with the name of its step; the questions are numbered.
 *
 * @param props - The clips of the access.
 */
export function ClipSpectrograms({ clips }: ClipSpectrogramsProps) {
  const { t } = useTranslation();
  const questions = clips.filter(({ step }) => step === 'question');

  return (
    <section className="clips" aria-labelledby="demo-clips-title">
      <h2 id="demo-clips-title">{t('demo.clips.title')}</h2>
      <p>{t('demo.clips.help')}</p>
      <div className="clips-list">
        {clips.map((item, index) => (
          <ClipSpectrogram
            key={index}
            clip={item.clip}
            label={fill(t(`demo.clips.${item.step}`), {
              number: (questions.indexOf(item) + 1).toString(),
            })}
          />
        ))}
      </div>
    </section>
  );
}
