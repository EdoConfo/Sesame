/**
 * Root component of the application: a navigation bar and the screen chosen in it.
 */
import { useState } from 'react';
import type { ApiClient } from './api/client.ts';
import { AdminPanel } from './features/admin/index.ts';
import { EnrollmentWizard } from './features/enrollment/index.ts';
import { VerificationFlow } from './features/verification/index.ts';
import { useTranslation } from './i18n/context.ts';
import type { MessageKey } from './i18n/en.ts';

/** Every screen reachable from the navigation bar, in the order it shows them. */
const screens = ['enrollment', 'verification', 'admin'] as const;

/** A screen of the application. */
type Screen = (typeof screens)[number];

/** Dictionary key of the navigation label of each screen. */
const screenLabels: Readonly<Record<Screen, MessageKey>> = {
  enrollment: 'nav.enrollment',
  verification: 'nav.verification',
  admin: 'nav.admin',
};

/** Props of {@link App}. */
export interface AppProps {
  /** Client for the backend API, shared by every screen; each screen creates its own if omitted. */
  readonly client?: ApiClient;
}

/**
 * Shows the navigation bar and the chosen screen, starting from the enrollment.
 *
 * Plain state is enough to switch screens, so no routing library is needed. Leaving a screen
 * unmounts it, so coming back starts its flow from the first step.
 *
 * @param props - Optional client, replaced in tests.
 */
export function App({ client }: AppProps) {
  const { t } = useTranslation();
  const [screen, setScreen] = useState<Screen>('enrollment');

  return (
    <>
      <nav aria-label={t('nav.label')}>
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
      </nav>
      <main>
        {screen === 'enrollment' && <EnrollmentWizard client={client} />}
        {screen === 'verification' && <VerificationFlow client={client} />}
        {screen === 'admin' && <AdminPanel client={client} />}
      </main>
    </>
  );
}
