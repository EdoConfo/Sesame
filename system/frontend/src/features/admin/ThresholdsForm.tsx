/**
 * Form adjusting the step-up and decision thresholds until the backend restarts.
 */
import { useId, useState, type FormEvent } from 'react';
import type { ApiClient } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { RequestStatus } from './RequestStatus.tsx';
import {
  thresholdsToInputs,
  validateThresholds,
  type ThresholdInputs,
  type Thresholds,
} from './thresholds.ts';
import { useAdminRequest } from './useAdminRequest.ts';

/** Props of {@link ThresholdsForm}. */
export interface ThresholdsFormProps {
  /** Client used to change the thresholds. */
  readonly client: ApiClient;
  /** Thresholds in use when the panel was loaded. */
  readonly thresholds: Thresholds;
}

/** Label and help text of each field, in the order shown. */
const fields: readonly {
  readonly name: keyof Thresholds;
  readonly label: MessageKey;
  readonly help: MessageKey;
}[] = [
  { name: 't_low', label: 'admin.thresholds.tLow', help: 'admin.thresholds.tLowHelp' },
  { name: 't_high', label: 'admin.thresholds.tHigh', help: 'admin.thresholds.tHighHelp' },
  { name: 't_final', label: 'admin.thresholds.tFinal', help: 'admin.thresholds.tFinalHelp' },
  { name: 't_voice', label: 'admin.thresholds.tVoice', help: 'admin.thresholds.tVoiceHelp' },
];

/**
 * One number field per threshold, checked before anything is sent.
 *
 * The backend keeps runtime changes in memory only, so the form always says that the values are
 * temporary: otherwise a tuned threshold could silently go back to the configuration file.
 *
 * @param props - Client and current thresholds.
 */
export function ThresholdsForm({ client, thresholds }: ThresholdsFormProps) {
  const { t } = useTranslation();
  const idPrefix = useId();
  const request = useAdminRequest();
  const [inputs, setInputs] = useState<ThresholdInputs>(() => thresholdsToInputs(thresholds));

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const validation = validateThresholds(inputs);
    if (!validation.ok) {
      request.setOutcome({ kind: 'error', key: validation.error });
      return;
    }
    void request.run(async () => {
      const result = await client.PUT('/admin/thresholds', {
        body: validation.thresholds,
      });
      if (result.data !== undefined) {
        setInputs(thresholdsToInputs(result.data));
      }
      return result;
    });
  };

  return (
    <section>
      <h2>{t('admin.thresholds.title')}</h2>
      <p>{t('admin.thresholds.temporary')}</p>
      <form noValidate onSubmit={onSubmit}>
        {fields.map(({ name, label, help }) => {
          const inputId = `${idPrefix}-${name}`;
          const helpId = `${inputId}-help`;
          return (
            <div key={name}>
              <label htmlFor={inputId}>{t(label)}</label>
              <input
                id={inputId}
                type="number"
                step="any"
                inputMode="decimal"
                aria-describedby={helpId}
                value={inputs[name]}
                disabled={request.busy}
                onChange={(event) => setInputs({ ...inputs, [name]: event.target.value })}
              />
              <small id={helpId}>{t(help)}</small>
            </div>
          );
        })}
        <button type="submit" disabled={request.busy}>
          {t('admin.thresholds.save')}
        </button>
      </form>
      <RequestStatus busy={request.busy} outcome={request.outcome} />
    </section>
  );
}
