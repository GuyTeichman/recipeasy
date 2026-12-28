# Running Recipeasy at home

Recipeasy runs on one always-on machine at home, the PC or a Raspberry Pi ([ADR-0004](adr/0004-home-hosting.md)).
This page covers setting it up on either, reaching it from the phone over HTTPS through Tailscale, the
mkcert fallback that needs no Tailscale, updating to a release, and what to do if Tailscale goes away.

## How it fits together

```
phone ──HTTPS──▶ tailscale serve (on the host) ──HTTP──▶ Recipeasy on 127.0.0.1:8321 ──▶ data dir, backups
PC (the host) ─────────────────────────────────HTTP──▶ http://127.0.0.1:8321
```

- **One process.** `recipeasy` serves the API and the built web app (`web/dist`) together. Any path that
  isn't a file or under `/api` gets the app's page, so `/recipes/12` opens directly; an unknown `/api/...`
  path is a JSON 404, never the page.
- **One server per data dir.** While it runs, `recipeasy` holds a lock on `<data dir>.lock`, an empty file beside
  the data dir (e.g. `D:\recipeasy-data.lock`). A second `recipeasy` on the same data dir waits a few seconds for it
  to let go, then logs `another Recipeasy is running on <dir>` and exits 1; `recipeasy-restore` and
  `recipeasy-import` refuse the same way. The other tools (`recipeasy-user`, `-rebuild`, `-ingredients`, …) work
  beside a running server. The OS lets go when the process stops, a crash included, so the file left behind never
  blocks anything; leave it there. If the lock file can't be made or locked (the folder holding the data dir is not
  yours to write to, or a network share without locks), the server warns that the data dir is not guarded and starts
  anyway.
