"""Summarise a coverage report by package, as a Markdown table for a CI job's summary (#371).

Usage:
    python tools/coverage_summary.py REPORT.json --root DIR --title TITLE >> "$GITHUB_STEP_SUMMARY"

REPORT is either coverage.py's JSON report (`--cov-report=json`, paths relative to the current folder) or Vitest's
`json-summary` (absolute paths). Each file counts towards the folder it sits in directly under DIR; files right in DIR
count as "(top-level files)". Line coverage only, and no threshold: the numbers are there to read, never to fail a
build. Standard library only, so it runs with nothing installed but Python.
"""

import argparse
import json
import sys
from pathlib import Path

TOP_LEVEL = '(top-level files)'


def _file_lines(report: dict) -> list[tuple[str, int, int]]:
    """Return (path, lines, covered lines) for each file in either report format."""
    if 'files' in report:  # coverage.py: its "lines" are statements
        return [
            (name, entry['summary']['num_statements'], entry['summary']['covered_lines'])
            for name, entry in report['files'].items()
        ]
    return [
        (name, entry['lines']['total'], entry['lines']['covered']) for name, entry in report.items() if name != 'total'
    ]


def summarise(report: dict, root: Path) -> list[tuple[str, int, int]]:
    """Return (package, lines, covered lines) per package under `root`, by name, the top-level files last."""
    root = root.resolve()
    totals: dict[str, list[int]] = {}
    for name, lines, covered in _file_lines(report):
        path = Path(name).resolve()  # a relative path is taken from the current folder, as the report was written
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            package = parts[0] if len(parts) > 1 else TOP_LEVEL
        else:
            package = f'(outside {root.name})'
        sums = totals.setdefault(package, [0, 0])
        sums[0] += lines
        sums[1] += covered
    names = sorted(name for name in totals if name != TOP_LEVEL)
    if TOP_LEVEL in totals:
        names.append(TOP_LEVEL)
    return [(name, totals[name][0], totals[name][1]) for name in names]


def _percent(lines: int, covered: int) -> str:
    # No lines counts as fully covered, as coverage.py reports an empty file.
    return f'{100 * covered / lines if lines else 100:.1f}%'


def markdown(title: str, rows: list[tuple[str, int, int]]) -> str:
    """Return the Markdown summary: a heading with the total, then a row per package and the total."""
    lines = sum(row[1] for row in rows)
    covered = sum(row[2] for row in rows)
    # No lines at all means nothing was measured (an empty or changed report), not full coverage.
    total = _percent(lines, covered) if lines else 'n/a'
    out = [
        f'### {title}: {total} of lines',
        '',
        '| Package | Lines | Covered | % |',
        '| --- | ---: | ---: | ---: |',
    ]
    out += [f'| {name} | {n} | {c} | {_percent(n, c)} |' for name, n, c in rows]
    out.append(f'| **Total** | **{lines}** | **{covered}** | **{total}** |')
    return '\n'.join(out) + '\n'


def main(argv: list[str] | None = None) -> None:
    """Print the summary of a coverage report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('report', type=Path)
    parser.add_argument('--root', type=Path, required=True, help='the folder whose subfolders are the packages')
    parser.add_argument('--title', required=True)
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text(encoding='utf-8'))
    sys.stdout.write(markdown(args.title, summarise(report, args.root)))


if __name__ == '__main__':
    main()
