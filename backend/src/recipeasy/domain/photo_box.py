"""Where a model says a recipe's dish photo (#220), or a photo of a step (#310), is: read strictly, and mapped onto
the image to crop.

A model reading a photo or a PDF may give, beside a recipe, the box around its photo of the finished dish: the page
(for a PDF), the size of the image or page as it saw it, and the box's edges in those pixels from the top left. The
model's own frame is used because it is the one its pixels are in: an image the provider shrank, or a PDF page it
rasterised at a size we never learn, is still measured consistently against the size the model reports. The box is
then a fraction of that frame, which maps onto the stored image (a photo import), or onto the page in points and so
onto the image the page draws under it (#246: a page of text and photos, read from the PDF without rendering it).

The reply is untrusted (rule 8): anything but whole pixels inside the frame, in range, of a useful size, is no box.
A box is only ever offered to the cook as a suggestion, never applied.

Pure: no Pillow, no PDF, no database.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

FIELDS = ('page', 'width', 'height', 'left', 'top', 'right', 'bottom')
MAX_FRAME = 10_000  # pixels a side: far past any image a model is shown
MAX_PAGE = 2_000  # as `pdf_pages.MAX_PAGES`
# A side under 5% of the frame's short side is a speck, not a photo. The short side, not each side's own: on a tall
# screenshot (976 x 4096, #246) 5% of the height is a fifth of the width, and a dish photo can be smaller than that.
MIN_SHARE = 0.05
# How much of the box an image on a PDF page must hold to be taken as the photo the model meant (#246): most of it,
# so a box straddling two images, or lying mostly over text, gives none. What lies past the image is cut off.
MIN_HELD = 0.7

Fractions = tuple[float, float, float, float]  # left, top, right, bottom, each 0..1 of an image, from its top left
Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 on a PDF page, in points, y up


@dataclass(frozen=True)
class PhotoBox:
    """A box in the model's frame: `width` × `height` pixels, edges from the top left; `page` for a PDF (from 1)."""

    page: int | None
    width: int
    height: int
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class PageImage:
    """A PDF page's visible area and where an image is drawn on it, both as (x0, y0, x1, y1) in points, y up."""

    page: Rect
    image: Rect


def _whole(value: Any, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return None
    return value


def read_photo_box(value: Any) -> PhotoBox | None:
    """The box a reply gives, or None if it gives none or one that is not whole pixels inside its frame."""
    read = _read(value)
    return read if isinstance(read, PhotoBox) else None


def photo_box_problem(value: Any) -> str | None:
    """Why a box a reply gives is refused, in fixed words and checked numbers only (never the reply's own text);
    None if it gives none, or one that holds. For the log: a cook never sees it."""
    read = _read(value)
    return read if isinstance(read, str) else None


def _read(value: Any) -> PhotoBox | str | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(box := cast(dict[object, Any], value)) != set(FIELDS):
        return 'not an object with page, width, height, left, top, right and bottom'
    page = None if box['page'] is None else _whole(box['page'], 1, MAX_PAGE)
    if box['page'] is not None and page is None:
        return f'its page is not a whole number from 1 to {MAX_PAGE}'
    width, height = _whole(box['width'], 1, MAX_FRAME), _whole(box['height'], 1, MAX_FRAME)
    if width is None or height is None:
        return f'its frame is not whole pixels from 1 to {MAX_FRAME}'
    left, right = _whole(box['left'], 0, width), _whole(box['right'], 0, width)
    top, bottom = _whole(box['top'], 0, height), _whole(box['bottom'], 0, height)
    if left is None or right is None or top is None or bottom is None:
        return f'its edges are not whole pixels inside its {width} x {height} frame'
    least = MIN_SHARE * min(width, height)
    if right - left < least or bottom - top < least:  # inside out, empty, or too small to be a photo
        return f'it is {right - left} x {bottom - top} pixels in a frame of {width} x {height}: too small to be a photo'
    return PhotoBox(page, width, height, left, top, right, bottom)


def image_fractions(box: PhotoBox) -> Fractions:
    """The box as fractions of the image the model saw: for a photo import, of the stored photo itself."""
    return (box.left / box.width, box.top / box.height, box.right / box.width, box.bottom / box.height)


def box_on_page(box: PhotoBox, page: Rect) -> Rect:
    """The box, given in the frame of a PDF page as the model saw it, on that page in points, y up.

    The frame is the page's visible area (`page`), top left first; PDF space has y up.
    """
    px0, py0, px1, py1 = page
    fx0, fy0, fx1, fy1 = image_fractions(box)
    return (
        px0 + fx0 * (px1 - px0),
        py1 - fy1 * (py1 - py0),
        px0 + fx1 * (px1 - px0),
        py1 - fy0 * (py1 - py0),
    )


def holding_image(box: PhotoBox, page: Rect, images: Sequence[Rect]) -> int | None:
    """Which of the images a PDF page draws (in drawing order) the box is in: the last drawn, so the one on top, that
    holds at least `MIN_HELD` of the box's area; None if none does."""
    x0, y0, x1, y1 = box_on_page(box, page)
    area = (x1 - x0) * (y1 - y0)
    if area <= 0:
        return None
    for index in range(len(images) - 1, -1, -1):
        ix0, iy0, ix1, iy1 = images[index]
        overlap = max(0.0, min(x1, ix1) - max(x0, ix0)) * max(0.0, min(y1, iy1) - max(y0, iy0))
        if overlap >= MIN_HELD * area:
            return index
    return None


def page_image_fractions(box: PhotoBox, drawn: PageImage) -> Fractions:
    """The box, given in the frame of a PDF page as the model saw it, as fractions of an image drawn on that page.

    The image's first row is its top. Clamped to the image: a box over the page past the image keeps only what the
    image holds.
    """
    ix0, iy0, ix1, iy1 = drawn.image
    x0, y_bottom, x1, y_top = box_on_page(box, drawn.page)

    def clamp(value: float) -> float:
        return min(1.0, max(0.0, value))

    return (
        clamp((x0 - ix0) / (ix1 - ix0)),
        clamp((iy1 - y_top) / (iy1 - iy0)),
        clamp((x1 - ix0) / (ix1 - ix0)),
        clamp((iy1 - y_bottom) / (iy1 - iy0)),
    )


# How far the shape of the model's frame may stray from the image's or page's own and still be taken as that frame.
FRAME_SHAPE_TOLERANCE = 0.1


def frame_matches(box: PhotoBox, width: float, height: float) -> bool:
    """Whether the model's frame has the shape of the real image or page, `width` × `height` (to 10%): a frame of
    another shape (a page it saw turned, a confused model) says its box is not where it seems."""
    if width <= 0 or height <= 0:
        return False
    real = width / height
    return abs(box.width / box.height - real) <= FRAME_SHAPE_TOLERANCE * real
