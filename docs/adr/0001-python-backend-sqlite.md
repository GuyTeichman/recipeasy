# ADR-0001: Python (FastAPI) backend with SQLite; separate web front end

- **Status:** accepted (front-end framework still open)
- **Date:** 2026-12-12

## Context

The app needs recipe-page scraping, unit handling and model-based extraction (all strongest in
Python), plus a phone-friendly UI that may work offline. It has one user.

## Decision

- Backend in Python with FastAPI; all domain logic in Python.
- SQLite as the only database: one file, FTS5 for search, JSON support, trivial backup.
- A separate installable web front end in `web/`. SvelteKit is the leaning (less boilerplate,
  simpler offline/installable setup); React remains an option for its richer component
  ecosystem. Decide before phase 1's recipe view (#7).

## Alternatives considered

- Django + HTMX: one codebase and a free admin, but offline use and rich editors are harder.
- TypeScript throughout: one language, but thinner import/unit libraries.
- PocketBase: patch resolution fits its hook model poorly; project status uncertain.
- Postgres: unnecessary server to run and back up for one user.

## Consequences

Two languages and two toolchains (uv, Node). One writer at a time, which is fine for one user.
Moving to Postgres later would need a migration but no model change.
