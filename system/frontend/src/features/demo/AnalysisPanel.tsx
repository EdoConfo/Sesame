/**
 * Side panel of the admin that tells, clip by clip, what the system heard and how it judged it.
 */
import { useEffect, type RefObject } from 'react';
import type { ApiClient, components } from '../../api/client.ts';
import { ScrollArea } from '../../components/ScrollArea/ScrollArea.tsx';
import { useTranslation } from '../../i18n/context.ts';
import { ClipScores } from './ClipScores.tsx';
import { ClipSpectrogram } from './ClipSpectrogram.tsx';
import { fill } from './format.ts';
import { isTestModel, modelName } from './models.ts';
import { clipLabel, type StepClip } from './stepClips.ts';
import { useSystemSettings } from './useSystemSettings.ts';

/** Props of {@link AnalysisPanel}. */
export interface AnalysisPanelProps {
  /** Client for the backend API, used for the models in use and the demo mode. */
  readonly client: ApiClient;
  /** Clips taken by the server, from the oldest to the latest. */
  readonly clips: readonly StepClip[];
  /** True while the preferences cover the panel, which then ignores the keyboard. */
  readonly covered: boolean;
  /** The title, which takes the focus when the panel is opened with the keyboard. */
  readonly title: RefObject<HTMLHeadingElement | null>;
  readonly onClose: () => void;
}

/** The models, in the order they are listed. */
const modelKinds = [
  'asr',
  'speaker',
  'antispoof',
  'prosody',
] as const satisfies readonly (keyof components['schemas']['ModelNamesResponse'])[];

/**
 * Lists the clips from the latest, with the text heard, the scores and the spectrogram of each,
 * and the models that made them.
 *
 * It is not a modal: the door beside it goes on working, space bar included. Nothing is kept here:
 * the clips belong to the access or the enrollment on the screen, and go away with it.
 *
 * @param props - Client, clips and how to close the panel.
 */
export function AnalysisPanel({ client, clips, covered, title, onClose }: AnalysisPanelProps) {
  const { t } = useTranslation();
  const { settings, failed, busy, turnOn } = useSystemSettings(
    client,
    covered,
    clips.at(-1)?.clip ?? null,
  );
  const off = settings?.demo_mode === false;
  // A clip taken with the demo mode off has nothing to tell. The latest is the first to be read.
  const analysed = off ? [] : clips.filter(({ analysis }) => analysis !== null).reverse();

  useEffect(() => {
    if (covered) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [covered, onClose]);

  return (
    <aside className="drawer" aria-labelledby="analysis-title">
      <ScrollArea className="analysis">
        <header>
          <h2 id="analysis-title" ref={title} tabIndex={-1}>
            {t('demo.live.title')}
          </h2>
          <button
            type="button"
            className="drawer-close"
            aria-label={t('demo.live.close')}
            onClick={(event) => {
              // After a click with the mouse the space bar must go back to the door.
              if (event.detail > 0) {
                event.currentTarget.blur();
              }
              onClose();
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </header>
        {failed && <p role="alert">{t('admin.error.generic')}</p>}
        {off && (
          <section>
            <p>{t('demo.live.off')}</p>
            <button
              type="button"
              disabled={busy}
              onClick={(event) => {
                // The button goes away: the focus stays in the panel only for the keyboard.
                if (event.detail > 0) {
                  event.currentTarget.blur();
                } else {
                  title.current?.focus({ preventScroll: true });
                }
                void turnOn();
              }}
            >
              {t('demo.live.turnOn')}
            </button>
          </section>
        )}
        {!off && analysed.length === 0 && <p>{t('demo.live.empty')}</p>}
        {analysed.map((item) => {
          const label = clipLabel(item, t);
          return (
            <article key={`${item.step}-${item.number}`} aria-label={label}>
              <h3>{label}</h3>
              {item.analysis !== null && (
                <>
                  {item.analysis.heard !== null && (
                    <p className="analysis-heard">
                      <span>{t('demo.live.heard')}</span>
                      <q>{item.analysis.heard}</q>
                    </p>
                  )}
                  <ClipScores analysis={item.analysis} />
                </>
              )}
              <ClipSpectrogram clip={item.clip} label={t('demo.live.spectrogram')} />
            </article>
          );
        })}
        {analysed.length > 0 && <p className="analysis-help">{t('demo.clips.help')}</p>}
        {settings !== null && (
          <section>
            <h3>{t('demo.live.models')}</h3>
            <dl className="models">
              {modelKinds.map((kind) => {
                const id = settings.models[kind];
                return (
                  <div key={kind}>
                    <dt>{t(`demo.model.${kind}`)}</dt>
                    <dd>
                      {isTestModel(id) ? fill(t('demo.model.test'), { model: id }) : modelName(id)}
                    </dd>
                    <dd className="scores-note">{t(`demo.model.${kind}Help`)}</dd>
                  </div>
                );
              })}
            </dl>
          </section>
        )}
      </ScrollArea>
    </aside>
  );
}
