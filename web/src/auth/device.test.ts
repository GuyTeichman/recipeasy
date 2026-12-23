import { afterEach, describe, expect, it, vi } from 'vitest';
import { MARKS_KEY } from '../shopping/marks';
import { CHOSEN_KEY } from '../shopping/selection';
import { fakeApi } from '../test/fakeApi';
import { handleSessionChanges, signOutHere } from './device';
import { getSession, resetSession, sessionEnded, setSession, SIGNED_OUT } from './session';

const clearOfflineCopy = vi.hoisted(() => vi.fn<() => Promise<void>>(async () => undefined));
vi.mock('../offline/controller', () => ({ clearOfflineCopy }));

const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const EZRA = { id: 'u-ezra', username: 'Ezra', role: 'reader' as const };
const as = (user: typeof DANA | typeof EZRA) =>
  setSession({ auth_required: true, user, csrf_token: 't' });

afterEach(() => {
  resetSession();
  clearOfflineCopy.mockClear();
});

describe('the device across sessions (#47)', () => {
  it('keeps the screens for the same account, starts afresh for another', async () => {
    const env = { clearQueries: vi.fn<() => void>(), refreshOffline: vi.fn<() => void>() };
    const stop = handleSessionChanges(env);
    as(DANA);
    await vi.waitFor(() => expect(env.refreshOffline).toHaveBeenCalledTimes(1));
    env.refreshOffline.mockClear();
    localStorage.setItem(CHOSEN_KEY, '[]');
    localStorage.setItem(MARKS_KEY, '{}');
    env.clearQueries.mockClear();
    clearOfflineCopy.mockClear();

    sessionEnded(); // expired: the copy goes, the screens stay
    expect(clearOfflineCopy).toHaveBeenCalledTimes(1);
    expect(env.clearQueries).not.toHaveBeenCalled();
    as(DANA); // back: only the copy is filled again
    expect(env.clearQueries).not.toHaveBeenCalled();
    expect(env.refreshOffline).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem(CHOSEN_KEY)).toBe('[]');
    expect(localStorage.getItem(MARKS_KEY)).toBe('{}');

    sessionEnded();
    as(EZRA); // another account: nothing of Dana's
    expect(env.clearQueries).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem(CHOSEN_KEY)).toBeNull();
    expect(localStorage.getItem(MARKS_KEY)).toBeNull();
    await vi.waitFor(() => expect(env.refreshOffline).toHaveBeenCalledTimes(2));
    stop();
  });

  it('signs out here even when deleting what the device holds fails', async () => {
    as(DANA);
    fakeApi({ 'DELETE /api/session': () => [204, null] });
    const clearQueries = vi.fn<() => void>();
    await expect(
      signOutHere({
        clearQueries,
        deleteDrafts: () => Promise.reject(new Error('storage broke')),
      }),
    ).rejects.toThrow('storage broke');
    expect(clearQueries).toHaveBeenCalled();
    expect(getSession()).toEqual(SIGNED_OUT);
  });
});
