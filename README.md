# Recipeasy

A personal recipe database: recipes compose from other recipes, variants are patches on a base
recipe, quantities convert and scale (including through sub-recipes), and search runs over the
resolved result of both.

Status: early scaffolding (phase 1, *Core*).

## Layout

```
backend/   Python API (FastAPI, SQLite) — domain logic: units, scaling, variant resolution, import
web/       Front end (installable web app) — not started yet
```

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env          # optional; defaults work for local use
cd backend
uv sync
uv run pytest
uv run recipeasy              # serves http://127.0.0.1:8000/api/health
```

Enable the git hooks once: `uv tool install pre-commit`, then `pre-commit install` in the repo root. Commits that fail ruff (lint or formatting) or the private-data checks are then blocked.

## Your data stays out of this repo

The code is public; recipes are not. The database, photos, import originals and backups live in
`RECIPEASY_DATA_DIR` (default `./data`), which is gitignored along with `.env` and any
`*.db`/`*.sqlite` file. A gitleaks pre-commit hook blocks committed secrets.

## License

MIT
