/**
 * The only screen of a verification: the vault door, always at the centre, is held to speak.
 */
import { useState } from 'react';
import type { ApiClient } from '../../api/client.ts';
import { Door } from '../../components/Door/Door.tsx';
import type { DoorMode } from '../../components/Door/engine.ts';
import { useHoldToRecord } from '../../components/Door/useHoldToRecord.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { DemoPanel, LabelForm } from '../demo/index.ts';
import { wantsOpening } from '../preferences/index.ts';
import { Countdown } from '../verification/index.ts';
import { Knob } from './Knob.tsx';
import { useHearing } from './useHearing.ts';
import { useVerification } from './useVerification.ts';

/** Props of {@link Home}. */
export interface HomeProps {
  /** Client for the backend API. */
  readonly client: ApiClient;
  /** True for the interface of the admin, which also has the enrollment and the demo analysis. */
  readonly admin: boolean;
  /** True while the preferences cover the home, which then ignores the space bar. */
  readonly covered: boolean;
  /** Opens the preferences. */
  readonly onPreferences: () => void;
  /** Opens the enrollment. */
  readonly onEnrollment: () => void;
}

/** Tells whether the page is used with a finger: a phone has no space bar to mention. */
function isTouchScreen(): boolean {
  return window.matchMedia('(hover: none) and (pointer: coarse)').matches;
}

/**
 * Guides a person through a verification without ever leaving the door.
 *
 * Only the end tells the outcome, and a silent alarm looks exactly like an access: a person forced
 * to authenticate must not let the attacker see that it was raised.
 *
 * @param props - Client, interface shown and how to reach the other screens.
 */
export function Home({ client, admin, covered, onPreferences, onEnrollment }: HomeProps) {
  const { t, language } = useTranslation();
  const [touch] = useState(isTouchScreen);
  const [leaves, setLeaves] = useState<'intro' | 'shut' | 'closing'>('intro');
  const verification = useVerification(client, language);
  const { phase, busy, received, granted } = verification;
  const result = phase === 'result';
  const shut = leaves === 'shut';
  const speaking = shut && !result && phase !== 'stuck';
  const canSpeak = speaking && !busy;
  const recorder = useHoldToRecord({
    maxDurationSeconds: verification.maxClipSeconds,
    enabled: canSpeak && !covered,
    ready: !covered && !result,
    onClip: (clip) => void verification.send(clip),
    onStart: verification.clearError,
  });
  const listening = recorder.status === 'recording';
  const heard = useHearing(recorder.analyser);
  const free = shut && !listening && !busy;
  const atRest = free && verification.atRest;
  // The scores also tell a silent alarm: they are never shown to a user.
  const demo = admin && result ? verification.demo : null;

  let doorMode: DoorMode = 'idle';
  if (leaves === 'intro') {
    doorMode = 'intro';
  } else if (result) {
    doorMode = granted ? 'granted' : 'denied';
  } else if (listening) {
    doorMode = 'recording';
  } else if (received) {
    doorMode = 'received';
  } else if (busy) {
    doorMode = 'waiting';
  }

  let message: MessageKey | null = null;
  if (result) {
    message = granted ? 'verification.result.accepted' : 'verification.result.rejected';
  } else if (received) {
    message = 'door.received';
  } else if (busy) {
    message = 'verification.loading';
  } else if (listening) {
    message = heard ? 'door.listening' : 'door.silence';
  } else if (recorder.status === 'requesting') {
    message = 'recorder.permissionRequest';
  } else if (speaking && recorder.refused === 'short') {
    message = 'door.holdLonger';
  } else if (speaking && phase === 'name') {
    message = touch ? 'door.holdNameTouch' : 'door.holdName';
  } else if (speaking) {
    message = touch ? 'door.holdTouch' : 'door.hold';
  }

  let problem: MessageKey | null = verification.error;
  if (recorder.status === 'denied') {
    problem = 'recorder.permissionDenied';
  } else if (recorder.status === 'unavailable') {
    problem = 'recorder.unavailable';
  } else if (speaking && recorder.refused === 'silent') {
    problem = 'door.unheard';
  }

  const restart = () => {
    // The leaves are open only after an access: until they shut the door cannot be used.
    if (granted) {
      setLeaves('closing');
    }
    verification.reset();
  };

  return (
    <section
      className="home"
      data-rest={verification.atRest || undefined}
      data-phase={shut ? phase : leaves}
      data-demo={demo !== null || undefined}
      inert={covered}
    >
      <div className="home-brand">
        <h1>{t('app.title')}</h1>
        {admin && <p>{t('home.admin')}</p>}
      </div>
      <div className="home-vault">
        <Door
          label={t('door.label')}
          mode={doorMode}
          enabled={canSpeak}
          analyser={recorder.analyser}
          opening={wantsOpening()}
          onPress={recorder.press}
          onRelease={recorder.release}
          onReady={() => setLeaves('shut')}
        />
      </div>
      <div className="home-below">
        {shut && !busy && (phase === 'question' || phase === 'digits') && (
          <>
            {phase === 'digits' && <p>{t('verification.digits.instructions')}</p>}
            <h2 className={phase === 'digits' ? 'home-text home-digits' : 'home-text'}>
              {verification.text}
            </h2>
            <Countdown key={verification.deadline} deadline={verification.deadline} />
          </>
        )}
        {problem === null ? (
          <p role="status" className="home-status">
            {message !== null && t(message)}
          </p>
        ) : (
          <p role="alert" className="home-status">
            {t(problem)}
          </p>
        )}
        {atRest && <p>{t('home.alone')}</p>}
        {atRest && admin && (
          <button type="button" onClick={onEnrollment}>
            {t('nav.enrollment')}
          </button>
        )}
        {free && phase === 'stuck' && (
          <button type="button" onClick={() => void verification.retry()}>
            {t('verification.retry')}
          </button>
        )}
        {result && (
          <button type="button" onClick={restart}>
            {t('verification.restart')}
          </button>
        )}
      </div>
      <div className="home-steps">
        {free && !atRest && !result && (
          <Knob
            side="left"
            label={t('home.cancel')}
            onPress={() => {
              recorder.forget();
              verification.reset();
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </Knob>
        )}
      </div>
      {atRest && (
        <Knob side="bottom" label={t('preferences.title')} onPress={onPreferences}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 7h9M19 7h1M4 17h1M11 17h9" />
            <circle cx="16" cy="7" r="3" />
            <circle cx="8" cy="17" r="3" />
          </svg>
        </Knob>
      )}
      {demo !== null && verification.sessionId !== null && (
        <div className="home-demo">
          <LabelForm client={client} sessionId={verification.sessionId} />
          <DemoPanel client={client} details={demo} />
        </div>
      )}
    </section>
  );
}
