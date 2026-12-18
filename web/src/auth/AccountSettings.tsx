import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useId, useState } from 'react';
import { useChangePassword } from '../api/generated/recipeasy';
import { useDrafts } from '../drafts/start';
import { deleteVisibleDrafts } from '../drafts/store';
import { signOutHere } from './device';
import { useSession } from './session';

/** Settings' first section once accounts exist (#47): who is signed in, their password, signing out. */
export function AccountSettings() {
  const session = useSession();
  if (session.user === null) return null;
  return (
    <section aria-labelledby="account-heading" className="settings-section account-form">
      <h2 id="account-heading">Account</h2>
      <p>
        Signed in as <strong>{session.user.username}</strong> (
        {session.user.role === 'owner'
          ? 'owner'
          : 'reader: reads, searches and makes shopping lists'}
        ).
      </p>
      <SignOut />
      <ChangePassword username={session.user.username} />
    </section>
  );
}

function SignOut() {
  const queryClient = useQueryClient();
  const drafts = useDrafts();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const unsent = drafts?.length ?? 0;

  const signOut = async () => {
    setBusy(true);
    setError(null);
    try {
      await signOutHere({
        clearQueries: () => queryClient.clear(),
        deleteDrafts: deleteVisibleDrafts,
      });
    } catch {
      setError('Signing out needs the server: check the connection, then try again.');
      setBusy(false);
    }
  };

  if (confirming) {
    return (
      <div role="alert" className="inline-error sign-out-warning">
        <p>
          {unsent === 1 ? '1 draft on this device is' : `${unsent} drafts on this device are`} not
          uploaded. Signing out deletes {unsent === 1 ? 'it' : 'them'} from this device, with the
          offline copy. Upload {unsent === 1 ? 'it' : 'them'} from the Drafts page first to keep{' '}
          {unsent === 1 ? 'it' : 'them'}.
        </p>
        <p className="actions">
          <button type="button" className="danger" disabled={busy} onClick={() => void signOut()}>
            Sign out and delete {unsent === 1 ? 'it' : 'them'}
          </button>
          <button type="button" onClick={() => setConfirming(false)}>
            Cancel
          </button>
        </p>
        {error !== null && <p>{error}</p>}
      </div>
    );
  }
  return (
    <>
      <p className="muted">
        Signing out deletes this device&apos;s offline copy and its drafts, so nobody else holding
        it can read them.
      </p>
      <p>
        <button
          type="button"
          disabled={busy}
          onClick={() => (unsent > 0 ? setConfirming(true) : void signOut())}
        >
          {busy ? 'Signing out…' : 'Sign out'}
        </button>
      </p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </>
  );
}

function fieldError(error: unknown, field: 'current' | 'new'): string | null {
  const detail = (error as { info?: { detail?: unknown } } | null)?.info?.detail;
  if (!Array.isArray(detail)) return null;
  const found = detail.find((d: { loc?: unknown[] }) => d.loc?.[1] === field) as
    { msg?: string } | undefined;
  return found?.msg ?? null;
}

function ChangePassword({ username }: { username: string }) {
  const ids = { current: useId(), next: useId(), again: useId() };
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [again, setAgain] = useState('');
  const [mismatch, setMismatch] = useState(false);
  const change = useChangePassword({
    mutation: {
      onSuccess: () => {
        setCurrent('');
        setNext('');
        setAgain('');
      },
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setMismatch(next !== again);
    if (next !== again) return;
    change.mutate({ data: { current, new: next } });
  };

  const currentError = change.isError ? fieldError(change.error, 'current') : null;
  const newError = change.isError ? fieldError(change.error, 'new') : null;
  return (
    <form onSubmit={submit} aria-labelledby="password-heading" className="change-password">
      <h3 id="password-heading">Change your password</h3>
      {/* For the browser's password manager: which account this is. */}
      <input type="text" hidden readOnly autoComplete="username" value={username} />
      <div className="field">
        <label htmlFor={ids.current}>Current password</label>
        <input
          id={ids.current}
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(event) => setCurrent(event.target.value)}
        />
        {currentError && <p className="inline-error">{currentError}</p>}
      </div>
      <div className="field">
        <label htmlFor={ids.next}>New password (at least 12 characters)</label>
        <input
          id={ids.next}
          type="password"
          autoComplete="new-password"
          required
          minLength={12}
          value={next}
          onChange={(event) => setNext(event.target.value)}
        />
        {newError && <p className="inline-error">{newError}</p>}
      </div>
      <div className="field">
        <label htmlFor={ids.again}>New password again</label>
        <input
          id={ids.again}
          type="password"
          autoComplete="new-password"
          required
          value={again}
          onChange={(event) => setAgain(event.target.value)}
        />
        {mismatch && <p className="inline-error">The two new passwords differ.</p>}
      </div>
      <p role="status" className="live-status">
        {change.isSuccess ? 'Password changed. Your other devices are signed out.' : ''}
      </p>
      {change.isError && currentError === null && newError === null && (
        <p role="alert" className="inline-error">
          Could not change the password. Try again.
        </p>
      )}
      <button type="submit" disabled={change.isPending}>
        Change password
      </button>
    </form>
  );
}
