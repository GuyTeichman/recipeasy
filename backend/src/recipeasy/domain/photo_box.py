"""Where a model says a recipe's dish photo is (#220), read strictly, and mapped onto the image to crop.

A model reading a photo or a PDF may give, beside a recipe, the box around its photo of the finished dish: the page
(for a PDF), the size of the image or page as it saw it, and the box's edges in those pixels from the top left. The
model's own frame is used because it is the one its pixels are in: an image the provider shrank, or a PDF page it
rasterised at a size we never learn, is still measured consistently against the size the model reports. The box is
then a fraction of that frame, which maps onto the stored image (a photo import) or onto the one image a PDF page
draws (`PageImage`, read from the PDF without rendering it).

The reply is untrusted (rule 8): anything but whole pixels inside the frame, in range, of a useful size, is no box.
A box is only ever offered to the cook as a suggestion, never applied.

Pure: no Pillow, no PDF, no database.
"""

from dataclasses import dataclass
from typing import Any

FIELDS = ('page', 'width', 'height', 'left', 'top', 'right', 'bottom')
MAX_FRAME = 10_000  # pixels a side: far past any image a model is shown
MAX_PAGE = 2_000  # as `pdf_pages.MAX_PAGES`
MIN_SHARE = 0.05  # a side under 5% of the frame is a speck, not a photo

Fractions = tuple[float, float, float, float]  # left, top, right, bottom, each 0..1 of an image, from its top left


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
    """A PDF page's visible area and where its one image is drawn on it, both as (x0, y0, x1, y1) in points, y up."""

    page: tuple[float, float, float, float]
    image: tuple[float, float, float, float]


def _whole(value: Any, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return None
    return value


def read_photo_box(value: Any) -> PhotoBox | None:
    """The box a reply gives, or None if it gives none or one that is not whole pixels inside its frame."""
    if not isinstance(value, dict) or set(value) != set(FIELDS):
        return None
    page = value['page']
    if page is not None and _whole(page, 1, MAX_PAGE) is None:
        return None
    width, height = _whole(value['width'], 1, MAX_FRAME), _whole(value['height'], 1, MAX_FRAME)
    if width is None or height is None:
        return None
    left, right = _whole(value['left'], 0, width), _whole(value['right'], 0, width)
    top, bottom = _whole(value['top'], 0, height), _whole(value['bottom'], 0, height)
    if left is None or right is None or top is None or bottom is None:
        return None
    if right - left < MIN_SHARE * width or bottom - top < MIN_SHARE * height:
        return None  # inside out, empty, or too small to be the dish
    return PhotoBox(page, width, height, left, top, right, bottom)


def image_fractions(box: PhotoBox) -> Fractions:
    """The box as fractions of the image the model saw: for a photo import, of the stored photo itself."""
    return (box.left / box.width, box.top / box.height, box.right / box.width, box.bottom / box.height)


def page_image_fractions(box: PhotoBox, drawn: PageImage) -> Fractions:
    """The box, given in the frame of a PDF page as the model saw it, as fractions of the image drawn on that page.

    The frame is the page's visible area, top left first; PDF space has y up, and the image's first row is its top.
    Clamped to the image: a box over the page's margin past the image keeps only what the image holds.
    """
    px0, py0, px1, py1 = drawn.page
    ix0, iy0, ix1, iy1 = drawn.image
    fx0, fy0, fx1, fy1 = image_fractions(box)
    # Page points, from the frame's fractions.
    x0, x1 = px0 + fx0 * (px1 - px0), px0 + fx1 * (px1 - px0)
    y_top, y_bottom = py1 - fy0 * (py1 - py0), py1 - fy1 * (py1 - py0)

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
