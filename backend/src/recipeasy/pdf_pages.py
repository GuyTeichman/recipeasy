"""Counting a PDF's pages and splitting it into page ranges (#45), so a long one can go to the model in parts.

The PDF is untrusted, and this is the one place Recipeasy opens one. So pypdf runs in a separate, isolated
Python process (`-I`): it gets the file and a time limit, and on Linux and macOS a memory and CPU limit too. A
crash, a hang or a memory bomb ends that process only, and the app sees a plain "could not be read". Nothing it
returns is trusted either: the parent reads back only a page count and the part files it asked for.
"""

import json
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

MAX_PAGES = 2_000
TIMEOUT_S = 60.0
_MEMORY_BYTES = 1024 * 1024 * 1024
_CPU_S = 60


class PdfPagesError(Exception):
    """The PDF could not be counted or split; the message is safe to show (it never quotes the file)."""


def count(data: bytes, work_dir: Path, *, max_pages: int = MAX_PAGES, timeout_s: float = TIMEOUT_S) -> int:
    """How many pages the PDF has; PdfPagesError if it is unreadable, encrypted or over `max_pages`."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix='.pdf-') as tmp:
        source = Path(tmp) / 'in.pdf'
        source.write_bytes(data)
        return _run(['count', str(source), str(max_pages)], timeout_s)['pages']


def split(
    data: bytes,
    ranges: Sequence[tuple[int, int]],
    work_dir: Path,
    *,
    max_pages: int = MAX_PAGES,
    timeout_s: float = TIMEOUT_S,
) -> list[bytes]:
    """One PDF per (first, last) range, pages counted from 1 and both included; ranges may overlap.

    ValueError for a range outside the PDF; PdfPagesError as `count`.
    """
    with tempfile.TemporaryDirectory(dir=work_dir, prefix='.pdf-') as tmp:
        source = Path(tmp) / 'in.pdf'
        source.write_bytes(data)
        spec = ','.join(f'{first}-{last}' for first, last in ranges)
        _run(['split', str(source), str(max_pages), spec, tmp], timeout_s)
        return [(Path(tmp) / f'part-{index}.pdf').read_bytes() for index in range(len(ranges))]


def _run(args: list[str], timeout_s: float) -> dict:
    try:
        done = subprocess.run(
            [sys.executable, '-I', '-m', 'recipeasy.pdf_pages', *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfPagesError('the PDF took too long to read') from exc
    try:
        answer = json.loads(done.stdout.decode('ascii').strip().splitlines()[-1])
    except (UnicodeDecodeError, ValueError, IndexError):
        answer = {'error': 'unreadable'}  # killed by a limit, or crashed: nothing usable came back
    error = answer.get('error') if isinstance(answer, dict) else 'unreadable'
    if error == 'range':
        raise ValueError('a page range is outside the PDF')
    if error == 'encrypted':
        raise PdfPagesError('the PDF is encrypted')
    if error == 'too_many':
        raise PdfPagesError(f'the PDF is over {args[2]} pages')
    if error is not None or not isinstance(answer.get('pages'), int):
        raise PdfPagesError('the PDF could not be read')
    return answer


# ---- the worker: runs in its own process ----


def _limit() -> None:
    try:
        import resource  # noqa: PLC0415 (POSIX only)
    except ImportError:  # Windows: the time limit alone
        return
    resource.setrlimit(resource.RLIMIT_AS, (_MEMORY_BYTES, _MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (_CPU_S, _CPU_S))


def _work(args: list[str]) -> dict:
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415 (only the worker loads pypdf)

    command, source, max_pages = args[0], Path(args[1]), int(args[2])
    try:
        reader = PdfReader(source, strict=False)
        if reader.is_encrypted:
            return {'error': 'encrypted'}
        pages = len(reader.pages)
    except Exception:  # noqa: BLE001 (any failure in an untrusted file is "unreadable")
        return {'error': 'unreadable'}
    if pages > max_pages:
        return {'error': 'too_many'}
    if command == 'split':
        ranges = [tuple(int(n) for n in part.split('-')) for part in args[3].split(',')]
        if any(not 1 <= first <= last <= pages for first, last in ranges):
            return {'error': 'range'}
        try:
            for index, (first, last) in enumerate(ranges):
                writer = PdfWriter()
                for number in range(first, last + 1):
                    writer.add_page(reader.pages[number - 1])
                with open(Path(args[4]) / f'part-{index}.pdf', 'wb') as out:
                    writer.write(out)
        except Exception:  # noqa: BLE001
            return {'error': 'unreadable'}
    return {'pages': pages}


if __name__ == '__main__':
    _limit()
    print(json.dumps(_work(sys.argv[1:])))
