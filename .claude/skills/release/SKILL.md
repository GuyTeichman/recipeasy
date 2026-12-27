---
name: release
description: >-
  Maintainer-only checklist for cutting a Recipeasy release: changelog, version bump PR, tag,
  GitHub Release. Use when the author says "cut a release", "release 0.x", "bump the version",
  or "tag a release". Never start it on your own initiative.
---

# Releasing Recipeasy

Two workflows do the work; the author picks the version and merges. A published release can't be
cleanly undone, so follow the order and stop at the **confirm** step for the author's go-ahead.

1. **Preflight.** The last merged PR's CI green (`main` itself runs CI only when dependencies
   change), no open PR the author wants in this release.
2. **Pick the bump** (SemVer; pre-1.0: minor = features or a breaking change, patch = fixes only;
   from 1.0, major = breaking). Propose it with a summary of what `[Unreleased]` will hold
   (`uv run --no-project python tools/assemble_changelog.py --dry-run`, which adds the fragments in
   `changelog.d/`), and say if it migrates the database — **confirm**.
3. **Prepare.** `gh workflow run prepare-release.yml --ref main -f bump=minor` (or the author: Actions →
   Prepare release → Run workflow). It merges the fragments in `changelog.d/` into `[Unreleased]`
   in `CHANGELOG.md` and deletes them (`tools/assemble_changelog.py`; preview with its `--dry-run`),
   bumps the version, dates `[Unreleased]`, and opens the `Release vX.Y.Z` PR. If it cannot open
   the PR, it still pushes the branch and prints the link to open it from.
4. **The author presses *Approve workflows to run* on the PR, and merges it when green. That publishes**: `release.yml` sees a version on `main` without a
   tag, runs the tests, builds the web app, and creates the tag and the GitHub Release with
   label-grouped notes and `recipeasy-web-vX.Y.Z.tar.gz` with its `.sha256`. Never push a tag by hand.
   - Other PRs merged while it is open: their fragments stay in `changelog.d/` and go into the
     next release, so merge it as it is. Only to have one of them in *this* release, close it,
     delete its branch and prepare again.
5. **Verify.** The run succeeded and `gh release view vX.Y.Z` shows both files. The tag is created
   last, so a failed run leaves nothing to clean up: re-run it, or after a fix is merged,
   `gh workflow run release.yml --ref main`.
6. **Deploy** — the author runs it on the home host; nothing reaches into the home network. On
   the host's checkout: `scripts\update.ps1` (PC, elevated PowerShell) or `scripts/update.sh`
   (Pi). It backs up, checks out the tag, syncs the backend, swaps in the release's web app,
   restarts the service and checks `/api/health` ([`docs/deploy.md`](../../../docs/deploy.md#updating)).
   Tell the author the command; never run it for them. If the new version fails to start, the way
   back is the backup the script just made, not the old version alone (it cannot open a migrated
   database): the script prints the one command that does it, and `docs/deploy.md` explains it.
