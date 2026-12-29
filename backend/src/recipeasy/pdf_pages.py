"""Counting a PDF's pages and splitting it into page ranges (#45), so a long one can go to the model in parts; and
listing the images a page draws and where, and reading one of them (#220, #246), to cut the dish photo from it. For a
model on this PC, which takes no PDF, each page's text and the picture a scanned page is (#442), which the review shows
as the Original too (#344). Nothing is rendered.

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


# An image a page draws, as the worker hands it back: at most this many bytes and pixels (the photo pipeline's own
# limits, checked again when it is cropped).
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_PLACED = 200  # images drawn on one page: past this, it is not a page to guess on


@dataclass(frozen=True)
class PageImages:
    """Where the images a page draws lie, in drawing order (so the last is on top), and the page's visible area.

    Each is (x0, y0, x1, y1) in points, y up: an image's own rectangle when `plain` (drawn upright, unturned and
    unmirrored), else the rectangle around it, so a box over it is never taken for an image underneath.
    """

    page: tuple[float, float, float, float]  # the page's visible area (its crop box)
    images: tuple[tuple[float, float, float, float], ...]
    plain: tuple[bool, ...]


def page_images(data: bytes, page: int, work_dir: Path, *, timeout_s: float = TIMEOUT_S) -> PageImages | None:
    """Where each image page `page` (from 1) draws lies on it; None if the page is turned, its drawing cannot be
    followed with certainty, or the PDF is unreadable. Read from the content, in the worker; never rendered."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source = Path(tmp) / 'in.pdf'
        source.write_bytes(data)
        try:
            answer = _run(['images', str(source), str(MAX_PAGES), str(page)], timeout_s)
        except (PdfPagesError, ValueError):
            return None
    found = answer.get('images')
    if not isinstance(found, dict):
        return None
    page_rect, placed = _rect(found.get('page')), found.get('placed')
    if page_rect is None or not isinstance(placed, list) or len(placed) > MAX_PLACED:
        return None
    images, plain = [], []
    for item in placed:
        rect = _rect(item.get('rect')) if isinstance(item, dict) else None
        if rect is None or not isinstance(item.get('plain'), bool):
            return None
        images.append(rect)
        plain.append(item['plain'])
    return PageImages(page_rect, tuple(images), tuple(plain))


def image_data(data: bytes, page: int, index: int, work_dir: Path, *, timeout_s: float = TIMEOUT_S) -> bytes | None:
    """The pixels of image `index` of `page_images` (JPEG as stored, anything else as PNG); None if it is not drawn
    plainly, is over the limits, or cannot be decoded plainly (a filter or colour space pypdf does not read)."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source, out = Path(tmp) / 'in.pdf', Path(tmp) / 'image'
        source.write_bytes(data)
        try:
            answer = _run(['image', str(source), str(MAX_PAGES), str(page), str(index), str(out)], timeout_s)
        except (PdfPagesError, ValueError):
            return None
        if answer.get('image') is not True or not out.is_file() or out.stat().st_size > MAX_IMAGE_BYTES:
            return None
        return out.read_bytes()


MAX_PAGE_TEXT = 200_000  # characters of text read from one PDF: far past what a local model takes


@dataclass(frozen=True)
class ReadPage:
    """What one page holds, for a model that takes no PDF: its text layer, and the picture it is if it is a scan."""

    text: str  # its visible text; '' for none, or for one that cannot be trusted
    odd: bool  # its text was left out for a character the PDF gives no meaning for, which may be a fraction
    scan: bytes | None  # the one upright image drawn over nearly the whole page, with nothing drawn over it
    blank: bool  # draws nothing at all
    pictures: bool  # draws any image: even a tiny one may be a fraction
    dropped: bool  # a character without a meaning was left out: an icon, or the ½ of "½ onion"
    scanned: bool = False  # it is a scan, whether or not its picture was read out (#344)


def read_pages(
    data: bytes, work_dir: Path, *, max_pages: int = MAX_PAGES, max_scans: int, timeout_s: float = TIMEOUT_S
) -> list[ReadPage]:
    """Every page's text and, for the first `max_scans` scanned pages, the picture it is; read in the worker, never
    rendered. PdfPagesError as `count`; the text stops at MAX_PAGE_TEXT characters in all."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source = Path(tmp) / 'in.pdf'
        source.write_bytes(data)
        pages = _run(['read', str(source), str(max_pages), tmp, str(max_scans)], timeout_s)['pages']
        try:
            listed = json.loads((Path(tmp) / 'pages.json').read_text(encoding='utf-8'))
            if len(listed) != pages:
                raise ValueError('not one entry a page')
            return [_read_page(entry, Path(tmp) / f'page-{index}') for index, entry in enumerate(listed)]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise PdfPagesError('the PDF could not be read', unreadable=True) from exc


