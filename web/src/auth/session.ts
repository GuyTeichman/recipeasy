/**
 * Who is signed in on this device (#47), as far as the app knows. The server decides every request;
 * this only says which screens to draw (the sign-in page, a reader's view) and holds the CSRF token
 * the API client sends on writes.
 *
 * The account (not the token) is remembered across visits, so a device opened offline still knows
 * whose it was. Until the server answers, a device that remembers nothing assumes no sign-in is
 * needed, as before #47: the first API answer (a 401) corrects it, and nothing is shown that the
 * server didn't send.
 */
import { useSyncExternalStore } from 'react';
import type { SessionOut, UserOut } from '../api/generated/recipeasy.schemas';

export const SESSION_KEY = 'recipeasy.session';

export interface Session {
  /** False while the server has no accounts: everyone may do everything. */
  authRequired: boolean;
  user: UserOut | null;
  /** Sent as X-CSRF-Token on every write; kept in memory only. */
  csrfToken: string | null;
}

export const NO_ACCOUNTS: Session = { authRequired: false, user: null, csrfToken: null };
export const SIGNED_OUT: Session = { authRequired: true, user: null, csrfToken: null };

/**
 * What a change of session means for the data on this device:
 * - `signed_out`: sign-in is needed and nobody is signed in (signed out here, or the session ended
 *   or was revoked on the server). The offline copy must go.
 * - `signed_in`: someone else than before is signed in. The copy starts afresh for them.
 */
export type SessionChange = 'signed_out' | 'signed_in';

function parse(raw: string | null): Session {
  try {
    const value = JSON.parse(raw ?? 'null') as Partial<Session> | null;
    if (value === null || typeof value.authRequired !== 'boolean') return NO_ACCOUNTS;
    const user = value.user;
    const valid =
      user === null ||
      (typeof user?.id === 'string' &&
        typeof user.username === 'string' &&
        (user.role === 'owner' || user.role === 'reader'));
    return valid
      ? { authRequired: value.authRequired, user: user ?? null, csrfToken: null }
      : NO_ACCOUNTS;
  } catch {
    return NO_ACCOUNTS;
  }
}

function load(): Session {
  try {
    return parse(localStorage.getItem(SESSION_KEY));
  } catch {
    return NO_ACCOUNTS;
  }
}

let current = load();
const listeners = new Set<() => void>();
const changeListeners = new Set<(change: SessionChange) => void>();

export function getSession(): Session {
  return current;
}

/** What `next` means for the device's data, coming from `before`; null when nothing changes. */
export function sessionChange(before: Session, next: Session): SessionChange | null {
  const signedOut = (s: Session) => s.authRequired && s.user === null;
  if (signedOut(next)) return signedOut(before) ? null : 'signed_out';
  if (next.user !== null && next.user.id !== before.user?.id) return 'signed_in';
  return null;
}

function apply(next: Session) {
  const change = sessionChange(current, next);
  current = next;
  try {
    localStorage.setItem(
      SESSION_KEY,
      JSON.stringify({ authRequired: next.authRequired, user: next.user }),
    );
  } catch {
    // Not remembered across visits, but still applied for this one.
  }
  for (const listener of listeners) listener();
  if (change !== null) for (const listener of changeListeners) listener(change);
}

/** The server's answer to GET or POST /api/session. */
export function setSession(out: SessionOut) {
  apply({ authRequired: out.auth_required, user: out.user, csrfToken: out.csrf_token });
}

/** The server said 401: whatever this device thought, nobody is signed in now. */
export function sessionEnded() {
  apply(SIGNED_OUT);
}

/** Be told when a sign-in or sign-out changes whose device this is (main.tsx clears the copy). */
export function onSessionChange(listener: (change: SessionChange) => void): () => void {
  changeListeners.add(listener);
  return () => changeListeners.delete(listener);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSession(): Session {
  return useSyncExternalStore(subscribe, getSession);
}

/** Whether this session may change anything: an owner, or anyone while there are no accounts. */
export function canWrite(session: Session): boolean {
  return !session.authRequired || session.user?.role === 'owner';
}

export function useCanWrite(): boolean {
  return canWrite(useSession());
}

/** Back to what a device that never signed in knows, for tests. */
export function resetSession() {
  try {
    localStorage.removeItem(SESSION_KEY);
  } catch {
    // Nothing stored.
  }
  current = NO_ACCOUNTS;
  for (const listener of listeners) listener();
}
