"""Counting a PDF's pages and splitting it into page ranges (#45), so a long one can go to the model in parts.

The PDF is untrusted, and this is the one place Recipeasy opens one. So pypdf runs in a separate, isolated
Python process (`-I`): it gets the file and a time limit, and on Linux and macOS a memory and CPU limit too. A
crash, a hang or a memory bomb ends that process only, and the app sees a plain "could not be read". Nothing it
returns is trusted either: the parent reads back only a page count and the part files it asked for.
"""

import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

MAX_PAGES = 2_000
TIMEOUT_S = 60.0
MAX_OUTPUT_BYTES = 256 * 1024 * 1024  # what one split may write: parts can each carry a shared stream
_PREFIX = '.pdf-'
_MEMORY_BYTES = 1024 * 1024 * 1024
_CPU_S = 60


class PdfPagesError(Exception):
    """The PDF could not be counted or split; the message is safe to show (it never quotes the file)."""

    def __init__(self, message: str, *, unreadable: bool = False) -> None:
        super().__init__(message)
        self.unreadable = unreadable  # not a PDF pypdf can read (or it crashed), rather than one it refuses


def count(data: bytes, work_dir: Path, *, max_pages: int = MAX_PAGES, timeout_s: float = TIMEOUT_S) -> int:
    """How many pages the PDF has; PdfPagesError if it is unreadable, encrypted or over `max_pages`."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source = Path(tmp) / 'in.pdf'
        source.write_bytes(data)
        return _run(['count', str(source), str(max_pages)], timeout_s)['pages']


def sweep(work_dir: Path) -> int:
    """Remove what a crash left mid-split (a copy of a private PDF and its parts); how many. Only while nothing
    can be splitting: the caller holds the extraction lock."""
    left = [path for path in work_dir.glob(f'{_PREFIX}*') if path.is_dir()]
    for path in left:
        shutil.rmtree(path, ignore_errors=True)
    return len(left)


def split(
    data: bytes,
    ranges: Sequence[tuple[int, int]],
    work_dir: Path,
    *,
    max_pages: int = MAX_PAGES,
    timeout_s: float = TIMEOUT_S,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
) -> list[bytes]:
    """One PDF per (first, last) range, pages counted from 1 and both included; ranges may overlap.

    ValueError for a range outside the PDF; PdfPagesError as `count`, or if the parts would pass `max_output_bytes`.
    """
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source = Path(tmp) / 'in.pdf'
        source.write_bytes(data)
        spec = ','.join(f'{first}-{last}' for first, last in ranges)
        _run(['split', str(source), str(max_pages), spec, tmp, str(max_output_bytes)], timeout_s)
        return [(Path(tmp) / f'part-{index}.pdf').read_bytes() for index in range(len(ranges))]


def _run(args: list[str], timeout_s: float) -> dict:
    try:
        done = subprocess.run(
            [sys.executable, '-I', '-m', 'recipeasy.pdf_pages', *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,  # one short line of JSON
            stderr=subprocess.DEVNULL,  # pypdf's warnings, which a crafted file can make endless
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfPagesError('the PDF took too long to read') from exc
    try:
        answer = json.loads(done.stdout[-4096:].decode('ascii').strip().splitlines()[-1])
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
        raise PdfPagesError('the PDF could not be read', unreadable=True)
    return answer


# ---- the worker: runs in its own process ----


def _limit() -> None:
    try:
        import resource  # noqa: PLC0415 (POSIX only)
    except ImportError:  # Windows: the time limit alone
        return
    resource.setrlimit(resource.RLIMIT_AS, (_MEMORY_BYTES, _MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (_CPU_S, _CPU_S))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))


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
    if pages < 1:
        return {'error': 'unreadable'}
    if pages > max_pages:
        return {'error': 'too_many'}
    if command == 'split':
        ranges = [tuple(int(n) for n in part.split('-')) for part in args[3].split(',')]
        if any(not 1 <= first <= last <= pages for first, last in ranges):
            return {'error': 'range'}
        budget = int(args[5])  # counted here too: Windows has no file-size limit
        try:
            for index, (first, last) in enumerate(ranges):
                path = Path(args[4]) / f'part-{index}.pdf'
                try:
                    _write_part(PdfWriter(), reader.pages[first - 1 : last], path, prune=True)
                except Exception:  # noqa: BLE001 (pruning failed on an odd file: send the pages as they are)
                    _write_part(PdfWriter(), reader.pages[first - 1 : last], path, prune=False)
                budget -= path.stat().st_size
                if budget < 0:
                    return {'error': 'unreadable'}
        except Exception:  # noqa: BLE001
            return {'error': 'unreadable'}
    return {'pages': pages}


def _write_part(writer, pages, path: Path, *, prune: bool) -> None:  # noqa: ANN001 (pypdf types: worker only)
    """Write `pages` as one PDF; with `prune`, each page keeps only the images it draws, and what no page uses
    any more is left out."""
    for page in pages:
        copied = writer.add_page(page)
        if prune:
            _keep_drawn_images(copied)
    if prune:
        writer.compress_identical_objects(remove_duplicates=False, remove_unreferenced=True)
    with open(path, 'wb') as out:
        writer.write(out)


# `/Name Do`: draws the XObject of that name. A name is a slash then regular characters (PDF 32000 7.3.5, 7.2.2).
_DRAWS = re.compile(rb'(/[^\s/\[\]()<>{}%]+)\s+Do\b')
_DO = re.compile(rb'\bDo\b')


def _keep_drawn_images(page) -> None:  # noqa: ANN001 (a pypdf PageObject; pypdf is imported in the worker only)
    """Give a copied page its own resources, listing only the images its content draws.

    A browser-printed PDF can give every page one shared resources dictionary naming every page's image, though
    each page draws only its own; copied as it is, every part carries them all and is as big as the whole PDF.
    Only pruned when it is surely safe: every `Do` in the content is read, and each draws an image found under its
    plain name. A form can draw other XObjects from the page's resources, so a page drawing one is left whole, as
    is one whose content cannot be read. Only the part written changes; the original is never touched.
    """
    try:
        resources = page['/Resources'].get_object()
        listed = resources['/XObject'].get_object()
        content = _decoded(page)
        names = _DRAWS.findall(content or b'')
        if not names or len(names) != len(_DO.findall(content)):
            return  # nothing drawn (or nothing read), or a Do this reading cannot pair with its name: leave it whole
        drawn = {name.decode('ascii') for name in names}
        if any(name not in listed or listed[name].get_object().get('/Subtype') != '/Image' for name in drawn):
            return
        from pypdf.generic import DictionaryObject, NameObject  # noqa: PLC0415 (only the worker loads pypdf)

        own = DictionaryObject({key: value for key, value in resources.items() if key != '/XObject'})
        own[NameObject('/XObject')] = DictionaryObject({NameObject(name): listed.raw_get(name) for name in drawn})
        page[NameObject('/Resources')] = own
    except Exception:  # noqa: BLE001 (anything odd in an untrusted file: the page goes as it is)
        return


class _Warned(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.warned = False

    def emit(self, record: logging.LogRecord) -> None:
        self.warned = True


def _decoded(page) -> bytes | None:  # noqa: ANN001
    """The page's content, decoded; None if pypdf warned while decoding it (it gives back what it could, even
    nothing, rather than fail), so a stream read only in part is never taken for the whole."""
    log = logging.getLogger('pypdf')
    warned = _Warned()
    log.addHandler(warned)
    try:
        content = page.get_contents()
        data = content.get_data() if content is not None else b''
    finally:
        log.removeHandler(warned)
    return None if warned.warned else data


if __name__ == '__main__':
    _limit()
    print(json.dumps(_work(sys.argv[1:])))