def _read_page(entry: dict, image: Path) -> ReadPage:
    text, flags = entry['text'], [entry[name] for name in ('odd', 'blank', 'pictures', 'dropped', 'scanned')]
    if not isinstance(text, str) or not all(isinstance(flag, bool) for flag in flags):
        raise ValueError('not a page')
    scan = image.read_bytes() if image.is_file() and image.stat().st_size <= MAX_IMAGE_BYTES else None
    odd, blank, pictures, dropped, scanned = flags
    return ReadPage(text, odd, scan, blank, pictures, dropped, scanned)


def page_scan(data: bytes, page: int, work_dir: Path, *, timeout_s: float = TIMEOUT_S) -> bytes | None:
    """The picture scanned page `page` (from 1) is, as `read_pages` reads it out (#344); None if the page is no scan,
    is outside the PDF, its picture cannot be read plainly or is over the limits, or the PDF is unreadable."""
    with tempfile.TemporaryDirectory(dir=work_dir, prefix=_PREFIX) as tmp:
        source, picture = Path(tmp) / 'in.pdf', Path(tmp) / 'page-0'
        source.write_bytes(data)
        try:
            answer = _run(['scan', str(source), str(MAX_PAGES), str(page), tmp], timeout_s)
        except (PdfPagesError, ValueError):
            return None
        if answer.get('scan') is not True or not picture.is_file() or picture.stat().st_size > MAX_IMAGE_BYTES:
            return None
        return picture.read_bytes()


def _rect(value: object) -> tuple[float, float, float, float] | None:
    """Four finite numbers, x0 < x1 and y0 < y1; None for anything else."""
    if not isinstance(value, list) or len(value) != 4 or not all(_finite(number) for number in value):
        return None
    x0, y0, x1, y1 = (float(number) for number in value)
    return (x0, y0, x1, y1) if x0 < x1 and y0 < y1 else None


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
    # A platform check rather than catching the ImportError, so pyright's Windows run (#531) knows the rest is POSIX.
    if sys.platform == 'win32':  # Windows: the time limit alone
        return
    import resource  # noqa: PLC0415 (POSIX only)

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
    if command == 'read':
        try:
            listed = _read_all(reader.pages, Path(args[3]), int(args[4]))
            (Path(args[3]) / 'pages.json').write_text(json.dumps(listed), encoding='utf-8')
        except Exception:  # noqa: BLE001
            return {'error': 'unreadable'}
    if command == 'scan':  # one page read as `read` reads each, so it is a scan exactly when `read` says so
        number = int(args[3])
        if not 1 <= number <= pages:
            return {'error': 'range'}
        try:
            _read_all(reader.pages[number - 1 : number], Path(args[4]), 1)
        except Exception:  # noqa: BLE001
            return {'pages': pages, 'scan': False}
        return {'pages': pages, 'scan': (Path(args[4]) / 'page-0').is_file()}
    if command in ('images', 'image'):
        number = int(args[3])
        if not 1 <= number <= pages:
            return {'error': 'range'}
        try:
            placed = _placements(reader.pages[number - 1])
        except Exception:  # noqa: BLE001 (anything odd in an untrusted file: nothing)
            placed = None
        if command == 'images':
            if placed is None:
                return {'pages': pages, 'images': None}
            box = reader.pages[number - 1].cropbox
            area = [float(box.left), float(box.bottom), float(box.right), float(box.top)]
            listed = [{'rect': list(rect), 'plain': plain} for _, rect, plain in placed]
            return {'pages': pages, 'images': {'page': area, 'placed': listed}}
        index = int(args[4])
        if placed is None or not 0 <= index < len(placed) or not placed[index][2]:
            return {'pages': pages, 'image': False}
        try:
            Path(args[5]).write_bytes(_image_bytes(placed[index][0]))
        except Exception:  # noqa: BLE001 (a filter, colour space or size it cannot read plainly: no image)
            return {'pages': pages, 'image': False}
        return {'pages': pages, 'image': True}
    return {'pages': pages}


