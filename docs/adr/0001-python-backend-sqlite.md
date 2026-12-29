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

  *(Note, 2026-12-29: for the offline copy to scale and convert units with no connection (#413), the
  web app will scale and word amounts itself, from facts the server prepares: the formatting rules,
  the factor for a target yield or weight and the flags that depend on the factor, mirrored in
  TypeScript and kept in step by a shared generated corpus: [ADR-0008](0008-scaling-on-the-device.md).
  Every other domain rule, and the server's answer whenever it can be reached, stays in Python.)*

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

CSS is linted by **stylelint** (#370) with **stylelint-config-recommended**, both pinned exactly and run by
`npm run lint` after oxlint, so the `web` job runs it. oxlint has no CSS rules. The recommended set is the
mistake-catching one (unknown properties and values, a selector written twice in one sheet, a property set twice
in a block); stylelint-config-standard was left out: its style rules (blank lines, `@import` notation, media
range syntax) flagged about 110 places in sheets that render correctly, none of them a bug. On top: no hex or
named colour outside base.css's tokens, which replaced a Vitest guard. `no-descending-specificity` is off: it
would reorder most sheets for no bug found.

The Python type checker (#372) is **pyright**, pinned in the backend's dev group (with Node from `nodejs-wheel`, so
it needs no Node install), run by a pre-commit hook and its own step in the `test` job. It is strict on
`recipeasy.domain` and basic on the rest of `src`, and widens package by package; the tests are not checked yet.
It checks as on Linux (`pythonPlatform`), so a Windows machine and CI agree.

## Alternatives considered

- Django + HTMX: one codebase and a free admin, but offline use and rich editors are harder.
- TypeScript throughout: one language, but thinner import/unit libraries.
- PocketBase: patch resolution fits its hook model poorly; project status uncertain.
- Postgres: unnecessary server to run and back up for one user.

## Consequences

Two languages and two toolchains (uv, Node). One writer at a time, which is fine for one user.
Moving to Postgres later would need a migration but no model change.

## The options as the design doc weighed them

Moved here word for word from the design doc's *Stack options* section (#373), which weighed them before this decision; the section now states only what was chosen.

> Recommended starting point: SQLite, a Python backend, and a small installable web front end, hosted either at home behind a private network or on a small server. *(Decided: option A — see ADR-0001.)*

*(Quoted as the design doc had it: its "see ADR-0001" points at this record.)*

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

**Supporting pieces**

- Units: a small own table of fixed factors (`recipeasy.domain.units`) plus the app's own density table; `pint` was evaluated and not needed (see #15).
