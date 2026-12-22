# Architecture

The long-form source is [`design-doc.md`](design-doc.md); this is the short summary.

## Shape

- **Backend** (`backend/`): FastAPI + SQLite. Domain logic (units, scaling, resolution, derived
  tags, import parsing) lives in plain Python modules with no web or DB imports, so it is tested
  directly. A thin persistence layer and API sit on top (the layers are below).
- **Front end** (`web/`): an installable web app for phone and computer, in React + TypeScript (ADR-0001).
- **Data** (`RECIPEASY_DATA_DIR`): the SQLite file, photos, and import originals. Never in git.
- **Deployment** ([`docs/deploy.md`](../deploy.md)): one process on a home machine serves the API and the
  built web app on `127.0.0.1`; the phone reaches it over HTTPS through Tailscale, from home or away, with an
  mkcert fallback ([ADR-0004](../adr/0004-home-hosting.md), [ADR-0005](../adr/0005-tailscale-https-remote-access.md)).
- **On the device**: the installed web app keeps an offline copy of every recipe (#51) and local drafts of
  recipes written or edited offline (#106), uploaded by hand; a revision on each recipe turns a save over a
  newer one into a conflict screen.

## Data model (summary)

Recipe → ingredient lines (ingredient *or* sub-recipe) and steps (with optional input lines/steps);
ingredients with density, weight per item, plural name, how they are measured and diet/allergen flags,
in a small category hierarchy; extra yields and aliases (other names) on a recipe; manual tags, the type tags
among them in a hierarchy; variants as patches; a resolved-recipe table rebuilt on change that search
reads exclusively; import jobs keeping the original, a draft and photos; app-wide settings (kitniyot, kitchen
region, shelf layout, translating imports) in a `setting` table; a ledger of what the cloud model cost.
Each recipe has a revision for conditional saves. Accounts (owner or reader) and their
sessions, stored as hashes, in `app_user` and `user_session` (#47); never exported. Terms: [`CONTEXT.md`](../../CONTEXT.md).
Not stored: a shopping list across several recipes is worked out per request from the chosen recipes, which
the web app keeps in its URL and the browser (no table); the flow chart (#52) and the recipe matrix (#97)
are views of what is stored; display units are a per-device choice in the browser.

## Backend layers

In `backend/src/recipeasy/`, each layer imports only from those under it in this list. Nothing enforces that, but it held
everywhere when last checked (2026-12), and a review should keep it so.

| Where | Holds |
| --- | --- |
| `api/` | FastAPI routes and the request and response models |
| `services/` | Work that spans several repositories, files or a model: capture, extraction, export, library import, variant import |
| `repositories/` | SQL, and the save rules that need the database (uniqueness, cycles, amounts other recipes rely on) |
| `providers/` | The model providers behind `domain/extractor.py` |
| `domain/` | Pure logic: no FastAPI, no database, no files |
| `db/` | Connections, transactions and the numbered migrations |

Beside them at the top level are the modules that touch the outside world (`photos`, `imports` for the originals' files,
`fetcher`, `pdf_pages`, `backup`, `offsite`, `locks`), the seeded data (`curated_catalogue`, `starter_tags`, `seed_data`)
and the command-line entry points (`*_cli`, `rebuild`, `seed`, `openapi`, `main`).

In `web/src/`, `pages/` holds the routes and each other folder one feature: its components and, in plain `.ts` files, the
logic they are tested through. `recipe-form/` is shared by the recipe, variant, draft and import review pages.

## Adding a field to a recipe

A recipe has one meaning and several forms, each for its own reason, so a new field visits all of these. Extra yields
(#260) and aliases (#269) are worked examples.

1. **Stored:** a migration (rule 6), then read and written in `repositories/recipes.py`.
2. **Domain:** `Recipe` and `validate_recipe` in `domain/recipe.py`; `domain/resolution.py`, so a variant
   gets it from its base; `domain/scaling.py` if it scales.
3. **API:** `RecipeIn`, `RecipeReplace` (optional there, so an older client cannot erase it) and `RecipeSummaryOut` in
   `api/recipes.py`; `api/recipe_view.py` if the page shows it. Then `npm run api`.
4. **Export:** `RecipeDoc` in `domain/export_format.py`, written by `services/export.py` only when set, read by
   `services/library_import.py`; `docs/export-format.md`; the Markdown in `domain/export_markdown.py`.
5. **Import draft**, if an import can hold it: `domain/draft.py` *and* its API twin `Draft` in `api/imports.py`; the readers
   (`schema_org.py`, `model_draft.py`); `variant_proposal.py`.
6. **Search**, if it is searched: `domain/resolved.py`, with a new build version.
7. **Web:** `recipe-form/draft.ts` and `RecipeForm.tsx`, the conflict view (`recipe-form/conflict.ts`), the import review
   (`import-review/review.ts`), and which fields a variant may change (`pages/VariantEditPages.tsx`).

## Build phases

All five are built; what is agreed but not built is in the design doc's *Decided, not built yet*.

1. **Core** — data model, manual entry, unit conversion, scaling, recipe view.
2. **Composition and variants** — sub-recipe lines, patches, resolution, stale patches.
3. **Search** — resolved table, derived tags, full-text search, filters.
4. **Import** — websites (schema.org) and text by rules, PDFs and photos through a model, with the review screen.
5. **Hardening and extras** — backups, export, offline copy and local drafts, home deployment over
   Tailscale, the flow chart and accounts with sign-in (#47).

## Explicitly out of scope for now

Public access, public sign-up, or separate libraries per person (a few accounts the owner creates,
owner and reader, sharing one library, are built in #47; passkeys after passwords); meal planning (shopping lists, for one recipe or across several, are in:
#66), nutrition; a native mobile app; variants of variants; linking a sub-recipe or a
variant automatically on import (each is only offered, for the cook to confirm). Don't build these unless asked.