- **The data dir sits in a folder of its own that you own**, such as `/mnt/ssd/recipeasy/data` on the Pi. Beside the
  data dir go its lock file and, while it runs, a restore's copy, which is then renamed into place (a rename on one
  drive is all or nothing). In a folder that isn't yours, as the bare `/mnt/ssd` mount point is root's, there is no
  lock, and `recipeasy-restore` (so the way back from an update too) refuses with
  `<folder> is not yours to write to` (#562). A Pi set up before this: see
  [the data dir of an older Pi setup](#the-data-dir-of-an-older-pi-setup).
- **Only the host can connect to it by default.** It listens on `127.0.0.1` over plain HTTP, so the host
  can always open it, with or without Tailscale.
- **Tailscale gives the phone HTTPS.** The phone needs HTTPS for its offline copy, because browsers only
  run service workers over HTTPS. `tailscale serve` handles the certificate (a real one that renews
  itself) and passes requests on to `127.0.0.1`. Recipeasy itself has no certificate in this setup.
- **Your data never goes through Tailscale.** The database, photos, import originals and backups stay in
  the data dir and backup folder on the host ([backup.md](backup.md)). Tailscale only carries the
  phone's requests. If Tailscale goes away, you [lose the phone's HTTPS, not your data](#if-tailscale-goes-away).

This page uses port **8321** in its examples. Any free port works, but keep the host's port separate from
the development server's 8000 if both run on the PC.

## Settings

Settings go in the `.env` file at the root of the host's checkout. It is gitignored: never commit it.

| Setting | Default | What it does |
| --- | --- | --- |
| `RECIPEASY_DATA_DIR` | `./data` | The library: database, photos, import originals. |
| `RECIPEASY_HOST` | `127.0.0.1` | Where to listen. Change it only for the [mkcert fallback](#fallback-mkcert-no-tailscale). |
| `RECIPEASY_PORT` | `8000` | The port. |
| `RECIPEASY_ALLOWED_HOSTS` | unset | Names of your own to answer to over plain HTTP, separated by commas. Seldom needed: see [below](#names-it-answers-to). |
| `RECIPEASY_WEB_DIR` | `./web/dist` | The built web app. Empty: serve the API only. |
| `RECIPEASY_TLS_CERT`, `RECIPEASY_TLS_KEY` | unset | The certificate and key for the mkcert fallback. Set both or neither. |
| `RECIPEASY_REQUIRE_LOGIN` | `0` | `1`: refuse to start while no account exists. See [Accounts and sign-in](#accounts-and-sign-in). |
| `RECIPEASY_BACKUP_DIR` and the rest | | See [backup.md](backup.md). |

Behind a proxy, Recipeasy trusts `X-Forwarded-Proto` and `X-Forwarded-For` only from the host itself
(`127.0.0.1` and `::1`). `tailscale serve` connects from `127.0.0.1` and sets `X-Forwarded-Proto: https`,
so the app knows the phone's request came over HTTPS. That matters for its redirects and for the sign-in
[cookie](#accounts-and-sign-in), which browsers keep only over HTTPS (or on the host itself). A device on the network can't spoof the header, because Recipeasy
doesn't accept it from anyone else. This is fixed in code. `FORWARDED_ALLOW_IPS` doesn't change it.

Any other proxy in front must pass the browser's original `Host` header, as `tailscale serve` does. nginx replaces it unless
told `proxy_set_header Host $http_host;`, and then every save is refused as coming from another site.

### Names it answers to

A web page can point a name of its own at your machine and so pass for Recipeasy in your browser. So Recipeasy refuses
a name it doesn't know, with the message "Recipeasy does not answer to the name …" (status 400). Nothing on this page needs a
setting for it. It answers to `localhost`, any IP address, a machine name without dots, and names ending in `.ts.net`,
`.local`, `.home.arpa` or `.internal`; to any name through a proxy that listens on another port than Recipeasy's; and to
any name at all with the mkcert fallback, where the browser checks the name against the certificate. If you open it
over plain HTTP, on its own port, under another name (`http://recipes.example.com:8321`), put that name in
`RECIPEASY_ALLOWED_HOSTS` (`recipes.example.com`, without `http://` or the port) and restart it. The same goes for a
proxy in front of a Recipeasy that itself runs on port 80: the browser's address then names no port, which reads as
Recipeasy's own.

## The log

Recipeasy writes its log to `logs/recipeasy.log` in the data dir, and to the console when there is one (on the Pi,
`journalctl` shows the same lines). It holds each start, request, import, model call with its cost in tokens, backup
and error, but never a recipe's text, a password or a key. An error names where in the code it happened, and its message only
when that is about a file or the database. The file is started afresh at 5 MB, and the 3 before it are kept as
`recipeasy.log.1` to `.3`. `recipeasy-backup` and `recipeasy-batch-import` write to `logs/recipeasy-cli.log` beside it.
Backups don't copy the logs. On Windows, while another program holds one of these files open, the log goes on in the
same file, past 5 MB.

If Recipeasy cannot start, the end of the file says why: a database that is damaged, say, or made by a newer version.
The exceptions are a mistake in `.env` and a data dir that cannot be made (its drive is missing), which stop it before
there is a log. Those are shown only on the console, so if the log says nothing of the failed start, run `uv run --no-dev recipeasy` in `backend/`.

## Setting up the PC (Windows)

Use a **separate checkout** for the running app, not your development one. Each then has its own `.env`,
port and data dir, and updating the app never touches your work in progress.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/).
2. Clone the code and check out the latest release:

   ```powershell
   git clone https://github.com/GuyTeichman/recipeasy C:\Recipeasy
   cd C:\Recipeasy
   git checkout (git tag --list 'v*.*.*' --sort=-v:refname | Select-Object -First 1)
   ```

3. Write `C:\Recipeasy\.env` (copy `.env.example`):

   ```
   RECIPEASY_DATA_DIR=D:\recipeasy-data
   RECIPEASY_PORT=8321
   RECIPEASY_BACKUP_DIR=E:\recipeasy-backups
   ```

   Not straight under `C:\` (`C:\recipeasy-data`): Windows lets you make folders there but not files, so the data
   dir's [lock file](#how-it-fits-together) can't be made beside it, and the server warns at each start that it runs
   unguarded. The root of another drive, as `D:\recipeasy-data`, is yours to write to as Windows sets it up; on
   `C:` use a folder of its own, such as `C:\Recipeasy-data\data`.

   Only one running server may use a data dir. If your library is in your development checkout's
   `data/`, stop that server and move the folder to `RECIPEASY_DATA_DIR`. Or export it and import it
   into the new one, as the [README](../README.md#your-data-stays-out-of-this-repo) describes.
4. Install the backend and the release's built web app. After this first time, the
   [update script](#updating) does both:

   ```powershell
   cd backend; uv sync --locked --no-dev; cd ..
   $tag = git describe --tags --exact-match
   if ($tag) {
       Invoke-WebRequest "https://github.com/GuyTeichman/recipeasy/releases/download/$tag/recipeasy-web-$tag.tar.gz" -OutFile web.tar.gz
       mkdir web\dist; tar -xzf web.tar.gz -C web\dist; del web.tar.gz
   } else { Write-Warning 'No release tag is checked out: go back to step 2, or build the web app yourself (below).' }
   ```

   The download needs step 2 to have checked out a release tag; with none, it is skipped with a warning.
   Instead of downloading, you can build the web app yourself with `npm ci; npm run build` in `web\`,
   which needs Node.
5. Try it: `cd backend; uv run --no-dev recipeasy`, then open <http://127.0.0.1:8321>. Stop it with Ctrl+C.
6. Run it as a service: a scheduled task that starts with Windows, before anyone signs in. From an
   **elevated** PowerShell:

   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\Recipeasy\scripts\install-windows-task.ps1
   ```

   It runs `backend\.venv\Scripts\python.exe -m recipeasy` as you, without storing your password. That
   means it can't reach network shares, so keep the backup folder on a local drive. Check it with
   `Get-ScheduledTask Recipeasy` and <http://127.0.0.1:8321/api/health>.

   The task also tries to start every 5 minutes, so a crashed server comes back within 5 minutes. One
   that is already running is left alone. Because of that, a stopped task starts again too.
   - To restart it: `Stop-ScheduledTask Recipeasy; Start-ScheduledTask Recipeasy`.
   - To keep it stopped: `Disable-ScheduledTask Recipeasy; Stop-ScheduledTask Recipeasy`. Bring it back
     with `Enable-ScheduledTask Recipeasy; Start-ScheduledTask Recipeasy`.
   - To remove it: `install-windows-task.ps1 -Remove`.

   The task has no console: to see what went wrong, read [the log file](#the-log).

   You could use [NSSM](https://nssm.cc/) instead, pointed at the same `python.exe -m recipeasy`, if you
   want a real Windows service. The scheduled task needs nothing extra installed.

## Setting up the Raspberry Pi

Use Raspberry Pi OS (64-bit). **The data dir goes on an SSD or USB drive, never the SD card.** SQLite's
writes wear an SD card out, and a dead card would take the library with it. Backups go to yet another
drive ([backup.md](backup.md#setting-it-up)).

1. Mount the SSD at a fixed place, through `/etc/fstab`, by UUID (`lsblk -f` shows it):

   ```
   UUID=<ssd-uuid>  /mnt/ssd  ext4  defaults,noatime,nofail  0  2
   ```

   Then make a folder of your own on it, with the data dir inside:

   ```bash
   sudo mkdir -p /mnt/ssd && sudo mount -a
   sudo mkdir /mnt/ssd/recipeasy && sudo chown $USER /mnt/ssd/recipeasy && mkdir /mnt/ssd/recipeasy/data
   ```

   `/mnt/ssd` stays root's; the data dir's [lock file and a restore's copy](#how-it-fits-together) go in
   `/mnt/ssd/recipeasy`, beside the data dir, which is yours.
2. Install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`), clone, and check out the latest release:

   ```bash
   git clone https://github.com/GuyTeichman/recipeasy ~/recipeasy
   cd ~/recipeasy
   git checkout "$(git tag --list 'v*.*.*' --sort=-v:refname | head -n 1)"
   ```

3. Write `~/recipeasy/.env`:

   ```
   RECIPEASY_DATA_DIR=/mnt/ssd/recipeasy/data
   RECIPEASY_PORT=8321
   RECIPEASY_BACKUP_DIR=/mnt/backup/recipeasy
   ```

4. Install the backend and the release's built web app. After this first time, the update script does both:

   ```bash
   (cd backend && uv sync --locked --no-dev)
   tag=$(git describe --tags --exact-match) || echo 'No release tag is checked out: go back to step 2.' >&2
   mkdir -p web/dist
   [ -n "$tag" ] && curl -fsSL "https://github.com/GuyTeichman/recipeasy/releases/download/$tag/recipeasy-web-$tag.tar.gz" | tar -xz -C web/dist
   ```

5. Install the service. The unit is a template: fill in your user, the checkout and the data dir. It
   starts only after the SSD is mounted. Otherwise Recipeasy would create an empty data dir in the bare
   mount point, on the SD card:

   ```bash
   sed "s|@USER@|$USER|g; s|@REPO@|$PWD|g; s|@DATA@|/mnt/ssd/recipeasy/data|g" scripts/recipeasy.service \
     | sudo tee /etc/systemd/system/recipeasy.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now recipeasy
   curl http://127.0.0.1:8321/api/health        # {"status":"ok"}
   journalctl -u recipeasy -n 50                # its log
   ```

### The data dir of an older Pi setup

Before #562 these steps put the data dir at `/mnt/ssd/recipeasy-data`, straight in the root-owned mount point. There
`recipeasy-restore`, and so `go-back.sh`, cannot run, and the data dir has no lock (the server's log warns of it at
each start; `update.sh` warns before an update it backs up). Put it right once, before you need a restore. Either
make the mount point yours, which is all it takes on an SSD that holds nothing else of root's. Do it with the SSD
mounted (`findmnt /mnt/ssd` shows it), or you change the empty folder on the SD card beneath it instead:

```bash
findmnt /mnt/ssd && sudo chown $USER /mnt/ssd
```

Or move to the layout above. The move is a rename on the same drive, so it takes no time and copies nothing. Paste
this as it is: it is one command, so a step that fails stops it there, and the server is started again only once the
database is found in its new place and `.env` names it.

```bash
cd ~/recipeasy && findmnt /mnt/ssd &&
  sudo systemctl disable --now recipeasy &&
  sudo mkdir -p /mnt/ssd/recipeasy && sudo chown $USER /mnt/ssd/recipeasy &&
  sudo mv -T /mnt/ssd/recipeasy-data /mnt/ssd/recipeasy/data &&
  sudo rm -f /mnt/ssd/recipeasy-data.lock &&
  sed -i 's|^RECIPEASY_DATA_DIR=.*|RECIPEASY_DATA_DIR=/mnt/ssd/recipeasy/data|' .env &&
  grep -qx 'RECIPEASY_DATA_DIR=/mnt/ssd/recipeasy/data' .env &&
  sudo sed -i 's|/mnt/ssd/recipeasy-data|/mnt/ssd/recipeasy/data|g' /etc/systemd/system/recipeasy.service &&
  sudo systemctl daemon-reload &&
  test -f /mnt/ssd/recipeasy/data/recipeasy.db &&
  sudo systemctl enable --now recipeasy &&
  echo 'Moved, and Recipeasy is started again.'
```

`sudo mv` is needed because the old folder is in root's `/mnt/ssd`; a rename keeps the data dir yours. The old lock
file goes (nothing holds it while the server is stopped). Without the closing `Moved` line it stopped at a failed
step, and the server stays stopped: the step's message says which (`findmnt`, `grep` and `test` fail silently; check
those three by hand), put it right and do the remaining steps by hand. Once started,
`curl http://127.0.0.1:8321/api/health` answers `{"status":"ok"}`.

The unit names the data dir only in `RequiresMountsFor`; the server reads it from `.env`. Backups don't depend on
where the data dir is. A `go-back.sh` written by an update before the move still names the old folder: should you
need it, change its `data=` line to `data=/mnt/ssd/recipeasy/data` first.

## HTTPS with Tailscale

Tailscale's free Personal plan is enough. In the commands below, `<machine>.<tailnet>.ts.net` stands for
your host's name on your tailnet.

1. **Install Tailscale on the host** and sign in. On Windows, use the installer from
   [tailscale.com/download](https://tailscale.com/download). Then turn on **Run unattended** in its tray
   menu, so it keeps running while no one is signed in, as the scheduled task does. On the Pi:
   `curl -fsSL https://tailscale.com/install.sh | sh`, then `sudo tailscale up`.
2. **Turn on HTTPS for the tailnet:** in the admin console, under **DNS**, enable MagicDNS and **HTTPS
   Certificates**.

   A certificate's name is published in the public Certificate Transparency logs. Your machine and
   tailnet names become public that way, though nothing behind them is reachable. So give the host a
   name that says nothing about you before you serve.
3. **Serve Recipeasy** over HTTPS on port 443, proxying to the app on localhost:

   ```bash
   tailscale serve --bg --https=443 http://127.0.0.1:8321
   ```

   On the Pi, use `sudo`. On Windows, use an elevated prompt. `--bg` keeps the setting across reboots
   and restarts of Tailscale. Use `127.0.0.1`, not `localhost`, which may resolve to `::1`, where Recipeasy
   isn't listening. Check it with
   `tailscale serve status`. Undo it with `tailscale serve --https=443 off`, or `tailscale serve reset`
   to clear all of it. The first request can take a few seconds, while Tailscale gets the certificate.
4. **On the phone:** install the Tailscale app, sign in to the same tailnet, and open
   `https://<machine>.<tailnet>.ts.net`. Then use **Install app** or **Add to Home Screen**. The offline
   copy works from here, because the page is HTTPS.

The phone also reaches the host this way when it's away from home, whenever Tailscale is connected. The
author has accepted this (#50). Nothing is published to the internet: that would be Tailscale *Funnel*,
which this setup doesn't use.

**Offline mode behind the proxy.** The app, its service worker and the API all share one origin, the
`https://…ts.net` address. The worker's scope is `/`, and every request the app makes is a relative path.
So nothing is fetched over plain HTTP, and there is no mixed content. Because Recipeasy trusts
`tailscale serve`'s `X-Forwarded-Proto` header, it sees the scheme as `https`, so any redirect it sends
stays on HTTPS.

## Accounts and sign-in

While Recipeasy has no account, anyone who can reach it can use it: the host itself and your tailnet. Before anyone
else gets access, create accounts (#47). There is no sign-up page, and the first account can only be made on the
host's own terminal, so nobody on the network can claim the app first.

**Create the first owner**, on the host, in the running app's checkout (the one whose `.env` names the data dir):

```powershell
# PC
cd C:\Recipeasy\backend
uv run --no-dev recipeasy-user add --owner <your-name>
```

```bash
# Pi
cd ~/recipeasy/backend && uv run --no-dev recipeasy-user add --owner <your-name>
```

Recipeasy must have started once in that data dir, so its database exists: `recipeasy-user` never creates one, and
it prints the database it wrote, so a typo can't make the account somewhere the server doesn't look. It asks for the
password twice: 12 to 256 characters, anything but the username. The server needn't stop or restart:
from its next request on, every page asks you to sign in. Open the app and sign in with that name and password, on
the PC (<http://127.0.0.1:8321>) and on the phone (`https://<machine>.<tailnet>.ts.net`). Start-up's log line says
which mode is on ("Sign-in required: 1 account(s)", or "No accounts").

**More accounts:** an owner adds them on the app's Users page (Settings → You → Manage accounts), which also
changes roles, disables an account, resets a forgotten password and shows which accounts are signed in where. A
lost phone: disable its account or reset its password there, and every device of that account is signed out at once.
The same on the terminal:

```
uv run --no-dev recipeasy-user add <name> --role reader    # reads, searches, shopping lists; changes nothing
uv run --no-dev recipeasy-user add <name> --role owner     # everything
uv run --no-dev recipeasy-user list
uv run --no-dev recipeasy-user passwd <name>               # a forgotten password: set a new one, ending its sessions
```

`passwd` is also the way back in if the owner forgets their own password: there is no email reset. Each command takes
`--data-dir` if the data dir isn't the one in `.env`.

**Too many wrong passwords.** After 5 failures in 15 minutes for one name, or from one address, each further try waits
(30 seconds, doubling up to 15 minutes). Anyone who can reach the sign-in page can keep a name locked this way by
guessing wrong every few minutes; devices already signed in are unaffected, and `recipeasy-user passwd` on the host
never needs the web page. Behind `tailscale serve`, the address is the one Tailscale passes in `X-Forwarded-For`.
After setting up Tailscale, check once that signing in and saving a recipe work from the phone: both rely on
`tailscale serve` passing `X-Forwarded-Proto: https` and the original `Host` header, as it does.

**Signed in for 30 days.** A session lasts 30 days from its last use, and 180 days at most, then asks again.
Signing out ends it. Changing your password ends your other sessions.

**On the host's plain HTTP address.** The session cookie is `Secure` with the `__Host-` prefix, which browsers
normally keep only over HTTPS. Chrome, Edge and Firefox treat `http://127.0.0.1` and `http://localhost` as secure,
so signing in there works (checked on Chromium 145 and Firefox 146). Safari doesn't, which only matters on a Mac
host. Sign-in over plain HTTP from another machine is refused, so a password never crosses the network unencrypted.

**Phones and the offline copy.** Signing out (Settings → You → Account → Sign out) deletes the device's offline copy and the
account's drafts, after a warning if any draft isn't uploaded yet: upload them first from the Drafts page. If a phone
is lost, reset its account's password with `recipeasy-user passwd` (or disable the account): the phone's session
ends, and the first time the app reaches the server again it deletes its offline copy. A phone that never comes back
online keeps its copy, which the phone's own lock protects.

**Fail closed.** With `RECIPEASY_REQUIRE_LOGIN=1` in `.env`, Recipeasy refuses to start while no account exists,
and refuses every request if the accounts vanish while it runs. Set it once you've created the first owner, so a
lost or replaced database can't silently open the app: restoring a backup from before you made accounts, or
importing an export into a new data dir when moving hosts, gives a library with no accounts, which would otherwise
start with sign-in off (the start-up log says so).

**Accounts and your data.** Accounts are never in an export: an export is for sharing or moving the library, and an
import leaves the accounts of the install it goes into. Backups copy the whole database, so a restore brings the
accounts back (passwords only as argon2id hashes, sessions only as sha256 hashes).

## Fallback: mkcert, no Tailscale

This fallback runs the same app with no code change: Recipeasy serves HTTPS itself, using a certificate
from [mkcert](https://github.com/FiloSottile/mkcert). mkcert is a local certificate authority (CA) that you
install on the phone. Switching is three lines of `.env`, and switching back is removing them.

1. On the host, install mkcert and create the CA and a certificate. Put the files outside the repo.
   They are secrets, and the repo ignores `*.pem` and `*.key` anyway. Use the host's fixed LAN address
   (reserve it in the router), plus `localhost` so the host can still open the app:

   ```powershell
   mkcert -install
   mkdir C:\recipeasy-tls
   mkcert -cert-file C:\recipeasy-tls\cert.pem -key-file C:\recipeasy-tls\key.pem 192.168.1.50 localhost 127.0.0.1
   ```

   Add a name too (`recipeasy.home.arpa`) if your router can give the host a DNS name.
2. Add to `.env`:

   ```
   RECIPEASY_HOST=0.0.0.0
   RECIPEASY_TLS_CERT=C:\recipeasy-tls\cert.pem
   RECIPEASY_TLS_KEY=C:\recipeasy-tls\key.pem
   ```

   Then restart the service (`Stop-ScheduledTask Recipeasy; Start-ScheduledTask Recipeasy`, or
   `sudo systemctl restart recipeasy`). With one of the two files set and not the other, Recipeasy
   refuses to start rather than fall back to plain HTTP. On Windows, allow the port through the firewall
   for the **Private** network profile only. The app now answers on every interface, so
   anyone on the home network can reach it, as [ADR-0004](adr/0004-home-hosting.md) allows.
3. **Trust the CA on the phone.** `mkcert -CAROOT` prints the folder holding `rootCA.pem`. Copy that
   file to the phone, and never `rootCA-key.pem`, which must not leave the host.
   - On Android: **Settings → Security → Encryption & credentials → Install a certificate → CA
     certificate**.
   - On iOS: open the file to install the profile, then turn it on under **Settings → General → About →
     Certificate Trust Settings**.
4. Open `https://192.168.1.50:8321` on the phone and install the app. On the host itself, the address is
   now `https://localhost:8321`: still on the host, still no Tailscale. Only plain HTTP is gone while
   TLS is on.

mkcert certificates last about two years. Before then, run step 1's last command again and restart. The
CA stays the same, so the phone needs nothing new.

To go back to Tailscale, remove the three lines and restart.

## Updating

A release (see the `release` skill) attaches the built web app, `recipeasy-web-vX.Y.Z.tar.gz` and its
checksum, to its GitHub Release. The host pulls it, along with the code. Nothing reaches into the home
network. On the host's checkout:

```powershell
# PC, from an elevated PowerShell
powershell -ExecutionPolicy Bypass -File C:\Recipeasy\scripts\update.ps1           # the newest release
powershell -ExecutionPolicy Bypass -File C:\Recipeasy\scripts\update.ps1 v0.2.0    # a given one
```

```bash
# Pi
~/recipeasy/scripts/update.sh            # or: scripts/update.sh v0.2.0
```

The script does these steps in order:

1. Refuses to start if the checkout has local changes.
2. Fetches the tags and downloads the web app.
3. Checks the download against its checksum, and stops if it doesn't match.
4. Runs a backup when `RECIPEASY_BACKUP_DIR` is set. If the backup fails, it stops before changing
   anything.
5. Stops the service.
6. Checks out the tag, runs `uv sync`, and swaps the new web app in.
7. Starts the service again and waits up to a minute until `/api/health` answers.

If anything fails, or you press Ctrl+C, the last lines say what state the server is in. What the script does depends on
whether the new version was started, because its first start may change the database:

| It failed | What you are left with |
| --- | --- |
| before step 5 | Nothing changed; the server was not stopped. (When you go back to an older version, a failed backup or a refused setting is only a warning.) |
| at step 5 or 6, or the new version does not accept a setting in `.env` | The previous version is put back, code and web app together, and started. The database was not changed, so there is nothing to restore. A service that was already off stays off. |
| at step 5 or 6, and the previous version could not be put back (a file is held open, say) | The service is stopped and off, so that a mix of two versions never opens your database. The script prints the commands that repair it. |
| at step 7 | The new version stays installed, with its service on. The previous one is never started. The script names the backup and prints the one command that [goes back](#if-an-update-goes-wrong). |

Closing the window or a power cut is the one thing it cannot tidy up after: run it again, and if it refuses, see
[If an update goes wrong](#if-an-update-goes-wrong).

The script updates its own file too, but the version that runs is the one you started. To use the newest release's script
instead (to update from 0.7.1 or older, whose script lacks the table above), copy it beside the old one first:

```powershell
# PC, from an elevated PowerShell
cd C:\Recipeasy
git fetch --tags origin
$tag = git tag --list 'v*.*.*' --sort=-v:refname | Select-Object -First 1
git show "${tag}:scripts/update.ps1" > scripts\update-new.ps1
powershell -ExecutionPolicy Bypass -File C:\Recipeasy\scripts\update-new.ps1
del scripts\update-new.ps1
```

The data dir isn't touched. On its next start, the new version brings the database up to date.

The script never reinstalls the service unit (it is filled in for your host). When a release changes
`scripts/recipeasy.service`, its changelog says so, with the command. Since the version that reads imports in the
background (#360), stopping waits up to 10 s for open requests, 20 s for a model's reading and 60 s for a backup, so
systemd must allow 120 s before it kills the server. On a Pi set up before that, add it once beside your unit, without
changing the rest of it:

```bash
sudo mkdir -p /etc/systemd/system/recipeasy.service.d
printf '[Service]\nTimeoutStopSec=120\n' | sudo tee /etc/systemd/system/recipeasy.service.d/stop-timeout.conf
sudo systemctl daemon-reload
systemctl show recipeasy -p TimeoutStopUSec      # TimeoutStopUSec=2min
```

### If an update goes wrong

An older version refuses to open a database a newer one has migrated, so going back takes the previous
version *and* the backup from before the update. **Install the previous version first:** restoring
upgrades the restored database to whatever version does the restoring.

**One command does it.** Before a new version is first started, the update writes `go-back.ps1` (on the Pi `go-back.sh`)
into the checkout, for that update and the backup made just before it. An update that fails prints the command; after one
that went well, the file stays until the next update, should the new version disappoint:

```powershell
# PC, from an elevated PowerShell
powershell -ExecutionPolicy Bypass -File C:\Recipeasy\go-back.ps1
```

```bash
# Pi
bash ~/recipeasy/go-back.sh
```

It says what it will do and asks first. It installs the previous version, restores the backup if the new version changed
the database (else your data stays as it is), and starts the server. What was saved after the backup isn't in it; the
replaced data folder is kept beside the restored one, as `<folder>.before-restore-<time>`. It stops at the first failure
and says what state the server is in; put the cause right and run it again. A run again goes on from where the last one
stopped: once the backup is restored it is not restored a second time, so it no longer needs the backup, which the
previous version may have cleaned up since; and if a restore was cut short after moving the data folder aside, it says
where that folder went and restores into its place. What it got done is noted in `go-back.state` in the checkout, a
few lines naming the backup (`restoring=`, `restored=`, `used=`); a later update's file names another backup, so its
lines don't count for that one. Delete `go-back.state` halfway and a run again restores the backup again (after asking),
undoing what was saved since. It needs the internet
for the previous version's web app: while it can't reach GitHub, it changes nothing.

Once the previous version is running again, the file has done its work: it is renamed `go-back.used-<time>.ps1` (`.sh`)
and refuses to run again, since what it would restore is no longer the backup to go back to. Delete it when you like.

There is no such file without a backup, or if the version before was not a release. Then, or for another backup, do it
by hand, **one line at a time**, going on only if the one before worked:

1. Run `update` with the previous tag, e.g. `v0.4.0`. If that version cannot open the newer one's database, the script
   installs it and leaves it off: that is expected until step 3.
2. Pick the snapshot: the one the failed update named, or the newest one whose `MANIFEST.json` has the previous version as `app_version`.
   `latest.txt` doesn't name it, because step 1 made a newer backup.
3. Stop Recipeasy, restore with the previous version's own command, and start it again. On Windows, the lines in between
   give the restored folder to your user, with the access list of the one it replaces: 0.7.1 and older leave it open to
   administrators only, and the task runs without those rights. Use one Windows PowerShell window for all of them.

```powershell
# PC, from an elevated PowerShell
Disable-ScheduledTask -TaskName Recipeasy; Stop-ScheduledTask -TaskName Recipeasy
$data = Get-Item -LiteralPath 'D:\recipeasy-data'; $access = $data.GetAccessControl('Access').GetSecurityDescriptorSddlForm('Access')
& 'C:\Recipeasy\backend\.venv\Scripts\recipeasy-restore.exe' 'E:\recipeasy-backups\2026-12-18T030000Z' --data-dir 'D:\recipeasy-data' --replace
icacls 'D:\recipeasy-data' /setowner "$env:USERDOMAIN\$env:USERNAME" /T /C /Q
$rights = $data.GetAccessControl('Access'); $rights.SetSecurityDescriptorSddlForm($access, 'Access'); $data.SetAccessControl($rights)
Enable-ScheduledTask -TaskName Recipeasy; Start-ScheduledTask -TaskName Recipeasy
```

```bash
# Pi
sudo systemctl disable --now recipeasy
~/recipeasy/backend/.venv/bin/recipeasy-restore /mnt/backup/recipeasy/2026-12-18T030000Z --data-dir /mnt/ssd/recipeasy/data --replace && sudo systemctl enable --now recipeasy
```

`--data-dir` is the service's data dir, the one `RECIPEASY_DATA_DIR` in `~/recipeasy/.env` names: on a Pi set up
before #562, `/mnt/ssd/recipeasy-data` (see [the data dir of an older Pi setup](#the-data-dir-of-an-older-pi-setup)).

## If Tailscale goes away

Tailscale might shut down, change its free plan, or you might just stop using it. Nothing in the library
depends on it, so this is a change of how the phone connects, not a recovery:

1. **Check that the data is all there, without Tailscale.** On the host, stop Tailscale (or uninstall it)
   and open <http://127.0.0.1:8321>. Every recipe is there, because the app reads only the data dir on
   this machine. **Back up now** in Settings still works. So does an export
   (`uv run recipeasy-export <out.zip>`, to a path outside the checkout, which is a clone of a public repo).
2. **Before switching, let the phone sync.** The phone's offline copy and any recipes it is holding to
   upload are stored for the `…ts.net` address. A new address starts with an empty offline copy. So while
   the old address still works, open the app once on the phone, so that whatever it is holding is
   uploaded.
3. **Switch the phone to the [mkcert fallback](#fallback-mkcert-no-tailscale)**, and install the app
   again from the new address.
4. Remove the Tailscale serve setting (`tailscale serve reset`), or uninstall Tailscale.

The data dir, its backups and the off-site copy are never stored by Tailscale, never sent through it,
and never changed by any of these steps.
