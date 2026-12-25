import { describe, expect, it } from 'vitest';
import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';
import { backupBanner, backupBannerShort, formatBytes } from './banner';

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

// A fixed format so the expected text does not depend on the machine's locale or time zone.
const when = (iso: string) => `<${iso}>`;

describe('backupBanner', () => {
  it('says nothing while backups are ok', () => {
    expect(backupBanner(OK, when)).toBeNull();
  });

  it('gives the date failing began and the reason', () => {
    const failing: BackupStatusOut = {
      ...OK,
      state: 'failing',
      last_attempt_at: '2026-12-19T05:00:00Z',
      failing_since: '2026-12-19T03:00:00Z',
      last_error: "The backup folder isn't there (E:\\recipeasy-backups not found).",
    };
    expect(backupBanner(failing, when)).toBe(
      "Backups are failing since <2026-12-19T03:00:00Z>: The backup folder isn't there " +
        '(E:\\recipeasy-backups not found). Your recipes are not being backed up.',
    );
  });

  it('says what a backup lacks, without claiming nothing is backed up', () => {
    const incomplete: BackupStatusOut = {
      ...OK,
      state: 'incomplete',
      warning: 'The backup was made, but without photos/a.jpg, the photo of recipe "Plum jam".',
      warning_summary: 'The last backup is missing 1 photo: Plum jam.',
    };
    expect(backupBanner(incomplete, when)).toBe('The last backup is missing 1 photo: Plum jam.');
  });

  it('gives the last success when backups are stale', () => {
    const stale: BackupStatusOut = { ...OK, state: 'stale' };
    expect(backupBanner(stale, when)).toBe(
      'No backup since <2026-12-18T03:00:00Z>. Your recipes are not being backed up.',
    );
  });

  it('says when no backup has been made yet', () => {
    const never: BackupStatusOut = { ...OK, state: 'stale', last_success_at: null };
    expect(backupBanner(never, when)).toBe(
      'No backup has been made yet. Your recipes are not being backed up.',
    );
  });

  it('says nothing about a first backup that is running now', () => {
    const first: BackupStatusOut = { ...OK, state: 'stale', last_success_at: null, running: true };
    expect(backupBanner(first, when)).toBeNull();
  });

  it('says when backups are not set up', () => {
    const off: BackupStatusOut = { ...OK, state: 'not_configured', target: null };
    expect(backupBanner(off, when)).toBe(
      'Backups are not set up. Your recipes are not being backed up.',
    );
  });

  it('ignores an answer that is not a backup status', () => {
    expect(backupBanner([] as unknown as BackupStatusOut, when)).toBeNull();
    expect(backupBanner(undefined, when)).toBeNull();
  });
});

const OFFSITE_OK: NonNullable<BackupStatusOut['offsite']> = {
  state: 'ok',
  last_attempt_at: '2026-12-18T03:00:00Z',
  last_success_at: '2026-12-18T03:00:00Z',
  failing_since: null,
  last_error: null,
  last_check_at: '2026-12-18T03:00:00Z',
  last_snapshot: '2026-12-18T030000Z',
};

describe('backupBanner with an off-site copy', () => {
  it('says nothing while both copies are ok', () => {
    expect(backupBanner({ ...OK, offsite: OFFSITE_OK }, when)).toBeNull();
  });

  it('warns about a failing off-site copy even while the local one is ok', () => {
    const offsite = {
      ...OFFSITE_OK,
      state: 'failing' as const,
      last_attempt_at: '2026-12-19T03:00:00Z',
      failing_since: '2026-12-19T03:00:00Z',
      last_error: "The off-site upload failed: rclone isn't installed (not found on PATH).",
    };
    expect(backupBanner({ ...OK, offsite }, when)).toBe(
      'The off-site copy is failing since <2026-12-19T03:00:00Z>: The off-site upload failed: ' +
        "rclone isn't installed (not found on PATH). Your recipes have no up-to-date copy away " +
        'from home.',
    );
  });

  it('gives both warnings when both copies fail', () => {
    const local: BackupStatusOut = {
      ...OK,
      state: 'failing',
      failing_since: '2026-12-19T03:00:00Z',
      last_error: 'The backup drive is full.',
      offsite: {
        ...OFFSITE_OK,
        state: 'failing',
        failing_since: '2026-12-17T03:00:00Z',
        last_error: 'The off-site upload failed: x',
      },
    };
    expect(backupBanner(local, when)).toBe(
      'Backups are failing since <2026-12-19T03:00:00Z>: The backup drive is full. Your recipes ' +
        'are not being backed up. The off-site copy is failing since <2026-12-17T03:00:00Z>: The ' +
        'off-site upload failed: x Your recipes have no up-to-date copy away from home.',
    );
  });

  it('warns about a stale off-site copy only while the local one is ok', () => {
    const offsite = { ...OFFSITE_OK, state: 'stale' as const };
    expect(backupBanner({ ...OK, offsite }, when)).toBe(
      'No off-site copy since <2026-12-18T03:00:00Z>. Your recipes have no up-to-date copy away ' +
        'from home.',
    );
    const localFailing: BackupStatusOut = {
      ...OK,
      state: 'failing',
      last_error: 'x',
      failing_since: null,
      last_attempt_at: null,
      offsite,
    };
    expect(backupBanner(localFailing, when)).toBe(
      'Backups are failing: x Your recipes are not being backed up.',
    );
  });

  it('says nothing about a first off-site copy that is not made yet while a backup runs', () => {
    const offsite = {
      ...OFFSITE_OK,
      state: 'stale' as const,
      last_success_at: null,
      last_check_at: null,
      last_attempt_at: null,
    };
    expect(backupBanner({ ...OK, running: true, offsite }, when)).toBeNull();
    expect(backupBanner({ ...OK, offsite }, when)).toBe(
      'No off-site copy has been made yet. Your recipes have no up-to-date copy away from home.',
    );
  });
});

// A phone's notice (#382): short for "not set up", the full words for anything worse.
describe('backupBannerShort', () => {
  it('is short while backups are not set up', () => {
    expect(backupBannerShort({ ...OK, state: 'not_configured', target: null })).toBe(
      'Your recipes are not being backed up.',
    );
  });

  it('has nothing shorter for a failure, or once an off-site copy has something to say', () => {
    expect(backupBannerShort({ ...OK, state: 'failing', last_error: 'x' })).toBeNull();
    expect(backupBannerShort({ ...OK, state: 'stale' })).toBeNull();
    const offsite = { ...OFFSITE_OK, state: 'failing' as const, last_error: 'y' };
    expect(backupBannerShort({ ...OK, state: 'not_configured', offsite })).toBeNull();
    expect(backupBannerShort(OK)).toBeNull();
    expect(backupBannerShort(undefined)).toBeNull();
  });
});

describe('formatBytes', () => {
  it('rounds to one decimal in the largest unit under 1000', () => {
    expect(formatBytes(512)).toBe('512 bytes');
    expect(formatBytes(1_500)).toBe('1.5 kB');
    expect(formatBytes(183_500_000)).toBe('183.5 MB');
    expect(formatBytes(2_000_000_000)).toBe('2 GB');
  });
});
