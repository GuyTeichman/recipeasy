"""A photo to suggest for an import in review (#220): the dish cut from its original, or the photo its page names.

Every suggestion is made by our code from untrusted input (rule 8) and goes through the recipe photo pipeline
(`photos.prepare`: the size and pixel limits on the whole image, metadata stripped, re-encoded), so what is stored is
a photo the app wrote. It is only ever offered: the cook accepts it (it becomes the import's photo) or dismisses it.

- **A photo import:** the model's box (`photo_box`) as fractions of the image it saw, cut from the stored original.
- **A PDF import:** only from a page whose content draws exactly one image over the whole page (a scan, a photo saved
  as a PDF); that image is read from the file in the isolated, time-limited PDF worker, never rendered, and the box is
  mapped from the page onto it. Any other page gives no suggestion.
- **A page's own photo (a URL import):** the `image_url` its schema.org data or og:image names, fetched when the page
  is captured, through the same fetcher and its rules (public addresses only, each redirect checked again, bytes and
  time limited). A fetch that fails gives no suggestion and a quiet note; it never holds up the import.
"""

import io
import logging
from collections.abc import Callable
from pathlib import Path

from PIL import Image

from recipeasy import pdf_pages, photos
from recipeasy.domain.photo_box import PageImage, PhotoBox, frame_matches, image_fractions, page_image_fractions
from recipeasy.fetcher import FetchedPage, FetchError

log = logging.getLogger(__name__)

PAGE_PHOTO_NOTE = "The page's own photo could not be offered: {}."


def from_photo(original: bytes, box: PhotoBox) -> photos.PreparedPhoto | None:
    """The dish cut from a photo import's stored original, or None if the box gives no usable photo."""
    if box.page not in (None, 1):
        return None  # a page of a single image: the model was confused, so its box is not trusted either
    try:
        with Image.open(io.BytesIO(original)) as image:  # reads the header only
            size = image.size
        if not frame_matches(box, *size):
            return None
        return photos.prepare(original, crop=image_fractions(box))
    except (photos.PhotoError, OSError):
        return None


def from_pdf(
    original: bytes, box: PhotoBox, work_dir: Path, read: dict[int, pdf_pages.DrawnImage | None] | None = None
) -> photos.PreparedPhoto | None:
    """The dish cut from the one image a PDF page draws, or None unless that page is image-only and the box usable.

    `read` holds the pages already read by the worker, by number, so several recipes' boxes cost one run a page.
    """
    if box.page is None:
        return None
    read = {} if read is None else read
    if box.page not in read:
        read[box.page] = pdf_pages.page_image(original, box.page, work_dir)
    drawn = read[box.page]
    if drawn is None:
        return None
    left, bottom, right, top = drawn.page
    if not frame_matches(box, right - left, top - bottom):
        return None
    try:
        return photos.prepare(drawn.data, crop=page_image_fractions(box, PageImage(drawn.page, drawn.image)))
    except photos.PhotoError:
        return None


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
