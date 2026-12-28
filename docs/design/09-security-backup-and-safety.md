# Security, backup, and safety

The app is private by default, treats everything it imports as untrusted ([hard rule
8](../../AGENTS.md#hard-rules-do-not-violate-without-the-authors-explicit-sign-off)), and never makes a diet or allergen
claim it cannot support ([hard rule
7](../../AGENTS.md#hard-rules-do-not-violate-without-the-authors-explicit-sign-off)).

**The Settings page (#389)** has four groups, each a card with a row per setting (its name, a line saying what it does
or how it stands, and its control where it can be changed there): *Kitchen* (the eggs you buy, which is the kitchen
region; kitniyot at Passover), *Library* (ingredients, categories and tags, export and import), *Imports and backups*
(backups, reading imports with a model, translating imports) and *You* (the account with its Sign out button, the
password, and for an owner the Users page). The header's gear (#388) opens a small menu: Settings, Save for offline
(refreshes this device's offline copy now, where it keeps one, saying when it was last saved and when it is done, or
that storage ran out) and, once accounts exist, Sign out. Signing out, here or in Settings, reads the device's drafts
afresh first (another tab may have saved one): with any there, or none readable, the Account row asks first. Both need a
connection. A reader sees only Library's ingredients and You; with no accounts, You is not shown. The groups are the
page's landmarks; a row is a heading and its text, not a region of its own. The page speaks plainly: environment
variable names, commands, `.env` and docs paths sit only in the folded "Details for whoever runs the server", which fits
the state (how to turn backups on while they are off, where to look when they fail, the off-site copy's settings,
Claude's credentials). A server message the page shows (a backup or off-site failure, why Claude cannot be used) is
plain words too; the error also carries a version naming the setting, `for_server`, which goes to the log and to a
command's output, never to the status or the page. While backups are not set up, the last backup and last error are
still shown if the status file holds them. A choice (the eggs, kitniyot, translating, the default reader and its models)
is shown at once while it saves, with a "Saving…" line (kitniyot: "Working out every recipe's tags again…"), and is not
disabled, which would drop the keyboard's focus. A change made meanwhile is kept and sent once the save before it is
done; a failure shows the stored value again with the error, and reads the setting again: a save can reach the server
with its answer lost, so the error goes once a read made after the failure shows the server holding the last choice
(what was read before cannot: a change back that was dropped would match it). A failed eggs or kitniyot save also marks
every page out of date, as a saved one does. A failure that ends after the cook has left Settings is said on the page
they are on (the app-wide late notice), naming the setting, since they last saw the change as made. A model missing on
this PC is said plainly too ("whoever runs the server can install it"), with `ollama pull` in the fold; a stored backup
error from an older version that names a setting is not shown while backups are off.

**Access**

- **Reach:** only from the host itself (plain HTTP on `127.0.0.1`) and over HTTPS through Tailscale, from devices on the
  tailnet, at home or away; nothing is exposed to the internet (ADR-0004, ADR-0005). The mkcert fallback serves HTTPS on
  the home network instead, with no Tailscale ([`docs/deploy.md`](../deploy.md)).
- <a id="account"></a>**Accounts (#47, built).** Before anyone else gets access, the owner creates accounts; there is no
  public sign-up.
  - **The Users page** (`/users`, from Settings; owners only, `/api/users`) lists every account with its role, the
    devices signed in now and when one was last used, never a hash. An owner can create an account, make it owner or
    reader, disable or enable it, reset its password, or delete it. Disabling, a reset or a deletion ends every session
    of that account at once (an owner resetting their own keeps the device doing it). A role change applies from the
    account's next request. The last enabled owner can be neither demoted, disabled nor deleted (409), checked inside
    the change's transaction, so the app can always be managed from the web; the terminal (`recipeasy-user`) stays the
    way back in regardless. While there are no accounts the routes refuse every change (409): every request then counts
    as an owner's, so otherwise anyone on the network could make the first account, and Settings doesn't offer the page.
  - **No account, no login.** While the `app_user` table is empty, every route answers without a session, as before: the
    tailnet is the access control while there is one user. The first owner is created only on the server's terminal
    (`recipeasy-user add --owner`), never over the network, so nobody on the network can claim an empty install. From
    the next request on, every `/api` route needs a session. `RECIPEASY_REQUIRE_LOGIN=1` refuses to start with no
    account, and refuses every request if the accounts vanish, so a lost table fails closed. Start-up logs which mode is
    active.
  - <a id="role"></a>**Two roles:** *owner* (everything: recipes, catalogue, imports and the URL fetcher, settings,
    export and import, backups, accounts) and *reader* (read and search everything, photos and shopping lists included,
    the offline copy, and their own password). One shared library, not one per person. Every route declares `Owner`,
    `Reader` or `Public` (sign-in, the session's state, the health check); a test walks the route table and fails on a
    route with none, and calls every route as nobody, a reader and the owner.
  - **Passwords:** argon2id (argon2-cffi, RFC 9106's low-memory profile: 64 MiB, t=3, p=4), 12 to 256 characters, no
    composition rules, not the username. An old hash is rehashed on sign-in. An unknown name costs a dummy verification
    and gets the same 401 as a wrong password. Sign-in is rate-limited in memory by name and by client address: after 5
    failures in 15 minutes each further attempt waits double the last (30 s up to 15 minutes), answered 429 with
    `Retry-After` before any password is checked. A forgotten password is reset on the terminal
    (`recipeasy-user passwd`); there is no email.
  - **Sessions:** a random 32-byte token in the cookie `__Host-recipeasy_session`
    (`Secure; HttpOnly; SameSite=Lax; Path=/`, no `Domain`), stored only as its sha256, so a copied database or backup
    can't be replayed. A new token on every sign-in (a planted cookie is ended, never adopted). 30 days from the last
    use (written at most hourly), 180 days at most. Signing out deletes it; changing your password ends your other
    sessions; a reset on the terminal ends them all.
  - **CSRF:** every write (anything but GET, HEAD, OPTIONS) must be same-origin (`Sec-Fetch-Site` same-origin or absent,
    `Origin` absent or the server's own scheme, host and port) and carry the session's token in `X-CSRF-Token`, compared
    in constant time. SameSite=Lax alone would let a sibling site on the network post a multipart form. Sign-in checks
    the origin too. GET routes never change the library. While no account exists there is no session to check, but a
    write is still refused when the browser says it came from another site's page: a `Sec-Fetch-Site` of `cross-site` or
    `same-site`, or an `Origin` whose host and port are not the request's `Host`. Otherwise any page open on the host
    could change the library. A request with neither header (a script) passes.
  - **Host names (#356, `api/host_check.py`):** in every mode, a request for a name that is not the server's is refused
    (400, naming `RECIPEASY_ALLOWED_HOSTS`), reads included, so a site that points its own name at the host (DNS
    rebinding) gets nothing. No setting is needed for any documented way in: IP addresses, `localhost`, names without a
    dot and `.localhost`, `.local`, `.home.arpa`, `.internal` and `.ts.net` names are answered, since no website can
    have one that points here.
    - A `Host` with another port than the socket's own came through something in between (`tailscale serve`, another
      proxy, the Vite dev server) and passes, because the server cannot know its name there: over HTTPS the browser
      checked it against the certificate, and Vite checks names itself. A rebound page always names the server's own
      port. `X-Forwarded-*` headers are not used, since a page can send them. Not covered: a plain-HTTP proxy or port
      forward on another port that takes any name.
    - With the mkcert fallback every browser has checked the name against the certificate, so there is no check.
  - **HTTPS:** a password is accepted only over HTTPS or from the host itself. Behind `tailscale serve` the app trusts
    `X-Forwarded-Proto` from localhost only. On the host's own `http://127.0.0.1`, Chromium and Firefox keep a
    `__Host-`/Secure cookie, since they count localhost as a secure context (checked on Chromium 145 and Firefox 146);
    Safari doesn't, which only matters on a Mac host.
  - **Not exported:** accounts and sessions belong to one install, and an export (#49) is meant to be shared or restored
    anywhere, so it never carries them and an import leaves the target's accounts as they are. Backups (#48) copy the
    whole database, hashes included, so a restore brings the accounts back.
  - **On the device (web):** a signed-out device shows only the sign-in page; a reader sees no control that changes
    anything, and owner-only pages say so. The generated API client sends the CSRF token on every write (refetching it
    once if refused) and treats a 401 as signed out.
    - The offline copy is the server's data held for whoever is signed in. It is deleted on sign-out here, at the first
      answer saying the session ended or was revoked (so a disabled account or a reset password wipes a lost phone once
      it next reaches the server), and when a different account signs in. A device that stays offline keeps its copy
      until then; the cached reads are the same shared library for every account, so nothing crosses between accounts.
    - Local drafts belong to the account that wrote them (`userId`; drafts from before accounts, to the owners). Signing
      out deletes the account's drafts, after a warning naming how many are not uploaded. A session that ends on its own
      keeps them, hidden, for when that account signs in again, rather than lose typed work to an expiry. Signing out
      needs the server: the HttpOnly cookie can only be cleared by it.
    - A session that ends on its own (a 401 mid-edit) keeps the app's screens mounted, hidden and inert, behind the
      sign-in page, so the same account signing in again finds its half-typed edit; signing out here, or another account
      signing in, drops them (and the in-memory answers, and the shopping list's chosen recipes). A sign-in or sign-out
      in another tab or the installed app's window follows in this one (the `storage` event). A CSRF retry is never sent
      as a different account than the one that typed it.
  - Passkeys are a later issue.

**Imported content**

- Imported text is stored as plain text or sanitised markup, never rendered as raw HTML.
- The URL fetcher only requests public web addresses, with size and time limits, so it cannot be pointed at devices on
  the home network.
- Uploaded files are checked for type and size and are never executed.
- Text inside an imported page or PDF is treated as data for extraction, not as instructions to the model.

**Backup and export**

- <a id="backup"></a><a id="snapshot"></a>Automatic backups of the database, photos, and import originals to a second
  location (the whole data dir). A backup holds the cook's private data, so it stays private and out of the repo. Built
  in #48: the running app takes a nightly snapshot (SQLite's online backup plus a copy of the files, unchanged files
  hard-linked from the previous snapshot, so each is complete on its own) into `RECIPEASY_BACKUP_DIR` on a second drive,
  keeps the newest of each of the last 7 days, 4 ISO weeks and 12 months that have one, plus the newest by each of the
  last 3 app versions and at each of the last 3 schema versions (#282: the way back from an update), and shows any
  failure in a banner (on the Recipes page and Settings, not while offline; "not set up" and "incomplete" can be hidden
  on the device for a week, a failing or stale backup can't, #382). A photo or original already missing from the data
  dir doesn't stop the backup: everything else is copied and restores, and the banner names the recipe, and Settings the
  file (`incomplete`). Until it is back, retention also keeps the newest snapshot that holds it, and nothing is pruned
  off-site. Status lives in `backup-status.json` in the data dir, not the database, so it reads even when the database
  can't. How to set it up and restore: [`docs/backup.md`](../backup.md).
- <a id="off-site-copy"></a>An off-site copy (decided on #48): each verified snapshot is uploaded with restic
  (encrypted, deduplicated) to Google Drive through rclone, with the same daily, weekly and monthly retention
  (`forget --prune`) and a weekly `restic check`. A failed upload never undoes the local backup's success: it has its
  own state (`ok`, `failing`, `stale`) in the status and in the same banner. Settings `RECIPEASY_OFFSITE_REPO` and
  `RECIPEASY_OFFSITE_PASSWORD_FILE`, off unless both are set; the password lives only in that file, outside the repo
  (and in the cook's password manager), and restic reads it, so it never passes through the app.
- A restore is tested when the backup is first set up, and again on every backup: each snapshot is checked as a restore
  would check it (file hashes, integrity, migrations, counts) before it counts. The photos and originals are hashed
  where they lie in the snapshot, against the manifest's hashes, and only the database is copied to a temp folder to be
  opened (#358): copying the whole library out again doubled a backup's time and disk as the photos grew.
  `recipeasy-restore` restores only into a new or empty folder, or moves the current one aside. It stages its copy
  beside the data dir, so that putting it in place is a rename on one drive, and so it first checks that the folder
  holding the data dir takes a new folder, refusing with that folder's name and the fix before anything changes
  (#562). The deploy steps give the data dir a folder of its own that the cook owns (`/mnt/ssd/recipeasy/data`).
- <a id="data-dir-lock"></a>**One Recipeasy per data dir (#368).** The server, `recipeasy-restore` and
  `recipeasy-import` each hold an OS lock (`msvcrt.locking` / `fcntl.flock`) on `<data dir>.lock` while they run, and
  refuse while another holds it; the server first waits a few seconds, since the update scripts start it right after
  stopping the old one. The file is beside the data dir, not in it: a restore wants an empty dir, and Windows cannot
  move aside a folder holding an open file. The OS lets go on a crash, so a stale file never blocks. The other tools
  take no lock (SQLite's own locking covers them, and `recipeasy-user add` beside a running server is the first-run
  step), and `create_app` takes none, so tests and the e2e servers, each on its own temp data dir, are unaffected. A
  lock file that cannot be opened (the data dir's parent not writable; the warning then says how to fix it) is logged
  and the server starts unguarded, rather than stop a library that ran before the lock; so is one whose filesystem
  cannot lock (any error but "held"), and the command-line tools print that warning on stderr.
- A photo or original deleted while a backup copies the files is deleted only once the copy is done (the delete itself
  returns at once), so a snapshot never refers to a file deleted under it.
- One-click export of all recipes to JSON, plus readable Markdown, so the data outlives the app. Import drafts and
  originals are not exported; backups cover them.
- <a id="export"></a>**Export (#49).** `GET /api/export` (and `recipeasy-export`) writes one zip: `recipeasy.json`,
  every recipe, variant, ingredient, category, manual tag and setting field for field as stored, with their stable ids,
  and the photos it refers to. Its format has its own version (now 1), independent of the schema, and is documented in
  [`docs/export-format.md`](../export-format.md). Derived data (resolved recipes, derived tags, the search index, name
  keys) and the reference tables are left out. It also holds every recipe and named variant as Markdown to read
  (`markdown/`), with no derived diet or allergen tags, which a file could not keep current. Everything is read in one
  snapshot, and an export whose photo file is missing fails rather than produce one that cannot be restored. The refusal
  has one line for each recipe and variant whose photos are gone, every one of them
  (`"Plum tart": the photo and 2 step photos`), and says how to fix it: copy the files back from a backup, upload each
  photo again or remove it (#358). Settings asks `GET /api/export/check` first and shows that list beside the button,
  each line linked to its recipe or variant, and only then starts the download; asking first, rather than fetching the
  zip into the page, keeps a large library out of the browser's memory.
- <a id="import-of-an-export"></a>**Import of an export (#49).** `POST /api/export/import` (and `recipeasy-import`)
  restores an export into a library with no recipes, variants, tags or import jobs: a restore, not a merge. The export's
  catalogue, tags and settings replace the target's (the cook's edits and deletions of seeded entries survive), ids and
  timestamps kept, with a seed catch-up re-applying any catalogue seeded by a migration newer than the export. The zip
  is untrusted: only `recipeasy.json` and the photos it lists are read, each with a byte cap; entry names are never
  paths (photos get new server-chosen names); each photo's size and SHA-256 must match and it must pass the upload's
  image checks; the document is checked whole (types, ids, references, names, cycles, the save rules) before one
  transaction writes it. Normalised quantities, variant statuses and the resolved recipes are worked out again, never
  read from the file. An older format is upgraded one version at a time; a newer one is refused. A migration that
  changes what stored data means ships an export upgrade step, checked by frozen fixtures imported on every build.

**Food safety**

- Diet and allergen tags follow [hard rule
  7](../../AGENTS.md#hard-rules-do-not-violate-without-the-authors-explicit-sign-off), and are hidden on variants that
  need review.
- Imports are reviewed against the original before saving.
- The app states that derived tags depend on how ingredients are classified, report what a recipe can be with suitable
  products, and leave checking the brand (and traces) to the cook.
