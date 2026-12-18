# Architecture

The long-form source is [`design-doc.md`](design-doc.md); this is the short summary.

## Shape

- **Backend** (`backend/`): FastAPI + SQLite. Domain logic (units, scaling, resolution, derived
  tags, import parsing) lives in plain Python modules with no web or DB imports, so it is tested
  directly. A thin persistence layer and API sit on top.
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
in a small category hierarchy; variants as patches; a resolved-recipe table rebuilt on change that search
reads exclusively; import jobs keeping the original; app-wide settings (kitniyot, kitchen region) in a
`setting` table. Each recipe has a revision for conditional saves. Accounts (owner or reader) and their
sessions, stored as hashes, in `app_user` and `user_session` (#47); never exported. Terms: [`CONTEXT.md`](../../CONTEXT.md).
Not stored: a shopping list across several recipes is worked out per request from the chosen recipes, which
the web app keeps in its URL and the browser (no table); the flow chart (#52) and the recipe matrix (#97)
are views of what is stored; display units are a per-device choice in the browser.

## Build phases

1. **Core** — data model, manual entry, unit conversion, scaling, recipe view.
2. **Composition and variants** — sub-recipe lines, patches, resolution, stale patches.
3. **Search** — resolved table, derived tags, full-text search, filters.
4. **Import** — websites (schema.org) first, then PDFs and photos, with the review screen.
5. **Hardening and extras** — backups, export, offline copy and local drafts, home deployment over
   Tailscale, the flow chart and accounts with sign-in (#47) are built.

## Explicitly out of scope for now

Public access, public sign-up, or separate libraries per person (a few accounts the owner creates,
owner and reader, sharing one library, are built in #47; passkeys after passwords); meal planning (shopping lists, for one recipe or across several, are in:
#66), nutrition; a native mobile app; variants of variants; automatic detection of sub-recipes
on import. Don't build these unless asked.