_WHOLE_PAGE = 0.85  # of the page's area: a scan leaves at most a thin margin
_WHOLE_SHOWS = 0.99  # of a picture's own area on the page: all of it, but for rounding at the page's edge
_FEW_CHARS = 200  # words over a picture of the whole page: a stamped number, not the page's text
_FEW_UNSEEN = 40  # characters not seen on a page of text: a label or a tag, not a page a scanner read
_FEW_ICONS = 10  # characters with no meaning on a page, before they are its font's and no longer icons
_UNKNOWN = '\ufffd'
# What a printed page puts an icon before: a label and its number, which no ingredient reads like.
_AFTER_ICON = re.compile(
    rf'\s*{_UNKNOWN}\s*(?:prep(?:aration)?|cook(?:ing)?|bak(?:e|ing)|total|active|hands-on|rest(?:ing)?|chill(?:ing)?'
    r'|serves|servings|yields?|makes|difficulty|level|temps)(?:\s+time)?\s*:?\s*(?:\d|$)',
    re.IGNORECASE,
)
# Bullets, as Word writes them in its symbol fonts; at the start of a line they are no amount.
_BULLETS = '\uf0b7\uf0a7\uf0d8\uf0fc\uf076\uf0a8\uf06f'


def _read_all(pages, folder: Path, max_scans: int) -> list[dict]:  # noqa: ANN001
    """What `ReadPage` says of each page; a scan's picture is written to `page-N`, at most `max_scans` of them."""
    listed, scans, room = [], 0, MAX_PAGE_TEXT
    for index, page in enumerate(pages):
        ink: list[tuple[int, bool]] = []
        clips: list[bool] = []
        try:
            drawn = _drawn(page, ink, clips) if page.get('/Contents') is not None else []
        except Exception:  # noqa: BLE001 (anything odd in an untrusted file: not a scan)
            drawn = None
        box = page.cropbox
        area = float(box.width) * float(box.height)
        shares = [_share(rect, box, area) for _, rect, _ in drawn or []]
        solid = [not _see_through(xobject) for xobject, _, _ in drawn or []]
        faded = _may_fade(page)
        text, unseen, inline = _page_text(page)
        text, odd, dropped = _legible(text)
        words = [before for before, is_text in ink if is_text]
        on_page = [n for n, share in enumerate(shares) if share > 0]
        # A picture that is all the page shows is a picture of the page, however little of it it covers: the last page
        # of a long screenshot a browser saved holds only its tail. The share tells a scan from a photo beside text, and
        # here there is none, seen or hidden, nor any other ink. All of the picture shows, too: none of it is off the
        # page or clipped away, since the model is sent all of it.
        alone = (
            drawn is not None
            and len(on_page) == 1
            and shares[on_page[0]] >= _WHOLE_SHOWS * _area(drawn[on_page[0]][1]) / area
            and not (ink or unseen or faded or clips or _annotated(page))
        )
        is_scan = (
            drawn is not None
            and len(on_page) == 1
            and drawn[on_page[0]][2]
            and (shares[on_page[0]] >= _WHOLE_PAGE or alone)
            and solid[on_page[0]]
            and not (faded and words)
            and int(page.get('/Rotate', 0) or 0) % 360 == 0
            # Ink before the image is under it, as some scanners put the text they recognised; ink after it is not.
            and all(before <= on_page[0] for before, _ in ink)
        )
        # Text not seen on the page is left out of `text` already; much of it is what a scanner made of the
        # page, and what is seen is a caption or a stamp. So is text under pictures that cover it, or before the last of
        # the strips that make up a page; and a few words over a picture of the whole page are not the page's text.
        hides = [share if solid[n] and not faded else 0 for n, share in enumerate(shares)]
        covering = sum(hides[words[0] :]) if words else 0
        whole = sum(hides) >= _WHOLE_PAGE
        strips = whole and max(hides) < _WHOLE_PAGE and bool(words) and any(hides[words[0] :])
        recognised = unseen > max(_FEW_UNSEEN, len(text) // 10)
        if recognised or strips or covering >= _WHOLE_PAGE or (whole and len(text) < _FEW_CHARS):
            text, odd, dropped = '', False, False
        text = text[:room]
        room -= len(text)
        if is_scan and drawn is not None and scans < max_scans:  # a scan has its drawings read
            try:
                (folder / f'page-{index}').write_bytes(_image_bytes(drawn[on_page[0]][0]))
                scans += 1
            except Exception:  # noqa: BLE001 (a filter, colour space or size it cannot read plainly: not a scan)
                pass
        listed.append(
            {
                'text': text,
                'odd': odd,
                'dropped': dropped,
                # Annotations draw too.
                'blank': not text and not odd and drawn is not None and not (on_page or ink or page.get('/Annots')),
                'pictures': drawn is None or bool(on_page) or inline,
                'scanned': bool(is_scan),
            }
        )
    return listed


def _page_text(page) -> tuple[str, int, bool]:  # noqa: ANN001
    """The page's text that is seen, how many characters are not, and whether the page has an inline image.

    Not seen is what is drawn in render mode 3 or 7, or with no opacity: how a scanner hides the text it recognised. It
    is taken out of each operation before pypdf reads it.
    """
    from pypdf.generic import ArrayObject, TextStringObject  # noqa: PLC0415 (only the worker loads pypdf)

    clear = _clear_states(page)
    states, unseen, inline = [(False, False)], 0, False  # hidden by its render mode, by its opacity

    def look(operator, operands, _matrix, _text_matrix) -> None:  # noqa: ANN001
        nonlocal unseen, inline
        if operator == b'q':
            states.append(states[-1])
        elif operator == b'Q' and len(states) > 1:
            states.pop()
        elif operator == b'Tr':
            states[-1] = (len(operands) == 1 and operands[0] in _UNSEEN, states[-1][1])
        elif operator == b'gs' and operands and str(operands[0]) in clear:
            states[-1] = (states[-1][0], clear[str(operands[0])])
        elif operator in _SHOWS_TEXT and any(states[-1]) and operands:
            shown = operands[-1]
            unseen += (
                sum(len(part) for part in shown if isinstance(part, (str, bytes))) if operator == b'TJ' else len(shown)
            )
            operands[-1] = ArrayObject() if operator == b'TJ' else TextStringObject('')
        elif operator == b'INLINE IMAGE':
            inline = True

    try:
        return page.extract_text(visitor_operand_before=look), unseen, inline
    except Exception:  # noqa: BLE001 (anything odd in an untrusted file: no text)
        return '', unseen, inline


def _clear_states(page) -> dict[str, bool]:  # noqa: ANN001
    """The page's graphics states that set the opacity of what is filled, and whether to none."""
    found = {}
    try:
        for name, state in _resolved(page['/Resources'].get_object().get('/ExtGState'), {}).items():
            opacity = state.get_object().get('/ca')
            if opacity is not None:
                found[str(name)] = float(opacity.get_object()) == 0
    except Exception:  # noqa: BLE001 (anything odd in an untrusted file: none known)
        return found
    return found


def _see_through(xobject) -> bool:  # noqa: ANN001
    """Whether an image has a mask, so what lies under it may show."""
    # Compared, not taken as a truth value: pypdf's BooleanObject(False) is truthy.
    stencil = _resolved(xobject.get('/ImageMask'), False) == True  # noqa: E712
    return stencil or any(xobject.get(name) not in (None, 0) for name in ('/SMask', '/Mask', '/SMaskInData'))


def _may_fade(page) -> bool:  # noqa: ANN001
    """Whether the page has a graphics state that draws images half transparent, as a watermark is."""
    try:
        states = page['/Resources'].get_object().get('/ExtGState')
        for state in _resolved(states, {}).values():
            state = state.get_object()
            blend = _resolved(state.get('/BM'), '/Normal')
            if float(_resolved(state.get('/ca'), 1)) < 1 or blend not in ('/Normal', '/Compatible'):
                return True
            if _resolved(state.get('/SMask'), '/None') != '/None':
                return True
    except KeyError:
        return False  # no resources of its own
    except Exception:  # noqa: BLE001 (anything odd in an untrusted file: it may)
        return True
    return False


def _annotated(page) -> bool:  # noqa: ANN001
    """Whether the page has an annotation that may draw: any but a link with no appearance of its own, which only marks
    where to click."""
    try:
        annots = [annot.get_object() for annot in _resolved(page.get('/Annots'), [])]
        return any(annot.get('/Subtype') != '/Link' or annot.get('/AP') is not None for annot in annots)
    except Exception:  # noqa: BLE001 (anything odd in an untrusted file: it may)
        return True


def _area(rect: tuple[float, float, float, float]) -> float:
    return (rect[2] - rect[0]) * (rect[3] - rect[1])


def _share(rect: tuple[float, float, float, float], box, area: float) -> float:  # noqa: ANN001
    """How much of the page's visible area an image covers."""
    width = min(rect[2], float(box.right)) - max(rect[0], float(box.left))
    height = min(rect[3], float(box.top)) - max(rect[1], float(box.bottom))
    return max(width, 0) * max(height, 0) / area if area > 0 else 0


def _legible(text: str) -> tuple[str, bool, bool]:
    """The text, whether it was left out for a character with no meaning where an amount may be, and whether one was
    dropped, unless it is before a label.

    Fonts most often lack the meaning of the odd glyphs, which are the fractions: "1<?> cups" would be read as 1 cup. So
    one is enough on a line with a number or a unit, or alone on a line between such lines. Elsewhere it is an icon,
    and dropped, as it is before a label ("<clock> Prep 20 minutes"), as is a bullet; but
    a page with many of them has a font that says too little.
    """
    from recipeasy.domain.translated_measures import may_be_amount, starts_with_unit  # noqa: PLC0415 (worker only)

    text = re.sub(rf'^([ \t]*)[{_BULLETS}]', r'\1', text.strip(), flags=re.MULTILINE).strip()
    marked = ''.join(_UNKNOWN if _is_unknown(char) else char for char in _GLYPH_NAME.sub(_UNKNOWN, text))
    count = marked.count(_UNKNOWN)
    if count > max(_FEW_ICONS, len(marked) // 50) or count * 4 > sum(char.isalpha() for char in marked):
        return '', count > 0, False
    dropped = False
    lines = marked.split('\n')
    for at, line in enumerate(lines):
        if _UNKNOWN not in line:
            continue
        if _AFTER_ICON.match(line) and line.count(_UNKNOWN) == 1:
            continue
        rest = line.replace(_UNKNOWN, ' ').strip()
        before, after = lines[at - 1].rstrip() if at else '', lines[at + 1] if at + 1 < len(lines) else ''
        if may_be_amount(rest) or (not rest and (before[-1:].isnumeric() or starts_with_unit(after))):
            return '', True, False
        dropped = True
    text = marked.replace(_UNKNOWN, '').strip()
    return (text, False, dropped) if any(char.isalnum() for char in text) else ('', False, False)


def _is_unknown(char: str) -> bool:
    import unicodedata  # noqa: PLC0415

    unseen = char < ' ' and char not in '\n\r\t\f\v'
    return unseen or char == _UNKNOWN or unicodedata.category(char) in ('Co', 'Cn', 'Cs')


_GLYPH_NAME = re.compile(r'\(cid:\d+\)|/(?:g|gid|glyph|cid|uni)[0-9A-F]{2,}\b')  # written out for want of a character


_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_MAX_FORM_DEPTH = 3  # forms within forms followed this deep; past it, the page is given up
_MAX_FORMS = 100  # forms followed on one page in all


def _placements(page) -> list | None:  # noqa: ANN001 (a pypdf PageObject: pypdf is the worker's only)
    """Each image the page draws, in drawing order: (its XObject, its rectangle on the page, whether it is plain).

    The content is followed only where that is certain: the matrix from `q`, `Q` and `cm`, and each `Do`. Anything
    else (text, paths, colour, clipping) only hides or surrounds an image and never moves it, so it is passed over. A
    form is followed into its own content with its own resources; one that would draw from someone else's, cannot be
    read, or nests too deep gives up the whole page, as do a restore with nothing saved, a malformed operator and too
    many images. An image wholly off the page is left out; a turned page gives none (the model saw it turned).
    """
    if int(page.get('/Rotate', 0) or 0) % 360 != 0:
        return None
    found = _drawn(page, [])
    if found is None:
        return None
    box = page.cropbox
    left, bottom, right, top = float(box.left), float(box.bottom), float(box.right), float(box.top)
    return [
        item for item in found if item[1][0] < right and item[1][2] > left and item[1][1] < top and item[1][3] > bottom
    ]


def _drawn(page, ink: list[tuple[int, bool]], clips: list[bool] | None = None) -> list | None:  # noqa: ANN001
    """Every image the page draws, as `_placements` but on it or off, turned or not. `ink` is given, for each other
    thing drawn that shows (text, a line, a fill), how many images came before it and whether it is text; `clips`, one
    entry for each clipping path set."""
    content = _content(page)
    if content is None:
        return None
    resources = page.get('/Resources')
    found: list = []
    own = resources.get_object() if resources is not None else None
    return found if _follow(content, own, _IDENTITY, 0, found, [0], ink, [] if clips is None else clips) else None


_SHOWS_TEXT = frozenset({b'Tj', b'TJ', b"'", b'"'})
_PAINTS = frozenset({b'S', b's', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*', b'sh', b'INLINE IMAGE'})
_UNSEEN = frozenset({3, 7})  # text render modes that paint nothing: how a scanner hides the text it recognised


def _follow(
    content: bytes,
    resources,  # noqa: ANN001
    ctm,  # noqa: ANN001
    depth: int,
    found: list,
    forms: list[int],
    ink: list[tuple[int, bool]],
    clips: list[bool],
) -> bool:
    """Walk one content stream from matrix `ctm`, adding each image it draws to `found`, to `ink` each other thing it
    draws and to `clips` each clipping path it sets (`_drawn`); False to give the page up."""
    from pypdf.generic import ContentStream, DecodedStreamObject  # noqa: PLC0415

    stream = DecodedStreamObject()
    stream.set_data(content)
    matrix, saved, unseen = ctm, [], False
    for operands, operator in ContentStream(stream, None).operations:
        if operator == b'q':
            saved.append((matrix, unseen))
        elif operator == b'Q':
            if not saved:
                return False
            matrix, unseen = saved.pop()
        elif operator == b'cm':
            if len(operands) != 6:
                return False
            matrix = _times(tuple(float(value) for value in operands), matrix)
        elif operator == b'Tr':
            unseen = len(operands) == 1 and operands[0] in _UNSEEN
        elif operator in _PAINTS or (operator in _SHOWS_TEXT and not unseen):
            ink.append((len(found), operator in _SHOWS_TEXT))
        elif operator in (b'W', b'W*'):
            clips.append(True)
        elif operator == b'Do':
            if len(operands) != 1:
                return False
            if resources is None:
                return False  # it would draw from resources not its own: which, is not certain
            listed = resources.get('/XObject')
            xobject = listed.get_object().get(str(operands[0])) if listed is not None else None
            if xobject is None:
                continue  # names nothing: draws nothing
            xobject = xobject.get_object()
            subtype = xobject.get('/Subtype')
            if subtype == '/Image':
                found.append((xobject, *_placed(matrix)))
                if len(found) > MAX_PLACED:
                    return False
            elif subtype == '/Form':
                forms[0] += 1
                if depth >= _MAX_FORM_DEPTH or forms[0] > _MAX_FORMS:
                    return False
                inner = _decoded(xobject)
                if inner is None:
                    return False
                form_matrix = tuple(float(value) for value in xobject.get('/Matrix', _IDENTITY))
                if len(form_matrix) != 6 or not all(math.isfinite(value) for value in form_matrix):
                    return False
                own = xobject.get('/Resources')
                own = own.get_object() if own is not None else None
                if not _follow(inner, own, _times(form_matrix, matrix), depth + 1, found, forms, ink, clips):
                    return False
            # anything else (a PostScript XObject) draws no image
    return True


def _placed(matrix) -> tuple[tuple[float, float, float, float], bool]:  # noqa: ANN001
    """Where an image drawn with `matrix` lies (the rectangle around the unit square's corners), and whether it is
    plain: upright, unmirrored, unskewed, so the rectangle is the image and its first row is the rectangle's top."""
    a, b, c, d, e, f = matrix
    if not all(math.isfinite(value) for value in matrix):
        raise ValueError('not a finite matrix')
    xs = (e, e + a, e + c, e + a + c)
    ys = (f, f + b, f + d, f + b + d)
    rect = (min(xs), min(ys), max(xs), max(ys))
    scale = max(abs(a), abs(d))
    plain = a > 0 and d > 0 and abs(b) <= 1e-9 * scale and abs(c) <= 1e-9 * scale
    return rect, plain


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
    """The image as a file the photo pipeline reads: a JPEG stream as it is stored, anything else decoded to PNG.
    ValueError for a stencil, an image whose values are remapped (/Decode: as stored it would read wrong) or one over
    the pixel limit; whatever pypdf raises for a filter or colour space it cannot decode."""
    import io  # noqa: PLC0415

    mask = xobject.get('/ImageMask')
    # Compared, not taken as a truth value: pypdf's BooleanObject(False) is truthy.
    if mask is not None and mask.get_object() == True:  # noqa: E712
        raise ValueError('a stencil, not a picture')
    decode = xobject.get('/Decode')
    if decode is not None and not _identity_decode(decode.get_object()):
        raise ValueError('values remapped')
    if not _plain_colours(xobject.get('/ColorSpace')):
        raise ValueError('a colour space read only by guessing')
    if int(xobject['/Width']) * int(xobject['/Height']) > MAX_IMAGE_PIXELS:
        raise ValueError('too many pixels')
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


_DEVICE_SPACES = frozenset({'/DeviceGray', '/DeviceRGB', '/DeviceCMYK'})
_CALIBRATED_SPACES = frozenset({'/CalGray', '/CalRGB'})  # read as grey and RGB: as scanners often write them


def _identity_decode(decode) -> bool:  # noqa: ANN001
    """Whether a /Decode array leaves the values as stored: 0 1 for each component."""
    if not isinstance(decode, list) or not decode or len(decode) % 2:
        return False
    return all(float(decode[i]) == 0 and float(decode[i + 1]) == 1 for i in range(0, len(decode), 2))


def _plain_colours(space) -> bool:  # noqa: ANN001
    """Whether the image's colour space is one read as it is meant: a device space, an ICC profile, or a palette over
    one of those. pypdf reads others (a separation, a named one it does not know) by guessing."""
    if space is None:
        return False
    space = space.get_object()
    if isinstance(space, list) and space:
        kind = space[0].get_object()
        if kind == '/ICCBased' or kind in _CALIBRATED_SPACES:
            return True
        if kind == '/Indexed' and len(space) == 4:
            base = space[1].get_object()
            return base in _DEVICE_SPACES or (isinstance(base, list) and bool(base) and base[0] == '/ICCBased')
        return False
    return space in _DEVICE_SPACES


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
        if not names or len(names) != len(_DO.findall(content or b'')):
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
            # pypdf types a resolved object as possibly none; an appearance stream is a dictionary, and anything else
            # raises here as it did before (reportOperatorIssue).
            if any('/Resources' not in stream.get_object() for stream in streams):  # pyright: ignore[reportOperatorIssue]
                return True  # an appearance with no resources of its own may use the page's
    return False


def _resolved(value, empty):  # noqa: ANN001, ANN202
    return value.get_object() if value is not None else empty


_MAX_CONTENT_BYTES = 64 * 1024 * 1024


def _content(page) -> bytes | None:  # noqa: ANN001
    """The page's whole content, decoded here rather than by pypdf, which gives back what it could read of a broken
    or cut-off stream without saying so; None unless every stream is plain or Flate and read to its end."""
    contents = page.get('/Contents')
    if contents is None:
        return None
    contents = contents.get_object()
    streams = contents if isinstance(contents, list) else [contents]
    parts = []
    for ref in streams:
        data = _decoded(ref.get_object())
        if data is None:
            return None
        parts.append(data)
    return b'\n'.join(parts)  # a page's content streams join as if one, with whitespace between


def _decoded(stream) -> bytes | None:  # noqa: ANN001
    """One content stream (a page's, or a form's), decoded as `_content` says; None if it cannot be, fully."""
    filters = stream.get('/Filter')
    filters = filters.get_object() if filters is not None else []
    filters = list(filters) if isinstance(filters, list) else [filters]
    raw = stream._data  # the stream's bytes as stored  # noqa: SLF001 (pypdf has no public name for them)
    if not filters:
        return raw
    if filters == ['/FlateDecode'] and stream.get('/DecodeParms') is None:
        return _inflated(raw, _MAX_CONTENT_BYTES)
    return None


def _inflated(raw: bytes, limit: int) -> bytes | None:
    """Zlib data inflated whole, at most `limit` bytes of it; None if cut short, corrupt, past the limit or not zlib.

    The Adler-32 checksum after the deflate data goes unchecked: some PDF writers get it wrong (#254), and pypdf and
    viewers read such streams. The deflate data itself must still be read to its end, so nothing is taken on trust.
    """
    import zlib  # noqa: PLC0415

    if len(raw) < 2:
        return None
    method, flags = raw[0], raw[1]
    # the header: deflate (8) with a window of at most 32 KiB, its check bits right, and no preset dictionary
    if method & 0x0F != 8 or method >> 4 > 7 or (method << 8 | flags) % 31 or flags & 0x20:
        return None
    inflate = zlib.decompressobj(-zlib.MAX_WBITS)  # raw deflate: the header is read above, the checksum not at all
    try:
        data = inflate.decompress(raw[2:], limit)
    except zlib.error:
        return None  # corrupt deflate data
    if not inflate.eof or inflate.unconsumed_tail:
        return None  # cut short, or too big to read here
    return data


if __name__ == '__main__':
    _limit()
    print(json.dumps(_work(sys.argv[1:])))
