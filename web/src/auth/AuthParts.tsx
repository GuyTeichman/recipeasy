import { type FormEvent, type ReactNode, useId, useState } from 'react';
import { Link } from 'react-router';
import { useSignIn } from '../api/generated/recipeasy';
import { signInErrorText } from './messages';
import { canWrite, setSession, useKeptFor, useSession } from './session';

/** The sign-in page in place of every page, while sign-in is needed and nobody is signed in (#47). */
export function AuthGate({ children }: { children: ReactNode }) {
  const session = useSession();
  const keptFor = useKeptFor();
  const signedOut = session.authRequired && session.user === null;
  if (signedOut && keptFor === null) return <SignInPage />;
  // A session that ended on its own keeps the screens behind the sign-in page, hidden and inert,
  // for the same account to come back to (a half-typed edit survives); keyed by account, so
  // another account signing in starts from fresh screens.
  return (
    <>
      {signedOut && <SignInPage />}
      <div key={keptFor ?? ''} className="kept-screens" hidden={signedOut} inert={signedOut}>
        {children}
      </div>
    </>
  );
}

export function SignInPage() {
  const usernameId = useId();
  const passwordId = useId();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const signIn = useSignIn({ mutation: { onSuccess: (session) => setSession(session) } });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    signIn.mutate({ data: { username, password } });
  };

  return (
    <main className="page sign-in">
      <h1 className="app-name">Recipeasy</h1>
      <form
        onSubmit={submit}
        className="sign-in-form account-form"
        aria-labelledby="sign-in-heading"
      >
        <h2 id="sign-in-heading">Sign in</h2>
        <div className="field">
          <label htmlFor={usernameId}>Username</label>
          <input
            id={usernameId}
            autoComplete="username"
            autoCapitalize="none"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor={passwordId}>Password</label>
          <input
            id={passwordId}
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        {signIn.isError && (
          <p role="alert" className="notice notice-error">
            {signInErrorText(signIn.error)}
          </p>
        )}
        <button type="submit" className="primary" disabled={signIn.isPending}>
          {signIn.isPending ? 'Signing in…' : 'Sign in'}
        </button>
        <p className="muted">
          No account? Ask whoever runs this Recipeasy to make you one. A forgotten password is reset
          by them too.
        </p>
      </form>
    </main>
  );
}

/** A page that changes the library: a reader is told it is for owners instead. */
export function OwnerOnly({ children }: { children: ReactNode }) {
  const session = useSession();
  // Signed out, the page stays as it was, hidden behind the sign-in page (see AuthGate).
  if (canWrite(session) || session.user === null) return children;
  return (
    <div className="owner-only">
      <h1>For owners only</h1>
      <p>
        You are signed in as {session.user?.username}, who can read recipes, search and make
        shopping lists, but not change anything.
      </p>
      <p>
        <Link to="/">Back to the recipes</Link>
      </p>
    </div>
  );
}
