"""Counting a PDF's pages and splitting it into page ranges (#45), so a long one can go to the model in parts; and
reading the one image an image-only page draws (#220), to cut the dish photo from it. Nothing is ever rendered.

The PDF is untrusted, and this is the one place Recipeasy opens one. So pypdf runs in a separate, isolated
Python process (`-I`): it gets the file and a time limit, and on Linux and macOS a memory and CPU limit too. A
crash, a hang or a memory bomb ends that process only, and the app sees a plain "could not be read". Nothing it
returns is trusted either: the parent reads back only a page count and the part files it asked for.
"""

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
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


# The image a page draws, as the worker hands it back: at most this many bytes and pixels (the photo pipeline's own
# limits, checked again when it is cropped).
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000


@dataclass(frozen=True)
class DrawnImage:
    """The one image an image-only page draws: its bytes (JPEG or PNG), and where it lies on the page."""

    data: bytes
    page: tuple[float, float, float, float]  # the page's visible area (its crop box), in points, y up
    image: tuple[float, float, float, float]  # where the image is drawn, in points, y up


def page_image(data: bytes, page: int, work_dir: Path, *, timeout_s: float = TIMEOUT_S) -> DrawnImage | None:
    """The image page `page` (from 1) draws, when its content draws exactly one image over the whole page and nothing
    else: a scan, or a photo saved as a PDF. None for any other page (text, two images, a drawing, a turned page) and
    for anything unreadable. Read from the file, in the worker, with its limits; never rendered."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source, out = Path(tmp) / 'in.pdf', Path(tmp) / 'image'
        source.write_bytes(data)
        try:
            answer = _run(['image', str(source), str(MAX_PAGES), str(page), str(out)], timeout_s)
        except (PdfPagesError, ValueError):
            return None
        found = answer.get('image')
        if not isinstance(found, dict) or not out.is_file() or out.stat().st_size > MAX_IMAGE_BYTES:
            return None
        rects = [found.get('page'), found.get('image')]
        if not all(
            isinstance(rect, list) and len(rect) == 4 and all(_finite(value) for value in rect) for rect in rects
        ):
            return None
        page_rect, image_rect = (tuple(float(value) for value in rect) for rect in rects)
        if not (page_rect[0] < page_rect[2] and page_rect[1] < page_rect[3]):
            return None
        if not (image_rect[0] < image_rect[2] and image_rect[1] < image_rect[3]):
            return None
        return DrawnImage(out.read_bytes(), page_rect, image_rect)


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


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
    if command == 'image':
        number = int(args[3])
        if not 1 <= number <= pages:
            return {'error': 'range'}
        try:
            return {'pages': pages, 'image': _drawn_image(reader.pages[number - 1], Path(args[4]))}
        except Exception:  # noqa: BLE001 (anything odd in an untrusted file: no image)
            return {'pages': pages, 'image': None}
    return {'pages': pages}


# What an image-only page's content may do: save and restore the state, set the matrix, draw an XObject. Anything
# else (text, paths, inline images, colour, a graphics state that could carry a soft mask) means it is not one.
_IMAGE_PAGE_OPERATORS = frozenset({b'q', b'Q', b'cm', b'Do'})
_EDGE_POINTS = 1.0  # how far short of the page edge an image may stop and still count as covering it


def _drawn_image(page, out: Path) -> dict | None:  # noqa: ANN001 (a pypdf PageObject: pypdf is the worker's only)
    """Where the one image the page draws lies, its bytes written to `out`; None unless the page is image-only."""
    from pypdf.generic import ContentStream, DecodedStreamObject  # noqa: PLC0415

    if int(page.get('/Rotate', 0) or 0) % 360 != 0:
        return None  # a turned page: the model saw it turned
    content = _content(page)
    if content is None:
        return None
    stream = DecodedStreamObject()
    stream.set_data(content)
    matrix, saved, drawn = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), [], []
    for operands, operator in ContentStream(stream, None).operations:
        if operator not in _IMAGE_PAGE_OPERATORS:
            return None
        if operator == b'q':
            saved.append(matrix)
        elif operator == b'Q':
            if not saved:
                return None
            matrix = saved.pop()
        elif operator == b'cm':
            if len(operands) != 6:
                return None
            matrix = _times(tuple(float(value) for value in operands), matrix)
        else:
            if len(operands) != 1:
                return None
            drawn.append((str(operands[0]), matrix))
    if len(drawn) != 1:
        return None
    name, (a, b, c, d, e, f) = drawn[0]
    xobject = page['/Resources'].get_object()['/XObject'].get_object()[name].get_object()
    if xobject.get('/Subtype') != '/Image' or b != 0 or c != 0 or a <= 0 or d <= 0:
        return None  # not an image, or drawn turned, mirrored or skewed
    if int(xobject['/Width']) * int(xobject['/Height']) > MAX_IMAGE_PIXELS:
        return None
    box = page.cropbox
    left, bottom, right, top = float(box.left), float(box.bottom), float(box.right), float(box.top)
    if not (e <= left + _EDGE_POINTS and f <= bottom + _EDGE_POINTS
            and e + a >= right - _EDGE_POINTS and f + d >= top - _EDGE_POINTS):  # fmt: skip
        return None  # it leaves part of the page uncovered: the page is more than this image
    out.write_bytes(_image_bytes(xobject))
    return {'page': [left, bottom, right, top], 'image': [e, f, e + a, f + d]}


def _times(m, n):  # noqa: ANN001, ANN202
    """The matrix product m × n of two PDF matrices (a, b, c, d, e, f): `m cm` applied within `n`."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + b * c2,
        a * b2 + b * d2,
        c * a2 + d * c2,
        c * b2 + d * d2,
        e * a2 + f * c2 + e2,
        e * b2 + f * d2 + f2,
    )


