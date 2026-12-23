import { afterEach, expect, it } from 'vitest';
import { getOfflineState, OFFLINE_STATE_KEY, reloadOfflineState } from './store';

afterEach(() => {
  localStorage.clear();
  reloadOfflineState();
});

it('drops the pins an older version stored on this device', () => {
  localStorage.setItem(
    OFFLINE_STATE_KEY,
    JSON.stringify({ pinned: ['r1', 'r9'], recent: ['r2'], scales: {}, syncedAt: 7 }),
  );
  reloadOfflineState();
  expect(getOfflineState().recent).toEqual(['r2']);
  expect(getOfflineState().syncedAt).toBe(7);
  const stored: unknown = JSON.parse(localStorage.getItem(OFFLINE_STATE_KEY)!);
  expect(stored).not.toHaveProperty('pinned');
  expect(stored).toHaveProperty('recent', ['r2']);
});
