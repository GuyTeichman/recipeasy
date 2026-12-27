# ADR-0004: Host at home, on the private network

- **Status:** accepted; partly superseded by [ADR-0005](0005-tailscale-https-remote-access.md)
  (2026-12-18): the server is reached over HTTPS through Tailscale, from home or away, so "home
  network only" and "no remote editing" no longer hold, and the HTTPS method is decided. The rest
  stands. The text below is kept as decided.
- **Date:** 2026-12-13

## Context

Recipeasy has one user (#10), who uses it from a PC and a phone and wants it usable offline in the
kitchen (#9). Others on the home network may get access later. The hosting choice (#8) decides
access control, backups and deployment.

## Decision

- **Host:** an always-on device at home: the author's PC, or a Raspberry Pi. It is reachable only
  on the home network; nothing is exposed to the internet.
- **No remote editing.** Away from home, the phone reads recipes from its offline copy (#51).
  Recipes drafted or edited on the phone while away are kept as **local drafts** on the phone and
  uploaded once it is back on the home network (#106).
- **No login for now.** Network reachability is the access control while there is one user. A
  login (#47) comes with giving others on the network access.
- **HTTPS on the home network.** The offline copy depends on a service worker, which browsers run
  only on HTTPS (or `localhost`). A phone opening `http://192.168.x.x` gets no offline mode, so
  the server needs a certificate the phone trusts. The way to get one is decided in #50 (options:
  Tailscale's `tailscale cert`, which also works off-network but exposes nothing publicly; a
  locally trusted CA such as mkcert, installed on the phone; or a domain the author owns, with a
  DNS-01 certificate pointing at the private address).
- **Storage on a Pi:** the data directory goes on an SSD or USB drive, not the SD card: SQLite's
  writes wear SD cards, and a card failure takes the database with it. Backups (#48) go to a second
  device either way.

## Alternatives considered

- **Rented server:** reachable anywhere, but it needs a login, patching and a public attack
  surface from day one, for an editing-anywhere need the author doesn't have.
- **Managed platform:** needs a persistent disk for SQLite, and has the same public exposure.

## Consequences

- Deployment (#50) targets Linux on ARM (Pi) as well as the author's PC: Python 3.13 via uv, and
  the built front end served by the backend or a small reverse proxy that also handles HTTPS.
- The offline copy and local drafts carry more weight, because they are the only way to use the
  app away from home.
- Opening access to others later means adding #47's login and revisiting the "no login" point.

## The options as the design doc weighed them

Moved here word for word from the design doc's *Stack options* section (#373), which weighed them before this decision; the section now states only what was chosen.

**Hosting**

| Option | For | Against |
| --- | --- | --- |
| Home machine (mini PC, NAS, Raspberry Pi) on a private network such as Tailscale (**chosen**: ADR-0004, ADR-0005) | Nothing exposed to the internet; no monthly fee | Needs an always-on device; the phone must be on the private network |
| Small rented server with automatic HTTPS (e.g. Caddy) | Reachable from anywhere | You maintain and patch it; login must be solid |
| Managed app platform | Least maintenance | Monthly cost; needs a persistent disk for SQLite |
