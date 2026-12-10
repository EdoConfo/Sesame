/**
 * Line telling the person that a request runs, succeeded or failed.
 */
import { useTranslation } from '../../i18n/context.ts';
import type { RequestOutcome } from './useAdminRequest.ts';

/** Props of {@link RequestStatus}. */
export interface RequestStatusProps {
  readonly busy: boolean;
  readonly outcome: RequestOutcome | null;
}

/**
 * Shows the state of the last request of a form; errors are announced as alerts.
 *
 * @param props - Busy flag and last outcome.
 */
export function RequestStatus({ busy, outcome }: RequestStatusProps) {
  const { t } = useTranslation();
  if (busy) {
    return <p role="status">{t('admin.loading')}</p>;
  }
  if (outcome === null) {
    return null;
  }
  return <p role={outcome.kind === 'error' ? 'alert' : 'status'}>{t(outcome.key)}</p>;
}
