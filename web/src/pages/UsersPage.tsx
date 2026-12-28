import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useId, useState } from 'react';
import { Link } from 'react-router';
import { LoadError } from '../api/LoadError';
import {
  getListUsersQueryKey,
  getSession,
  useCreateUser,
  useDeleteUser,
  useListUsers,
  useUpdateUser,
} from '../api/generated/recipeasy';
import type { UserAccountOut, UserCreateRole } from '../api/generated/recipeasy.schemas';
import { accountErrorText } from '../auth/messages';
import { setSession } from '../auth/session';
import { ServerDetails } from './SettingsParts';

const ROLE_HINTS: Record<UserCreateRole, string> = {
  owner: 'Owner: everything, accounts included',
  reader: 'Reader: reads, searches and makes shopping lists',
};

/** "today", "yesterday", "3 days ago", or the date. */
function lastSeen(iso: string | null, now = Date.now()): string {
  if (iso === null) return 'not signed in anywhere';
  const days = Math.floor((now - Date.parse(iso)) / 86_400_000);
  if (days <= 0) return 'last used today';
  if (days === 1) return 'last used yesterday';
  if (days < 30) return `last used ${days} days ago`;
  return `last used ${iso.slice(0, 10)}`;
}

/** /users: an owner's accounts (#47). The first owner is made on the server's terminal, never here. */
export function UsersPage() {
  const accounts = useListUsers();
  return (
    <>
      <p className="back">
        <Link to="/settings">Settings</Link>
      </p>
      <h1>Accounts</h1>
      <p className="muted">
        Everyone shares one library. An owner can change everything; a reader can read, search and
        make shopping lists. A forgotten password is reset here.
      </p>
      <ServerDetails>
        <p>
          A forgotten password can also be reset on the server, with{' '}
          <code>recipeasy-user passwd &lt;username&gt;</code>: the way back in when no owner can
          sign in.
        </p>
      </ServerDetails>
      {accounts.data !== undefined && accounts.isError && (
        <p role="alert" className="notice notice-error">
          Could not reload the accounts: showing them as last loaded.
        </p>
      )}
      {accounts.isPending ? (
        <p role="status">Loading accounts…</p>
      ) : accounts.data === undefined ? (
        <LoadError what="the accounts" />
      ) : (
        <ul className="account-list">
          {accounts.data.map((account) => (
            <AccountRow key={account.id} account={account} />
          ))}
        </ul>
      )}
      <NewAccount />
    </>
  );
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: getListUsersQueryKey() });
}

function AccountRow({ account }: { account: UserAccountOut }) {
  const refresh = useRefresh();
  const update = useUpdateUser({
    mutation: {
      onSuccess: () => {
        void refresh();
        // Your own role changed: what this device may show changes with it.
        if (account.is_you) void getSession().then(setSession, () => undefined);
      },
    },
  });
  const remove = useDeleteUser({ mutation: { onSuccess: refresh } });
  const [resetting, setResetting] = useState(false);
  const [password, setPassword] = useState('');
  const passwordId = useId();
  const busy = update.isPending || remove.isPending;
  const error = update.error ?? remove.error;
  const name = account.username;

  const change = (data: Parameters<typeof update.mutate>[0]['data']) =>
    update.mutate({ userId: account.id, data });

  const reset = (event: FormEvent) => {
    event.preventDefault();
    update.mutate(
      { userId: account.id, data: { password } },
      {
        onSuccess: () => {
          setResetting(false);
          setPassword('');
        },
      },
    );
  };

  return (
    <li className="account-row account-form">
      <div className="account-who">
        <strong>{name}</strong>
        {account.is_you && <span className="muted"> (you)</span>}
        <span className="account-role">{account.role === 'owner' ? 'Owner' : 'Reader'}</span>
        {account.disabled && <span className="account-disabled">Disabled</span>}
        <p className="muted">
          {account.sessions === 0
            ? 'Not signed in anywhere'
            : `Signed in on ${account.sessions} ${account.sessions === 1 ? 'device' : 'devices'}, ${lastSeen(account.last_seen_at)}`}
        </p>
      </div>
      <p className="account-actions">
        <button
          className="button"
          type="button"
          disabled={busy}
          onClick={() => {
            // Demoting yourself takes this page away at once: ask first.
            if (
              account.is_you &&
              account.role === 'owner' &&
              !window.confirm(
                'Make yourself a reader? You will no longer be able to change anything.',
              )
            )
              return;
            change({ role: account.role === 'owner' ? 'reader' : 'owner' });
          }}
        >
          {account.role === 'owner' ? 'Make reader' : 'Make owner'}
        </button>
        <button
          className="button"
          type="button"
          disabled={busy}
          onClick={() => {
            if (
              account.is_you &&
              !window.confirm(
                'Disable your own account? Every device of yours is signed out, this one too.',
              )
            )
              return;
            change({ disabled: !account.disabled });
          }}
        >
          {account.disabled ? 'Enable' : 'Disable'}
        </button>
        <button
          className="button"
          type="button"
          disabled={busy}
          onClick={() => setResetting(!resetting)}
        >
          Reset password
        </button>
      </p>
      {resetting && (
        <form onSubmit={reset} className="account-reset">
          <div className="field">
            <label htmlFor={passwordId}>New password for {name}</label>
            <input
              id={passwordId}
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>
          <button className="button" type="submit" disabled={busy}>
            Set it and sign {name} out everywhere
          </button>
        </form>
      )}
      {error != null && (
        <p role="alert" className="notice notice-error">
          {accountErrorText(error)}
        </p>
      )}
      {/* Apart from the other buttons, so a slip of the finger on Reset password cannot reach it (#389). */}
      <p className="account-delete">
        <button
          type="button"
          className="button danger"
          disabled={busy}
          onClick={() => {
            if (window.confirm(`Delete ${name}'s account? They are signed out everywhere.`))
              remove.mutate({ userId: account.id });
          }}
        >
          Delete account
        </button>
      </p>
    </li>
  );
}

function NewAccount() {
  const refresh = useRefresh();
  const ids = { username: useId(), password: useId(), role: useId() };
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<UserCreateRole>('reader');
  const create = useCreateUser({
    mutation: {
      onSuccess: () => {
        setUsername('');
        setPassword('');
        void refresh();
      },
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate({ data: { username, password, role } });
  };

  return (
    <form
      onSubmit={submit}
      aria-labelledby="new-account-heading"
      className="settings-section account-form"
    >
      <h2 id="new-account-heading">New account</h2>
      <div className="field">
        <label htmlFor={ids.username}>Username</label>
        <input
          id={ids.username}
          autoComplete="off"
          required
          value={username}
          onChange={(event) => setUsername(event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor={ids.password}>Password (at least 12 characters)</label>
        <input
          id={ids.password}
          type="password"
          autoComplete="new-password"
          required
          minLength={12}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor={ids.role}>Role</label>
        <select
          id={ids.role}
          value={role}
          onChange={(event) => setRole(event.target.value as UserCreateRole)}
        >
          {(['reader', 'owner'] as const).map((value) => (
            <option key={value} value={value}>
              {ROLE_HINTS[value]}
            </option>
          ))}
        </select>
      </div>
      {create.isError && (
        <p role="alert" className="notice notice-error">
          {accountErrorText(create.error)}
        </p>
      )}
      <p role="status" className="live-status">
        {create.isSuccess ? `Created ${create.data.username}.` : ''}
      </p>
      <button type="submit" className="button primary" disabled={create.isPending}>
        Create account
      </button>
    </form>
  );
}
