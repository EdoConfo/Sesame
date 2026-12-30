/**
 * The only screen of the app: the vault door, always at the centre, is held to speak.
 */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { flushSync } from 'react-dom';
import type { ApiClient } from '../../api/client.ts';
import { Door } from '../../components/Door/Door.tsx';
import type { DoorMode } from '../../components/Door/engine.ts';
import { useHoldToRecord } from '../../components/Door/useHoldToRecord.ts';
import { ScrollArea } from '../../components/ScrollArea/ScrollArea.tsx';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { AnalysisPanel, ClipSpectrograms, DemoPanel, LabelForm } from '../demo/index.ts';
import { wantsOpening } from '../preferences/index.ts';
import { Countdown } from '../verification/index.ts';
import { EnrollmentStep } from './EnrollmentStep.tsx';
import { Knob } from './Knob.tsx';
import { ModeArc, type Mode } from './ModeArc.tsx';
import { ProgressRing } from './ProgressRing.tsx';
import { useEnrollment } from './useEnrollment.ts';
import { useHearing } from './useHearing.ts';
import { usePlayback } from './usePlayback.ts';
import { useVerification } from './useVerification.ts';

/** Props of {@link Home}. */
export interface HomeProps {
  /** Client for the backend API. */
  readonly client: ApiClient;
  /** True for the interface of the admin, which also has the enrollment and the analysis. */
  readonly admin: boolean;
  /** True while the preferences cover the home, which then ignores the space bar. */
  readonly covered: boolean;
  /** Opens the preferences. */
  readonly onPreferences: () => void;
}

/** Tells whether the page is used with a finger: a phone has no space bar to mention. */
function isTouchScreen(): boolean {
  return window.matchMedia('(hover: none) and (pointer: coarse)').matches;
}

/** Width up to which the analysis covers the home; the same as in the style sheet. */
const narrowPage = '(max-width: 820px)';

function followSize(onChange: () => void): () => void {
  window.addEventListener('resize', onChange);
  return () => window.removeEventListener('resize', onChange);
}

function isNarrowPage(): boolean {
  return window.matchMedia(narrowPage).matches;
}

/**
 * Calls a function when Enter is pressed, except in the fields and on the buttons that already
 * use it; the door does not, because it is held with the space bar.
 *
 * @param onEnter - What to do, or null when there is nothing to do.
 */
function useEnter(onEnter: (() => void) | null): void {
  // The listener lives as long as the page, so it reads the latest function from here.
  const latest = useRef(onEnter);
  useEffect(() => {
    latest.current = onEnter;
  });

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Enter' || event.repeat || latest.current === null) {
        return;
      }
      const elsewhere = 'input, select, textarea, a, button:not(.door)';
      if (event.target instanceof Element && event.target.closest(elsewhere) !== null) {
        return;
      }
      event.preventDefault();
      latest.current();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);
}

/**
 * Guides a person through a verification, or an enrollment, without ever leaving the door.
 *
 * A user can only verify; an admin chooses between the two with a slider around the door. Only
 * the end of a verification tells the outcome, and a silent alarm looks exactly like an access: a
 * person forced to authenticate must not let the attacker see that it was raised.
 *
 * @param props - Client, interface shown and how to reach the preferences.
 */
