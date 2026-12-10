/**
 * One recording to upload: a prompt, the microphone recorder and the button sending the clip.
 */
import { useState, type ReactNode } from 'react';
import { Recorder } from '../../components/Recorder/index.ts';
import { useTranslation } from '../../i18n/context.ts';

/** Props of {@link ClipStep}. */
export interface ClipStepProps {
  /** What to say, shown above the recorder. */
  readonly prompt: ReactNode;
  /** Longest clip the session accepts, in seconds, as returned when it started. */
  readonly maxClipSeconds: number;
  /** True while the clip is being uploaded; the button is disabled meanwhile. */
  readonly busy: boolean;
  /** Uploads the recorded clip. */
  readonly onSubmit: (clip: Blob) => void;
}

/**
 * Records one clip and sends it when the person presses Next.
 *
 * The parent gives each recording its own `key`, so the recorder starts empty again after an
 * accepted upload; after a refused one the clip is kept until the person records it again.
 *
 * @param props - Prompt, clip limit, busy flag and action.
 */
export function ClipStep({ prompt, maxClipSeconds, busy, onSubmit }: ClipStepProps) {
  const { t } = useTranslation();
  const [clip, setClip] = useState<Blob | null>(null);

  return (
    <section>
      {prompt}
      <Recorder
        maxDurationSeconds={maxClipSeconds}
        onRecorded={setClip}
        onDiscarded={() => setClip(null)}
      />
      <button
        type="button"
        disabled={busy || clip === null}
        onClick={() => {
          if (clip !== null) {
            onSubmit(clip);
          }
        }}
      >
        {t('verification.next')}
      </button>
    </section>
  );
}
