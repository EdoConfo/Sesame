/**
 * Question asked after a demo access: who was really speaking.
 */
import { useState } from 'react';
import type { ApiClient } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { labelChoiceKey, labelChoices, trueLabelOf, type LabelChoice } from './labels.ts';

/** Props of {@link LabelForm}. */
export interface LabelFormProps {
  /** Client for the backend API. */
  readonly client: ApiClient;
  /** Session whose attempt is labelled, as returned by `POST /sessions`. */
  readonly sessionId: string;
}

/** Where the sending of the label stands. */
type SendState = 'idle' | 'sending' | 'saved' | 'failed';

/** Message shown for each state, if any. */
const stateMessages: Readonly<Record<SendState, MessageKey | null>> = {
  idle: null,
  sending: 'demo.label.loading',
  saved: 'demo.label.saved',
  failed: 'demo.label.error',
};

/**
 * Asks the operator who was really speaking and stores the answer on the attempt.
 *
 * The label lets FAR, FRR and EER be computed from live accesses. Sending again replaces the
 * label, so a wrong choice can be corrected while the session lasts.
 *
 * @param props - Client and session to label.
 */
export function LabelForm({ client, sessionId }: LabelFormProps) {
  const { t } = useTranslation();
  const [choice, setChoice] = useState<LabelChoice | null>(null);
  const [state, setState] = useState<SendState>('idle');
  const message = stateMessages[state];

  const send = async (picked: LabelChoice) => {
    setState('sending');
    try {
      const { error } = await client.POST('/sessions/{session_id}/label', {
        params: { path: { session_id: sessionId } },
        body: { true_label: trueLabelOf(picked) },
      });
      setState(error === undefined ? 'saved' : 'failed');
    } catch {
      // A network failure makes the client throw instead of returning an error body.
      setState('failed');
    }
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (choice !== null) {
          void send(choice);
        }
      }}
    >
      <fieldset disabled={state === 'sending'}>
        <legend>{t('demo.label.question')}</legend>
        {labelChoices.map((item) => (
          <label key={item}>
            <input
              type="radio"
              name="true-label"
              value={item}
              checked={choice === item}
              onChange={() => {
                setChoice(item);
                setState('idle');
              }}
            />
            {t(labelChoiceKey(item))}
          </label>
        ))}
        <button type="submit" disabled={choice === null}>
          {t('demo.label.send')}
        </button>
      </fieldset>
      {message !== null && <p role={state === 'failed' ? 'alert' : 'status'}>{t(message)}</p>}
    </form>
  );
}