export function Home({ client, admin, covered, onPreferences }: HomeProps) {
  const { t, language } = useTranslation();
  const [touch] = useState(isTouchScreen);
  const [leaves, setLeaves] = useState<'intro' | 'shut' | 'closing'>('intro');
  const [mode, setMode] = useState<Mode>('verification');
  const [name, setName] = useState('');
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const narrow = useSyncExternalStore(followSize, isNarrowPage);
  const nameField = useRef<HTMLInputElement>(null);
  const analysisButton = useRef<HTMLButtonElement>(null);
  const analysisTitle = useRef<HTMLHeadingElement>(null);
  const analysisSlot = useRef<HTMLDivElement>(null);
  const verification = useVerification(client, language, admin);
  const enrollment = useEnrollment(client, language);

  // Back in the interface of the user, nothing of the admin may stay behind.
  if (!admin && mode === 'enrollment') {
    setMode('verification');
    setName('');
    enrollment.reset();
  }
  if (!admin && analysisOpen) {
    setAnalysisOpen(false);
  }

  const enrolling = mode === 'enrollment';
  const flow = enrolling ? enrollment : verification;
  const { busy } = flow;
  const received = !enrolling && verification.received;
  const asksQuestion = verification.phase === 'question';
  const asksDigits = verification.phase === 'digits';
  const result = !enrolling && verification.phase === 'result';
  const naming = enrolling && enrollment.phase === 'name';
  const finished = enrolling && enrollment.phase === 'done';
  const shut = leaves === 'shut';
  const speaking =
    shut && (enrolling ? enrollment.canRecord : !result && verification.phase !== 'stuck');
  const canSpeak = speaking && !busy;
  const playback = usePlayback(enrolling ? enrollment.playable : null);
  const recorder = useHoldToRecord({
    maxDurationSeconds: flow.maxClipSeconds,
    enabled: canSpeak && !covered,
    ready: !covered && !result && !naming && !finished,
    onClip: (clip) => {
      if (enrolling) {
        enrollment.setClip(clip);
      } else {
        void verification.send(clip);
      }
    },
    onStart: () => {
      flow.clearError();
      if (enrolling) {
        playback.stop();
        enrollment.setClip(null);
      }
    },
  });
  const listening = recorder.status === 'recording';
  const heard = useHearing(recorder.analyser);
  const free = shut && !listening && !busy;
  const atRest = free && flow.atRest;
  // A clip about to be recorded belongs to the step on the screen, which must not change.
  const canGoOn = free && recorder.status !== 'requesting' && enrolling && enrollment.canGoOn;
  // The scores also tell a silent alarm: they are never shown to a user.
  const demo = admin && result ? verification.demo : null;

  let doorMode: DoorMode = 'idle';
  if (leaves === 'intro') {
    doorMode = 'intro';
  } else if (result) {
    doorMode = verification.granted ? 'granted' : 'denied';
  } else if (listening) {
    doorMode = 'recording';
  } else if (received) {
    doorMode = 'received';
  } else if (busy) {
    doorMode = 'waiting';
  }

  let message: MessageKey | null = null;
  if (result) {
    message = verification.granted
      ? 'verification.result.accepted'
      : 'verification.result.rejected';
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
  } else if (enrolling && enrollment.playable !== null) {
    message = touch ? 'door.redoTouch' : 'door.redo';
  } else if (speaking && flow.phase === 'name') {
    message = touch ? 'door.holdNameTouch' : 'door.holdName';
  } else if (speaking) {
    message = touch ? 'door.holdTouch' : 'door.hold';
  }

  let problem: MessageKey | null = flow.error;
  if (naming) {
    // Nobody speaks here, and the form shows its own errors.
    problem = null;
  } else if (recorder.status === 'denied') {
    problem = 'recorder.permissionDenied';
  } else if (recorder.status === 'unavailable') {
    problem = 'recorder.unavailable';
  } else if (speaking && recorder.refused === 'silent') {
    problem = 'door.unheard';
  }

  const restart = () => {
    // The leaves are open only after an access: until they shut the door cannot be used.
    if (verification.granted) {
      setLeaves('closing');
    }
    verification.reset();
  };

  const choose = (next: Mode) => {
    verification.reset();
    enrollment.reset();
    recorder.forget();
    setMode(next);
  };

  const tryIt = () => {
    setName('');
    choose('verification');
  };

  const goOn = () => {
    // A press refused on a step already sent says nothing about the next one.
    recorder.forget();
    enrollment.next();
  };

  const openAnalysis = () => {
    // A click leaves no focus on the button, and then the space bar must stay with the door.
    const byKeyboard = document.activeElement === analysisButton.current;
    flushSync(() => setAnalysisOpen(true));
    if (byKeyboard) {
      analysisTitle.current?.focus({ preventScroll: true });
    }
  };

  const closeAnalysis = useCallback(() => {
    const focused = analysisSlot.current?.contains(document.activeElement) ?? false;
    // On a phone the button can take the focus only after the home is active again.
    flushSync(() => setAnalysisOpen(false));
    if (focused) {
      analysisButton.current?.focus({ preventScroll: true });
    }
  }, []);

  let onEnter: (() => void) | null = null;
  if (canGoOn && !covered) {
    onEnter = goOn;
  } else if (free && finished && !covered) {
    onEnter = tryIt;
  }
  useEnter(onEnter);

  return (
    <>
      <ScrollArea className="home-box">
        <section
          className="home"
          data-mode={mode}
          data-rest={flow.atRest || undefined}
          data-arc={(admin && flow.atRest) || undefined}
          data-phase={shut ? flow.phase : leaves}
          data-demo={demo !== null || undefined}
          // Not while the door listens: the home would lose the finger that holds it.
          inert={covered || (analysisOpen && narrow && !listening)}
        >
          <div className="home-brand">
            <h1>{t('app.title')}</h1>
            {admin && <p>{t('home.admin')}</p>}
          </div>
          <div
            className="home-vault"
            onMouseDown={(event) => {
              if (naming) {
                // Otherwise the click takes the focus back from the field that the door gave it to.
                event.preventDefault();
              }
            }}
          >
            {enrolling && !naming && (
              <ProgressRing
                total={enrollment.total}
                completed={enrollment.completed}
                current={enrollment.current}
              />
            )}
            <Door
              label={t('door.label')}
              mode={doorMode}
              enabled={canSpeak}
              analyser={recorder.analyser}
              opening={wantsOpening()}
              onPress={() => {
                if (naming) {
                  nameField.current?.focus();
                } else {
                  recorder.press();
                }
              }}
              onRelease={recorder.release}
              onReady={() => setLeaves('shut')}
            />
            {atRest && admin && <ModeArc mode={mode} onChange={choose} />}
          </div>
          <div className="home-below">
            {shut && enrolling && (
              <EnrollmentStep
                enrollment={enrollment}
                name={name}
                onName={setName}
                nameField={nameField}
                onTryIt={tryIt}
              />
            )}
            {shut && !enrolling && !busy && (asksQuestion || asksDigits) && (
              <>
                {asksDigits && <p>{t('verification.digits.instructions')}</p>}
                <h2 className={asksDigits ? 'home-text home-digits' : 'home-text'}>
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
            {atRest && !enrolling && <p>{t('home.alone')}</p>}
            {free && !enrolling && verification.phase === 'stuck' && (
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
            {free && !atRest && !result && !finished && (
              <Knob
                side="left"
                label={t(enrolling ? 'enrollment.back' : 'home.cancel')}
                onPress={() => {
                  recorder.forget();
                  if (enrolling) {
                    enrollment.back();
                  } else {
                    verification.reset();
                  }
                }}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d={enrolling ? 'M19 12H5M11 6l-6 6 6 6' : 'M6 6l12 12M18 6L6 18'} />
                </svg>
              </Knob>
            )}
            {free && enrolling && enrollment.playable !== null && (
              <Knob
                side="middle"
                label={t(playback.playing ? 'home.stop' : 'home.listen')}
                onPress={playback.toggle}
              >
                <svg viewBox="0 0 24 24" className="knob-solid" aria-hidden="true">
                  <path d={playback.playing ? 'M7 7h10v10H7z' : 'M9 6.5l9 5.5-9 5.5z'} />
                </svg>
              </Knob>
            )}
            {canGoOn && (
              <Knob
                side="right"
                label={t(enrollment.finishFailed ? 'enrollment.retry' : 'enrollment.next')}
                strong
                onPress={goOn}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M5 12h14M13 6l6 6-6 6" />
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
          {admin && leaves !== 'intro' && (
            <Knob
              ref={analysisButton}
              side="corner"
              label={t('demo.live.title')}
              expanded={analysisOpen}
              onPress={analysisOpen ? closeAnalysis : openAnalysis}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M3 12h4l3-7 4 14 3-7h4" />
              </svg>
            </Knob>
          )}
          {demo !== null && verification.sessionId !== null && (
            <div className="home-demo">
              <LabelForm client={client} sessionId={verification.sessionId} />
              <DemoPanel client={client} details={demo} />
              {/* The analysis beside the door already shows them, clip by clip. */}
              {!analysisOpen && <ClipSpectrograms clips={verification.clips} />}
            </div>
          )}
        </section>
      </ScrollArea>
      {admin && (
        <div
          ref={analysisSlot}
          className="analysis-slot"
          data-open={analysisOpen || undefined}
          inert={covered}
        >
          {analysisOpen && (
            <AnalysisPanel
              client={client}
              clips={flow.clips}
              covered={covered}
              title={analysisTitle}
              onClose={closeAnalysis}
            />
          )}
        </div>
      )}
    </>
  );
}