def _image_bytes(xobject) -> bytes:  # noqa: ANN001
    """The image as a file the photo pipeline reads: a JPEG stream as it is stored, anything else decoded to PNG."""
    import io  # noqa: PLC0415

    filters = xobject.get('/Filter')
    filters = filters.get_object() if filters is not None else []
    filters = list(filters) if isinstance(filters, list) else [filters]
    if filters == ['/DCTDecode']:
        data = xobject._data  # noqa: SLF001 (the JPEG as stored)
    else:
        image = xobject.decode_as_image()  # decodes the stream's filters; draws nothing
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        data = buffer.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError('too large')
    return data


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
    Pruned only when it is surely safe: the whole content is read, every `Do` in it pairs with a plainly written
    name, each names an image, and nothing else can draw from the page's resources (a form, pattern, soft mask,
    Type3 glyph or an appearance stream without its own resources can). Otherwise the page goes as it is. Only
    the part written changes; the original is never touched.
    """
    try:
        resources = page['/Resources'].get_object()
        listed = resources['/XObject'].get_object()
        if _others_can_draw(page, resources):
            return
        content = _content(page)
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


def _others_can_draw(page, resources) -> bool:  # noqa: ANN001
    """Whether something besides the page's content may draw an XObject from its resources."""
    from pypdf.generic import StreamObject  # noqa: PLC0415 (only the worker loads pypdf)

    if resources.get('/Pattern'):
        return True  # a tiling pattern's cell is content of its own
    for state in _resolved(resources.get('/ExtGState'), {}).values():
        if state.get_object().get('/SMask', '/None') != '/None':
            return True  # a soft mask is a form
    for font in _resolved(resources.get('/Font'), {}).values():
        if font.get_object().get('/Subtype') == '/Type3':
            return True  # its glyphs are content streams
    for annot in _resolved(page.get('/Annots'), []):
        for entry in _resolved(annot.get_object().get('/AP'), {}).values():
            entry = entry.get_object()
            streams = [entry] if isinstance(entry, StreamObject) else entry.values()  # one, or one per state
            if any('/Resources' not in stream.get_object() for stream in streams):
                return True  # an appearance with no resources of its own may use the page's
    return False


def _resolved(value, empty):  # noqa: ANN001, ANN202
    return value.get_object() if value is not None else empty


_MAX_CONTENT_BYTES = 64 * 1024 * 1024


def _content(page) -> bytes | None:  # noqa: ANN001
    """The page's whole content, decoded here rather than by pypdf, which gives back what it could read of a broken
    or cut-off stream without saying so; None unless every stream is plain or Flate and read to its end."""
    import zlib  # noqa: PLC0415

    contents = page.get('/Contents')
    if contents is None:
        return None
    contents = contents.get_object()
    streams = contents if isinstance(contents, list) else [contents]
    parts = []
    for ref in streams:
        stream = ref.get_object()
        filters = stream.get('/Filter')
        filters = filters.get_object() if filters is not None else []
        filters = list(filters) if isinstance(filters, list) else [filters]
        raw = stream._data  # the stream's bytes as stored  # noqa: SLF001 (pypdf has no public name for them)
        if not filters:
            parts.append(raw)
        elif filters == ['/FlateDecode'] and stream.get('/DecodeParms') is None:
            inflate = zlib.decompressobj()
            data = inflate.decompress(raw, _MAX_CONTENT_BYTES)
            if not inflate.eof or inflate.unconsumed_tail:
                return None  # cut short, or too big to read here
            parts.append(data)
        else:
            return None
    return b'\n'.join(parts)  # a page's content streams join as if one, with whitespace between


if __name__ == '__main__':
    _limit()
    print(json.dumps(_work(sys.argv[1:])))
