/**
 * Side panel of demo mode: the scores, thresholds and checks behind a decision.
 */
import { useEffect, useState } from 'react';
import type { ApiClient } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { checkResults, type DemoDetails } from './checks.ts';
import { fill, formatScore } from './format.ts';

/** Props of {@link DemoPanel}. */
export interface DemoPanelProps {
  /** Client for the backend API, used to read the step-up thresholds. */
  readonly client: ApiClient;
  /** Demo details returned with the decision. */
  readonly details: DemoDetails;
}

/** Thresholds that decided how many questions were asked, in [0, 1]. */
interface StepUpThresholds {
  readonly tLow: number;
  readonly tHigh: number;
}

/** One line of the panel: a name and its value. */
interface Row {
  readonly key: MessageKey;
  readonly value: string;
}

/**
 * Reads the current step-up thresholds.
 *
 * They are not part of the demo details, so they come from the runtime options, which include
 * any change made in the admin panel.
 *
 * @param client - Client for the backend API.
 * @returns The thresholds, or null when they cannot be read.
 */
async function loadStepUpThresholds(client: ApiClient): Promise<StepUpThresholds | null> {
  try {
    const { data } = await client.GET('/admin/settings');
    return data === undefined
      ? null
      : { tLow: data.thresholds.t_low, tHigh: data.thresholds.t_high };
  } catch {
    // A network failure makes the client throw; the panel then shows the other values only.
    return null;
  }
}

/**
 * Shows the voice score against T_low, T_high and T_voice, the questions, the digits, the
 * coercion signal, the spoof and stress scores against their thresholds and the fused score
 * against T_final, each check marked as passed or failed.
 *
 * @param props - Client and demo details.
 */
export function DemoPanel({ client, details }: DemoPanelProps) {
  const { t, language } = useTranslation();
  const [stepUp, setStepUp] = useState<StepUpThresholds | null>(null);

  useEffect(() => {
    let active = true;
    void loadStepUpThresholds(client).then((loaded) => {
      // Ignore a response arriving after the panel was closed.
      if (active) {
        setStepUp(loaded);
      }
    });
    return () => {
      active = false;
    };
  }, [client]);

  const checks = checkResults(details);
  const score = (value: number) => formatScore(value, language);
  const mark = (passed: boolean) => t(passed ? 'demo.passed' : 'demo.failed');
  const scored = (value: number, passed: boolean) => `${score(value)} (${mark(passed)})`;

  const stepUpRows: Row[] =
    stepUp === null
      ? []
      : [
          { key: 'demo.tLow', value: score(stepUp.tLow) },
          { key: 'demo.tHigh', value: score(stepUp.tHigh) },
        ];
  const rows: Row[] = [
    { key: 'demo.voice', value: scored(details.voice, checks.voice) },
    ...stepUpRows,
    { key: 'demo.tVoice', value: score(details.t_voice) },
    { key: 'demo.digits', value: mark(checks.digits) },
    { key: 'demo.duress', value: t(details.duress ? 'demo.yes' : 'demo.no') },
    { key: 'demo.spoof', value: scored(details.spoof, checks.spoof) },
    { key: 'demo.spoofThreshold', value: score(details.spoof_threshold) },
    { key: 'demo.stress', value: scored(details.stress, checks.stress) },
    { key: 'demo.stressThreshold', value: score(details.stress_threshold) },
    { key: 'demo.fused', value: scored(details.fused, checks.fused) },
    { key: 'demo.tFinal', value: score(details.t_final) },
  ];

  return (
    <aside aria-labelledby="demo-panel-title">
      <h2 id="demo-panel-title">{t('demo.title')}</h2>
      <p>
        {fill(t('demo.questions'), {
          correct: details.answers_ok.toString(),
          asked: details.answers_asked.toString(),
        })}
      </p>
      <dl>
        {rows.map((row) => (
          <div key={row.key}>
            <dt>{t(row.key)}</dt>
            <dd>{row.value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}
