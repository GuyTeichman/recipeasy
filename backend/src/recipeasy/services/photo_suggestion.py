"""Photos to suggest for an import in review: the dish (#220) or its steps (#310) cut from its original, or the photo
its page names.

Every suggestion is made by our code from untrusted input (rule 8) and goes through the recipe photo pipeline
(`photos.prepare`: the size and pixel limits on the whole image, metadata stripped, re-encoded), so what is stored is
a photo the app wrote. It is only ever offered: the cook accepts it (it becomes the import's photo) or dismisses it.

- **A photo import:** the model's box (`photo_box`) as fractions of the image it saw, cut from the stored original.
- **A PDF import:** the box is mapped from the page as the model saw it onto the page in points, and onto the image
  the page draws there (#246): a scan, a photo saved as a PDF, or a printed web page of text with the dish photo among
  it. Where each image lies, and the pixels of the one chosen, are read from the file in the isolated, time-limited
  PDF worker, never rendered. The image on top that holds most of the box is cut, only where the box lies on it; a box
  over no image, or over one drawn turned, gives no suggestion.
- **A page's step photos (a URL import, #310):** those its recipe data names for a step, or its article shows beside the
  step's words (`domain/article.py`), fetched the same way, a few at once, all within one time limit.
- **A page's own photo (a URL import):** the one its schema.org Recipe data names (the draft's `image_url`), else the
  one the page names or shows as its own (`domain/page_photo.py`, #433: its link preview tags such as `og:image`, its
  Article or WebPage data, then the first photo in its article). Fetched when the page is captured, through the same
  fetcher and its rules (public addresses only, each redirect checked again, bytes and time limited). A fetch that
  fails gives no suggestion and a quiet note; it never holds up the import.

When a box was given but no photo is cut, `NoSuggestion` says why in a line for the log (never the image, never the
reply's text): the cook sees nothing, but a re-read that offers nothing can be diagnosed.

Known limit: the image on top is taken, so a decorative overlay drawn over a photo (a gradient as its own image)
would be cut instead of the photo beneath.
"""

import io
import logging
import sqlite3
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from recipeasy import fetcher, pdf_pages, photos
from recipeasy.domain.photo_box import (
    PageImage,
    PhotoBox,
    frame_matches,
    holding_image,
    image_fractions,
    page_image_fractions,
)
from recipeasy.fetcher import FetchedPage, FetchError
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories.imports import StepPhotoOffer

log = logging.getLogger(__name__)

PAGE_PHOTO_NOTE = "The page's own photo could not be offered: {}."
# A page's photo may be as large as a photo the cook uploads; the photo pipeline refuses anything past that anyway.
PAGE_PHOTO_LIMITS = fetcher.FetchLimits(max_bytes=photos.MAX_PHOTO_BYTES)


class NoSuggestion(Exception):  # noqa: N818 (an outcome, not a fault)
    """A box was given but no photo can be cut from it; str() says why, in fixed words and numbers, for the log."""


def from_photo(original: bytes, box: PhotoBox) -> photos.PreparedPhoto:
    """A photo cut from a photo import's stored original; NoSuggestion if the box gives no usable photo."""
    if box.page not in (None, 1):
        raise NoSuggestion(f'the box is on page {box.page} of a single image')  # a confused model: not trusted
    try:
        with Image.open(io.BytesIO(original)) as image:  # reads the header only
            width, height = image.size
    except OSError as exc:
        raise NoSuggestion('the original could not be opened') from exc
    if not frame_matches(box, width, height):
        raise NoSuggestion(f'the {box.width} x {box.height} frame is not the shape of the {width} x {height} image')
    try:
        return photos.prepare(original, crop=image_fractions(box))
    except (photos.PhotoError, OSError) as exc:
        raise NoSuggestion(f'the cut could not be prepared ({type(exc).__name__})') from exc


# Images kept while cutting one reading's photos: a scanned page's one image serves all its boxes, and a page of photos
# drawn apart never needs one twice, so a few are enough; each may be 10 MiB.
MAX_IMAGES_KEPT = 4


@dataclass
class PdfReads:
    """What the PDF worker has read of one import, so several boxes on a page or image cost one run."""

    pages: dict[int, pdf_pages.PageImages | None] = field(default_factory=dict[int, pdf_pages.PageImages | None])
    images: dict[tuple[int, int], bytes | None] = field(default_factory=dict[tuple[int, int], bytes | None])


