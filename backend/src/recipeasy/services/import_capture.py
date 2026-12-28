"""Capturing an import (#39): store the original, create its job, and draft what rules can read (#41, #173).

Plain functions over a connection and the data dir, so the HTTP routes and a batch command call the same code.
Capture writes the original first, then inserts the job in a short transaction, so no database lock is held during
a fetch; a failed insert deletes the file again, and the start-up sweep removes one left by a crash in between.
"""

import copy
import io
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, NotRequired, TypedDict, Unpack

from recipeasy import fetcher, imports, photos
from recipeasy.domain import draft as draft_schema
from recipeasy.domain import ingredient_matching, schema_org, step_inputs, text_recipe
from recipeasy.domain.article import MAX_PHOTOS, Article, match_step_photos, read_article
from recipeasy.domain.html_text import page_heading, page_text
from recipeasy.domain.ingredient_matching import CatalogueEntry, IngredientIndex
from recipeasy.domain.limits import MAX_URL
from recipeasy.domain.page_photo import page_photo
from recipeasy.fetcher import FetchedPage, FetchError
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories.imports import ImportJob, SourceKind
from recipeasy.services import photo_suggestion

log = logging.getLogger(__name__)

UNUSED_NAMED = (
    8  # lines of a typed text left out of its draft that the review names, each cut to `UNUSED_CUT` characters
)
UNUSED_CUT = 80
NO_RECIPE_DATA = (
    'the page has no schema.org Recipe data, and no ingredient list could be found in its text; '
    'fill the recipe in by hand beside the original'
)
NO_RECIPE_TEXT = 'no ingredient list could be found in the text; fill the recipe in by hand beside the original'
NO_RECIPE_TEXT_READ = 'the text could not be read into a draft; fill the recipe in by hand beside the original'
NO_RECIPE_DATA_READ = (
    "the page's schema.org Recipe data could not be read; fill the recipe in by hand beside the original"
)


class CaptureError(ValueError):
    """A URL that was refused or failed, or a page that is not one to import; str() is the reason. No job was made."""


def capture_file(conn: sqlite3.Connection, data_dir: Path, data: bytes, filename: str | None) -> str:
    """Store an uploaded PDF or photo as a new import's original, with no draft yet; return the job's id.

    The type is read from the content, never the file name, which is kept as display text only. A PDF is stored as
    given and never opened; a photo is stored upright, at most 4096 px, its metadata stripped. Read at most
    `imports.MAX_UPLOAD_BYTES + 1` bytes into `data`. Raises `imports.EmptyOriginalError`,
    `imports.OriginalTooLargeError` or `imports.UnsupportedOriginalError`.
    """
    return capture_upload(conn, data_dir, io.BytesIO(data), filename)


def capture_upload(conn: sqlite3.Connection, data_dir: Path, upload: BinaryIO, filename: str | None) -> str:
    """As `capture_file`, from a file object: a PDF is copied to disk in chunks as it is read, never held whole."""
    saved = imports.save_upload(data_dir, upload)
    return _insert(
        conn,
        data_dir,
        saved.stored,
        media_type=saved.media_type,
        charset=None,
        size=saved.size,
        sha256=saved.sha256,
        source_kind='file',
        original_name=imports.display_name(filename),
    )


