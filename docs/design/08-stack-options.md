# Stack options

Recommended starting point: SQLite, a Python backend, and a small installable web front end, hosted either at home behind a private network or on a small server. *(Decided: option A — see ADR-0001.)*

**Database**

| Option | For | Against |
| --- | --- | --- |
| SQLite (chosen) | One file; built-in full-text search (FTS5) and JSON; trivial to back up and move | One writer at a time, which does not matter for one user |
| Postgres | Richer types and search; easier to grow to several users | A server to run, patch, and back up |

**Application**

| Option | For | Against |
| --- | --- | --- |
| A. Python API (FastAPI) + separate web front end (React; see ADR-0001) — **chosen** | Domain logic in Python, where the scraping, unit, and model libraries are strongest; front end can work offline | Two codebases and two languages |
| B. Python, server-rendered (Django + HTMX) | One codebase; Django's admin gives a data-entry interface for free; least front-end work | Offline use and rich editors (patches, step graph) are harder |
| C. TypeScript throughout (SvelteKit or Next.js) | One language for everything; best installable-app and offline support | Import and unit libraries are thinner than Python's |
| D. Backend-in-a-box (PocketBase) | Login, file storage, and admin interface out of the box | Patch resolution and derived tags fit poorly in its hook model; still on 0.x and its GitHub repository showed as archived on 26 Oct 2026, so check its status first ([releases](https://github.com/pocketbase/pocketbase/releases)) |

**Hosting**

| Option | For | Against |
| --- | --- | --- |
| Home machine (mini PC, NAS, Raspberry Pi) on a private network such as Tailscale (**chosen**: ADR-0004, ADR-0005) | Nothing exposed to the internet; no monthly fee | Needs an always-on device; the phone must be on the private network |
| Small rented server with automatic HTTPS (e.g. Caddy) | Reachable from anywhere | You maintain and patch it; login must be solid |
| Managed app platform | Least maintenance | Monthly cost; needs a persistent disk for SQLite |

**Supporting pieces**

- Import: a schema.org reader for websites and a rule-based reader for plain text (#41, #173); a vision-capable model, in the cloud or local, for PDFs, photos and pages neither reads (#45).
- Units: a small own table of fixed factors (`recipeasy.domain.units`) plus the app's own density table; `pint` was evaluated and not needed (see #15).
- Backup: a nightly copy using SQLite's backup command plus the files (chosen in #48 over Litestream, which covers only the database and doesn't support Windows).
- Photos and original import files: stored on disk beside the database and included in backups.
