/**
 * Switch turning demo mode on or off.
 */
import { useId, useState } from 'react';
import type { ApiClient } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import { RequestStatus } from './RequestStatus.tsx';
import { useAdminRequest } from './useAdminRequest.ts';

/** Props of {@link DemoModeForm}. */
export interface DemoModeFormProps {
  /** Client used to change demo mode. */
  readonly client: ApiClient;
  /** Whether demo mode was on when the panel was loaded. */
  readonly enabled: boolean;
}

/**
 * Two radio buttons, On and Off, applied as soon as one is chosen.
 *
 * The shown choice changes only once the backend confirms it, so it never claims a state the
 * server is not in.
 *
 * @param props - Client and current state.
 */
export function DemoModeForm({ client, enabled }: DemoModeFormProps) {
  const { t } = useTranslation();
  const groupName = useId();
  const request = useAdminRequest();
  const [current, setCurrent] = useState(enabled);

  const choose = (next: boolean) => {
    if (next === current) {
      return;
    }
    void request.run(async () => {
      const result = await client.PUT('/admin/demo-mode', { body: { enabled: next } });
      if (result.data !== undefined) {
        setCurrent(result.data.enabled);
      }
      return result;
    });
  };

  return (
    <section>
      <fieldset disabled={request.busy}>
        <legend>{t('admin.demo.title')}</legend>
        <label>
          <input type="radio" name={groupName} checked={current} onChange={() => choose(true)} />
          {t('admin.demo.on')}
        </label>
        <label>
          <input type="radio" name={groupName} checked={!current} onChange={() => choose(false)} />
          {t('admin.demo.off')}
        </label>
      </fieldset>
      <RequestStatus busy={request.busy} outcome={request.outcome} />
    </section>
  );
}
