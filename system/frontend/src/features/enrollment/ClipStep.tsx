/**
 * One recording to upload: a prompt, the microphone recorder and the button sending the clip.
 */
import { useState, type ReactNode } from 'react';
import { Recorder } from '../../components/Recorder/index.ts';
import { useTranslation } from '../../i18n/context.ts';

/**
 * Longest clip the recorder accepts, in seconds.
 *
 * It matches the default `audio.max_clip_s` of the backend, which refuses longer clips.
 */
// TODO(#203): read the limit from the API once it returns it.
const maxClipSeconds = 30;

/** Props of {@link ClipStep}. */
export interface ClipStepProps {
  /** What to say or answer, shown above the recorder. */
  readonly prompt: ReactNode;
  /** True while the clip is being uploaded; the buttons are disabled meanwhile. */
  readonly busy: boolean;
  /** Uploads the recorded clip. */
  readonly onSubmit: (clip: Blob) => void;
  /** Goes back to the previous screen; no Back button is shown when missing. */
  readonly onBack?: () => void;
}

/**
 * Records one clip and sends it when the person presses Next.
 *
 * The parent gives each recording its own `key`, so the recorder starts empty again after an
 * accepted upload; after a refused one the clip is kept until the person records it again.
 *
 * @param props - Prompt, busy flag and actions.
 */
export function ClipStep({ prompt, busy, onSubmit, onBack }: ClipStepProps) {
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
      <div>
        {onBack !== undefined && (
          <button type="button" disabled={busy} onClick={onBack}>
            {t('enrollment.back')}
          </button>
        )}
        <button
          type="button"
          disabled={busy || clip === null}
          onClick={() => {
            if (clip !== null) {
              onSubmit(clip);
            }
          }}
        >
          {t('enrollment.next')}
        </button>
      </div>
    </section>
  );
}