def capture_url(
    conn: sqlite3.Connection,
    data_dir: Path,
    url: str,
    *,
    fetch_page: Callable[[str], FetchedPage] = fetcher.fetch_page,
    fetch_image: Callable[[str], FetchedPage] | None = None,
) -> str:
    """Fetch a public web page, store it as a new import's original and draft it; return the job's id.

    Only the page itself is fetched (the fetcher's rules), and, with `fetch_image`, the one photo
    of the dish it names or shows (#220, #433) and those of its steps (#310), under the same rules, to offer the cook;
    nothing else it links to is.
    CaptureError with the reason if the page is refused or fails, leaving no job and no file; the dish's photo that
    cannot be fetched only leaves a note, a step's is left out.
    """
    if len(url) > MAX_URL:
        raise CaptureError(f'the address is over {MAX_URL} characters long')
    try:
        page = fetch_page(url)
    except FetchError as exc:
        raise CaptureError(str(exc)) from exc
    if len(page.url) > MAX_URL:
        raise CaptureError(f'the page redirected to an address over {MAX_URL} characters long')
    try:
        original = imports.prepare_page(page.body, page.media_type, page.charset)
    except imports.OriginalError as exc:
        raise CaptureError(str(exc)) from exc
    job_id = _store(conn, data_dir, original, source_kind='url', source_url=url, final_url=page.url)
    # Read once, as stored: the charset kept is the one the review reads the original with again (#311).
    document, article = _read_page(job_id, original.data, original.charset, page.url)
    _extract_page(conn, job_id, page.url, document, article)
    if fetch_image is not None:
        job = imports_repo.get_job(conn, job_id)
        dish, of_steps = _photo_urls(job, page.url, document, article)
        if dish is not None:
            _suggest_page_photo(conn, data_dir, job_id, dish, fetch_image)
        _suggest_step_photos(conn, data_dir, job, of_steps, fetch_image)
    return job_id


def _read_page(job_id: str, body: bytes, charset: str | None, url: str) -> tuple[str | None, Article | None]:
    """The page decoded, and its article (#310, #311); None for what could not be read (untrusted input)."""
    try:
        document = schema_org.decode_page(body, charset)
    except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
        log.exception('import %s: decoding the page failed', job_id)
        return None, None
    try:
        return document, read_article(document, url)
    except Exception:  # noqa: BLE001 - its photos and introduction are only offered: never a reason to fail
        log.warning('import %s: reading the article failed', job_id, exc_info=True)
        return document, None


def _photo_urls(
    job: ImportJob, url: str, document: str | None, article: Article | None
) -> tuple[str | None, list[tuple[int, str]]]:
    """The photos to offer for a page just captured: the dish's, and the steps' as (step index, address).

    The dish's is the one the draft names (#220), else the page's own (#433), which is not written into the draft: that
    may not exist, and says only what the recipe data does. It is offered for no step. Matched now, the draft still in
    the page's own words: a model may translate it later. Never failing: a suggestion is no reason to fail the import.
    """
    draft = job.draft or {}
    dish: str | None = draft.get('image_url')
    of_steps: list[tuple[int, str]] = []
    if document is None or article is None:
        return dish, of_steps
    try:
        of_steps = _step_photo_urls(document, url, article, [step['text'] for step in draft.get('steps', [])])
        if dish is None:
            dish = page_photo(document, url, article, {photo for _, photo in of_steps})
            of_steps = [(step, photo) for step, photo in of_steps if photo != dish]
    except Exception:  # untrusted input, and the job is stored
        log.warning('import %s: looking for the page photos failed', job.id, exc_info=True)
    return dish, of_steps


def _suggest_page_photo(
    conn: sqlite3.Connection, data_dir: Path, job_id: str, url: str, fetch_image: Callable[[str], FetchedPage]
) -> None:
    """Offer the page's photo at `url`, or note why not; never on the cook's behalf, never failing."""
    prepared, note = photo_suggestion.from_page(url, fetch_image)
    stored = None
    try:
        stored = None if prepared is None else photos.save(data_dir, prepared)
        imports_repo.set_suggested_photo(conn, job_id, stored, note)
    except Exception:  # the job is stored and committed: a photo that cannot be kept is no reason to fail it
        if stored is not None:
            photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        log.warning('import %s: the page photo could not be stored', job_id, exc_info=True)
        try:  # say so on the job, as for a photo that could not be fetched; a locked database may refuse this too
            imports_repo.set_suggested_photo(
                conn, job_id, None, photo_suggestion.PAGE_PHOTO_NOTE.format('it could not be stored')
            )
        except Exception:
            log.warning('import %s: nor could the note saying so', job_id, exc_info=True)


