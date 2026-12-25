import { afterEach, describe, expect, it, vi } from 'vitest';
import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';
import { BANNER_HIDDEN_KEY, canHide, hideForAWeek, isHidden } from './hide';

const OK: BackupStatusOut = {
  state: 'ok',
  running: false,
  target: 'E:\\recipeasy-backups',
  last_attempt_at: '2026-12-18T03:00:00Z',
  last_success_at: '2026-12-18T03:00:00Z',
  failing_since: null,
  last_snapshot: '2026-12-18T030000Z',
  last_error: null,
  warning: null,
  warning_summary: null,
  files: 3,
  bytes: 183_500_000,
  snapshots: 7,
  offsite: null,
};
const NOT_SET_UP: BackupStatusOut = { ...OK, state: 'not_configured', target: null };
const STALE: BackupStatusOut = { ...OK, state: 'stale' };
const INCOMPLETE: BackupStatusOut = {
  ...OK,
  state: 'incomplete',
  warning_summary: 'The last backup is missing 1 photo: Plum jam.',
};
const FAILING: BackupStatusOut = { ...OK, state: 'failing', last_error: 'No drive.' };
const OFFSITE_FAILING: BackupStatusOut = {
  ...OK,
  state: 'not_configured',
  offsite: {
    state: 'failing',
    last_attempt_at: '2026-12-19T05:00:00Z',
    last_success_at: null,
    failing_since: '2026-12-19T05:00:00Z',
    last_error: 'No network.',
    last_check_at: null,
    last_snapshot: null,
  },
};

// A fixed clock: noon on 1 December 2026, UTC, and a week as counted by hand.
const NOON = Date.UTC(2026, 11, 1, 12, 0, 0);
const WEEK_MS = 7 * 24 * 60 * 60 * 1000; // 604 800 000

afterEach(() => {
  localStorage.removeItem(BANNER_HIDDEN_KEY);
  vi.restoreAllMocks();
});

describe('hiding the backup notice for a week (#382)', () => {
  it('stays hidden for seven days, then comes back', () => {
    hideForAWeek(NOT_SET_UP, NOON);

    expect(isHidden(NOT_SET_UP, NOON)).toBe(true);
    // 7 December 2026, 11:59:59.999: still within the week.
    expect(isHidden(NOT_SET_UP, Date.UTC(2026, 11, 8, 11, 59, 59, 999))).toBe(true);
    // 8 December 2026, noon: the week is over.
    expect(isHidden(NOT_SET_UP, Date.UTC(2026, 11, 8, 12, 0, 0))).toBe(false);
    expect(isHidden(NOT_SET_UP, NOON + WEEK_MS + 1)).toBe(false);
  });

  it('is shown when nothing was hidden', () => {
    expect(isHidden(NOT_SET_UP, NOON)).toBe(false);
  });

  it('comes back at once for a different problem than the one hidden', () => {
    hideForAWeek(NOT_SET_UP, NOON);
    // Backups were set up meanwhile, and the first one lacks a photo: a new warning.
    expect(isHidden(INCOMPLETE, NOON + 60_000)).toBe(false);
  });

  it('never hides a failing backup, here or off-site, nor one with no backup for two days', () => {
    expect(canHide(FAILING)).toBe(false);
    expect(canHide(OFFSITE_FAILING)).toBe(false);
    expect(canHide(STALE)).toBe(false);
    expect(canHide({ ...OK, offsite: { ...OFFSITE_FAILING.offsite!, state: 'stale' } })).toBe(
      false,
    );
    expect(canHide(NOT_SET_UP)).toBe(true);
    expect(canHide(INCOMPLETE)).toBe(true);

    hideForAWeek(FAILING, NOON);
    expect(isHidden(FAILING, NOON)).toBe(false);
    expect(localStorage.getItem(BANNER_HIDDEN_KEY)).toBeNull();
  });

  it('shows a failure that starts while a lesser warning is hidden', () => {
    hideForAWeek(NOT_SET_UP, NOON);
    expect(isHidden(OFFSITE_FAILING, NOON + 60_000)).toBe(false);
  });

  it('is not hidden longer than a week by a hide stored while the clock was ahead', () => {
    // Hidden on 1 January 2027 by a clock a month fast; the clock now says 1 December 2026.
    hideForAWeek(NOT_SET_UP, Date.UTC(2027, 0, 1, 12, 0, 0));
    expect(isHidden(NOT_SET_UP, NOON)).toBe(false);
    // Back to the hide's own time, the stored end is exactly a week off: within it.
    expect(isHidden(NOT_SET_UP, Date.UTC(2027, 0, 1, 12, 0, 0))).toBe(true);
  });

  it('shows the notice when what is stored cannot be read', () => {
    localStorage.setItem(BANNER_HIDDEN_KEY, 'not json');
    expect(isHidden(NOT_SET_UP, NOON)).toBe(false);
    localStorage.setItem(BANNER_HIDDEN_KEY, JSON.stringify({ until: 'soon', kind: 1 }));
    expect(isHidden(NOT_SET_UP, NOON)).toBe(false);
  });

  it('does not throw when storage is off', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('off', 'SecurityError');
    });
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('off', 'SecurityError');
    });
    expect(() => hideForAWeek(NOT_SET_UP, NOON)).not.toThrow();
    expect(isHidden(NOT_SET_UP, NOON)).toBe(false);
  });
});
