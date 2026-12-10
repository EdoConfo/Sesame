/**
 * Admin page: enrolled users, Whisper engine, demo mode and thresholds.
 */
import { useCallback, useEffect, useState } from 'react';
import { createApiClient, type ApiClient, type components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { DemoModeForm } from './DemoModeForm.tsx';
import { EngineForm } from './EngineForm.tsx';
import { errorMessageKey } from './messages.ts';
import { ThresholdsForm } from './ThresholdsForm.tsx';
import { UserList, type EnrolledUser } from './UserList.tsx';

/** Runtime options returned by the backend. */
type AdminSettings = components['schemas']['AdminSettingsResponse'];

/** Props of {@link AdminPanel}. */
export interface AdminPanelProps {
  /** Client for the backend API; the default one sends requests to `/api`. */
  readonly client?: ApiClient;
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
 * Lists and deletes users and changes the runtime options of the backend.
 *
 * There is no authentication: the panel is meant for the demo machine only.
 *
 * @param props - Optional client, replaced in tests.
 */
export function AdminPanel({ client }: AdminPanelProps) {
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
      }
    });
    return () => {
      active = false;
    };
  }, [api]);

  const onRemoved = useCallback((id: string) => {
    setState((previous) =>
      previous.kind === 'ready'
        ? { ...previous, users: previous.users.filter((user) => user.id !== id) }
        : previous,
    );
  }, []);

  return (
    <div>
      <h1>{t('admin.title')}</h1>
      {state.kind === 'loading' && <p role="status">{t('admin.loading')}</p>}
      {state.kind === 'failed' && <p role="alert">{t(state.key)}</p>}
      {state.kind === 'ready' && (
        <>
          <UserList client={api} users={state.users} onRemoved={onRemoved} />
          <EngineForm
            client={api}
            engine={state.settings.asr_engine}
            availableEngines={state.settings.available_engines}
          />
          <DemoModeForm client={api} enabled={state.settings.demo_mode} />
          <ThresholdsForm client={api} thresholds={state.settings.thresholds} />
        </>
      )}
    </div>
  );
}