def _suggest_step_photos(
    conn: sqlite3.Connection,
    data_dir: Path,
    job: ImportJob,
    wanted: list[tuple[int, str]],
    fetch_image: Callable[[str], FetchedPage],
) -> None:
    """Offer the photos `wanted` for the steps of the job's draft (#310), as it was when they were matched. Never
    failing: without photos the import is only what it was before."""
    if not wanted:
        return
    try:
        found = photo_suggestion.step_photos_from_page(wanted, fetch_image)
        log.info('import %s: %d of %d step photos fetched', job.id, len(found), len(wanted))
        # Another window may have opened, changed or read the import again meanwhile: its draft is not written over.
        if found and imports_repo.get_job(conn, job.id).updated_at == job.updated_at:
            photo_suggestion.offer_step_photos(conn, data_dir, job.id, found)
    except Exception:  # the job is stored and committed: a suggestion is no reason to fail it
        log.warning('import %s: its step photos could not be offered', job.id, exc_info=True)


def _step_photo_urls(document: str, url: str, article: Article, steps: list[str]) -> list[tuple[int, str]]:
    """(step index, photo address) for each photo to offer: the one the recipe data names for the step, else those the
    article shows beside its words. Never one the recipe data names for the dish."""
    if not steps:
        return []
    own, dish = schema_org.step_images(document, url)
    if len(own) != len(steps):  # the draft was read from the page's text
        own = [None] * len(steps)
    in_article = match_step_photos(article, steps)
    wanted: list[tuple[int, str]] = []
    for step, (image, shown) in enumerate(zip(own, in_article, strict=True)):
        urls = [image] if image else [photo.url for photo in shown if photo.url not in own and photo.url not in dish]
        wanted += [(step, url) for url in urls]
    return wanted[:MAX_PHOTOS]


def captured_steps(job: ImportJob, data_dir: Path) -> list[str] | None:
    """The words of the steps a page or a typed text was drafted with when captured, read from its original again (free:
    no model); None if it cannot be read, or gives no draft."""
    try:
        path = imports.locate(data_dir, job.original_path)
        if path is None:
            return None
        data, source = path.read_bytes(), job.final_url or job.source_url
        if job.media_type == 'text/plain':
            draft = text_recipe.text_draft(data.decode('utf-8'), title=None, source=None).draft
        else:
            draft = schema_org.page_draft(data, job.charset, source or '')
            if draft is None:
                document = schema_org.decode_page(data, job.charset)
                draft = text_recipe.text_draft(
                    page_text(document), title=page_heading(document), source=source, page=True
                ).draft
        return None if draft is None else [step['text'] for step in draft_schema.validate_draft(draft)['steps']]
    except Exception:  # untrusted input: not knowing costs only the photos' places
        log.warning('import %s: its first steps could not be read again', job.id, exc_info=True)
        return None


def capture_text(conn: sqlite3.Connection, data_dir: Path, text: str) -> str:
    """Store typed or pasted text as a new import's original and draft it (#173); return the job's id.

    Raises `imports.OriginalError` if it is blank or too long.
    """
    original = imports.prepare_text(text)
    job_id = _store(conn, data_dir, original, source_kind='text')
    _extract_text(conn, job_id, text, title=None, source=None, no_draft=NO_RECIPE_TEXT)
    return job_id


class _Source(TypedDict):
    """Where an original came from, as its job stores it."""

    source_kind: SourceKind
    source_url: NotRequired[str | None]
    final_url: NotRequired[str | None]
    original_name: NotRequired[str | None]


def _store(
    conn: sqlite3.Connection, data_dir: Path, original: imports.PreparedOriginal, **source: Unpack[_Source]
) -> str:
    """Write the original, then insert its job and return its id; the file is deleted again if the insert fails."""
    stored = imports.save(data_dir, original)
    return _insert(
        conn,
        data_dir,
        stored,
        media_type=original.media_type,
        charset=original.charset,
        size=len(original.data),
        sha256=original.sha256,
        **source,
    )


def _insert(
    conn: sqlite3.Connection,
    data_dir: Path,
    stored: str,
    *,
    media_type: str,
    charset: str | None,
    size: int,
    sha256: str,
    **source: Unpack[_Source],
) -> str:
    """Insert the job of an original already written to `stored`; the file is deleted again if the insert fails."""
    try:
        job_id = imports_repo.create_job(
            conn, original_path=stored, media_type=media_type, charset=charset, size_bytes=size, sha256=sha256, **source
        )
    except BaseException:
        imports.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    # Never the content, the file name or the URL (whose query may carry a token): only what identifies the job.
    log.info('import %s: %s, %d bytes, %s', job_id, source['source_kind'], size, media_type)
    return job_id


