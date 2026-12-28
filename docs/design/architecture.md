# Architecture

The long-form source is the design doc, one file per section ([index](design-doc.md)); this is the short summary.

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
| `services/` | Work that spans several repositories, files or a model: the recipe page and the shopping list, capture, extraction (a model's reading runs as a background job in the server, `reading_jobs`, #360), export, library import, variant import |
| `repositories/` | SQL, and the save rules that need the database (uniqueness, cycles, amounts other recipes rely on) |
| `providers/` | The model providers behind `domain/extractor.py` |
| `auth/` | Password hashing and sign-in rate limits |
| `domain/` | Pure logic: no FastAPI, no database, no files |
| `db/` | Connections, transactions and the numbered migrations |

Beside them at the top level are the modules that touch the outside world (`photos`, `imports` for the originals' files,
`stored_files` under both, `fetcher`, `pdf_pages`, `backup`, `offsite`, `locks`), the seeded data (`curated_catalogue`,
`starter_tags`, `seed_data`) and the command-line entry points (`*_cli`, `rebuild`, `seed`, `openapi`, `main`), which
share their start-up in `cli` (the data dir, and opening the database already there). `main.create_app` takes its
`Settings`: the entry points read them from the environment, and `create_app()` without settings falls back to the
environment.

In `web/src/`, `pages/` holds the routes and each other folder one feature: its components and, in plain `.ts` files, the
logic they are tested through. `recipe-form/` is shared by the recipe, variant, draft and import review pages.

### Library writes and the resolved rows

Search reads only the stored resolved rows (`repositories/resolved.py`), built from the recipes, their variants, the
catalogue, the tags and the kitniyot setting. Every write to any of those goes through one context manager,
`library_writes.library_write` (#366): a transaction (a savepoint inside one already open) whose end rebuilds the rows
it can have changed, before it commits, so a refused write takes its rebuild with it. Writes nest, and only the
outermost rebuilds: an export import, a base saved with its variants or a seeded library rebuilds once. Each write says
what it changed. `recipes(id, …)` for a recipe or one of its variants: those rows and the rows of every recipe using it
at any depth (a line, or a patch adding a line of it or switching to one of its variants) are rebuilt. An ingredient
save names the recipes with a line of it or a patch using it. `everything()` for a tag's rename, merge or delete, the
kitniyot setting, the curated flag fill and a restore: every row. `no_rows()` for what no row reads yet (a new
ingredient or tag). A write that says nothing but changed rows rebuilds everything, so forgetting costs time, never
freshness. A variant's save also refuses there an operation it would newly break (`variant_review.check_save`), whoever
calls it. The tests hold every module to it: an authorizer on each connection (`tests/library_write_guard.py`) fails a
test in which app code writes those tables outside a library write, and every golden-path flow ends by comparing the
stored rows with a full rebuild (`tests/resolved_freshness.py`). A new writer goes inside `library_write` and says what
it changed; a new table a row reads goes into the guard's list.

### Migrations

`db/migrations/NNNN_name.sql`, numbered one past the highest, each run once at start-up in its own transaction with its
row in `schema_version` (the rules are in `db/__init__.py`). That row keeps the file's checksum (#371): SHA-256 of its
text with LF line endings and no BOM, so a Windows and a Linux checkout agree. At every open the runner compares each
applied migration's file with it and logs a warning naming any that changed, with what to do; the start goes on,
because what ran is in the database already. A shipped migration is never edited: the change goes in a new one. Rows
applied before the column existed (migration 0035) get the checksum of their file as it was on the first start after.

## Adding a field to a recipe

A recipe has one meaning and several forms, each for its own reason, so a new field visits all of these. Extra yields
(#260) and aliases (#269) are worked examples.

1. **Stored:** a migration (rule 6), then read and written in `repositories/recipes.py`.
2. **Domain:** `Recipe` and `validate_recipe` in `domain/recipe.py`; `domain/scaling.py` if it scales. A variant takes
   it from its base with no change (`apply` in `domain/patch.py` copies the base).
3. **API:** `RecipeIn` and `RecipeReplace` in `api/recipe_requests.py`, `RecipeSummaryOut` in
   `api/recipe_responses.py`; `RecipeView` in `api/recipe_view.py` if the page shows it (how it reads is worked out in
   `domain/recipe_display.py`). Then `npm run api`. **An older client's `PUT`
   must not erase the field.** Making it optional is not enough: left out, it would be saved as its default. The route
   (`api/recipes.py`) has to notice it is missing (`model_fields_set`) and tell `update_recipe` to keep the stored
   value, as `keep_aliases` does, with a test of a `PUT` without it.
4. **Export:** `RecipeDoc` in `domain/export_format.py`, written by `services/export.py` only when set, read by
   `services/library_import.py`; `docs/export-format.md`; the Markdown in `domain/export_markdown.py`.
5. **Import draft**, if an import can hold it: `Draft` in `domain/draft.py`, which the API uses too (and `RecipePart`, if
   an import can be unsure of it), then `npm run api`; the readers (`schema_org_draft.py`, `model_draft.py`);
   `variant_proposal.py`. If a variant can't change it, also the lists that say so: `NOT_EXPRESSED_FIELDS` there
   (one that is not text also needs its comparison in `_not_expressed`), its description in `api/import_variants.py`,
   and its label in `web/src/import-review/variantProposal.ts`.
6. **Search**, if it is searched: `domain/resolved.py`, and `repositories/resolved.py`, which also builds the rows of
   recipes that can't be resolved and holds `BUILD_VERSION`, to raise.
7. **Web:** `pages/RecipeViewPage.tsx` to show it. `drafts/upload.ts` must read a draft kept on a device from before
   the field existed. In the forms, a field with one input gets a row in `recipe-form/fields.ts` (a type error until it
   has one), which the draft, the request, the import review and the variant form read. Then it needs an input in one
   of the form's sections, such as `DetailsSection.tsx` (a test asks for it), and a line in the conflict view,
   `recipe-form/conflict.ts` (a type error until it has one). A list, or a field with a shape of its own, also goes by
   hand into `recipe-form/draft.ts` and `import-review/review.ts`. A field a variant can change (`inVariant` in
   `fields.ts`) also needs an input in `VariantDetails` (`variant/ChangeSections.tsx`; a test asks for it); one it
   cannot change is not on the variant editor at all.

## Build phases

The build ran in five phases, each usable on its own; all five are built. Open questions were tracked as decision issues under #1, phases as #2–#6. Work since then is tracked issue by issue.
What is agreed but not built is in the design doc's [*Decided, not built yet*](12-decided-not-built-yet.md).

1. **Core** — data model, manual entry, unit conversion, scaling, and the recipe view on phone and computer.
2. **Composition and variants** — sub-recipe lines, patches, resolution, stale patches.
3. **Search** — resolved table, derived tags, full-text search, filters.
4. **Import** — websites first (schema.org) and text by rules, then PDFs and photos through a model, with the review
   screen.
5. **Hardening and extras** — backups (#48), export (#49), the offline copy and local drafts (#51, #106), home
   deployment over Tailscale (#50), the flow chart (#52) and accounts with sign-in (#47).

## Explicitly out of scope for now

Public access, public sign-up, or separate libraries per person (a few accounts the owner creates,
owner and reader, sharing one library, are built in #47; passkeys after passwords); meal planning (shopping lists, for one recipe or across several, are in:
#66), nutrition; a native mobile app; variants of variants; linking a sub-recipe or a
variant automatically on import (each is only offered, for the cook to confirm). Don't build these unless asked.
