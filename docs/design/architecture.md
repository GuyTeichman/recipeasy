# Architecture

The long-form source is [`design-doc.md`](design-doc.md); this is the short summary.

## Shape

- **Backend** (`backend/`): FastAPI + SQLite. Domain logic (units, scaling, resolution, derived
  tags, import parsing) lives in plain Python modules with no web or DB imports, so it is tested
  directly. A thin persistence layer and API sit on top.
- **Front end** (`web/`): an installable web app for phone and computer, in React + TypeScript (ADR-0001).
- **Data** (`RECIPEASY_DATA_DIR`): the SQLite file, photos, and import originals. Never in git.

## Data model (summary)

Recipe → ingredient lines (ingredient *or* sub-recipe) and steps (with optional input lines/steps);
ingredients with density and diet/allergen flags in a small category hierarchy; variants as
patches; a resolved-recipe table rebuilt on change that search reads exclusively; import jobs
keeping the original. Terms: [`CONTEXT.md`](../../CONTEXT.md).
Not stored: a shopping list across several recipes is worked out per request from the chosen recipes, which
the web app keeps in its URL and the browser (no table).

## Build phases

1. **Core** — data model, manual entry, unit conversion, scaling, recipe view.
2. **Composition and variants** — sub-recipe lines, patches, resolution, stale patches.
3. **Search** — resolved table, derived tags, full-text search, filters.
4. **Import** — websites (schema.org) first, then PDFs and photos, with the review screen.
5. **Hardening and extras** — backups, export, login or private network, then the flow chart.

## Explicitly out of scope for now

Multiple users or sharing; meal planning (shopping lists, for one recipe or across several, are in:
#66), nutrition; a native mobile app; variants of variants; automatic detection of sub-recipes
on import. Don't build these unless asked.
