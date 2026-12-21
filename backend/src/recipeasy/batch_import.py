"""Batch import (#45): many captures in one run, from a folder, a Chrome bookmarks folder or a list of URLs.

Each item becomes an import job through the same capture service the API uses (the same fetcher, public
addresses only, and the same size limits), so every result is a draft for review, never a recipe. The run is
resumable: an item already imported (the same URL, or a file with the same bytes) is not captured again, and a
job the model has not yet read is offered to it on the next run with `--extract`.

This module gathers the items and runs them; `batch_cli` wires it to the real services and prints the report.
"""

import hashlib
import json
import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from recipeasy import imports, photos

# What the app accepts as an upload, by suffix; the content is still checked by `imports.prepare_upload`.
FILE_SUFFIXES = frozenset({'.pdf', '.jpg', '.jpeg', '.png', '.webp'})
_HEIC_SUFFIXES = frozenset({'.heic', '.heif'})
HEIC_SKIPPED = 'HEIC photos are not supported: save it as JPEG first'
NOT_HTTP = 'not an http(s) address'
MAX_URL_LIST_BYTES = 1024 * 1024
# C0 and C1 controls (ESC among them) and the bidi overrides: never echoed to the terminal from untrusted text.
CONTROL_CHARS = re.compile('[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
MAX_BOOKMARKS_BYTES = 64 * 1024 * 1024

# The dry run's rough, local estimate of what the model reads, in input tokens; nothing is sent to price it.
PROMPT_TOKENS = 2_000  # the instructions and the reply's schema
PDF_PAGE_TOKENS = 3_000  # a page goes to the model as its text and as an image
PHOTO_TOKENS = 1_600  # a photo is scaled to about 1.15 megapixels: at most about 1 600 tokens
_PDF_BYTES_A_PAGE = 100 * 1024  # when the pages can't be counted
# A page object's dictionary, as written uncompressed; `/Pages` (the page tree) is not one.
_PDF_PAGE = re.compile(rb'/Type\s*/Page(?![A-Za-z])')


class GatherError(Exception):
    """A source of items that cannot be read; its message is for the person at the terminal."""


class BookmarksError(GatherError):
    """A bookmarks file or folder that cannot be used."""


@dataclass(frozen=True)
class Item:
    """One thing to import: a file's path or a page's URL."""

    kind: Literal['file', 'url']
    source: str


@dataclass
class Gathered:
    """The items found in a source, what was skipped with a reason, and how many other files were ignored."""

    items: list[Item] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    ignored: int = 0


def folder_items(root: Path) -> Gathered:
    """Every PDF and photo under `root`, at any depth, in a stable order; other files are skipped."""
    root = Path(root)
    if not root.is_dir():
        raise GatherError(f'{root} is not a folder')
    gathered = Gathered()
    for folder, folders, files in os.walk(root):
        # os.walk follows a Windows junction (only symlinks are left alone), which could loop the walk or lead out
        # of the folder: neither is followed.
        folders[:] = sorted((d for d in folders if not _is_link(Path(folder) / d)), key=str.casefold)
        for name in sorted(files, key=str.casefold):
            path = Path(folder) / name
            suffix = path.suffix.lower()
            if suffix in FILE_SUFFIXES:
                gathered.items.append(Item('file', str(path)))
            elif suffix in _HEIC_SUFFIXES:
                gathered.skipped.append((str(path), HEIC_SKIPPED))
            else:
                gathered.ignored += 1
    return gathered


def _is_link(path: Path) -> bool:
    try:
        return path.is_symlink() or path.is_junction()
    except OSError:
        return True  # unreadable: not walked


def is_http_url(text: str) -> bool:
    """Whether `text` is an http(s) address with a host and no control characters (it is printed to a terminal).

    The fetcher still decides whether it may be reached.
    """
    if CONTROL_CHARS.search(text):
        return False
    try:
        parts = urlsplit(text)
    except ValueError:
        return False
    return parts.scheme.lower() in ('http', 'https') and bool(parts.hostname)


def url_list_items(path: Path) -> Gathered:
    """The URLs in a text file, one a line; blank lines and lines starting with # are left out, repeats too."""
    try:
        with Path(path).open('rb') as file:
            data = file.read(MAX_URL_LIST_BYTES + 1)
    except OSError as exc:
        raise GatherError(f'could not read {path}: {exc.strerror or exc}') from exc
    if len(data) > MAX_URL_LIST_BYTES:
        raise GatherError(f'{path} is larger than {MAX_URL_LIST_BYTES // 1024} KiB')
    gathered = Gathered()
    seen: set[str] = set()
    for line in data.decode('utf-8-sig', errors='replace').splitlines():
        url = line.strip()
        if not url or url.startswith('#') or url in seen:
            continue
        seen.add(url)
        if is_http_url(url):
            gathered.items.append(Item('url', url))
        else:
            gathered.skipped.append((printable(url), NOT_HTTP))
    return gathered


def default_bookmarks_file() -> Path:
    """Chrome's bookmarks file in its default profile on Windows."""
    return Path(os.environ.get('LOCALAPPDATA', '')) / 'Google' / 'Chrome' / 'User Data' / 'Default' / 'Bookmarks'


def read_bookmarks(path: Path, folder_path: str) -> list[str]:
    """The http(s) URLs in one folder of a Chrome bookmarks file (see `bookmark_urls`)."""
    try:
        with Path(path).open('rb') as file:
            data = file.read(MAX_BOOKMARKS_BYTES + 1)
    except OSError as exc:
        raise BookmarksError(f'could not read {path}: {exc.strerror or exc}') from exc
    if len(data) > MAX_BOOKMARKS_BYTES:
        raise BookmarksError(f'{path} is larger than {MAX_BOOKMARKS_BYTES // (1024 * 1024)} MiB')
    try:
        document = json.loads(data.decode('utf-8-sig'))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise BookmarksError(f'{path} is not a Chrome bookmarks file') from exc
    return bookmark_urls(document, folder_path)


def bookmark_urls(document: Any, folder_path: str) -> list[str]:
    """The http(s) URLs in the folder named by `folder_path`, its subfolders included, each once, in order.

    `folder_path` is folder names joined by `/`, matched against the end of each folder's full path (whose first
    name is the root's, e.g. "Bookmarks bar"), ignoring case: "Recipes" names any folder called that, and
    "Bookmarks bar/Recipes" the one on the bar. A path that names two folders is refused, listing both.
    """
    wanted = [_name_key(part) for part in folder_path.split('/')]
    if not all(wanted):
        raise BookmarksError(f'{folder_path!r} is not a folder path such as "Bookmarks bar/Recipes"')
    roots = document.get('roots') if isinstance(document, dict) else None
    if not isinstance(roots, dict):
        raise BookmarksError('the file is not a Chrome bookmarks file')
    matches = [(path, node) for path, node in _folders(roots.values()) if _ends_with(path, wanted)]
    if not matches:
        raise BookmarksError(f'no bookmarks folder is called {folder_path!r}')
    if len(matches) > 1:
        names = ', '.join(repr('/'.join(path)) for path, _ in matches)
        raise BookmarksError(f'{folder_path!r} names more than one folder ({names}); give more of its path')
    urls: list[str] = []
    for url in _urls(matches[0][1]):
        if is_http_url(url) and url not in urls:
            urls.append(url)
    return urls


def _ends_with(path: list[str], wanted: list[str]) -> bool:
    return len(path) >= len(wanted) and [_name_key(name) for name in path[-len(wanted) :]] == wanted


def _name_key(name: str) -> str:
    return name.strip().casefold()


def _children(node: dict) -> list[dict]:
    children = node.get('children')
    return [child for child in children if isinstance(child, dict)] if isinstance(children, list) else []


def _folders(roots: Any) -> list[tuple[list[str], dict]]:
    """Every folder with its full path of names, depth first in file order (no recursion: depth is unbounded)."""
    found = []
    stack = [([str(root.get('name', ''))], root) for root in reversed(list(roots)) if isinstance(root, dict)]
    while stack:
        path, node = stack.pop()
        found.append((path, node))
        for child in reversed(_children(node)):
            if child.get('type') == 'folder':
                stack.append(([*path, str(child.get('name', ''))], child))
    return found


def _urls(folder: dict) -> list[str]:
    """The URLs of a folder and its subfolders, in the order Chrome shows them."""
    urls = []
    stack = [folder]
    while stack:
        node = stack.pop()
        if node.get('type') == 'url' and isinstance(node.get('url'), str):
            urls.append(node['url'])
        stack.extend(reversed(_children(node)))
    return urls


def estimate_pdf_pages(data: bytes) -> int:
    """A PDF's pages, by a byte search for its page objects (never a parse), else one per started 100 KiB."""
    return len(_PDF_PAGE.findall(data)) or max(1, math.ceil(len(data) / _PDF_BYTES_A_PAGE))


def estimate_input_tokens(data: bytes) -> int:
    """A rough upper estimate of the model's input for a file, worked out locally; a PDF is never opened.

    A PDF's pages are counted by a byte search for its page objects (a search, not a parse); pages packed in
    compressed object streams don't show, so a PDF with none found is counted at one page per started 100 KiB.
    """
    if data.startswith(b'%PDF-'):
        return PROMPT_TOKENS + estimate_pdf_pages(data) * PDF_PAGE_TOKENS
    return PROMPT_TOKENS + PHOTO_TOKENS


# ---- the run ----


class StopRun(Exception):  # noqa: N818 - a signal to stop, not an error of the item
    """Nothing more can be done this run (a cost cap reached, the API key refused); its message says why."""


class CaptureInterrupted(Exception):  # noqa: N818 - a signal to stop, not an error of the item
    """Ctrl-C after a capture had stored its job (#250), e.g. while fetching the page's photo: the item is captured,
    and reported so, and the run stops."""

    def __init__(self, job_id: str) -> None:
        super().__init__(job_id)
        self.job_id = job_id


class _StoppedAfter(Exception):  # noqa: N818 - carries an item's outcome out of `_one`, then stops the run
    def __init__(self, outcome: 'Outcome') -> None:
        super().__init__(outcome.detail)
        self.outcome = outcome


@dataclass(frozen=True)
class JobState:
    """What the run needs to know of an import job."""

    id: str
    has_draft: bool  # a draft or raw model output to review, or saved as a recipe already
    model_tried: bool  # the model has read it (whatever it found), so a re-run never pays for it again


@dataclass(frozen=True)
class Extraction:
    """What one model extraction gave: the jobs holding its drafts (none if it found no recipe), and why not."""

    job_ids: list[str]
    problem: str | None = None


class Library:
    """What a run does to the library; `batch_cli` gives the real one (the database and the import services)."""

    def job_for_url(self, url: str) -> JobState | None:
        """The job already imported from `url` (as entered, or after redirects), if any."""
        raise NotImplementedError

    def job_for_file(self, sha256: str) -> JobState | None:
        """The job already imported from a file with these bytes, if any."""
        raise NotImplementedError

    def job(self, job_id: str) -> JobState:
        """A job just captured."""
        raise NotImplementedError

    def capture_file(self, data: bytes, name: str) -> str:
        """Store a file as a new import job, through the API's capture service; return its id."""
        raise NotImplementedError

    def capture_url(self, url: str) -> str:
        """Fetch a page into a new import job, drafted by the free paths if they can; return its id."""
        raise NotImplementedError

    def extract(self, job_id: str) -> Extraction:
        """Have the model read the job; StopRun when a cap or the key stops every further call."""
        raise NotImplementedError

    def estimate_file_usd(self, data: bytes) -> float | None:
        """A rough, local upper estimate of what the model would cost to read the file (None: no price); nothing
        is sent."""
        raise NotImplementedError

    def month_spent_usd(self) -> float | None:
        """What the model has cost this month, or None if no cloud model is in use."""
        raise NotImplementedError


Result = Literal['drafted', 'waiting', 'skipped', 'failed', 'planned', 'not_reached']


@dataclass(frozen=True)
class Outcome:
    """What happened to one item."""

    item: Item
    result: Result
    detail: str
    job_ids: tuple[str, ...] = ()
    estimate_usd: float | None = 0.0  # None: the model has no price to estimate with


@dataclass
class Report:
    """A run's outcomes in item order, and why it stopped early, if it did."""

    outcomes: list[Outcome] = field(default_factory=list)
    stopped: str | None = None

    def of(self, result: Result) -> list[Outcome]:
        """The outcomes with this result."""
        return [o for o in self.outcomes if o.result == result]

    @property
    def drafts(self) -> int:
        """How many drafts the run created (one document can give several)."""
        return sum(len(o.job_ids) for o in self.of('drafted'))


def run(
    items: list[Item],
    library: Library,
    *,
    extract: bool,
    dry_run: bool,
    read_file: Callable[[str], bytes] | None = None,
    progress: Callable[[int, int, Outcome], None] | None = None,
) -> Report:
    """Import each item in turn; a failed item is reported and the run goes on, a StopRun ends it cleanly."""

    def default_read(path: str) -> bytes:
        with open(path, 'rb') as file:  # noqa: PTH123 - a plain bounded read
            return file.read(imports.MAX_UPLOAD_BYTES + 1)

    read = read_file or default_read
    report = Report()
    for index, item in enumerate(items):
        if report.stopped is not None:
            report.outcomes.append(Outcome(item, 'not_reached', report.stopped))
            continue
        try:
            outcome = _one(item, library, extract=extract, dry_run=dry_run, read=read)
        except StopRun as stop:
            report.stopped = str(stop)
            outcome = Outcome(item, 'not_reached', report.stopped)
        except _StoppedAfter as stop:  # interrupted once the item's job was stored: it is done, the rest is not
            report.stopped = 'interrupted'
            outcome = stop.outcome
        except KeyboardInterrupt:
            report.stopped = 'interrupted'
            outcome = Outcome(item, 'not_reached', report.stopped)
        except Exception as exc:  # noqa: BLE001 - one item's failure never stops the run
            outcome = Outcome(item, 'failed', _reason(exc))
        report.outcomes.append(outcome)
        if progress is not None:
            progress(index + 1, len(items), outcome)
    return report


def _one(item: Item, library: Library, *, extract: bool, dry_run: bool, read: Callable[[str], bytes]) -> Outcome:
    data = b''
    if item.kind == 'file':
        data = read(item.source)
        state = library.job_for_file(hashlib.sha256(data).hexdigest())
    else:
        state = library.job_for_url(item.source)

    if state is not None:
        if state.has_draft:
            return Outcome(item, 'skipped', 'already imported', (state.id,))
        if not extract:
            return Outcome(item, 'skipped', 'already imported, waiting for extraction', (state.id,))
        if state.model_tried:
            return Outcome(item, 'skipped', 'already imported; the model found no recipe in it', (state.id,))
        if dry_run:
            return _planned(item, library, data, 'would have the model read the import already captured')
        return _extracted(item, library, state.id)

    if dry_run:
        if item.kind == 'file':
            check_file(data)
        if item.kind == 'url':
            detail = 'would fetch the page; the model reads it only if it holds no recipe data'
            return Outcome(item, 'planned', detail if extract else 'would fetch the page')
        if extract:
            return _planned(item, library, data, 'would capture the file and have the model read it')
        return Outcome(item, 'planned', 'would capture the file, to extract later')

    if item.kind == 'file':
        job_id = library.capture_file(data, Path(item.source).name)
    else:
        try:
            job_id = library.capture_url(item.source)
        except CaptureInterrupted as stop:
            # Reported as captured, so the summary counts it; not sent to the model, which a later run does.
            raise _StoppedAfter(_captured(item, library, stop.job_id, extract=False)) from stop
    return _captured(item, library, job_id, extract=extract)


def _captured(item: Item, library: Library, job_id: str, *, extract: bool) -> Outcome:
    """A job just captured: drafted, waiting for extraction, or (with `extract`) read by the model now."""
    state = library.job(job_id)
    if state.has_draft:
        return Outcome(item, 'drafted', 'drafted from its recipe data', (job_id,))
    if not extract:
        why = 'no recipe data on the page' if item.kind == 'url' else 'captured'
        return Outcome(item, 'waiting', f'{why}; waiting for extraction', (job_id,))
    return _extracted(item, library, job_id)


def check_file(data: bytes) -> None:
    """For the dry run: refuse a file the capture would refuse by its first bytes or size, with the same reason."""
    if not data:
        raise imports.EmptyOriginalError('the file is empty')
    if data.startswith(b'%PDF-'):
        limit = imports.MAX_PDF_BYTES
    elif photos.sniff(data) is not None:
        limit = imports.MAX_IMAGE_BYTES
    else:
        raise imports.UnsupportedOriginalError('the file is not a PDF, JPEG, PNG or WebP image')
    if len(data) > limit:
        raise imports.OriginalTooLargeError(f'the file is larger than {limit // (1024 * 1024)} MiB')


def _planned(item: Item, library: Library, data: bytes, detail: str) -> Outcome:
    estimate = library.estimate_file_usd(data) if item.kind == 'file' else 0.0
    return Outcome(item, 'planned', detail, estimate_usd=estimate)


def _extracted(item: Item, library: Library, job_id: str) -> Outcome:
    extraction = library.extract(job_id)
    if extraction.job_ids:
        count = len(extraction.job_ids)
        detail = 'drafted by the model' if count == 1 else f'{count} drafts by the model'
        return Outcome(item, 'drafted', detail, tuple(extraction.job_ids))
    return Outcome(item, 'waiting', extraction.problem or 'the model found no recipe', (job_id,))


def printable(text: str) -> str:
    """Untrusted text (a URL, a file name, a page- or model-derived reason) made safe to print to a terminal."""
    return CONTROL_CHARS.sub('\ufffd', text)


def _reason(exc: Exception) -> str:
    """A failure's reason for the report: the exception's own message, which never holds file content."""
    message = getattr(exc, 'message', None) or str(exc) or type(exc).__name__
    return message if isinstance(message, str) else str(message)
