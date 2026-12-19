import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  canWrite,
  NO_ACCOUNTS,
  onSessionChange,
  resetSession,
  SESSION_KEY,
  sessionChange,
  followOtherTabs,
  getSession as current,
  sessionEnded,
  setSession,
  signedOutHere,
  SIGNED_OUT,
} from './session';

const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const EZRA = { id: 'u-ezra', username: 'Ezra', role: 'reader' as const };
const as = (user: typeof DANA | typeof EZRA) => ({ authRequired: true, user, csrfToken: 't' });

afterEach(() => resetSession());

describe('what a change of session means for the device', () => {
  it.each([
    [
      'a device that never signed in, told sign-in is needed',
      NO_ACCOUNTS,
      SIGNED_OUT,
      'signed_out',
    ],
    ['a signed-in device told its session ended', as(DANA), SIGNED_OUT, 'signed_out'],
    ['already signed out', SIGNED_OUT, SIGNED_OUT, null],
    ['the first sign-in', SIGNED_OUT, as(DANA), 'signed_in'],
    ['someone else signing in', as(DANA), as(EZRA), 'signed_in'],
    ['the same account, a new token', as(DANA), { ...as(DANA), csrfToken: 'u' }, null],
    ['still no accounts', NO_ACCOUNTS, NO_ACCOUNTS, null],
  ] as const)('%s', (_, before, next, change) => {
    expect(sessionChange(before, next)).toBe(change);
  });
});

describe('the session store', () => {
  it('remembers the account across visits, never the CSRF token', () => {
    setSession({ auth_required: true, user: DANA, csrf_token: 'secret-token' });
    const stored = localStorage.getItem(SESSION_KEY)!;
    expect(JSON.parse(stored)).toEqual({ authRequired: true, user: DANA });
    expect(stored).not.toContain('secret-token');
  });

  it('tells listeners when the device signs out, once', () => {
    const changes = vi.fn<(change: string) => void>();
    const stop = onSessionChange(changes);
    setSession({ auth_required: true, user: DANA, csrf_token: 't' });
    sessionEnded();
    sessionEnded();
    stop();
    expect(changes.mock.calls).toEqual([['signed_in'], ['signed_out']]);
    expect(current()).toEqual(SIGNED_OUT);
  });

  it('lets owners and everyone without accounts write, never readers or nobody', () => {
    expect(canWrite(NO_ACCOUNTS)).toBe(true);
    expect(canWrite(as(DANA))).toBe(true);
    expect(canWrite(as(EZRA))).toBe(false);
    expect(canWrite(SIGNED_OUT)).toBe(false);
  });
});

describe('an account coming back', () => {
  const changesOf = (steps: () => void) => {
    const changes = vi.fn<(change: string) => void>();
    const stop = onSessionChange(changes);
    steps();
    stop();
    return changes.mock.calls.map(([change]) => change);
  };

  it('to the screens it left, after its session ended on its own', () => {
    expect(
      changesOf(() => {
        setSession({ auth_required: true, user: DANA, csrf_token: 't' });
        sessionEnded();
        setSession({ auth_required: true, user: DANA, csrf_token: 'u' });
      }),
    ).toEqual(['signed_in', 'signed_out', 'returned']);
  });

  it('starts afresh after signing out here, or as another account', () => {
    expect(
      changesOf(() => {
        setSession({ auth_required: true, user: DANA, csrf_token: 't' });
        signedOutHere();
        setSession({ auth_required: true, user: DANA, csrf_token: 'u' });
        sessionEnded();
        setSession({ auth_required: true, user: EZRA, csrf_token: 'v' });
      }),
    ).toEqual(['signed_in', 'signed_out', 'signed_in', 'signed_out', 'signed_in']);
  });
});

describe('other tabs', () => {
  const stored = (value: unknown) =>
    window.dispatchEvent(
      new StorageEvent('storage', { key: SESSION_KEY, newValue: JSON.stringify(value) }),
    );

  it('signing out there signs out here; another account there asks the server', () => {
    const refresh = vi.fn<() => void>();
    const stop = followOtherTabs(refresh);
    setSession({ auth_required: true, user: DANA, csrf_token: 't' });
    stored({ authRequired: true, user: DANA });
    expect(refresh).not.toHaveBeenCalled();
    stored({ authRequired: true, user: EZRA });
    expect(refresh).toHaveBeenCalledTimes(1);
    stored({ authRequired: true, user: null });
    expect(current()).toEqual(SIGNED_OUT);
    stop();
  });
});
