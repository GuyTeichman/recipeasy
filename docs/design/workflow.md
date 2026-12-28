# Development workflow

Work is tracked as GitHub issues and reaches `main` only through pull requests. `main` is
protected by a ruleset: no direct or force pushes, no deletion, and every CI check, which all run on every PR, must
pass before it can merge, on a branch up to date with `main`. So what lands was already tested, and `main` runs CI itself
only when dependencies change. The required checks are `test`, `test (windows)` (the backend suite and pyright as
Windows, on `windows-latest`: file locks, backup and restore renames, paths), `secrets`, `web`, `e2e`, and
`update-scripts (ubuntu-latest)` / `update-scripts (windows-latest)`, which lint `scripts/` and run both update scripts
for real. Auto-merge waits for all of them. A new job is not protected until its check name is added to the ruleset
(Settings → Rules). The `test` and
`web` jobs also measure line coverage and show it per package in their job summary (#371): read it, it never fails a
job. No approving
review is required (solo maintainer); a clean-context agent review stands in for a second pair of eyes.
Only the author merges.

## How the backlog is organised

- **Umbrella issues**, one per build phase in the [architecture](architecture.md#build-phases) doc (label `umbrella` +
  `phase-N`), plus one umbrella for open **decisions** (label `decision`). Each holds its tasks as
  GitHub **sub-issues**, so the umbrella shows progress.
- **Sub-issues** are the unit of work: one branch, one PR. Each links the design-doc section it
  implements (one file per section in `docs/design/`, listed in [`design-doc.md`](design-doc.md)),
  lists acceptance criteria, and names what it is blocked by. Read that section before
  starting; if the issue and the design doc disagree, ask, then fix whichever is wrong.
- **Order:** finish a phase's sub-issues roughly in number order. A blocker that is still an
  *open issue* blocks; a blocker that is an *open PR* usually doesn't — stack on it, unless its
  design is still in question (see [Stacked PRs](#stacked-prs)). A `decision` issue is closed by recording the answer (in an ADR if it's
  hard to reverse, otherwise in the design doc) — not by code.
- New work found mid-task becomes a new sub-issue under the right umbrella, not scope creep in the
  current PR.

## The loop

1. **Issue.** Work starts from a GitHub issue (bug or feature form). Small chores may skip this,
   but anything with a design question gets one.
2. **Branch.** `issue-<N>-<slug>` off an up-to-date `main` (e.g. `issue-12-unit-conversion`) —
   or off the parent PR's branch when stacking. No issue → a short descriptive name
   (`chore-bump-deps`).
3. **Build it TDD.** Failing test → implementation → refactor. Run `uv run pytest` (in `backend/`), ruff, `uv run pyright`,
   the `web/` checks if the front end or an endpoint changed (`npm test`, `npm run lint`, `npm run
   typecheck`, `npm run format:check`, `npm run build`, `npm run api`), the browser tests if a flow through the
   screen may have changed (`e2e/`, see *Commands* in [`AGENTS.md`](../../AGENTS.md)), and
   `uvx pre-commit run --all-files` before pushing (CI fails on formatting diffs).
4. **Changelog.** For any user-visible change add a fragment, `changelog.d/<N>-<slug>.<section>.md`
   (section `added` / `changed` / `fixed` / `removed` / …), holding the entry line as it will read in
   `CHANGELOG.md`; format in [`changelog.d/README.md`](../../changelog.d/README.md). Don't edit
   `CHANGELOG.md` itself: the release merges the fragments into `## [Unreleased]`, and PRs no longer
   conflict there. Internal-only changes may skip it — label the PR `skip-changelog`.
5. **Screenshots** if a screen changed (below).
6. **PR.** Push and open a PR into `main` (or `--base <parent-branch>` when stacking) using the
   template; body includes `Closes #<N>`.
   Label it (`bug`, `enhancement`, `ui`, `breaking`, `dependencies`, `chore`, `documentation`) —
   labels group the release notes.
7. **Review.** Immediately after opening the PR, run `/code-review` in a clean-context subagent,
   steered toward correctness, data safety/privacy, security and YAGNI. Report findings in chat
   (nothing is posted to GitHub), fix the real ones, and push.
8. **Merge.** When every required CI check is green the author merges (usually as a merge commit). The branch is deleted
   automatically and the issue closes.

## Stacked PRs

Preferred whenever an issue builds on work that is still in review: don't wait for the blocker to
merge — stack on it. While several PRs are open they form one linear stack (below), and the author
reviews it in one sitting, bottom to top.

- **Branch off the parent's branch**, not `main`, and open the PR with `--base <parent-branch>`,
  so its diff shows only its own changes. CI runs on it as on any PR.
- **First line of the body:** `Stacked on #<parent PR> — review and merge that first.` Each PR
  still has its own issue, `Closes #<N>`, review, changelog fragment and screenshots.
- **The long-running linear stack.** Open PRs form one linear stack, even across unrelated topics. New work
  branches off the top PR's branch and opens with it as base; its body says where it sits. A review
  fix in a lower branch is merged into the ones above it. The author merges the stack either
  **top-down as merge commits** (the top PR into its base, and so on, `main` last), or **bottom-up**
  after rebasing it onto `main`.
- **After a partial merge**, the PRs left are brought up to date at once, and CI re-run. After merge
  commits, merge each base into the PR above it. After a rebase the merged commits were rewritten, so
  merging conflicts: replay only each PR's own commits onto the new base instead, check that its change
  is the same as before, and push that feature branch with `--force-with-lease` (never `main`).
- **Short stacks off `main`**, when the author asks for them instead (a tree is fine; keep them shallow, ≤ 3), merge bottom-up instead:
  merging a child first would merge it into the parent's *branch*, not `main`.
- **After the parent squash-merges**, GitHub deletes its branch and retargets the children to
  `main` automatically, but each child's diff then repeats the parent's changes (the squash
  commit is new). Fix it by merging `main` into the child — `git merge origin/main`, resolve,
  re-run the tests, push. Expect conflicts in any
  code the child built on (keep the child's version, which already contains the parent's). No
  force-push needed; this falls under the standing authorization below.
- **Review feedback on the parent** that changes something a child relies on: fix it in the
  parent, then merge the parent's branch into the child and re-run its tests. Pushing to the
  parent is covered only if the author pointed Claude at the parent's issue too (e.g. "work
  through phase 1"); otherwise ask.
- Don't stack on a PR whose design is still in question (an unapproved rule-6 plan, an open
  review finding about its API) — the rework would cascade.

## Standing authorization

When the author points Claude at a specific issue, Claude may create the branch, push it, and
open the PR (`gh pr create`) without asking each time, and may push follow-up commits to that
PR's branch. This includes the screenshot flow for that PR: pushing images under `pr-<N>/` to
the `assets` branch and commenting on or editing that PR to attach them. This does **not** cover: merging, force-pushing, pushing to `main`, changing repo
settings or rulesets, creating releases or tags, or anything outside that issue.

One exception, agreed with the author: when the base of a stacked PR was rebased, Claude may force-push that PR's own
feature branch, for any open PR of the stack, to replay it onto the new base. Only with `--force-with-lease`, only after
checking that the PR's change is the same as before, and never `main` or `assets`.

## Attaching screenshots to a PR

Required for any PR that changes what a screen looks like: 1–3 images, before/after for an
existing screen, phone viewport first (it's the main kitchen device), desktop when layout
differs. Skip for changes with no visual surface. Screenshots must show **sample data only**,
never the author's real recipes.

`gh` cannot upload image attachments, so images are hosted on the orphan **`assets`** branch:

1. Capture, from the repo root: `uv run tools/capture_ui.py http://127.0.0.1:5173/recipes/1`
   (once per machine first: `uv run tools/capture_ui.py --install`; see `--help` for
   `--viewport phone|desktop|both`). Output goes to the gitignored `.ui_shots/`.
2. In a throwaway worktree of `assets`, copy the PNGs to `pr-<N>/`, commit, `git push origin
   assets` (rebase and retry if the push is rejected — parallel PRs share the branch).
3. Link them in the PR body or a comment as
   `https://raw.githubusercontent.com/GuyTeichman/recipeasy/<assets-commit-sha>/pr-<N>/<file>.png`
   — pinned to the commit SHA so the link survives later pushes.
4. Note that the images live on the `assets` branch, not in the PR diff.

Never merge `assets` into `main`. The `ui-screenshots` skill automates steps 1–4.

## Releases

Versions follow SemVer (pre-1.0: minor = features, patch = fixes). The single version source is
`backend/pyproject.toml`. Maintainer-only; use the `release` skill. In short:

1. The author runs **Prepare release** (Actions tab) and picks `patch`, `minor` or `major`. It bumps the
   version, merges the fragments in `changelog.d/` into `[Unreleased]` in `CHANGELOG.md` (and deletes them), moves
   `[Unreleased]` to a dated section, and opens the `release-vX.Y.Z` PR.
   It needs *Allow GitHub Actions to create and approve pull requests* (Settings → Actions → General);
   without it, the run pushes the branch and prints the link to open the PR from.
2. On that PR the author presses *Approve workflows to run* (GitHub holds the checks of a PR its own token
   opened), and merges it when they are green. The merge is the approval to publish: `.github/workflows/release.yml` runs the tests,
   builds the web app, then creates the tag and the GitHub Release, with notes grouped by label. It does
   nothing for a merge whose version already has a tag.

No secret is stored for any of this, and nothing bypasses `main`'s rules.
The release has the built web app attached (`recipeasy-web-vX.Y.Z.tar.gz`, with its SHA-256),
which the home host's update script installs; see [`docs/deploy.md`](../deploy.md).

## Dependencies

Dependabot opens weekly grouped PRs for Python (uv) and npm (`web/`), and a monthly one for GitHub Actions, labelled
`dependencies`. A bump of FastAPI or orval can change the generated API client; if the `web` job
reports it stale, run `npm run api` in `web/` and push the result to the Dependabot branch.
They go through the same CI gate; the author merges them.

**Pin new actions by SHA** (#372). Every `uses:` in `.github/workflows/` names a full commit SHA with its version
tag in a trailing comment (`actions/checkout@<40-hex sha> # v7.0.1`), so a moved or hijacked tag can't change what
CI runs; Dependabot updates the SHA and the comment together. Look the SHA up with
`git ls-remote https://github.com/<owner>/<repo> 'refs/tags/<tag>*'` (for an annotated tag, the `^{}` line is the
commit). The same goes for what CI runs through pre-commit: the hook repos' `rev:` in `.pre-commit-config.yaml` are
SHAs with a `# frozen: <tag>` comment (`pre-commit autoupdate --freeze` writes them that way; Dependabot doesn't
update these, so bump them by hand), and CI runs a pinned `uvx pre-commit@<version>`.
