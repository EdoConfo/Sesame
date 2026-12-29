/**
 * Admin panel: the way to the enrolled users, Whisper engine, demo mode and thresholds.
 */
import { useEffect, useState, type ReactNode, type RefObject } from 'react';
import { createApiClient, type ApiClient, type components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { DemoModeForm } from './DemoModeForm.tsx';
import { EngineForm } from './EngineForm.tsx';
import { errorMessageKey } from './messages.ts';
import { ThresholdsForm } from './ThresholdsForm.tsx';
import type { EnrolledUser } from './UsersDrawer.tsx';

/** Runtime options returned by the backend. */
type AdminSettings = components['schemas']['AdminSettingsResponse'];

/** Props of {@link AdminPanel}. */
export interface AdminPanelProps {
  /** Client for the backend API; the default one sends requests to `/api`. */
  readonly client?: ApiClient;
  /** Enrolled users still in the list, or null before they are loaded. */
  readonly users: readonly EnrolledUser[] | null;
  /** Called with the enrolled users once they are loaded. */
  readonly onUsers: (users: readonly EnrolledUser[]) => void;
  /** Whether the drawer of the users is open beside this panel. */
  readonly usersOpen: boolean;
  /** Filled with the button that opens the users, which takes the focus back when they close. */
  readonly usersButton?: RefObject<HTMLButtonElement | null>;
  /** Called when the person opens or closes the users. */
  readonly onToggleUsers: () => void;
  /** Sections to add at the end of the panel. */
  readonly children?: ReactNode;
}

/** What the panel shows while and after loading. */
type LoadState =
  | { readonly kind: 'loading' }
  | { readonly kind: 'failed'; readonly key: MessageKey }
  | {
      readonly kind: 'ready';
      readonly settings: AdminSettings;
      readonly users: readonly EnrolledUser[];
    };

/**
 * Loads the settings and the users together, so every section starts from the same snapshot.
 *
 * @param client - Client for the backend API.
 * @returns The loaded data, or the dictionary key of the first error.
 */
async function loadPanel(client: ApiClient): Promise<LoadState> {
  try {
    const [settings, users] = await Promise.all([
      client.GET('/admin/settings'),
      client.GET('/admin/users'),
    ]);
    if (settings.data === undefined) {
      return { kind: 'failed', key: errorMessageKey(settings.error) };
    }
    if (users.data === undefined) {
      return { kind: 'failed', key: errorMessageKey(users.error) };
    }
    return { kind: 'ready', settings: settings.data, users: users.data.users };
  } catch (thrown) {
    return { kind: 'failed', key: errorMessageKey(thrown) };
  }
}

/**
 * Opens the list of the users and changes the runtime options of the backend.
 *
 * There is no authentication: the panel is meant for the demo machine only.
 *
 * @param props - Optional client, replaced in tests, state of the list of the users and sections
 *   to add at the end.
 */
export function AdminPanel({
  client,
  users,
  onUsers,
  usersOpen,
  usersButton,
  onToggleUsers,
  children,
}: AdminPanelProps) {
  const { t } = useTranslation();
  // Created once, so the loading effect does not run again on every render.
  const [api] = useState<ApiClient>(() => client ?? createApiClient());
  const [state, setState] = useState<LoadState>({ kind: 'loading' });

  useEffect(() => {
    let active = true;
    void loadPanel(api).then((loaded) => {
      // Ignore a response arriving after the panel was closed.
      if (active) {
        setState(loaded);
        if (loaded.kind === 'ready') {
          onUsers(loaded.users);
        }
      }
    });
    return () => {
      active = false;
    };
  }, [api, onUsers]);

  return (
    <div>
      <h1>{t('admin.title')}</h1>
      {state.kind === 'loading' && <p role="status">{t('admin.loading')}</p>}
      {state.kind === 'failed' && <p role="alert">{t(state.key)}</p>}
      {state.kind === 'ready' && (
        <>
          <button
            ref={usersButton}
            type="button"
            className="users-open"
            aria-expanded={usersOpen}
            onClick={onToggleUsers}
          >
            <span>{t('admin.users.title')}</span>
            <span>{users?.length}</span>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M9 5l7 7-7 7" />
            </svg>
          </button>
          <EngineForm
            client={api}
            engine={state.settings.asr_engine}
            availableEngines={state.settings.available_engines}
          />
          <DemoModeForm client={api} enabled={state.settings.demo_mode} />
          <ThresholdsForm client={api} thresholds={state.settings.thresholds} />
          {children}
        </>
      )}
    </div>
  );
}
