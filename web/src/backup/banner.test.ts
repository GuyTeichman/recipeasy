import { describe, expect, it } from 'vitest';
import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';
import { backupBanner, formatBytes } from './banner';

const OK: BackupStatusOut = {
  state: 'ok',
  running: false,
  target: 'E:\\recipeasy-backups',
  last_attempt_at: '2026-12-18T03:00:00Z',
  last_success_at: '2026-12-18T03:00:00Z',
  failing_since: null,
  last_snapshot: '2026-12-18T030000Z',
  last_error: null,
  files: 3,
  bytes: 183_500_000,
  snapshots: 7,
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

describe('formatBytes', () => {
  it('rounds to one decimal in the largest unit under 1000', () => {
    expect(formatBytes(512)).toBe('512 bytes');
    expect(formatBytes(1_500)).toBe('1.5 kB');
    expect(formatBytes(183_500_000)).toBe('183.5 MB');
    expect(formatBytes(2_000_000_000)).toBe('2 GB');
  });
});
