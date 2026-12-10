/**
 * State shared by the admin forms: whether a request runs and how the last one ended.
 */
import { useCallback, useState } from 'react';
import type { MessageKey } from '../../i18n/en.ts';
import { errorMessageKey } from './messages.ts';

/** How the last request ended, as a dictionary key to show. */
export interface RequestOutcome {
  readonly kind: 'success' | 'error';
  readonly key: MessageKey;
}

/** What {@link useAdminRequest} gives to a form. */
export interface AdminRequest {
  /** True while a request is running; forms disable their controls meanwhile. */
  readonly busy: boolean;
  /** Result of the last request, or null before the first one. */
  readonly outcome: RequestOutcome | null;
  /** Shows a message without sending anything, e.g. a validation error. */
  readonly setOutcome: (outcome: RequestOutcome | null) => void;
  /**
   * Runs a request and records its outcome.
   *
   * @param send - Sends the request and returns the error body, or undefined on success.
   * @returns True when the request succeeded.
   */
  readonly run: (send: () => Promise<unknown>) => Promise<boolean>;
}

/**
 * Tracks one admin request at a time.
 *
 * @returns The busy flag, the last outcome and a function running a request.
 */
export function useAdminRequest(): AdminRequest {
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<RequestOutcome | null>(null);

  const run = useCallback(async (send: () => Promise<unknown>) => {
    setBusy(true);
    setOutcome(null);
    try {
      const error = await send();
      if (error === undefined) {
        setOutcome({ kind: 'success', key: 'admin.saved' });
        return true;
      }
      setOutcome({ kind: 'error', key: errorMessageKey(error) });
    } catch (thrown) {
      // A network failure makes the client throw instead of returning an error body.
      setOutcome({ kind: 'error', key: errorMessageKey(thrown) });
    } finally {
      setBusy(false);
    }
    return false;
  }, []);

  return { busy, outcome, setOutcome, run };
}
