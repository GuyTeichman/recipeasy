import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  canWrite,
  getSession,
  NO_ACCOUNTS,
  onSessionChange,
  resetSession,
  SESSION_KEY,
  sessionChange,
  sessionEnded,
  setSession,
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
    expect(getSession()).toEqual(SIGNED_OUT);
  });

  it('lets owners and everyone without accounts write, never readers or nobody', () => {
    expect(canWrite(NO_ACCOUNTS)).toBe(true);
    expect(canWrite(as(DANA))).toBe(true);
    expect(canWrite(as(EZRA))).toBe(false);
    expect(canWrite(SIGNED_OUT)).toBe(false);
  });
});
