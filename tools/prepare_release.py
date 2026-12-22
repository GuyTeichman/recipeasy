"""Prepare a release: bump the version and date the changelog's [Unreleased] section.

Usage (from the repo root):
    python tools/prepare_release.py patch|minor|major

Changes `backend/pyproject.toml`, `backend/uv.lock` and `CHANGELOG.md`, and prints the new version. It does not
commit, tag or publish: the "Prepare release" workflow (.github/workflows/prepare-release.yml) runs it and opens
the release PR. Standard library only, so the workflow needs nothing installed but uv.
"""

import argparse
import re
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNRELEASED = "## [Unreleased]"


class ReleaseError(Exception):
    """The repository is not in a state that can be released."""


def next_version(current: str, bump: str) -> str:
    """Return `current` (X.Y.Z) with its major, minor or patch part raised by one."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", current)
    if not match:
        raise ReleaseError(f"the current version {current!r} is not X.Y.Z")
    major, minor, patch = map(int, match.groups())
    return {
        "major": f"{major + 1}.0.0",
        "minor": f"{major}.{minor + 1}.0",
        "patch": f"{major}.{minor}.{patch + 1}",
    }[bump]


def release_changelog(text: str, version: str, date: str) -> str:
    """Return the changelog with [Unreleased] renamed to `version`, and a new empty [Unreleased] above it."""
    if re.search(rf"^## \[{re.escape(version)}\]", text, re.MULTILINE):
        raise ReleaseError(f"CHANGELOG.md already has a section for {version}")
    section = re.search(
        rf"^{re.escape(UNRELEASED)}\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    if not section:
        raise ReleaseError(f'CHANGELOG.md has no "{UNRELEASED}" section')
    if not re.search(r"^- ", section.group(1), re.MULTILINE):
        raise ReleaseError(
            "nothing to release: [Unreleased] in CHANGELOG.md has no entries"
        )
    heading = f"{UNRELEASED}\n\n## [{version}] - {date}\n"
    return text[: section.start()] + heading + text[section.start(1) :]


def current_version(root: Path) -> str:
    """Read the version from backend/pyproject.toml, its single source."""
    return tomllib.loads(
        (root / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]


def set_version(root: Path, version: str) -> None:
    """Write the version to backend/pyproject.toml and uv.lock, leaving the locked dependencies as they are."""
    subprocess.run(
        ["uv", "version", "--no-sync", "--quiet", version],
        cwd=root / "backend",
        check=True,
    )


def main(argv: list[str] | None = None) -> None:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("bump", choices=["patch", "minor", "major"])
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="the repository (default: this one)"
    )
    parser.add_argument(
        "--date",
        default=f"{datetime.now(UTC):%Y-%m-%d}",
        help="release date (default: today, UTC)",
    )
    args = parser.parse_args(argv)
    changelog = args.root / "CHANGELOG.md"
    try:
        version = next_version(current_version(args.root), args.bump)
        text = release_changelog(
            changelog.read_text(encoding="utf-8"), version, args.date
        )
    except ReleaseError as error:
        sys.exit(f"prepare_release: {error}")
    set_version(args.root, version)
    changelog.write_text(text, encoding="utf-8", newline="\n")
    print(version)


if __name__ == "__main__":
    main()
