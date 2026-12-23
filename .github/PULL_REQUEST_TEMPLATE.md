Closes #

## Summary

<!-- What changed and why. -->

## Test plan

- [ ] New/changed logic has tests (TDD); `cd backend && uv run pytest` passes
- [ ] Front end or an endpoint changed: the `web/` checks and the `e2e/` browser tests pass — or N/A
- [ ] `uvx pre-commit run --all-files` passes
- [ ] CI is green: `test`, `secrets`, `web`, `e2e` (the ruleset blocks a merge only on the first two)
- [ ] `CHANGELOG.md` updated under `[Unreleased]` (or labelled `skip-changelog`)
- [ ] Screenshots attached (1–3, sample data only) if a screen changed — or N/A: no visual surface
- [ ] No private data: no real recipes, databases, photos, `.env` or keys in the diff
- [ ] Schema / export / patch format change? Migration added and old data still loads — or N/A
