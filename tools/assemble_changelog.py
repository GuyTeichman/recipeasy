"""Merge the changelog fragments in changelog.d/ into the [Unreleased] section of CHANGELOG.md, and delete them.

Usage (from the repo root):
    python tools/assemble_changelog.py            # merge the fragments in and delete them
    python tools/assemble_changelog.py --dry-run  # print the [Unreleased] section it would write; change nothing

Each PR adds its own fragment file instead of a line in CHANGELOG.md, so stacked PRs no longer conflict there. The
"Prepare release" workflow (.github/workflows/prepare-release.yml) runs this just before prepare_release.py dates
[Unreleased]. The fragment format is in changelog.d/README.md. Standard library only, like prepare_release.py.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
UNRELEASED = '## [Unreleased]'
# Keep a Changelog's sections, in its order; a section missing from [Unreleased] is added in this order.
SECTIONS = ('Added', 'Changed', 'Deprecated', 'Removed', 'Fixed', 'Security')
FRAGMENT_NAME = re.compile(r'(?P<name>[^.]+)\.(?P<section>[^.]+)\.md')
# What else lives here: the format's description, and what an editor or Windows leaves (dotfiles, desktop.ini).
NOT_FRAGMENTS = {'readme.md', 'desktop.ini'}


class ChangelogError(Exception):
    """A fragment or the changelog is not in a shape that can be merged."""


class Fragment(NamedTuple):
    """One fragment file: the section it goes in and its entry lines."""

    path: Path
    section: str
    lines: list[str]


def _order(path: Path) -> tuple[int, str]:
    # By issue number, as a number (#9 before #10); a fragment without one goes last. Then by name, so the order
    # never depends on the file system.
    number = re.match(r'\d+', path.name)
    return (int(number.group()) if number else sys.maxsize, path.name)


def read_fragments(folder: Path) -> list[Fragment]:
    """Read every fragment in `folder`, in the order they go in; refuse any file that is not a valid fragment."""
    if not folder.is_dir():
        return []
    sections = {section.lower(): section for section in SECTIONS}
    fragments = []
    for path in sorted(folder.iterdir(), key=_order):
        if path.name.lower() in NOT_FRAGMENTS or path.name.startswith('.'):
            continue
        match = FRAGMENT_NAME.fullmatch(path.name)
        if not match:
            raise ChangelogError(f'{path.name} is not <issue>-<slug>.<section>.md (sections: {", ".join(sections)})')
        if match['section'] not in sections:
            raise ChangelogError(
                f'{path.name}: unknown section {match["section"]!r} (use one of: {", ".join(sections)})'
            )
        if not path.is_file():
            raise ChangelogError(f'{path.name} is a folder, not a fragment file')
        # utf-8-sig: Windows PowerShell 5.1 starts a UTF-8 file with a byte order mark. Split on "\n" only, not
        # splitlines(), which would also break an entry at characters such as U+2028.
        text = path.read_text(encoding='utf-8-sig')
        lines = [line.rstrip() for line in text.split('\n') if line.strip()]
        if not lines or not lines[0].startswith('- '):
            raise ChangelogError(f'{path.name}: a fragment is one or more entries, each starting with "- "')
        if bad := next((line for line in lines if not line.startswith(('- ', ' ', '\t'))), None):
            raise ChangelogError(f'{path.name}: {bad!r} is not an entry ("- ...") or the indented rest of one')
        fragments.append(Fragment(path, sections[match['section']], lines))
    return fragments


def _find_unreleased(text: str) -> re.Match[str]:
    section = re.search(rf'^{re.escape(UNRELEASED)}\n(.*?)(?=^## |\Z)', text, re.MULTILINE | re.DOTALL)
    if not section:
        raise ChangelogError(f'CHANGELOG.md has no "{UNRELEASED}" section')
    return section


def unreleased_section(text: str) -> str:
    """Return the [Unreleased] section of the changelog, its heading included."""
    return _find_unreleased(text).group(0)


def assemble(text: str, fragments: list[Fragment]) -> str:
    """Return the changelog with each fragment's lines added at the end of its section under [Unreleased]."""
    if not fragments:
        return text
    found = _find_unreleased(text)
    # The section's text before its first "### " heading, then (heading, lines) for each "### " section, as written.
    preamble, *parts = re.split(r'^### (.+)\n', found.group(1), flags=re.MULTILINE)
    pairs = zip(parts[::2], parts[1::2], strict=True)
    sections = [(heading.strip(), body.strip('\n').split('\n')) for heading, body in pairs]
    merged = '\n' + found.group(1) + '\n'
    for fragment in fragments:
        # Already there: a run cut short after writing CHANGELOG.md, before every fragment was deleted, is run again.
        if '\n' + '\n'.join(fragment.lines) + '\n' in merged:
            continue
        existing = next((lines for heading, lines in sections if heading == fragment.section), None)
        if existing is not None:
            while existing and not existing[-1].strip():
                existing.pop()
            existing.extend(fragment.lines)
            continue
        # Before the first section that comes after it in Keep a Changelog's order, or at the end.
        rank = SECTIONS.index(fragment.section)
        at = next(
            (i for i, (heading, _) in enumerate(sections) if heading in SECTIONS and SECTIONS.index(heading) > rank),
            len(sections),
        )
        sections.insert(at, (fragment.section, list(fragment.lines)))
    blocks = ([preamble.strip('\n')] if preamble.strip() else []) + [
        f'### {heading}\n' + '\n'.join(lines) for heading, lines in sections
    ]
    body = '\n\n'.join(blocks) + '\n'
    # A section after [Unreleased] is set apart by a blank line, as the changelog does.
    if found.end() < len(text):
        body += '\n'
    return text[: found.start(1)] + '\n' + body + text[found.end() :]


def main(argv: list[str] | None = None) -> None:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', type=Path, default=ROOT, help='the repository (default: this one)')
    parser.add_argument('--dry-run', action='store_true', help='print the [Unreleased] section; change nothing')
    args = parser.parse_args(argv)
    changelog = args.root / 'CHANGELOG.md'
    try:
        fragments = read_fragments(args.root / 'changelog.d')
        text = assemble(changelog.read_text(encoding='utf-8'), fragments)
    except ChangelogError as error:
        sys.exit(f'assemble_changelog: {error}')
    if args.dry_run:
        # The changelog has characters (such as "⋯") that a Windows console's code page cannot print.
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stdout.write(unreleased_section(text))
        return
    # CHANGELOG.md first, then the fragments: if the run stops between the two, running it again skips what is
    # already merged and deletes the rest, so nothing is lost or added twice.
    changelog.write_text(text, encoding='utf-8', newline='\n')
    for fragment in fragments:
        fragment.path.unlink()
    print(f'Merged {len(fragments)} fragment{"" if len(fragments) == 1 else "s"} into [Unreleased].')


if __name__ == '__main__':
    main()
