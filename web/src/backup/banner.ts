import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';

const NOT_BACKED_UP = 'Your recipes are not being backed up.';

/** A time from the server, in the reader's own locale and time zone. */
export function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/**
 * The banner text for a backup status, or null when there is nothing to warn about: backups are ok,
 * or the first one is running now. `when` formats a time (injectable so tests need no locale).
 */
export function backupBanner(
  status: BackupStatusOut | undefined,
  when: (iso: string) => string = formatWhen,
): string | null {
  // Anything but a status object (a test's stub, an old server) shows no banner rather than a wrong one.
  if (status === undefined || typeof status !== 'object' || !('state' in status)) return null;
  const local = localBanner(status, when);
  // While the local copy is not ok, a stale off-site one follows from it and is not worth a second warning.
  const remote = offsiteBanner(status, when, { failingOnly: local !== null });
  const parts = [local, remote].filter((part): part is string => part !== null);
  return parts.length > 0 ? parts.join(' ') : null;
}

/**
 * The words for a phone's narrow screen (#382), where there are shorter ones: while backups are
 * simply not set up. Anything worse (a failure here or off-site) keeps its full words: null.
 */
export function backupBannerShort(status: BackupStatusOut | undefined): string | null {
  if (status === undefined || typeof status !== 'object' || !('state' in status)) return null;
  // Not set up here, a stale off-site copy is not mentioned (backupBanner); a failing one is.
  if (status.state !== 'not_configured' || status.offsite?.state === 'failing') return null;
  return NOT_BACKED_UP;
}

const NO_COPY_AWAY = 'Your recipes have no up-to-date copy away from home.';

function offsiteBanner(
  status: BackupStatusOut,
  when: (iso: string) => string,
  { failingOnly }: { failingOnly: boolean },
): string | null {
  const remote = status.offsite;
  if (!remote) return null;
  if (remote.state === 'failing') {
    const since = remote.failing_since ?? remote.last_attempt_at;
    const prefix = since
      ? `The off-site copy is failing since ${when(since)}`
      : 'The off-site copy is failing';
    return `${prefix}: ${remote.last_error ?? 'no reason given.'} ${NO_COPY_AWAY}`;
  }
  if (remote.state === 'stale' && !failingOnly) {
    if (remote.last_success_at) {
      return `No off-site copy since ${when(remote.last_success_at)}. ${NO_COPY_AWAY}`;
    }
    return status.running ? null : `No off-site copy has been made yet. ${NO_COPY_AWAY}`;
  }
  return null;
}

function localBanner(status: BackupStatusOut, when: (iso: string) => string): string | null {
  switch (status.state) {
    case 'failing': {
      const since = status.failing_since ?? status.last_attempt_at;
      const prefix = since ? `Backups are failing since ${when(since)}` : 'Backups are failing';
      return `${prefix}: ${status.last_error ?? 'no reason given.'} ${NOT_BACKED_UP}`;
    }
    case 'stale':
      if (status.last_success_at) {
        return `No backup since ${when(status.last_success_at)}. ${NOT_BACKED_UP}`;
      }
      return status.running ? null : `No backup has been made yet. ${NOT_BACKED_UP}`;
    case 'incomplete':
      return status.warning_summary ?? 'The last backup is incomplete.';
    case 'not_configured':
      return `Backups are not set up. ${NOT_BACKED_UP}`;
    default:
      return null;
  }
}

/** A byte count as a short decimal size: 183.5 MB. */
export function formatBytes(bytes: number): string {
  const units = ['bytes', 'kB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const rounded = unit === 0 ? value : Math.round(value * 10) / 10;
  return `${rounded} ${units[unit]}`;
}
