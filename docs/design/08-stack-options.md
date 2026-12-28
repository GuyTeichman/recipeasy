# Stack options

The stack is decided: SQLite, a Python API (FastAPI) and a separate React web front end
([ADR-0001](../adr/0001-python-backend-sqlite.md)), hosted at home and reached over HTTPS through Tailscale
([ADR-0004](../adr/0004-home-hosting.md), [ADR-0005](../adr/0005-tailscale-https-remote-access.md)). The options
weighed for each, as this section first set them out, are kept in those ADRs.

**Supporting pieces**

- Import: a schema.org reader for websites and a rule-based reader for plain text (#41, #173); a vision-capable model,
  in the cloud or local, for PDFs, photos and pages neither reads (#45).
- Units: a small own table of fixed factors (`recipeasy.domain.units`) plus the app's own density table (the library
  weighed against it is in [ADR-0001](../adr/0001-python-backend-sqlite.md#the-options-as-the-design-doc-weighed-them)).
- Backup: a nightly copy using SQLite's backup command plus the files
  ([ADR-0006](../adr/0006-nightly-snapshot-backups.md)).
- Photos and original import files: stored on disk beside the database and included in backups.
