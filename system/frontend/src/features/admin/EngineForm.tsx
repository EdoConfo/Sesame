/**
 * Form switching the Whisper engine among those the backend can run.
 */
import { useId, useState, type FormEvent } from 'react';
import type { ApiClient, components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import { RequestStatus } from './RequestStatus.tsx';
import { useAdminRequest } from './useAdminRequest.ts';

/** A Whisper engine as named by the API. */
export type AsrEngine = components['schemas']['AsrEngineRequest']['engine'];

/** Props of {@link EngineForm}. */
export interface EngineFormProps {
  /** Client used to switch the engine. */
  readonly client: ApiClient;
  /** Engine in use when the panel was loaded. */
  readonly engine: AsrEngine;
  /** Engines that can run on the backend machine, as returned by the API. */
  readonly availableEngines: readonly AsrEngine[];
}

/**
 * Lets the person pick an engine and switch to it.
 *
 * The options come from the API rather than from a fixed list, because `mlx_whisper` exists only
 * on Apple Silicon and offering it elsewhere would only lead to an error.
 *
 * @param props - Client, current engine and the engines available.
 */
export function EngineForm({ client, engine, availableEngines }: EngineFormProps) {
  const { t } = useTranslation();
  const selectId = useId();
  const request = useAdminRequest();
  const [options, setOptions] = useState<readonly AsrEngine[]>(availableEngines);
  const [selected, setSelected] = useState<AsrEngine>(engine);

  const onChange = (value: string) => {
    const match = options.find((option) => option === value);
    if (match !== undefined) {
      setSelected(match);
    }
  };

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void request.run(async () => {
      const result = await client.PUT('/admin/asr-engine', {
        body: { engine: selected },
      });
      if (result.data !== undefined) {
        setOptions(result.data.available_engines);
        setSelected(result.data.engine);
      }
      return result;
    });
  };

  return (
    <section>
      <h2>{t('admin.engine.title')}</h2>
      <form onSubmit={onSubmit}>
        <label htmlFor={selectId}>{t('admin.engine.label')}</label>
        <select
          id={selectId}
          value={selected}
          disabled={request.busy}
          onChange={(event) => onChange(event.target.value)}
        >
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
        <button type="submit" disabled={request.busy}>
          {t('admin.engine.save')}
        </button>
      </form>
      <RequestStatus busy={request.busy} outcome={request.outcome} />
    </section>
  );
}
