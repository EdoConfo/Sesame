/**
 * Microphone recorder: start, stop and retry buttons, elapsed time and live Mel spectrogram.
 */
import { useTranslation } from '../../i18n/context.ts';
import { Spectrogram } from './Spectrogram.tsx';
import { useRecorder } from './useRecorder.ts';

/** Props of {@link Recorder}. */
export interface RecorderProps {
  /** Longest clip allowed, in seconds; recording stops by itself when it is reached. */
  readonly maxDurationSeconds: number;
  /** Receives each finished clip, in the format chosen by the browser (usually WebM/Opus). */
  readonly onRecorded: (clip: Blob) => void;
  /** Called when the person discards the recorded clip to record it again. */
  readonly onDiscarded?: () => void;
}

/**
 * Fills `{name}` placeholders of a translated string.
 *
 * @param template - Translated string with placeholders.
 * @param values - Value of each placeholder.
 * @returns The string with every placeholder replaced.
 */
function fill(template: string, values: Readonly<Record<string, string>>): string {
  return template.replace(/\{(\w+)\}/g, (placeholder, name: string) => values[name] ?? placeholder);
}

/**
 * Records one clip from the microphone and gives it to the parent as a Blob.
 *
 * @param props - Maximum length and where to send the clip.
 */
export function Recorder({ maxDurationSeconds, onRecorded, onDiscarded }: RecorderProps) {
  const { t } = useTranslation();
  const recorder = useRecorder({ maxDurationSeconds, onRecorded, onDiscarded });
  const { status } = recorder;

  const messages: string[] = [];
  if (status === 'requesting') {
    messages.push(t('recorder.permissionRequest'));
  } else if (status === 'recording') {
    messages.push(
      fill(t('recorder.recording'), {
        elapsed: Math.floor(recorder.elapsedSeconds).toString(),
        max: maxDurationSeconds.toString(),
      }),
    );
  } else if (status === 'recorded') {
    messages.push(t('recorder.recorded'));
    if (recorder.reachedMaxDuration) {
      messages.push(t('recorder.maxLengthReached'));
    }
  } else if (status === 'denied') {
    messages.push(t('recorder.permissionDenied'));
  } else if (status === 'unavailable') {
    messages.push(t('recorder.unavailable'));
  }
  const isProblem = status === 'denied' || status === 'unavailable';

  return (
    <section>
      <div>
        {status === 'recording' ? (
          <button type="button" onClick={recorder.stop}>
            {t('recorder.stop')}
          </button>
        ) : status === 'recorded' ? (
          <button type="button" onClick={() => void recorder.retry()}>
            {t('recorder.retry')}
          </button>
        ) : (
          <button
            type="button"
            disabled={status === 'requesting'}
            onClick={() => void recorder.start()}
          >
            {t('recorder.start')}
          </button>
        )}
      </div>
      <Spectrogram analyser={recorder.analyser} />
      <div role={isProblem ? 'alert' : 'status'}>
        {messages.map((message) => (
          <p key={message}>{message}</p>
        ))}
      </div>
    </section>
  );
}
