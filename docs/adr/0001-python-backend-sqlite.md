# ADR-0001: Python (FastAPI) backend with SQLite; separate web front end

- **Status:** accepted (front end: React, decided 2026-12-12 — see #7)
- **Date:** 2026-12-12

## Context

The app needs recipe-page scraping, unit handling and model-based extraction (all strongest in
Python), plus a phone-friendly UI that may work offline. It has one user.

## Decision

- Backend in Python with FastAPI; all domain logic in Python.
- SQLite as the only database: one file, FTS5 for search, JSON support, trivial backup.
- A separate installable web front end in `web/`, in **React with TypeScript** (decided in #7),
  with a fixed stack so each screen doesn't re-open the choice: Vite (build), React Router
  (pages), TanStack Query (server data), a typed API client generated from FastAPI's OpenAPI
  schema, `vite-plugin-pwa` (installable; offline later if #9 needs it), Vitest (tests). Built as
  static files; no Next.js or server rendering, since FastAPI is the server.

### Why React over SvelteKit

Nearly all front-end code is AI-written and the author reviews logic and the end product rather
than syntax. React is what coding models write most reliably; Svelte 5's newer syntax is
frequently confused with Svelte 4. React's ecosystem also covers the hard editors out of the box
(dnd-kit for reordering, React Flow for the step graph and flow chart, Radix/shadcn for accessible
components), leaving less custom code to review. Offline/installability was not a differentiator:
both use the same service-worker tooling. Costs: more code per screen than Svelte, and
React-specific bugs (effects, stale closures, over-rendering) — front-end reviews should look for
those.

## Alternatives considered

- Django + HTMX: one codebase and a free admin, but offline use and rich editors are harder.
- TypeScript throughout: one language, but thinner import/unit libraries.
- PocketBase: patch resolution fits its hook model poorly; project status uncertain.
- Postgres: unnecessary server to run and back up for one user.

## Consequences

Two languages and two toolchains (uv, Node). One writer at a time, which is fine for one user.
Moving to Postgres later would need a migration but no model change.
