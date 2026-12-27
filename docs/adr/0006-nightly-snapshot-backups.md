# ADR-0006: Nightly snapshots of the whole data dir, not Litestream

- **Status:** accepted
- **Date:** 2026-12-18 (decided on #48, built in #157, #159 and #162)

## Context

The database, photos and import originals all live in the data dir, and losing any of them loses the cook's
recipes. #48 asked for "Litestream replication or a nightly SQLite backup, per the hosting decision", with photos
and originals included, a tested restore and visible failures. The host is the author's PC or a Raspberry Pi
([ADR-0004](0004-home-hosting.md)), so the method has to run on Windows too.

## Decision

The running app takes a nightly snapshot of the whole data dir with SQLite's online backup plus a copy of the
files, checks each one by restoring it, and uploads each verified snapshot off site with restic. The current
rules are in the design doc's [Backup and export](../design/09-security-backup-and-safety.md) and in
[`docs/backup.md`](../backup.md).

## Alternatives considered

As the design doc's *Stack options* section recorded it (moved here word for word, #373):

- Backup: a nightly copy using SQLite's backup command plus the files (chosen in #48 over Litestream, which covers only the database and doesn't support Windows).

## Consequences

One mechanism covers the database and the files together, at the cost of losing up to a day's changes between
snapshots; the off-site copy needs restic and rclone set up outside the app.
