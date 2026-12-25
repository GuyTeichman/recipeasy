import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';

// The backup notice, hidden for a week on this device (#382). Storage can throw (disabled, private
// mode); then nothing is remembered and the notice shows, which is the safe side.

export const BANNER_HIDDEN_KEY = 'recipeasy.backupNoticeHidden';
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

/** Which warning this is: a hide covers only the one hidden, so a new problem shows at once. */
export function kind(status: BackupStatusOut): string {
  return `${status.state}/${status.offsite?.state ?? 'none'}`;
}

// Failing, or no backup for two days (a failure that gave no message), here or off-site.
const SERIOUS = new Set(['failing', 'stale']);

/**
 * Whether the notice may be hidden: never while a backup, here or off-site, is failing or has not
 * been made for two days. "Not set up" and "incomplete" (made, but without a missing photo) may.
 */
export function canHide(status: BackupStatusOut): boolean {
  return !SERIOUS.has(status.state) && !SERIOUS.has(status.offsite?.state ?? 'none');
}

/** Hide the notice on this device for seven days from `now` (ms), if it may be hidden. */
export function hideForAWeek(status: BackupStatusOut, now: number) {
  if (!canHide(status)) return;
  try {
    localStorage.setItem(
      BANNER_HIDDEN_KEY,
      JSON.stringify({ until: now + WEEK_MS, kind: kind(status) }),
    );
  } catch {
    // Not remembered; hidden only until the page is opened again.
  }
}

/** Whether the notice for this status was hidden here, and the week is not over at `now` (ms). */
export function isHidden(status: BackupStatusOut, now: number): boolean {
  if (!canHide(status)) return false;
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(BANNER_HIDDEN_KEY) ?? 'null');
    if (typeof stored !== 'object' || stored === null) return false;
    const { until, kind: hidden } = stored as Record<string, unknown>;
    // Never more than a week ahead either, so a clock that was fast can't hide it for longer.
    return (
      typeof until === 'number' && now < until && until - now <= WEEK_MS && hidden === kind(status)
    );
  } catch {
    return false;
  }
}
