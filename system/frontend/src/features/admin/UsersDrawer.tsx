/**
 * Drawer with the enrolled users, next to the preferences: a search and a confirmed delete.
 *
 * The list may hold hundreds of names, so it scrolls on its own and the question before a delete
 * takes the place of the row of the user, where the eye already is.
 */
import { useEffect, useId, useRef, useState } from 'react';
import type { ApiClient, components } from '../../api/client.ts';
import { ScrollArea } from '../../components/ScrollArea/ScrollArea.tsx';
import { useTranslation } from '../../i18n/context.ts';
import { errorMessageKey, fill } from './messages.ts';
import { RequestStatus } from './RequestStatus.tsx';
import type { RequestOutcome } from './useAdminRequest.ts';

/** An enrolled user as listed by the backend. */
export type EnrolledUser = components['schemas']['EnrolledUserResponse'];

/** Props of {@link UsersDrawer}. */
export interface UsersDrawerProps {
  /** Client used to delete users. */
  readonly client: ApiClient;
  /** Users to show, sorted by the backend. */
  readonly users: readonly EnrolledUser[];
  /** Whether the drawer is on screen. */
  readonly open: boolean;
  /** Called when the person closes the drawer with its button. */
  readonly onClose: () => void;
  /** Called with the identifier of a user who is no longer enrolled. */
  readonly onRemoved: (id: string) => void;
}

/** Drops case and accents, so that "nicolo" finds "Nicolò". */
function simplified(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim();
}

/** Gives a name its capital letters back: the backend stores it in lower case. */
function capitalized(name: string): string {
  return name.replace(/(^|[\s'-])\p{L}/gu, (start) => start.toUpperCase());
}

/**
 * Lists the users, finds one by name and deletes one only after the person confirms it.
 *
 * Deleting removes the voiceprint and the stored answers for good, so a single click is never
 * enough: the first one only asks for confirmation.
 *
 * @param props - Client, users, whether the drawer is open and its handlers.
 */
export function UsersDrawer({ client, users, open, onClose, onRemoved }: UsersDrawerProps) {
  const { t } = useTranslation();
  const titleId = useId();
  const questionId = useId();
  const search = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [pendingId, setPendingId] = useState<string | null>(null);
  /** User whose delete was given up or failed: the focus goes back to their row. */
  const [keptId, setKeptId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<RequestOutcome | null>(null);

  // The drawer is still outside the screen: without the option the page would scroll to reach it.
  useEffect(() => {
    if (open) {
      search.current?.focus({ preventScroll: true });
    }
  }, [open]);

  const wanted = simplified(query);
  const shown = users.filter((user) => simplified(user.name).includes(wanted));
  const total = users.length.toString();

  const keep = (id: string) => {
    setKeptId(id);
    setPendingId(null);
  };

  const confirmDelete = async (id: string) => {
    setBusy(true);
    setOutcome(null);
    try {
      const { error, response } = await client.DELETE('/admin/users/{profile_id}', {
        params: { path: { profile_id: id } },
      });
      // The status decides: an error response without a body comes back with no error at all.
      const key = response.ok ? null : errorMessageKey(error);
      // A user already gone is removed from the table too, so the list matches the storage.
      if (key === null || key === 'admin.error.profile_not_found') {
        onRemoved(id);
        // The row is about to disappear together with the focused button.
        search.current?.focus({ preventScroll: true });
      }
      setOutcome(
        key === null ? { kind: 'success', key: 'admin.users.deleted' } : { kind: 'error', key },
      );
    } catch (thrown) {
      setOutcome({ kind: 'error', key: errorMessageKey(thrown) });
    } finally {
      setBusy(false);
      keep(id);
    }
  };

  return (
    <div className="users-slot" data-open={open || undefined} inert={!open}>
      <aside className="drawer" aria-labelledby={titleId}>
        <div className="users-top">
          <header>
            <h1 id={titleId}>{t('admin.users.title')}</h1>
            <button
              type="button"
              className="drawer-close"
              aria-label={t('admin.users.close')}
              onClick={onClose}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </header>
          <input
            ref={search}
            type="search"
            aria-label={t('admin.users.search')}
            placeholder={t('admin.users.search')}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPendingId(null);
              setKeptId(null);
            }}
          />
          <p role="status">
            {wanted === ''
              ? fill(t('admin.users.count'), { total })
              : fill(t('admin.users.found'), { found: shown.length.toString(), total })}
          </p>
        </div>
        <ScrollArea className="users-list">
          {shown.length === 0 ? (
            <p>{t(users.length === 0 ? 'admin.users.empty' : 'admin.users.noMatch')}</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">{t('admin.users.name')}</th>
                  <th scope="col">{t('admin.users.language')}</th>
                  <td />
                </tr>
              </thead>
              <tbody>
                {shown.map((user) =>
                  user.id === pendingId ? (
                    <tr key={user.id} className="users-confirm">
                      <td colSpan={3}>
                        <p id={questionId}>
                          {fill(t('admin.users.confirmDelete'), { name: capitalized(user.name) })}
                        </p>
                        <button
                          type="button"
                          autoFocus
                          aria-describedby={questionId}
                          disabled={busy}
                          onClick={() => keep(user.id)}
                        >
                          {t('admin.users.cancel')}
                        </button>
                        <button
                          type="button"
                          data-danger
                          aria-describedby={questionId}
                          disabled={busy}
                          onClick={() => void confirmDelete(user.id)}
                        >
                          {t('admin.users.confirm')}
                        </button>
                      </td>
                    </tr>
                  ) : (
                    <tr key={user.id}>
                      <td>{capitalized(user.name)}</td>
                      <td>{t(`language.${user.language}`)}</td>
                      <td>
                        <button
                          type="button"
                          autoFocus={user.id === keptId}
                          disabled={busy}
                          onClick={() => {
                            setOutcome(null);
                            setPendingId(user.id);
                          }}
                        >
                          {t('admin.users.delete')}
                        </button>
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          )}
        </ScrollArea>
        <div className="users-status">
          <RequestStatus busy={busy} outcome={outcome} />
        </div>
      </aside>
    </div>
  );
}