def from_pdf(original: bytes, box: PhotoBox, work_dir: Path, read: PdfReads | None = None) -> photos.PreparedPhoto:
    """A photo cut from the image a PDF page draws under the box; NoSuggestion if there is none to cut."""
    if box.page is None:
        raise NoSuggestion('the box names no page')
    read = PdfReads() if read is None else read
    if box.page not in read.pages:
        read.pages[box.page] = pdf_pages.page_images(original, box.page, work_dir)
    placed = read.pages[box.page]
    if placed is None:
        raise NoSuggestion(f'where the images on page {box.page} lie could not be read with certainty')
    left, bottom, right, top = placed.page
    if not frame_matches(box, right - left, top - bottom):
        raise NoSuggestion(
            f'the {box.width} x {box.height} frame is not the shape of page {box.page}, '
            f'{right - left:.0f} x {top - bottom:.0f} pt'
        )
    index = holding_image(box, placed.page, placed.images)
    if index is None:
        raise NoSuggestion(f'no image on page {box.page} holds most of the box (of {len(placed.images)} drawn)')
    if not placed.plain[index]:
        raise NoSuggestion(f'the image holding the box on page {box.page} is drawn turned, mirrored or skewed')
    key = (box.page, index)
    if key not in read.images:
        if len(read.images) >= MAX_IMAGES_KEPT:
            read.images.pop(next(iter(read.images)))  # the one read first
        read.images[key] = pdf_pages.image_data(original, box.page, index, work_dir)
    data = read.images[key]
    if data is None:
        raise NoSuggestion(f'the image holding the box on page {box.page} could not be decoded plainly')
    try:
        return photos.prepare(data, crop=page_image_fractions(box, PageImage(placed.page, placed.images[index])))
    except photos.PhotoError as exc:
        raise NoSuggestion(f'the cut could not be prepared ({type(exc).__name__})') from exc


def offer_step_photos(
    conn: sqlite3.Connection, data_dir: Path, job_id: str, found: Sequence[tuple[int, photos.PreparedPhoto, bool]]
) -> None:
    """Store photos found for an import's steps and offer them (#310): (step index in its draft, photo, best guess).

    They replace any it was offered before. `imports_repo.set_step_photos` says which are not taken, and why this must
    run right after the draft is stored, before a cook can have it open. If it fails, no file is left behind.
    """
    offers: list[StepPhotoOffer] = []
    try:
        for step, prepared, best_guess in found:
            offers.append(StepPhotoOffer(step, photos.save(data_dir, prepared), best_guess))
        unused = imports_repo.set_step_photos(conn, job_id, offers)
    except BaseException:
        for offer in offers:
            photos.remove(data_dir, offer.path)  # the database never pointed at it
        raise
    for path in unused:
        photos.remove(data_dir, path)


# Fetching a page's step photos (#310): how long it may hold up a capture in all, and how many are fetched at once.
STEP_PHOTOS_S = 20.0
STEP_PHOTO_FETCHES = 4


def step_photos_from_page(
    wanted: Sequence[tuple[int, str]], fetch_image: Callable[[str], FetchedPage]
) -> list[tuple[int, photos.PreparedPhoto, bool]]:
    """The photos at these (step index, address) pairs, for `offer_step_photos`, in order.

    One that fails, or is not there within STEP_PHOTOS_S of the start, is left out and logged. A fetch still going then
    is not waited for: it ends at its own time limit, and what it brings is dropped.
    """
    decoding = threading.Lock()  # a decoded photo is large, so one at a time however many are fetched

    def fetch(url: str) -> photos.PreparedPhoto:
        fetched = fetch_image(url)
        with decoding:
            return photos.prepare(fetched.body)

    pool = ThreadPoolExecutor(STEP_PHOTO_FETCHES, thread_name_prefix='step-photo')
    try:
        fetches = [pool.submit(fetch, url) for _, url in wanted]
        wait(fetches, timeout=STEP_PHOTOS_S)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    found: list[tuple[int, photos.PreparedPhoto, bool]] = []
    for (step, _), fetching in zip(wanted, fetches, strict=True):
        if fetching.cancelled() or not fetching.done():
            log.info('a photo of step %d was not fetched in time', step + 1)
        elif (error := fetching.exception()) is not None:  # never the address: it may carry a token
            log.info('a photo of step %d could not be fetched (%s)', step + 1, type(error).__name__)
        else:
            found.append((step, fetching.result(), False))
    return found


def fetch_page_photo(url: str) -> FetchedPage:
    """Fetch the photo a page names (#220) under `PAGE_PHOTO_LIMITS`; the one default for the server and the CLI."""
    # Looked up on each call, not bound at import, so a test that replaces the fetcher replaces it here too.
    return fetcher.fetch_image(url, limits=PAGE_PHOTO_LIMITS)


def from_page(url: str, fetch_image: Callable[[str], FetchedPage]) -> tuple[photos.PreparedPhoto | None, str | None]:
    """The photo a web page names, fetched and prepared; or None and a note saying, in a line, why not."""
    try:
        fetched = fetch_image(url)
        return photos.prepare(fetched.body), None
    except FetchError as exc:
        return None, PAGE_PHOTO_NOTE.format(str(exc).rstrip('.'))
    except photos.PhotoError as exc:
        return None, PAGE_PHOTO_NOTE.format(str(exc).rstrip('.'))
    except Exception:  # an unexpected failure is no reason to hold up the import
        log.warning('the photo a page named could not be fetched', exc_info=True)
        return None, PAGE_PHOTO_NOTE.format('something went wrong reading it')
