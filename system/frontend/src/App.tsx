/**
 * Root component of the application: the home, and the preferences that slide over it.
 */
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { createApiClient, type ApiClient } from './api/client.ts';
import { ScrollArea } from './components/ScrollArea/ScrollArea.tsx';
import { EnrollmentWizard } from './features/enrollment/index.ts';
import { Home } from './features/home/index.ts';
import {
  loadRole,
  PreferencesDrawer,
  restoreTheme,
  saveRole,
  type Role,
} from './features/preferences/index.ts';
import { useTranslation } from './i18n/context.ts';

/** Props of {@link App}. */
export interface AppProps {
  /** Client for the backend API, shared by every screen; the default one if omitted. */
  readonly client?: ApiClient;
  /** Sections to add at the end of the admin panel. */
  readonly tools?: ReactNode;
}

/**
 * Shows the home, where a person is verified, and lets an admin reach the enrollment from it.
 *
 * Plain state is enough to switch screens, so no routing library is needed. The preferences open
 * over the home, which stays as it is.
 *
 * @param props - Optional client, replaced in tests, and sections for the admin panel.
 */
export function App({ client, tools }: AppProps) {
  const { t } = useTranslation();
  const [api] = useState<ApiClient>(() => client ?? createApiClient());
  const [enrolling, setEnrolling] = useState(false);
  const [role, setRole] = useState<Role>(loadRole);
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  /** What had the focus before the preferences opened. */
  const focused = useRef<Element | null>(null);

  // Before the first paint, or a dark page would start with a white flash.
  useLayoutEffect(restoreTheme, []);

  const openPreferences = () => {
    // Only the keyboard leaves the focus on the button: after a click the space bar must go on
    // moving the door, not open the preferences again.
    focused.current = document.activeElement;
    setPreferencesOpen(true);
  };

  const closePreferences = () => {
    // Nothing in the home can take the focus back until it is active again.
    flushSync(() => setPreferencesOpen(false));
    if (focused.current instanceof HTMLElement) {
      focused.current.focus({ preventScroll: true });
    }
  };

  if (enrolling) {
    return (
      <>
        <nav aria-label={t('nav.label')}>
          <button type="button" onClick={() => setEnrolling(false)}>
            {t('nav.verification')}
          </button>
        </nav>
        <main>
          <EnrollmentWizard client={api} />
        </main>
      </>
    );
  }

  return (
    <main>
      <ScrollArea className="home-box">
        <Home
          client={api}
          admin={role === 'admin'}
          covered={preferencesOpen}
          onPreferences={openPreferences}
          onEnrollment={() => setEnrolling(true)}
        />
      </ScrollArea>
      {preferencesOpen && (
        <PreferencesDrawer
          client={api}
          role={role}
          onRole={(next) => {
            saveRole(next);
            setRole(next);
          }}
          tools={tools}
          onClosed={closePreferences}
        />
      )}
    </main>
  );
}