def _extract_page(
    conn: sqlite3.Connection, job_id: str, url: str, document: str | None, article: Article | None
) -> None:
    """Draft the page's schema.org Recipe data into the job, else its readable text (#41, #173); else record why.

    A page with neither keeps no draft, for model extraction (#45) or the cook to fill in by hand. The extractors
    are pure and bounded; should one still fail, the job keeps no draft rather than the capture failing. Its
    article's introduction is the description when the draft has none (#311).
    """
    if document is None:
        imports_repo.attach_problem(conn, job_id, NO_RECIPE_DATA_READ)
        return
    introduction = None if article is None else article.introduction
    try:
        draft = schema_org.document_draft(document, url)
    except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
        log.exception('import %s: reading the schema.org data failed', job_id)
        imports_repo.attach_problem(conn, job_id, NO_RECIPE_DATA_READ)
        return
    if draft is None:
        log.info('import %s: no schema.org Recipe data; reading its text', job_id)
        try:
            text, title = page_text(document), page_heading(document)
        except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
            log.exception('import %s: reading the page text failed', job_id)
            imports_repo.attach_problem(conn, job_id, NO_RECIPE_TEXT_READ)
            return
        _extract_text(
            conn,
            job_id,
            text,
            title=title,
            source=url,
            no_draft=NO_RECIPE_DATA,
            page=True,
            introduction=introduction,
        )
        return
    log.info('import %s: schema.org Recipe with %d lines, %d steps', job_id, len(draft['lines']), len(draft['steps']))
    attach_draft(conn, job_id, _with_introduction(job_id, draft, introduction))


def _extract_text(
    conn: sqlite3.Connection,
    job_id: str,
    text: str,
    *,
    title: str | None,
    source: str | None,
    no_draft: str,
    page: bool = False,
    introduction: str | None = None,
) -> None:
    """Draft plain text into the job (#173): typed text, or a `page`'s readable text; without one, record `no_draft`.

    A page's article `introduction` (#311) is its description when the text gives none."""
    try:
        found = text_recipe.text_draft(text, title=title, source=source, page=page)
        draft = None if found.draft is None else draft_schema.validate_draft(found.draft)
    except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
        log.exception('import %s: reading the text failed', job_id)
        imports_repo.attach_problem(conn, job_id, NO_RECIPE_TEXT_READ)
        return
    if draft is None:
        log.info('import %s: no ingredient list in the text', job_id)
        imports_repo.attach_problem(conn, job_id, no_draft)
        return
    log.info('import %s: text with %d lines, %d steps', job_id, len(draft['lines']), len(draft['steps']))
    attach_draft(conn, job_id, _with_introduction(job_id, draft, introduction))
    if found.unused:
        imports_repo.note_problem(conn, job_id, _unused_note(found.unused))


@dataclass(frozen=True)
class DescriptionChoice:
    """What an imported page offers as the recipe's description (#311): its article's introduction, and its recipe
    data's own description, each as capture reads it; None where the page has none."""

    introduction: str | None
    description: str | None


def description_choice(job: ImportJob, data_dir: Path) -> DescriptionChoice:
    """The introduction of an imported page's article and its recipe data's own description, read again from its
    stored original as capture read them (the same charset, the same cleaning). Both None for an original that is
    no page. Raises `FileNotFoundError` if the original is gone.
    """
    if job.media_type not in imports.PAGE_MEDIA_TYPES:
        return DescriptionChoice(None, None)
    path = imports.locate(data_dir, job.original_path)
    if path is None:
        raise FileNotFoundError(job.original_path)
    url = job.final_url or job.source_url or ''
    document, article = _read_page(job.id, path.read_bytes(), job.charset, url)
    if document is None:
        return DescriptionChoice(None, None)
    return DescriptionChoice(
        None if article is None else article.introduction, _data_description(job.id, document, url)
    )


