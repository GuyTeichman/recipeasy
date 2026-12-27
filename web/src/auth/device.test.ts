import { afterEach, describe, expect, it, vi } from 'vitest';
import { OPENED_KEY } from '../search/recent';
import { MARKS_KEY } from '../shopping/marks';
import { CHOSEN_KEY, loadChosen, saveChosen } from '../shopping/lists';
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
  it('forgets on sign-out a shopping list that could not be stored either', async () => {
    as(DANA);
    fakeApi({ 'DELETE /api/session': () => [204, null] });
    const full = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    const recipeId = '00000000-0000-4000-8000-000000000001';
    saveChosen([{ recipeId, variantId: null, scale: null }]);
    full.mockRestore();
    expect(loadChosen()).toHaveLength(1);

    localStorage.setItem(OPENED_KEY, '["r1"]');

    await signOutHere({ clearQueries: () => undefined, deleteDrafts: async () => undefined });
    expect(loadChosen()).toEqual([]);
    expect(localStorage.getItem(OPENED_KEY)).toBeNull(); // nor what was opened (#392)
  });

  it('keeps the screens for the same account, starts afresh for another', async () => {
    const env = { clearQueries: vi.fn<() => void>(), refreshOffline: vi.fn<() => void>() };
    const stop = handleSessionChanges(env);
    as(DANA);
    await vi.waitFor(() => expect(env.refreshOffline).toHaveBeenCalledTimes(1));
    env.refreshOffline.mockClear();
    localStorage.setItem(CHOSEN_KEY, '[]');
    localStorage.setItem(MARKS_KEY, '{}');
    localStorage.setItem(OPENED_KEY, '["r1"]');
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
    expect(localStorage.getItem(OPENED_KEY)).toBe('["r1"]');

    sessionEnded();
    as(EZRA); // another account: nothing of Dana's
    expect(env.clearQueries).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem(CHOSEN_KEY)).toBeNull();
    expect(localStorage.getItem(MARKS_KEY)).toBeNull();
    expect(localStorage.getItem(OPENED_KEY)).toBeNull();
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
