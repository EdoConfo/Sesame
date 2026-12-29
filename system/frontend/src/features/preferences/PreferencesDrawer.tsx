/**
 * Preferences in a drawer that rises from the bottom, over the page.
 *
 * The enrolled users have their own drawer: it comes from the right and pushes this one to the
 * left.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import type { ApiClient } from '../../api/client.ts';
import { ScrollArea } from '../../components/ScrollArea/ScrollArea.tsx';
import { Segmented } from '../../components/Segmented/Segmented.tsx';
import { useTranslation } from '../../i18n/context.ts';
import { languages } from '../../i18n/languages.ts';
import { AdminPanel, UsersDrawer, type EnrolledUser } from '../admin/index.ts';
import {
  chooseTheme,
  currentTheme,
  saveOpening,
  wantsOpening,
  type Role,
  type Theme,
} from './preferences.ts';

/** Props of {@link PreferencesDrawer}. */
export interface PreferencesDrawerProps {
  /** Client for the backend API, used by the admin panel. */
  readonly client: ApiClient;
  /** Interface shown now. */
  readonly role: Role;
  /** Called with the interface just chosen. */
  readonly onRole: (role: Role) => void;
  /** Sections to add at the end of the admin panel. */
  readonly tools?: ReactNode;
  /** Called when the drawer has left the screen. */
  readonly onClosed: () => void;
}

/**
 * Shows the choices of the user and, in the interface of the admin, the admin panel.
 *
 * The switch between the two interfaces, at the bottom, is there only to show both from the same
 * page: it is not an access control.
 *
 * @param props - Client, interface shown, sections for the admin panel and handlers.
 */
export function PreferencesDrawer({
  client,
  role,
  onRole,
  tools,
  onClosed,
}: PreferencesDrawerProps) {
  const { t, language, setLanguage } = useTranslation();
  const [theme, setTheme] = useState<Theme>(currentTheme);
  const [opening, setOpening] = useState(wantsOpening);
  const [leaving, setLeaving] = useState(false);
  const [users, setUsers] = useState<readonly EnrolledUser[] | null>(null);
  const [usersOpen, setUsersOpen] = useState(false);
  const closeButton = useRef<HTMLButtonElement>(null);
  const usersButton = useRef<HTMLButtonElement>(null);

  // The drawer is still below the screen: without the option the page would scroll to reach it.
  useEffect(() => {
    closeButton.current?.focus({ preventScroll: true });
  }, []);

  const closeUsers = useCallback(() => {
    setUsersOpen(false);
    usersButton.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') {
        return;
      }
      // One drawer at a time, starting from the one on top.
      if (usersOpen) {
        closeUsers();
      } else {
        setLeaving(true);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [usersOpen, closeUsers]);

  return (
    <div
      className="drawer-scrim"
      data-leaving={leaving || undefined}
      data-users={usersOpen || undefined}
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          setLeaving(true);
        }
      }}
    >
      <aside
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-label={t('preferences.title')}
        onAnimationEnd={(event) => {
          // The animations of the content end here too.
          if (leaving && event.target === event.currentTarget) {
            onClosed();
          }
        }}
      >
        <ScrollArea className="drawer-body">
          <header>
            <h1>{t('preferences.title')}</h1>
            <button
              ref={closeButton}
              type="button"
              className="drawer-close"
              aria-label={t('preferences.close')}
              onClick={() => setLeaving(true)}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </header>
          <Segmented
            label={t('language.label')}
            value={language}
            options={languages.map((code) => ({ value: code, label: t(`language.${code}`) }))}
            onChange={setLanguage}
          />
          <Segmented
            label={t('preferences.theme')}
            value={theme}
            options={[
              { value: 'light', label: t('preferences.light') },
              { value: 'dark', label: t('preferences.dark') },
            ]}
            onChange={(next) => {
              chooseTheme(next);
              setTheme(next);
            }}
          />
          <Segmented
            label={t('preferences.opening')}
            value={opening ? 'on' : 'off'}
            options={[
              { value: 'on', label: t('preferences.on') },
              { value: 'off', label: t('preferences.off') },
            ]}
            onChange={(next) => {
              saveOpening(next === 'on');
              setOpening(next === 'on');
            }}
          />
          {role === 'admin' && (
            <div className="drawer-admin">
              <AdminPanel
                client={client}
                users={users}
                onUsers={setUsers}
                usersOpen={usersOpen}
                usersButton={usersButton}
                onToggleUsers={() => setUsersOpen((open) => !open)}
              >
                {tools}
              </AdminPanel>
            </div>
          )}
        </ScrollArea>
        <footer>
          <p>{t('preferences.academic')}</p>
          <Segmented
            quiet
            label={t('preferences.role')}
            value={role}
            options={[
              { value: 'user', label: t('preferences.user') },
              { value: 'admin', label: t('preferences.admin') },
            ]}
            onChange={(next) => {
              setUsersOpen(false);
              onRole(next);
            }}
          />
        </footer>
      </aside>
      {role === 'admin' && users !== null && (
        <UsersDrawer
          client={client}
          users={users}
          open={usersOpen}
          onClose={closeUsers}
          onRemoved={(id) => setUsers((all) => all?.filter((user) => user.id !== id) ?? null)}
        />
      )}
    </div>
  );
}
