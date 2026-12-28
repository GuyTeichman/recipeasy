"""A PDF import's Original, page by page (#344): the text of a page that has text, the picture a scanned page is.

Both are read on demand, by the isolated PDF worker that reads the PDF for a model on this PC (#442); nothing new reads
the file, nothing is rendered, and nothing is stored, so an import made before this shows its pages the same, and the
export and backup hold what they held. The PDF itself never reaches a viewer in the browser: a page's text is served
as JSON, cleaned like a draft's, and a scan's picture only after it is decoded and re-encoded as a plain, size-capped
image, with its metadata stripped, as a photo upload is.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from recipeasy import imports, pdf_pages, photos
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import NOT_FOUND, ErrorMessage, Responses
from recipeasy.api.recipe_photos import SERVED_PHOTO
from recipeasy.domain import draft as draft_schema
from recipeasy.domain.errors import NotFoundError
from recipeasy.repositories import imports as imports_repo
from recipeasy.services.model_extraction import is_right_to_left

router = APIRouter(prefix='/api/imports', tags=['imports'])

# Each read is a worker process with a memory limit of its own, then a decode here: a few at once (the semaphore is
# `app.state.page_reads`). One past them waits this long, then is refused, rather than holding a thread for minutes.
MAX_PAGE_READS = 2
PAGE_READ_WAIT_S = 3.0
_BUSY: Responses = {
    429: {'model': ErrorMessage, 'description': f'{MAX_PAGE_READS} reads of PDF pages are already running'}
}
# An import's original never changes, so neither do its pages; `private`: only a signed-in reader gets them.
_CACHE = 'private, max-age=86400'


class ImportPageOut(BaseModel):
    """One page of a PDF original, as the review shows it."""

    number: int = Field(description='Counted from 1')
    kind: Literal['text', 'scan', 'blank', 'unread'] = Field(
        description='`text`: shown as its text; `scan`: shown as its picture; `blank`: draws nothing; `unread`: '
        'neither (pictures and drawings only, or text that cannot be trusted): only the PDF itself shows it'
    )
    text: str = Field(description="The page's visible text, cleaned like a draft's; empty unless `kind` is `text`")
    picture_url: str | None = Field(description='Where to GET the picture a scanned page is; null for any other')
    right_to_left: bool = Field(
        description='Its text is right to left (Hebrew, Arabic), by the test that keeps such a PDF from the local '
        'model: a PDF does not say where the numbers in it belong, so as read they may be out of place'
    )


class ImportPagesOut(BaseModel):
    """A PDF original's pages, or why they could not be read."""

    pages: list[ImportPageOut]
    problem: str | None = Field(description='Why the PDF could not be read (then no pages): plain words, safe to show')


@contextmanager
def _page_read(request: Request) -> Generator[None]:
    """Hold one of the few slots for reading a PDF's pages, or answer 429 when none frees up soon."""
    slots = request.app.state.page_reads
    if not slots.acquire(timeout=PAGE_READ_WAIT_S):
        raise HTTPException(429, 'The PDF is busy being read: try again in a moment.', headers={'Retry-After': '1'})
    try:
        yield
    finally:
        slots.release()


def _pdf_original(conn: Connection, data_dir: DataDir, job_id: str) -> bytes:
    job = imports_repo.get_job(conn, job_id)
    if job.media_type != 'application/pdf':
        raise NotFoundError(f'the original of import {job_id} is not a PDF')
    # locate() accepts only a path the app itself wrote, so no other file in the data dir is ever read.
    path = imports.locate(data_dir, job.original_path)
    if path is None:
        raise NotFoundError(f'the original of import {job_id} is missing')
    return path.read_bytes()


def _kind(page: pdf_pages.ReadPage) -> Literal['text', 'scan', 'blank', 'unread']:
    if page.scanned:
        return 'scan'
    if page.text.strip():
        return 'text'
    return 'blank' if page.blank else 'unread'


@router.get('/{job_id}/pages', dependencies=[Owner], responses=NOT_FOUND | _BUSY)
def list_import_pages(request: Request, conn: Connection, data_dir: DataDir, job_id: str) -> ImportPagesOut:
    """Read a PDF import's pages for the review: each page's text, or that it is a scan, with its picture's URL.

    404 if the original is not a PDF or is gone. A PDF the worker cannot read (encrypted, broken, over 2 000 pages,
    too slow) gives no pages and says why. The text stops at 200 000 characters in all. 429 while other reads hold the
    few slots for a few seconds.
    """
    data = _pdf_original(conn, data_dir, job_id)
    try:
        with _page_read(request):
            read = pdf_pages.read_pages(data, data_dir, max_scans=0)
    except pdf_pages.PdfPagesError as exc:
        return ImportPagesOut(pages=[], problem=str(exc))
    pages: list[ImportPageOut] = []
    for number, page in enumerate(read, 1):
        kind = _kind(page)
        text = draft_schema.clean_text(page.text) if kind == 'text' else ''
        pages.append(
            ImportPageOut(
                number=number,
                kind=kind,
                text=text,
                picture_url=f'/api/imports/{job_id}/pages/{number}/picture' if kind == 'scan' else None,
                right_to_left=is_right_to_left(text),
            )
        )
    return ImportPagesOut(pages=pages, problem=None)


@router.get(
    '/{job_id}/pages/{number}/picture',
    dependencies=[Owner],
    response_class=Response,
    responses=SERVED_PHOTO | NOT_FOUND | _BUSY,
)
def get_import_page_picture(
    request: Request, conn: Connection, data_dir: DataDir, job_id: str, number: int
) -> Response:
    """The picture scanned page `number` (from 1) of a PDF import is, re-encoded as a photo upload is: 2048 px a side
    at most.

    404 if the page is no scan or is not in the PDF, if its picture is over the limits or is not a plain JPEG, PNG or
    WebP image once read out, or if the original is not a PDF or is gone. Never the PDF, nor the bytes as stored in it.
    429 while other reads hold the few slots for a few seconds.
    """
    data = _pdf_original(conn, data_dir, job_id)
    if not 1 <= number <= pdf_pages.MAX_PAGES:  # no PDF read has such a page: no worker for it
        raise NotFoundError(f'page {number} of import {job_id} has no picture to show')
    with _page_read(request):
        scan = pdf_pages.page_scan(data, number, data_dir)
        if scan is None:
            raise NotFoundError(f'page {number} of import {job_id} has no picture to show')
        try:
            # Decoded and drawn again, inside the same limit: whatever the file stored there, only plain pixels leave.
            picture = photos.prepare(scan)
        except photos.PhotoError as exc:
            raise NotFoundError(f'the picture of page {number} of import {job_id} cannot be shown: {exc}') from exc
    headers = {
        'X-Content-Type-Options': 'nosniff',
        'Content-Disposition': 'inline',
        'Content-Security-Policy': "default-src 'none'; sandbox",
        'Cache-Control': _CACHE,
    }
    return Response(picture.data, media_type=picture.media_type, headers=headers)
