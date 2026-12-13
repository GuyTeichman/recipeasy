---
name: ui-screenshots
description: >-
  Capture and attach Recipeasy UI screenshots to a PR whenever a change is visible on a screen
  (new/changed page, component, layout, copy). Use before opening or updating such a PR, or when
  asked to "screenshot the page" / "show what it looks like". Skip for backend-only, docs, CI.
---

# UI screenshots for PRs

Rule 4 in `CLAUDE.md`: visible UI changes ship with 1–3 screenshots. The engine is
`tools/capture_ui.py` (Playwright, headless); this skill adds the when and the publish flow.

## 1. Is it visible?

Yes if a user would see a difference on any screen: layout, component, copy, colours, a new
page or state. For a change to an existing screen, capture **before** (from `main`) and **after**.
When unsure, capture.

## 2. Run with sample data only

Seed a throwaway data dir with the invented sample recipes, then start the backend against it and
the front end as usual. **Never** screenshot the author's real data — the repo and its assets
branch are public.

```bash
shots=$(mktemp -d)
(cd backend && uv run recipeasy-seed --data-dir "$shots")   # absolute path to a new or empty dir only
(cd backend && RECIPEASY_DATA_DIR="$shots" uv run recipeasy)
```

If a screen needs data the seed lacks (a new field, a new kind of recipe), extend
`backend/src/recipeasy/seed_data.py` in the same PR rather than typing it in by hand.

## 3. Capture

```bash
# from the repo root
uv run tools/capture_ui.py --install                      # once per machine (same Playwright as the script)
uv run tools/capture_ui.py http://127.0.0.1:5173/recipes/1 --viewport both   # -> .ui_shots/ (gitignored)
```

Phone first (the kitchen device); add desktop when the layout differs. Look at every PNG before
publishing — check it shows the change and contains no real data.

## 4. Publish to the `assets` branch (in a throwaway worktree)

```bash
git fetch origin assets
git worktree add ../recipeasy-assets origin/assets --detach
mkdir -p ../recipeasy-assets/pr-<N> && cp .ui_shots/*.png ../recipeasy-assets/pr-<N>/
cd ../recipeasy-assets && git add pr-<N> && git commit -m "Screenshots for PR #<N>"
git push origin HEAD:assets || (git pull --rebase origin assets && git push origin HEAD:assets)
sha=$(git rev-parse HEAD); cd - && git worktree remove ../recipeasy-assets && rm -rf .ui_shots
```

If `assets` doesn't exist yet, create it once as an orphan branch with a README saying it holds PR
images only and must never be merged.

## 5. Attach

Comment on the PR (or edit its body) with
`![phone](https://raw.githubusercontent.com/GuyTeichman/recipeasy/<sha>/pr-<N>/<file>.png)`,
pinned to the SHA, plus a note that the images live on the `assets` branch, not in the diff.
