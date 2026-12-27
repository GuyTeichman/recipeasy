# Recipeasy

A personal recipe database: recipes compose from other recipes, variants are patches on a base
recipe, quantities convert and scale (including through sub-recipes), and search runs over the
resolved result of both.

Status: pre-1.0, under active development. Built: recipes, sub-recipes, variants, units and scaling,
search with derived diet tags, import from web pages and text, and from PDFs and photos through a model (off by
default), shopping lists, a flow chart, an offline copy with local drafts, backups and export, and accounts with
sign-in for a few people.

## Layout

```
backend/   Python API (FastAPI, SQLite) — domain logic: units, scaling, variant resolution, import
web/       Front end (installable web app, works offline) — React + TypeScript, Vite
e2e/       Browser end-to-end tests — Playwright against the real backend and the built web app
scripts/   Install and update the app on the home machine
tools/     Developer helpers: UI screenshots, release preparation
docs/      Design, decisions (ADRs), workflow and user guides; start at docs/design/architecture.md
```

## Development

Requires [uv](https://docs.astral.sh/uv/) and, for the front end, [Node.js](https://nodejs.org/) 26 (see `web/.nvmrc`).

```bash
cp .env.example .env          # optional; defaults work for local use
cd backend
uv sync
uv run pytest
uv run recipeasy              # serves http://127.0.0.1:8000/api/health
```

To work against sample data instead of your own, seed a throwaway data dir with invented recipes
and point the server at it. So that it can never touch real data, `--data-dir` is required (there is
no fallback to `RECIPEASY_DATA_DIR`) and must be an absolute path to a directory that does not exist
yet or is empty; the configured data dir (`RECIPEASY_DATA_DIR`, or `./data`) is refused even when empty:

```bash
dev=$(mktemp -d)                              # a new, empty dir outside the repo
uv run recipeasy-seed --data-dir "$dev"
RECIPEASY_DATA_DIR="$dev" uv run recipeasy
```

The seed is six invented recipes (a plain one; one with step inputs, groups, sized eggs, an optional
line, a free-text unit and a drawn photo; one with ranges; one with no complexity or times; a lemon
curd and sandwiches built from it and the biscuits as sub-recipes) and two new catalogue ingredients.
It lives in `backend/src/recipeasy/seed_data.py`, to be extended as features land.

The front end, in a second terminal (the backend must be running for API calls):

```bash
cd web
npm ci
npm run dev                   # http://127.0.0.1:5173, proxies /api to the backend on :8000
npm test                      # Vitest
npm run lint                  # oxlint
npm run typecheck             # tsc
npm run format                # Prettier (format:check to only check)
npm run build                 # static files in web/dist/, installable as an app (PWA)
npm run api                   # regenerate the typed API client after changing a backend endpoint
```

The API client in `web/src/api/generated/` is generated from the backend's OpenAPI schema
(`web/openapi.json`, dumped by `uv run recipeasy-openapi` without starting the server) and committed;
CI fails if it is out of date. Never edit it by hand. The app icons in `web/public/` are generated
from `web/public/favicon.svg` by `npm run icons`.

Enable the git hooks once: `uv tool install pre-commit`, then `pre-commit install` in the repo root. Commits that fail ruff (lint or formatting) or the private-data checks are then blocked.

## Running it at home

`uv run recipeasy` serves the API and, once `npm run build` has run, the web app from one process on
http://127.0.0.1:8000. To run it as a service on the PC or a Raspberry Pi, reach it from the phone over
HTTPS (Tailscale, or the mkcert fallback) and update it to a release, see [`docs/deploy.md`](docs/deploy.md).

## Model extraction

Off by default (`RECIPEASY_EXTRACT_PROVIDER`). With Claude, set up with `ant auth login` or a key, an import's
**Read with Claude** button has Claude transcribe a PDF, a photo, or a page with no recipe data into a draft to review.
It sends only that import's original or text to Anthropic's API, and only when you press it. **Suggest tags**, on the
"Not sorted yet" shelf, asks the model which of your type tags fit the recipes there: pressing its button sends those recipes'
titles, the names of their ingredients and sub-recipes, and your type tags' names, and nothing is saved until you accept it. A model
on this PC, through Ollama, does both for free (slower, and with more mistakes to check), and nothing
leaves the machine. You pick one each time, and the default in Settings. Monthly and per-import cost caps apply to Claude: raise the monthly one with `RECIPEASY_MODEL_MONTHLY_CAP_USD`. See
[`docs/model-extraction.md`](docs/model-extraction.md) for exactly what is sent, the caps, and how to turn it on.

## Bulk import

`uv run recipeasy-batch-import` in `backend/` imports a folder of PDFs and photos, a Chrome bookmarks folder
or a list of URLs in one go, each as a draft to review in the app; re-running it skips what is already
imported. For example `--folder "D:\Recipes\Cards" --extract --dry-run` shows what a folder would cost the
model, and `--bookmarks-folder "Bookmarks bar/Recipes"` drafts the pages' own recipe data for free. See
[`docs/bulk-import.md`](docs/bulk-import.md).

## Your data stays out of this repo

The code is public; recipes are not. The database, photos, import originals and backups live in
`RECIPEASY_DATA_DIR` (default `./data`), which is gitignored along with `.env` and,
anywhere in the checkout, databases, archives, PDFs and photos. The pre-commit hooks block a commit that holds one
of those (`forbid-private-data`) or a secret (gitleaks).

To take your library elsewhere, export it: `GET /api/export`, or, in `backend/` (a missing folder is created):

```bash
uv run recipeasy-export "D:/Recipe exports/library.zip"
```

Give a path outside this repo, because a bare file name would put a zip of your whole library in the public
checkout. The zip holds every recipe, variant, ingredient, tag and setting, and the photos; its format is
documented in [`docs/export-format.md`](docs/export-format.md). `uv run recipeasy-import <in.zip>` restores
one into a fresh install.

## License

MIT
