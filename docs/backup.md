# Backups and restoring them

Recipeasy backs up its whole data folder every night: the database, recipe and step photos, and
import originals. Each backup is tested before it counts, with the checks a restore makes: every file
against the size and hash its manifest recorded, read where it lies in the backup, and the database
opened in a temp folder. This page covers setting it up, what the banner means, and how to restore.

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
runs outside the server, so in the rare case where a photo is deleted at the same moment, it fails or
says the photo is missing, naming it, and you run it again.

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
- **A lost photo's last copy is kept.** While a backup lacks a file that is missing from the data folder, the newest
  snapshot that still holds it is never deleted. Retention goes on as usual once the file is back, or no recipe uses
  it any more.
- **The last backup before an update is kept too**, even if you back up again the same day. Retention
  keeps the newest snapshot made by each of the last 3 versions of Recipeasy, and the newest at each
  of the last 3 database versions. Each `MANIFEST.json` names both (`app_version`,
  `schema_version`). To go back after an update, follow
  [If an update goes wrong](deploy.md#if-an-update-goes-wrong).
- **Unfinished snapshots are never kept.** A snapshot that fails partway leaves nothing behind
  (`.tmp-…` folders are cleaned up on the next run).

## The banner

A banner shows on the Recipes page and on Settings, linked to Settings, whenever backups aren't `ok`
(not while the app is offline, when nothing can be done about it). **Hide for a week** puts it off on
that device for seven days; it comes back sooner if the problem changes, and a failing or stale backup, here
or off-site, can't be hidden at all.

| State | Meaning | What to do |
|---|---|---|
| failing | The last attempt failed; the reason is shown, e.g. "The backup folder isn't there (E:\recipeasy-backups not found). Is the backup drive connected?" | Fix the cause (connect the drive, free space), then **Back up now**. Otherwise the next hourly check retries. |
| incomplete | The backup was made and can be restored, but a photo or import original was already missing from the data folder. The banner names the recipe; Settings also names the file. | Copy the file back from an older backup's `photos` or `imports` folder, or upload the photo again, or remove it. Then **Back up now**. Until then, the newest backup that holds the file is kept, however old. |
| stale | No successful backup for 48 hours, or none yet | Check that Recipeasy is running and the drive is connected. |
| not_configured | `RECIPEASY_BACKUP_DIR` isn't set | Set it (above). Settings still shows the last backup and its error, if backups were set up before. |

The page and the banner say a failure in plain words; the server log, and `recipeasy-backup` on the terminal,
also name the setting. The usual ones:

| The page says | What to do |
|---|---|
| The backup folder is on the same drive (volume) as the data … Choose a folder on a second drive. | Set `RECIPEASY_BACKUP_DIR` to a folder on a second drive, or set `RECIPEASY_BACKUP_ALLOW_SAME_DEVICE=1` to allow it (see *Only one drive* above). |
| The off-site copy is half set up: it needs both a repository and a password file. | Set both `RECIPEASY_OFFSITE_REPO` and `RECIPEASY_OFFSITE_PASSWORD_FILE` ([The off-site copy](#the-off-site-copy-google-drive-encrypted)). |
| The off-site password file must be set as an absolute path … / is inside the Recipeasy code folder / isn't there. | Point `RECIPEASY_OFFSITE_PASSWORD_FILE` at the file by its full path, outside the code folder. |
| restic isn't installed on the server … / there's no restic repository there yet … | Install restic, or create the repository once with `restic init` (*One-time setup* below). |

The status is kept in `backup-status.json` in the data folder. The server log has the full details
of any failure.

## Restoring

1. **Stop Recipeasy.** While a server runs on the data dir, `recipeasy-restore` waits a few seconds, then refuses
   with `Recipeasy is running on <dir>; stop it first.` and changes nothing (#368).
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

   Either way the folder that holds the data dir must be yours to write to: the restore makes its copy there, beside
   the data dir, and then renames it into place. Where it isn't (the bare `/mnt/ssd` of an older Pi setup), it
   refuses with `<folder> is not yours to write to`, says how to fix it, and changes nothing (#562; see
   [the data dir of an older Pi setup](deploy.md#the-data-dir-of-an-older-pi-setup)).

4. The command checks every file against `MANIFEST.json`, checks the database, upgrades a snapshot
   made by an older Recipeasy (one made by a newer Recipeasy is refused), and rebuilds the search
   rows. Then it prints the counts, e.g. `recipes: 42, variants: 7, photos: 63, originals: 12`.
   Compare them with what you expect. A damaged file is refused by name, and nothing is changed. A photo that
   was already missing when the backup was made is named, and everything else is restored.
   While it runs, only you can open the new folder. Then it gets the permissions of the folder it replaces, or of a
   new folder there. Recipeasy 0.7.1 and older leave that out: on Windows, restored from an elevated PowerShell, the
   server cannot open the folder. `go-back.ps1`, or the lines under
   [If an update goes wrong](deploy.md#if-an-update-goes-wrong), put it right.
5. Point `RECIPEASY_DATA_DIR` at the restored folder if it's a new one, and start Recipeasy.
6. Once everything looks right, delete the `.before-restore-…` folder.

Every nightly backup already runs this same restore into a temporary folder and fails if it
wouldn't work. So a backup that counts as successful has already been restored once.

## The off-site copy (Google Drive, encrypted)

A second drive at home covers a failing disk, but not a fire or a theft. So after each verified
backup, Recipeasy can upload that snapshot with [restic](https://restic.net/) to Google Drive
(through [rclone](https://rclone.org/)).

- **Encrypted:** restic encrypts everything before it leaves the machine, so Drive never holds a
  readable recipe or photo.
- **Only changes upload:** restic deduplicates, so each night sends only what changed.
- **Daily, weekly and monthly retention:** old copies are thinned as the local ones are, with
  `restic forget --prune --keep-daily 7 --keep-weekly 4 --keep-monthly 12`, and
  `restic check` runs once a week. Off-site, only the newest copy of a day is kept, even on the day
  of an update; the backup from before the update stays in the local folder. While the newest backup lacks a missing
  file, nothing off-site is thinned at all, so the copies that hold it stay; Settings says so.
- **When an upload fails,** the local backup still counts, but the banner says the off-site copy
  is failing and why.

**Keep the restic password somewhere other than this PC**, for example in a password manager.
Without it, the copy on Drive can't be read by anyone, including you.

### One-time setup

1. **Install restic and rclone**, so both are on the `PATH` of the user that runs Recipeasy:
   - Windows: `winget install restic.restic` and `winget install Rclone.Rclone`, then open a new
     terminal.
   - Raspberry Pi OS: `sudo apt install restic rclone`. If the packaged versions are old,
     `sudo restic self-update` updates restic, and rclone's site has a current install script.
2. **Make your own Google client ID** (once, free), following
   [rclone's steps](https://rclone.org/drive/#making-your-own-client-id): a Google Cloud project with the
   Google Drive API enabled, a consent screen (audience *External*, yourself as a test user) and an
   OAuth client of type *Desktop app*. Where it asks for scopes, `.../auth/drive.file` is the only one
   this setup uses. Then press **Publish app** under *Audience*: left in *Testing*,
   Google ends the sign-in after a week and the nightly upload starts failing. An app only you use
   needs no verification; the sign-in shows an "unverified app" warning once, which you click through.
   The client secret is a password for this app: paste it only into `rclone config`.
3. **Connect rclone to Google Drive**: run `rclone config`, then answer:
   - `n` (new remote), and name it `gdrive`;
   - storage type: `drive` (Google Drive);
   - `client_id` and `client_secret`: your own, from step 2. rclone's shared client is being
     retired during 2026, and `rclone config` now warns if these are left blank;
   - scope: `drive.file`, so rclone sees only the files it creates itself, not the rest of your
     Drive;
   - `root_folder_id` and `service_account_file`: leave blank;
   - edit advanced config: `n`;
   - use auto config: `y`. A browser opens: sign in to Google and allow access. On a Pi with no
     browser, answer `n` and follow the prompt: run `rclone authorize "drive"` on a computer that
     has a browser, and paste the token it prints;
   - shared drive: `n`. Then confirm with `y` and quit with `q`.

   Check the remote with `rclone lsd gdrive:`.
4. **Make the password file.** Put one long random line in a file **outside the Recipeasy
   folder** (Recipeasy refuses a password file inside it), such as
   `C:\recipeasy-secrets\restic-password.txt` or `/home/pi/.config/recipeasy/restic-password`.
   On Linux, `chmod 600` it. Save the same password in your password manager.
5. **Create the restic repository once.** In PowerShell:

   ```powershell
   $env:RESTIC_REPOSITORY = 'rclone:gdrive:recipeasy'
   $env:RESTIC_PASSWORD_FILE = 'C:\recipeasy-secrets\restic-password.txt'
   restic init
   ```

   On the Pi, the same with `export RESTIC_REPOSITORY=…` and `export RESTIC_PASSWORD_FILE=…`.
6. **Tell Recipeasy.** Add to `.env` (never commit it), then restart Recipeasy:

   ```
   RECIPEASY_OFFSITE_REPO=rclone:gdrive:recipeasy
   RECIPEASY_OFFSITE_PASSWORD_FILE=C:\recipeasy-secrets\restic-password.txt
   ```

   Leave both unset to turn the off-site copy off. Settings → Imports and backups → Backups shows the off-site copy's
   last upload, last check and last error. To try it straight away, use **Back up now**.

**How it behaves:**

- Both the server's nightly backup and `recipeasy-backup` upload. While an upload runs,
  Settings shows the backup as running, and **Back up now** waits for it.
- Each snapshot has a new folder name, so restic re-reads (but doesn't re-send) every photo each
  night. That costs disk reads, not upload.
- If restic saves a snapshot but couldn't read some files, that counts as a failure. The old
  copies are then kept, and nothing is cleaned up that night.
- If restic or rclone is stopped halfway (the server shut down, or a time limit was reached),
  restic's lock can make the next night's clean-up fail. It clears itself within about half an
  hour.

Recipeasy never reads the password itself. restic gets the repository and the password file
through `RESTIC_REPOSITORY` and `RESTIC_PASSWORD_FILE`, never on a command line, and neither
appears in the log, the status or the API: restic's messages are shown with both replaced
by placeholders.

### Restoring from Google Drive

1. On any machine with restic and rclone set up as above (step 2), and the password file
   recreated from your password manager:

   ```powershell
   $env:RESTIC_REPOSITORY = 'rclone:gdrive:recipeasy'
   $env:RESTIC_PASSWORD_FILE = 'C:\recipeasy-secrets\restic-password.txt'
   restic snapshots --tag recipeasy          # lists the copies, newest last
   restic restore latest --tag recipeasy --target D:\from-drive
   ```

2. restic recreates the snapshot's full original path under the target, for example
   `D:\from-drive\E\recipeasy-backups\2026-12-18T030000Z`. Find the folder that holds
   `MANIFEST.json`.

   If the backups folder was under `C:\Users`, restic may end with
   `failed to restore timestamp of "...\C\Users": Access is denied` and `Fatal: There were 1 errors`.
   The files are restored all the same, but the restored `D:\from-drive\C\Users` can't be deleted
   normally until `icacls D:\from-drive\C /reset /T` gives it ordinary permissions. To avoid it,
   restore only the snapshot's own folder, into a fresh folder named for the backup:

   ```powershell
   restic snapshots --tag recipeasy          # note the ID of the copy you want, e.g. 4d39c69e
   restic ls 4d39c69e                        # its folder's path in restic's form, e.g. /C/Users/me/recipeasy-backups/2026-12-18T030000Z
   restic restore '4d39c69e:/C/Users/me/recipeasy-backups/2026-12-18T030000Z' --tag recipeasy --target D:\from-drive\2026-12-18T030000Z
   ```

   The path after the ID is the one `restic ls` prints, with forward slashes (restic refuses
   backslashes there). In this form `MANIFEST.json` is directly in the target,
   `D:\from-drive\2026-12-18T030000Z`, and that is the folder to restore in step 3.
3. Restore it with `recipeasy-restore` as above (Restoring, step 3):

   ```bash
   uv run recipeasy-restore D:\from-drive\E\recipeasy-backups\2026-12-18T030000Z --data-dir D:\recipeasy-data-restored
   ```

   Restored as the snapshot's own folder, it is `D:\from-drive\2026-12-18T030000Z` instead.
