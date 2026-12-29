"""`recipeasy-ingredients`: work on the ingredient catalogue from the server's terminal (#233).

    recipeasy-ingredients fill-flags                 preview: each ingredient and the flags it would fill
    recipeasy-ingredients fill-flags --apply         write them

`fill-flags` matches each ingredient to the curated catalogue (`recipeasy/curated_catalogue.py`) by its name or an
alias, folded as names are compared, and fills only the flags it leaves unknown: a value the cook recorded is never
changed. An ingredient matching two curated entries is left alone. By default nothing is written; `--apply` writes
it all in one transaction and rebuilds the derived tags. It works on the configured data dir (RECIPEASY_DATA_DIR,
or `--data-dir`), only on a database the server has already created, and the server may be running.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from recipeasy import cli, db
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.services import curated_seed

PROG = 'recipeasy-ingredients'


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description='Work on the ingredient catalogue.')
    commands = parser.add_subparsers(dest='command', required=True)
    fill = commands.add_parser(
        'fill-flags',
        help="Fill your ingredients' unknown diet and allergen flags from the curated catalogue, matched by name.",
    )
    fill.add_argument('--apply', action='store_true', help='Write the flags. Without it, only list what would be.')
    fill.add_argument('--data-dir', type=Path, help='The data dir; defaults to the configured RECIPEASY_DATA_DIR.')
    return parser


def _plural(count: int, word: str) -> str:
    return f'{count} {word}' if count == 1 else f'{count} {word}s'


def _described(fill: curated_seed.Fill) -> str:
    """'yes: kitniyot; no: meat, fish; depends: dairy', in the flag list's order (depends: #234)."""
    values = {key: 'yes' if value else 'depends' if key in fill.depends else 'no' for key, value in fill.flags.items()}
    parts = []
    for label in ('yes', 'no', 'depends'):
        keys = [key for key in FLAG_KEYS if values.get(key) == label]
        if keys:
            parts.append(f'{label}: {", ".join(keys)}')
    return '; '.join(parts)


def _fill_flags(conn: sqlite3.Connection, *, apply: bool, out) -> None:
    plan = curated_seed.plan_fills(conn)
    for fill in plan.fills:
        print(f'  {fill.name} (as {fill.curated}): {_described(fill)}', file=out)
    for found in plan.ambiguous:
        print(f'  {found.name}: matches {", ".join(found.matches)}; left alone', file=out)
    total = sum(len(fill.flags) for fill in plan.fills)
    if not plan.fills:
        print('Nothing to fill.', file=out)
    elif apply:
        written = curated_seed.apply_fills(conn, plan.fills)
        print(f'Filled {_plural(written, "flag")} on {_plural(len(plan.fills), "ingredient")}.', file=out)
    else:
        print(
            f'{_plural(len(plan.fills), "ingredient")}, {_plural(total, "flag")} to fill. '
            'Run again with --apply to write them.',
            file=out,
        )


def main(argv: list[str] | None = None, *, out=None) -> int:
    """Run `recipeasy-ingredients`; return the exit code."""
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    data_dir = cli.data_dir_of(args.data_dir)
    path = data_dir / db.DATABASE_FILENAME
    conn = cli.open_existing(PROG, data_dir, hint='; start Recipeasy there once first')
    if conn is None:
        return 1
    try:
        mode = '' if args.apply else ' (dry run: nothing is written)'
        print(f'Filling flags from the curated catalogue in {path.resolve()}{mode}:', file=out)
        _fill_flags(conn, apply=args.apply, out=out)
    except sqlite3.Error as exc:
        print(f'{PROG}: {exc}', file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0
