# Backups and restoring them

Recipeasy backs up its whole data folder every night: the database, recipe and step photos, and
import originals. Each backup is tested by restoring it before it counts. This page covers setting
it up, what the banner means, and how to restore.

**A backup holds all your private data**: every recipe, photo and imported page (and, once there
is a login, its password hashes). Keep the backup folder private: not shared on the network for
everyone, never in a cloud folder that syncs in plain text, and never in this repository.

## Setting it up

Pick a folder on a **second drive**, so that one failing drive can't take both the data and its
backups. Recipeasy compares volumes: on Windows each drive letter, on Linux each mounted filesystem.
A second partition of the *same* physical disk passes that check but doesn't protect against the disk
failing, so use a separate disk. The backup folder can't be inside the data folder or inside the
Recipeasy code folder (a public git repository). Then set `RECIPEASY_BACKUP_DIR` in the `.env` file at the repo root (never commit it), and
restart Recipeasy.

**PC (Windows), a second hard drive in the same PC.** This is the usual setup. The second drive has
its own drive letter, and Recipeasy treats each drive letter (each volume) as a separate drive:

```
RECIPEASY_BACKUP_DIR=E:\recipeasy-backups
```

Create the folder once (`mkdir E:\recipeasy-backups`). Recipeasy never creates it. If the drive is
missing, a backup fails and says so. It never quietly writes the backups to the wrong disk instead.

**PC, a USB drive or a NAS share.** The same, with that drive's letter or the share's path
(`\\nas\backups\recipeasy`). Some network shares can't hard-link files, and then every photo is
copied each night. That still works, but it takes more space.

**Raspberry Pi.** Use a USB drive that isn't the one holding the data (ADR-0004 puts the data on an
SSD, not the SD card), mounted at a fixed place:

```
RECIPEASY_BACKUP_DIR=/mnt/backup/recipeasy
```

**Only one drive.** A folder on the same drive (volume) as the data is refused. To allow it anyway, for
example when the off-site copy is your only copy off the machine, also set
`RECIPEASY_BACKUP_ALLOW_SAME_DEVICE=1`.

Recipeasy then checks once an hour while it is running. It backs up when the last successful backup
is 24 hours old, and right away the first time. A PC that was off or asleep backs up within an hour
of starting. To back up now, use **Back up now** in Settings, or run:

```bash
cd backend
uv run recipeasy-backup
```

The command exits with a non-zero code when the backup fails. Only one backup runs into a folder at
a time: a second one, say the command while the server's own backup is running, is refused straight
away (`.recipeasy-backup.lock` in the backup folder is how they tell, and the operating system
releases it if a process dies). Prefer the app's button while the server is running. The command
runs outside the server, so in the rare case where a photo is deleted at the same moment, it fails,
naming the photo, and you run it again.

## What's in the backup folder

```
E:\recipeasy-backups\
  2026-12-18T030000Z\        one snapshot (UTC time), complete on its own
    recipeasy.db
    photos\…   imports\…
    MANIFEST.json            size and sha256 of every file, counts, schema version
  latest.txt                 the newest verified snapshot
  .recipeasy-backup.lock     held while a backup runs
```

- **Snapshots are plain folders**, so you can read them without any tool.
- **Unchanged photos and originals are hard-linked** from the previous snapshot. Each snapshot looks
  like a full copy but costs only its new files.
- **Retention** keeps the newest snapshot of each of the last 7 days, 4 weeks and 12 months that have
  one, and never deletes the newest snapshot. Folders Recipeasy didn't make are left alone.
- **Unfinished snapshots are never kept.** A snapshot that fails partway leaves nothing behind
  (`.tmp-…` folders are cleaned up on the next run).

## The banner

A banner shows on every page, linked to Settings, whenever backups aren't `ok`:

| State | Meaning | What to do |
|---|---|---|
| failing | The last attempt failed; the reason is shown, e.g. "The backup folder isn't there (E:\recipeasy-backups not found). Is the backup drive connected?" | Fix the cause (connect the drive, free space), then **Back up now**. Otherwise the next hourly check retries. |
| stale | No successful backup for 48 hours, or none yet | Check that Recipeasy is running and the drive is connected. |
| not_configured | `RECIPEASY_BACKUP_DIR` isn't set | Set it (above). |

The status is kept in `backup-status.json` in the data folder. The server log has the full details
of any failure.

## Restoring

1. **Stop Recipeasy.**
2. Pick the snapshot to restore, normally the one `latest.txt` names.
3. Restore it into a **new or empty** folder:

   ```bash
   cd backend
   uv run recipeasy-restore E:\recipeasy-backups\2026-12-18T030000Z --data-dir D:\recipeasy-data-restored
   ```

   Or replace the current data folder. `--replace` moves it aside to
   `<folder>.before-restore-<time>` and never deletes it:

   ```bash
   uv run recipeasy-restore E:\recipeasy-backups\2026-12-18T030000Z --data-dir D:\recipeasy-data --replace
   ```

4. The command checks every file against `MANIFEST.json`, checks the database, upgrades a snapshot
   made by an older Recipeasy (one made by a newer Recipeasy is refused), and rebuilds the search
   rows. Then it prints the counts, e.g. `recipes: 42, variants: 7, photos: 63, originals: 12`.
   Compare them with what you expect. A damaged file is refused by name, and nothing is changed.
5. Point `RECIPEASY_DATA_DIR` at the restored folder if it's a new one, and start Recipeasy.
6. Once everything looks right, delete the `.before-restore-…` folder.

Every nightly backup already runs this same restore into a temporary folder and fails if it
wouldn't work. So a backup that counts as successful has already been restored once.
