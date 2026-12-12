---
name: release
description: >-
  Maintainer-only checklist for cutting a Recipeasy release: changelog, version bump PR, tag,
  GitHub Release. Use when the author says "cut a release", "release 0.x", "bump the version",
  or "tag a release". Never start it on your own initiative.
---

# Releasing Recipeasy

Tag pushes and published releases can't be cleanly undone — follow the order exactly and stop
at each **confirm** step for the author's go-ahead.

1. **Preflight.** On an up-to-date `main`: `git status` clean, latest CI on `main` green, no open
   PR the author wants in this release.
2. **Pick the version** (SemVer; pre-1.0: minor = features, patch = fixes; `breaking` label →
   minor pre-1.0, major after). Propose it with the `[Unreleased]` summary — **confirm**.
3. **Release PR.** Branch `release-vX.Y.Z`:
   - `cd backend && uv version X.Y.Z` (updates `pyproject.toml` and `uv.lock`).
   - In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` and add a fresh
     empty `## [Unreleased]` above it.
   - Commit, push, open the PR labelled `skip-changelog`. The author merges it.
4. **Tag** — **confirm** first. On the merged `main`:
   `git pull && git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin vX.Y.Z`.
5. **Verify.** `.github/workflows/release.yml` checks the tag matches `pyproject.toml`, runs the
   tests, and creates the GitHub Release with label-grouped notes. Confirm the run succeeded and
   the release exists (`gh release view vX.Y.Z`); if the version check failed, delete the tag
   (local and remote) only with the author's OK, fix, and re-tag.
6. **Deploy** — not automated yet; add a step here once hosting is chosen.
