# Recipe Database — Design Doc

> Imported from the author's original design doc (2026-11-17). This copy in the repo is the
> reference for contributors and agents; update it in a PR when a design decision changes.
> Decisions made since: stack **A** (Python/FastAPI + SQLite + separate web front end), with a
> React + TypeScript front end (#7) — see [ADR-0001](../adr/0001-python-backend-sqlite.md); hosting at home
> ([ADR-0004](../adr/0004-home-hosting.md)), reached over HTTPS through Tailscale, from home or away
> ([ADR-0005](../adr/0005-tailscale-https-remote-access.md)). The build phases
> ([Open questions and build phases](13-open-questions-and-build-phases.md)) are tracked as umbrella
> issues on GitHub, with one sub-issue per task.

The design is split into one file per section (#373), listed here in order. Approved work that is not
built yet is in [Decided, not built yet](12-decided-not-built-yet.md).

## Sections

1. [Overview](01-overview.md)
2. [Requirements](02-requirements.md)
3. [Data model](03-data-model.md)
4. [Units and scaling](04-units-and-scaling.md)
5. [Variants and composition](05-variants-and-composition.md)
6. [Search and filtering](06-search-and-filtering.md)
7. [Import pipeline](07-import-pipeline.md)
8. [Stack options](08-stack-options.md)
9. [Security, backup, and safety](09-security-backup-and-safety.md)
10. [Recipe flow chart](10-recipe-flow-chart.md)
11. [Offline copy and local drafts](11-offline-copy-and-local-drafts.md)
12. [Decided, not built yet](12-decided-not-built-yet.md)
13. [Open questions and build phases](13-open-questions-and-build-phases.md)
