/**
 * Table of the enrolled users, with a confirmed delete for each one.
 */
import { useId, useState } from 'react';
import type { ApiClient, components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import { errorMessageKey, fill } from './messages.ts';
import { RequestStatus } from './RequestStatus.tsx';
import type { RequestOutcome } from './useAdminRequest.ts';

/** An enrolled user as listed by the backend. */
export type EnrolledUser = components['schemas']['EnrolledUserResponse'];

/** Props of {@link UserList}. */
export interface UserListProps {
  /** Client used to delete users. */
  readonly client: ApiClient;
  /** Users to show, sorted by the backend. */
  readonly users: readonly EnrolledUser[];
  /** Called with the identifier of a user who is no longer enrolled. */
  readonly onRemoved: (id: string) => void;
}

/**
 * Lists the users and deletes one only after the person confirms it.
 *
 * Deleting removes the voiceprint and the stored answers for good, so a single click is never
 * enough: the first one only asks for confirmation.
 *
 * @param props - Client, users and removal callback.
 */
export function UserList({ client, users, onRemoved }: UserListProps) {
  const { t } = useTranslation();
  const confirmId = useId();
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<RequestOutcome | null>(null);

  const pendingUser = users.find((user) => user.id === pendingId);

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
      }
      setOutcome(
        key === null ? { kind: 'success', key: 'admin.users.deleted' } : { kind: 'error', key },
      );
    } catch (thrown) {
      setOutcome({ kind: 'error', key: errorMessageKey(thrown) });
    } finally {
      setBusy(false);
      setPendingId(null);
    }
  };

  return (
    <section>
      <h2>{t('admin.users.title')}</h2>
      {users.length === 0 ? (
        <p>{t('admin.users.empty')}</p>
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
            {users.map((user) => (
              <tr key={user.id}>
                <td>{user.name}</td>
                <td>{t(`language.${user.language}`)}</td>
                <td>
                  <button
                    type="button"
                    disabled={busy || pendingId !== null}
                    onClick={() => {
                      setOutcome(null);
                      setPendingId(user.id);
                    }}
                  >
                    {t('admin.users.delete')}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {pendingUser !== undefined && (
        <div role="alertdialog" aria-labelledby={confirmId}>
          <p id={confirmId}>{fill(t('admin.users.confirmDelete'), { name: pendingUser.name })}</p>
          <button type="button" disabled={busy} onClick={() => void confirmDelete(pendingUser.id)}>
            {t('admin.users.confirm')}
          </button>
          <button type="button" disabled={busy} onClick={() => setPendingId(null)}>
            {t('admin.users.cancel')}
          </button>
        </div>
      )}
      <RequestStatus busy={busy} outcome={outcome} />
    </section>
  );
}
