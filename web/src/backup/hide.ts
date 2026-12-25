import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';

// The backup notice, hidden for a week on this device (#382). Storage can throw (disabled, private
// mode); then nothing is remembered and the notice shows, which is the safe side.

export const BANNER_HIDDEN_KEY = 'recipeasy.backupNoticeHidden';
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

/** Which warning this is: a hide covers only the one hidden, so a new problem shows at once. */
function kind(status: BackupStatusOut): string {
  return `${status.state}/${status.offsite?.state ?? 'none'}`;
}

/** Whether the notice may be hidden: never while a backup, here or off-site, is failing. */
export function canHide(status: BackupStatusOut): boolean {
  return status.state !== 'failing' && status.offsite?.state !== 'failing';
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
    return typeof until === 'number' && now < until && hidden === kind(status);
  } catch {
    return false;
  }
}
