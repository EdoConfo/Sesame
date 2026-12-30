/**
 * Scores and checks of one clip, each score drawn next to the thresholds it is compared with.
 */
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { fill, formatScore } from './format.ts';
import type { ClipAnalysis } from './stepClips.ts';

/** Props of {@link ClipScores}. */
export interface ClipScoresProps {
  readonly analysis: ClipAnalysis;
}

/** One score of the clip and how to read it. */
interface Score {
  readonly key: MessageKey;
  readonly value: number | null;
  readonly thresholds: readonly (number | null)[];
  /** What the score means against its thresholds. */
  readonly notes: readonly MessageKey[];
  /** True only if this clip is enough to have the person rejected. */
  readonly bad?: boolean;
}

/** Explains what the voice on the name decides at once: how many questions are asked. */
function stepUpNote({ voice, t_low, t_high }: ClipAnalysis): MessageKey[] {
  if (voice === null || t_low === null || t_high === null) {
    return [];
  }
  if (voice >= t_high) {
    return ['demo.live.voiceHigh'];
  }
  return [voice < t_low ? 'demo.live.voiceLow' : 'demo.live.voiceBetween'];
}

/** Place of a value on a bar that goes from 0 to 1. */
function percent(value: number): string {
  return `${Math.min(Math.max(value, 0), 1) * 100}%`;
}

/**
 * Shows the scores of a clip, with their thresholds and their meaning, and the result of its check.
 *
 * Voice and stress are judged only at the end, on the mean of the clips, so here they are never
 * marked as failed; a spoof score above its threshold is, because one clip is enough to reject.
 *
 * @param props - The analysis of the clip.
 */
export function ClipScores({ analysis }: ClipScoresProps) {
  const { t, language } = useTranslation();
  const { voice, t_low, t_high, t_voice, spoof, spoof_threshold, stress, stress_threshold } =
    analysis;
  const spoofed = spoof !== null && spoof_threshold !== null && spoof > spoof_threshold;

  if (voice === null && spoof === null && stress === null) {
    return <p>{t(analysis.heard === null ? 'demo.live.takeOnly' : 'demo.live.textOnly')}</p>;
  }

  const scores: Score[] = [
    {
      key: 'demo.voice',
      value: voice,
      thresholds: [t_low, t_high, t_voice],
      notes: ['demo.live.goodHigh', ...stepUpNote(analysis), 'demo.live.voiceMean'],
    },
    {
      key: 'demo.spoof',
      value: spoof,
      thresholds: [spoof_threshold],
      notes: [spoofed ? 'demo.live.spoofHigh' : 'demo.live.spoofLow'],
      bad: spoofed,
    },
    {
      key: 'demo.stress',
      value: stress,
      thresholds: [stress_threshold],
      notes: ['demo.live.stressMean'],
    },
  ];
  const written = (value: number | null) => (value === null ? '' : formatScore(value, language));
  const limits = {
    tLow: written(t_low),
    tHigh: written(t_high),
    tVoice: written(t_voice),
    spoof: written(spoof_threshold),
    stress: written(stress_threshold),
  };
  const checks: (readonly [MessageKey, boolean | null])[] = [
    ['demo.live.answer', analysis.answer_ok],
    ['demo.digits', analysis.digits_ok],
  ];

  return (
    <dl className="scores">
      {checks.map(
        ([key, passed]) =>
          passed !== null && (
            <div key={key}>
              <dt>{t(key)}</dt>
              <dd>{t(passed ? 'demo.live.match' : 'demo.live.noMatch')}</dd>
            </div>
          ),
      )}
      {scores.map(({ key, value, thresholds, notes, bad }) =>
        value === null ? (
          <div key={key}>
            <dt>{t(key)}</dt>
            <dd className="scores-note">{t('demo.live.notComputed')}</dd>
          </div>
        ) : (
          <div key={key} data-bad={bad || undefined}>
            <dt>{t(key)}</dt>
            <dd>{written(value)}</dd>
            <dd className="scores-note">
              <span className="scores-bar" aria-hidden="true">
                <span style={{ width: percent(value) }} />
                {thresholds.map(
                  (threshold, index) =>
                    threshold !== null && <i key={index} style={{ left: percent(threshold) }} />,
                )}
              </span>
              {notes.map((note) => fill(t(note), limits)).join(' ')}
            </dd>
          </div>
        ),
      )}
    </dl>
  );
}
