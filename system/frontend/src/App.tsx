/**
 * Root component of the application: the home, and the preferences that slide over it.
 */
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { createApiClient, type ApiClient } from './api/client.ts';
import { ScrollArea } from './components/ScrollArea/ScrollArea.tsx';
import { Home } from './features/home/index.ts';
import { useTranslation } from './i18n/context.ts';
import {
  loadRole,
  PreferencesDrawer,
  restoreTheme,
  saveRole,
  type Role,
} from './features/preferences/index.ts';

/** Props of {@link App}. */
export interface AppProps {
  /** Client for the backend API, shared by every screen; the default one if omitted. */
  readonly client?: ApiClient;
  /** Sections to add at the end of the admin panel. */
  readonly tools?: ReactNode;
}

/**
 * Shows the home, where a person is verified or enrolled, and the preferences over it.
 *
 * The home stays as it is while the preferences are open, so no routing library is needed.
 *
 * @param props - Optional client, replaced in tests, and sections for the admin panel.
 */
export function App({ client, tools }: AppProps) {
  const { t } = useTranslation();
  const [api] = useState<ApiClient>(() => client ?? createApiClient());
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

  return (
    <main>
      <ScrollArea className="home-box">
        <Home
          client={api}
          admin={role === 'admin'}
          covered={preferencesOpen}
          onPreferences={openPreferences}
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
      {/* The style sheet shows it only on a phone held sideways, where the door has no room: a page
          in the browser cannot lock the rotation. */}
      <div className="upright">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <rect x="7" y="2.5" width="10" height="19" rx="2.5" />
          <path d="M11 18.5h2" />
        </svg>
        <p>{t('app.upright')}</p>
      </div>
    </main>
  );
}
