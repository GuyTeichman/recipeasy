# Changelog fragments

A PR with a user-visible change adds its `CHANGELOG.md` entry here, as a file of its own, instead
of editing `CHANGELOG.md`. Two PRs never write to the same file, so they no longer conflict over
the changelog. At release time the "Prepare release" workflow runs `tools/assemble_changelog.py`,
which adds every fragment to `## [Unreleased]` in `CHANGELOG.md` and deletes it, then dates that
section.

## Format

One file per change, named `<issue>-<slug>.<section>.md`:

- `<issue>-<slug>` as in the branch name, e.g. `373-changelog-fragments`. A change with no issue
  uses a short name without a number (`tidy-icons`).
- `<section>`: `added`, `changed`, `deprecated`, `removed`, `fixed` or `security` — the
  `### Added`, `### Changed`, … heading it goes under. Any other is refused.

The body is the entry exactly as it will read in `CHANGELOG.md`: one or more lines starting with
`- `, with the issue number, and an entry may go on over indented lines. No headings. Blank lines
are dropped. A PR with changes in two sections adds two files (`373-thing.added.md`,
`373-thing.fixed.md`).

```markdown
- Timers are named by their fruit (#21), in the list and on the recipe page.
```

Under each heading the fragments go after the entries already there, by issue number and then by
name. `uv run --no-project python tools/assemble_changelog.py --dry-run` prints the `[Unreleased]` section a release
would have, without changing anything; `backend/tests/test_assemble_changelog.py` checks that every
fragment here can be read.
