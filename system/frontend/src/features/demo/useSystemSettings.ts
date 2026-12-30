/**
 * Demo mode and models in use, as the backend tells them now.
 */
import { useEffect, useState } from 'react';
import type { ApiClient, components } from '../../api/client.ts';

/** Runtime options of the backend. */
type AdminSettings = components['schemas']['AdminSettingsResponse'];

/** What {@link useSystemSettings} gives to the panel. */
export interface SystemSettings {
  /** The options read last, or null before the first time. */
  readonly settings: AdminSettings | null;
  /** True if the last request failed. */
  readonly failed: boolean;
  /** True while the demo mode is being turned on. */
  readonly busy: boolean;
  /** Turns the demo mode on. */
  readonly turnOn: () => Promise<void>;
}

/**
 * Reads the options of the backend, and reads them again when something may have changed them.
 *
 * @param client - Client for the backend API.
 * @param paused - True while the preferences are open: they can change the options, which are read
 *   again after they close.
 * @param latest - The last clip taken: the demo mode may be changed from another page, and each
 *   reply follows the mode of its moment.
 * @returns The options and a way to turn the demo mode on.
 */
export function useSystemSettings(
  client: ApiClient,
  paused: boolean,
  latest: Blob | null,
): SystemSettings {
  const [settings, setSettings] = useState<AdminSettings | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // While the demo mode is being turned on, an answer could still tell the old one.
    if (paused || busy) {
      return;
    }
    let active = true;
    const finish = (data: AdminSettings | undefined) => {
      if (active) {
        setFailed(data === undefined);
        setSettings((previous) => data ?? previous);
      }
    };
    client.GET('/admin/settings').then(
      ({ data }) => finish(data),
      () => finish(undefined),
    );
    return () => {
      active = false;
    };
  }, [client, paused, busy, latest]);

  const turnOn = async () => {
    setBusy(true);
    try {
      const { data } = await client.PUT('/admin/demo-mode', { body: { enabled: true } });
      setFailed(data === undefined);
      if (data !== undefined) {
        setSettings((previous) => previous && { ...previous, demo_mode: data.enabled });
      }
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  return { settings, failed, busy, turnOn };
}