def _data_description(job_id: str, document: str, url: str) -> str | None:
    """The description the page's recipe data gives, cleaned as its stored draft's is; None if it gives none."""
    try:
        draft = schema_org.document_draft(document, url)
        description = None if draft is None else draft_schema.validate_draft(draft)['description']
    except Exception:  # noqa: BLE001 - untrusted input, and only offered: no way back is no reason to fail
        log.warning('import %s: reading the recipe data description failed', job_id, exc_info=True)
        return None
    return description if description and description.strip() else None


def _with_introduction(job_id: str, draft: dict[str, Any], introduction: str | None) -> dict[str, Any]:
    """The draft with the article's `introduction` as its description, marked unsure (medium), when the recipe data
    gives none (#311). A description the data gives is kept: the review offers the introduction beside it."""
    if introduction is None or (draft.get('description') or '').strip():
        return draft
    log.info('import %s: no description in the recipe data; the article introduction filled in', job_id)
    return draft | {'description': introduction, 'confidence': {**draft.get('confidence', {}), 'description': 'medium'}}


def _unused_note(unused: Sequence[str]) -> str:
    """What the review says of a typed text's lines that are not in its draft: how many, and the first of them."""
    count = f'{len(unused)} lines of the text were' if len(unused) > 1 else '1 line of the text was'
    named = [f'“{text}”' if len(text) <= UNUSED_CUT else f'“{text[:UNUSED_CUT].rstrip()}…”' for text in unused]
    more = f'; and {len(unused) - UNUSED_NAMED} more' if len(unused) > UNUSED_NAMED else ''
    return f'{count} not used: {"; ".join(named[:UNUSED_NAMED])}{more}. Add what is missing from the original'


def prepare_draft(conn: sqlite3.Connection, job_id: str, draft: dict[str, Any]) -> dict[str, Any]:
    """The draft with its lines matched to the catalogue (#43) and its steps' inputs suggested (#46)."""
    try:
        catalogue = catalogue_repo.catalogue_entries(conn)
    except Exception:  # noqa: BLE001 - reading the catalogue may never cost the cook the draft
        log.exception('import %s: reading the catalogue failed', job_id)
        catalogue = []
    draft = _match_ingredients(job_id, draft, catalogue)
    return _suggest_step_inputs(job_id, draft, catalogue)


def attach_draft(conn: sqlite3.Connection, job_id: str, draft: dict[str, Any]) -> None:
    """Match the draft's lines to the catalogue (#43), suggest its steps' inputs (#46), and store it on the job."""
    imports_repo.attach_extraction(conn, job_id, prepare_draft(conn, job_id, draft))


def _match_ingredients(job_id: str, draft: dict[str, Any], catalogue: list[CatalogueEntry]) -> dict[str, Any]:
    """The draft with its lines matched to the catalogue as it is now (#43); unmatched if matching fails.

    The matched draft must still pass validation (matching adds to every line, and a draft near 1 MiB could go
    over): one that does not is dropped for the unmatched one, so matching can never cost the cook the draft.
    """
    try:
        matched = ingredient_matching.match_draft(copy.deepcopy(draft), IngredientIndex(catalogue))
        draft_schema.validate_draft(matched)
    except Exception:  # noqa: BLE001 - the draft is still worth reviewing, its names matched by hand
        log.exception('import %s: matching ingredients failed', job_id)
        return draft
    return matched


def _suggest_step_inputs(job_id: str, draft: dict[str, Any], catalogue: list[CatalogueEntry]) -> dict[str, Any]:
    """The draft with each step's suggested inputs (#46); without any if suggesting fails or overfills it.

    Like matching, suggesting may never cost the cook the draft: the steps are then left as plain text.
    """
    try:
        suggested = step_inputs.suggest_step_inputs(copy.deepcopy(draft), catalogue)
        draft_schema.validate_draft(suggested)
    except Exception:  # noqa: BLE001 - plain-text steps, linked by hand, are still a full review
        log.exception('import %s: suggesting step inputs failed', job_id)
        return draft
    return suggested
