import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, type ReactNode, useId, useState } from 'react';
import { apiError } from '../api/errors';
import { useChangePassword } from '../api/generated/recipeasy';
import { useDrafts } from '../drafts/start';
import { SettingsRow } from '../pages/SettingsParts';
import { deleteVisibleDrafts } from '../drafts/store';
import { signOutHere } from './device';
import { useSession } from './session';

/**
 * Settings' rows for the account once accounts exist (#47): who is signed in with the Sign out button
 * beside it, and the password.
 */
export function AccountSettings() {
  const session = useSession();
  if (session.user === null) return null;
  return (
    <>
      <Account
        who={
          <p>
            Signed in as <strong>{session.user.username}</strong> (
            {session.user.role === 'owner'
              ? 'owner'
              : 'reader: reads, searches and makes shopping lists'}
            ).
          </p>
        }
      />
      <SettingsRow
        headingId="password-heading"
        name="Password"
        choices
        line={<p className="muted">Changing it signs your other devices out.</p>}
        control={<ChangePassword username={session.user.username} />}
      />
    </>
  );
}

/** Who is signed in, and signing out, which first asks while this device holds unsent drafts. */
function Account({ who }: { who: ReactNode }) {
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

  // Under the row, full width: the warning about unsent drafts, or why signing out failed.
  const more = confirming ? (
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
  ) : error !== null ? (
    <p role="alert" className="inline-error">
      {error}
    </p>
  ) : undefined;

  return (
    <SettingsRow
      headingId="account-heading"
      name="Account"
      line={
        <>
          {who}
          <p className="muted">Signing out deletes this device&rsquo;s offline copy and drafts.</p>
        </>
      }
      control={
        confirming ? undefined : (
          <button
            type="button"
            disabled={busy}
            onClick={() => (unsent > 0 ? setConfirming(true) : void signOut())}
          >
            {busy ? 'Signing out…' : 'Sign out'}
          </button>
        )
      }
    >
      {more}
    </SettingsRow>
  );
}

function fieldError(error: unknown, field: 'current' | 'new'): string | null {
  const found = apiError(error).problems?.find((problem) => problem.loc[1] === field);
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
    <form onSubmit={submit} aria-label="Change your password" className="change-password">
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
