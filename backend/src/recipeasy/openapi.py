"""Dump the API's OpenAPI schema without serving, so the web client can be generated (and checked in CI)."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from recipeasy.main import create_app


def schema_json() -> str:
    """Return the OpenAPI schema as stable, newline-terminated JSON text."""
    # create_app migrates a database in its data dir; a throwaway dir keeps the real one untouched.
    with tempfile.TemporaryDirectory() as tmp:
        schema = create_app(data_dir=Path(tmp)).openapi()
    return json.dumps(schema, indent=2, ensure_ascii=False) + '\n'


def main(argv: list[str] | None = None) -> None:
    """Write the schema to the given path, or to stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?', type=Path, help='file to write (default: stdout)')
    args = parser.parse_args(argv)
    text = schema_json()
    if args.output is None:
        sys.stdout.write(text)
    else:
        # newline='\n': keep LF on Windows too, so the committed file and CI's regeneration match.
        args.output.write_text(text, encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
