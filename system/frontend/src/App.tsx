/**
 * Root component of the application: the screens, and the preferences that slide over them.
 */
import { useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { createApiClient, type ApiClient } from './api/client.ts';
import { EnrollmentWizard } from './features/enrollment/index.ts';
import {
  loadRole,
  PreferencesDrawer,
  restoreTheme,
  saveRole,
  type Role,
} from './features/preferences/index.ts';
import { VerificationFlow } from './features/verification/index.ts';
import { useTranslation } from './i18n/context.ts';
import type { MessageKey } from './i18n/en.ts';

/** Every screen reachable from the navigation bar, in the order it shows them. */
const screens = ['enrollment', 'verification'] as const;

/** A screen of the application. */
type Screen = (typeof screens)[number];

/** Dictionary key of the navigation label of each screen. */
const screenLabels: Readonly<Record<Screen, MessageKey>> = {
  enrollment: 'nav.enrollment',
  verification: 'nav.verification',
};

/** Props of {@link App}. */
export interface AppProps {
  /** Client for the backend API, shared by every screen; the default one if omitted. */
  readonly client?: ApiClient;
}

/**
 * Shows the navigation bar and the chosen screen, starting from the enrollment.
 *
 * Plain state is enough to switch screens, so no routing library is needed. Leaving a screen
 * unmounts it, so coming back starts its flow from the first step. The preferences open over the
 * screen, which stays as it is.
 *
 * @param props - Optional client, replaced in tests.
 */
export function App({ client }: AppProps) {
  const { t } = useTranslation();
  const [api] = useState<ApiClient>(() => client ?? createApiClient());
  const [screen, setScreen] = useState<Screen>('enrollment');
  const [role, setRole] = useState<Role>(loadRole);
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  const preferencesButton = useRef<HTMLButtonElement>(null);

  // Before the first paint, or a dark page would start with a white flash.
  useLayoutEffect(restoreTheme, []);

  const closePreferences = () => {
    // The button cannot take the focus back until the page under the drawer is active again.
    flushSync(() => setPreferencesOpen(false));
    preferencesButton.current?.focus({ preventScroll: true });
  };

  return (
    <>
      <nav aria-label={t('nav.label')} inert={preferencesOpen}>
        <ul>
          {screens.map((item) => (
            <li key={item}>
              <button
                type="button"
                aria-current={item === screen ? 'page' : undefined}
                onClick={() => setScreen(item)}
              >
                {t(screenLabels[item])}
              </button>
            </li>
          ))}
        </ul>
        <button
          ref={preferencesButton}
          type="button"
          className="preferences-open"
          title={t('preferences.title')}
          aria-label={t('preferences.title')}
          onClick={() => setPreferencesOpen(true)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 7h9M19 7h1M4 17h1M11 17h9" />
            <circle cx="16" cy="7" r="3" />
            <circle cx="8" cy="17" r="3" />
          </svg>
        </button>
      </nav>
      <main>
        <div inert={preferencesOpen}>
          {screen === 'enrollment' && <EnrollmentWizard client={api} />}
          {screen === 'verification' && <VerificationFlow client={api} />}
        </div>
        {preferencesOpen && (
          <PreferencesDrawer
            client={api}
            role={role}
            onRole={(next) => {
              saveRole(next);
              setRole(next);
            }}
            onClosed={closePreferences}
          />
        )}
      </main>
    </>
  );
}
