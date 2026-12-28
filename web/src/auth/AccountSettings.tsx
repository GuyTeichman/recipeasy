import { type FormEvent, type ReactNode, useEffect, useId, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { apiError } from '../api/errors';
import { useChangePassword } from '../api/generated/recipeasy';
import { SettingsRow } from '../pages/SettingsParts';
import { useSession } from './session';
import { useSignOutHere } from './useSignOutHere';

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

/**
 * What the header's Sign out passes on to Settings when it stopped to ask: the Account row asks at
 * once, about the drafts it found (null: they could not be read).
 */
export type ConfirmSignOut = { confirmSignOut: true; unsent: number | null };

/** Who is signed in, and signing out, which first asks while this device holds unsent drafts. */
function Account({ who }: { who: ReactNode }) {
  const { signOut, busy, error, unsent, found, forget } = useSignOutHere();
  const [confirming, setConfirming] = useState(false);
  // Sent here by the header's Sign out, which found drafts not uploaded: the question is asked at
  // once, also when the gear is used on Settings itself, each time it is.
  const { state, key, pathname, search } = useLocation();
  const navigate = useNavigate();
  const sent =
    (state as ConfirmSignOut | null)?.confirmSignOut === true ? (state as ConfirmSignOut) : null;
  const [askedFor, setAskedFor] = useState<string | null>(null);
  if (sent !== null && askedFor !== key) {
    setAskedFor(key);
    found(sent.unsent);
    setConfirming(true);
  }
  // Asked once: a reload or Back does not ask again.
  useEffect(() => {
    if (sent !== null) void navigate(pathname + search, { replace: true, state: null });
  }, [sent, navigate, pathname, search]);

  const ask = () =>
    void signOut().then((outcome) => {
      if (typeof outcome === 'object') setConfirming(true);
    });
  const cancel = () => {
    setConfirming(false);
    forget();
  };

  // Not while the drafts are still being read, nor once there are none after all.
  const asking = confirming && unsent !== undefined && unsent !== 0;
  const them = unsent === 1 ? 'it' : 'them';
  // Under the row, full width: the warning about unsent drafts, or why signing out failed.
  const more = asking ? (
    <div role="alert" className="notice notice-error sign-out-warning">
      {unsent === null ? (
        <p>
          The drafts on this device could not be read, so some may not be uploaded. Signing out
          deletes them from this device, with the offline copy. Open the Drafts page first to check.
        </p>
      ) : (
        <p>
          {unsent === 1 ? '1 draft on this device is' : `${unsent} drafts on this device are`} not
          uploaded. Signing out deletes {them} from this device, with the offline copy. Upload{' '}
          {them} from the Drafts page first to keep {them}.
        </p>
      )}
      <p className="actions">
        <button
          type="button"
          className="button danger"
          disabled={busy}
          onClick={() => void signOut({ deleting: true })}
        >
          Sign out and delete {them}
        </button>
        <button className="button" type="button" onClick={cancel}>
          Cancel
        </button>
      </p>
      {error !== null && <p>{error}</p>}
    </div>
  ) : error !== null ? (
    <p role="alert" className="notice notice-error">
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
        asking ? undefined : (
          <button className="button" type="button" disabled={busy} onClick={ask}>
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
        {currentError && <p className="notice notice-error">{currentError}</p>}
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
        {newError && <p className="notice notice-error">{newError}</p>}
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
        {mismatch && <p className="notice notice-error">The two new passwords differ.</p>}
      </div>
      <p role="status" className="live-status">
        {change.isSuccess ? 'Password changed. Your other devices are signed out.' : ''}
      </p>
      {change.isError && currentError === null && newError === null && (
        <p role="alert" className="notice notice-error">
          Could not change the password. Try again.
        </p>
      )}
      <button className="button" type="submit" disabled={change.isPending}>
        Change password
      </button>
    </form>
  );
}
