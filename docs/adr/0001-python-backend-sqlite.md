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

  *(Note, 2026-12-18: #9 did need offline use, and it is built on `vite-plugin-pwa` as planned: the
  offline copy (#51) and local drafts kept on the device (#106), described in the design doc's
  "Offline copy and local drafts" section. Since #50 the backend also serves the built front end
  (`web/dist`) itself, still as static files.)*

### Why React over SvelteKit

Nearly all front-end code is AI-written and the author reviews logic and the end product rather
than syntax, so the deciding question was which framework AI tools write most reliably. Our
judgement is React: it has by far the most code and examples to learn from, while Svelte 5's
syntax is recent and AI output often falls back to the older Svelte 4 style. Both ecosystems
cover the editors the later phases need (React: dnd-kit, React Flow, Radix/shadcn; Svelte:
svelte-dnd-action, Svelte Flow, Bits UI/shadcn-svelte); React's options are more numerous and more
mature, which is a mild plus rather than a deciding one. Offline/installability was not a
differentiator: both use the same service-worker tooling. Costs: more code per screen than Svelte, and
React-specific bugs (effects, stale closures, over-rendering) — front-end reviews should look for
those.

### Tooling (added with the web scaffold, #22)

The scaffold uses TypeScript 7 (the Vite template default), which constrains two tool choices:

- **API client: orval**, not openapi-typescript + openapi-fetch. TS 7 dropped the JS compiler API
  that openapi-typescript needs at runtime (its peer range is `typescript ^5.x`), and the project
  went into maintenance mode in Nov 2026. orval does not depend on `typescript`, is actively
  maintained, and generates TanStack Query hooks directly.
- **Lint: oxlint** (with the React hooks rules as errors), not ESLint + typescript-eslint, which
  requires `typescript <6.1`.

Going back to TS 6 would bring typescript-eslint back but **not** openapi-typescript (TS 6 is
outside its `^5.x` peer range too), so don't downgrade TypeScript to "fix" either choice. Revisit
when typescript-eslint supports TS 7.

Coverage (#371) is measured with **pytest-cov** (coverage.py, on Python's `sys.monitoring`) and
**@vitest/coverage-v8**, which must stay on the same version as `vitest`. CI only reports it, per
package, in the `test` and `web` job summaries (`tools/coverage_summary.py`): no threshold and no
coverage service.

## Alternatives considered

- Django + HTMX: one codebase and a free admin, but offline use and rich editors are harder.
- TypeScript throughout: one language, but thinner import/unit libraries.
- PocketBase: patch resolution fits its hook model poorly; project status uncertain.
- Postgres: unnecessary server to run and back up for one user.

## Consequences

Two languages and two toolchains (uv, Node). One writer at a time, which is fine for one user.
Moving to Postgres later would need a migration but no model change.
