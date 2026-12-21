"""Where a model says the dish photo is (#220), read strictly and mapped onto the image to crop.

Every expected value is worked by hand from the boxes below, never from the code's output.
"""

import math

import pytest

from recipeasy.domain.photo_box import (
    PageImage,
    PhotoBox,
    frame_matches,
    image_fractions,
    page_image_fractions,
    read_photo_box,
)

GOOD = {'page': None, 'width': 800, 'height': 600, 'left': 200, 'top': 150, 'right': 600, 'bottom': 450}


def test_a_box_within_its_image_is_read():
    assert read_photo_box(GOOD) == PhotoBox(None, 800, 600, 200, 150, 600, 450)
    assert read_photo_box(GOOD | {'page': 3}) == PhotoBox(3, 800, 600, 200, 150, 600, 450)


def test_none_is_no_box():
    assert read_photo_box(None) is None


@pytest.mark.parametrize(
    'value',
    [
        'the top half',
        [200, 150, 600, 450],
        GOOD | {'left': -1},  # negative
        GOOD | {'right': 801},  # past the image
        GOOD | {'bottom': 601},
        GOOD | {'left': 600, 'right': 200},  # inside out
        GOOD | {'top': 450, 'bottom': 450},  # no height
        GOOD | {'left': 200.5},  # not whole pixels
        GOOD | {'left': math.nan},
        GOOD | {'right': math.inf},
        GOOD | {'width': 10**30, 'right': 10**29},  # huge
        GOOD | {'width': 0},
        GOOD | {'left': True},  # a flag is not a number
        GOOD | {'left': '200'},
        GOOD | {'page': 0},
        GOOD | {'page': -2},
        GOOD | {'page': 2001},
        GOOD | {'page': 1.0},
        GOOD | {'right': 230},  # 30 px of 800 wide: a speck, not a photo
        {k: v for k, v in GOOD.items() if k != 'bottom'},  # a part missing
        GOOD | {'colour': 'red'},  # a part unknown
    ],
)
def test_a_hostile_or_useless_box_is_refused(value):
    assert read_photo_box(value) is None


def test_a_box_maps_to_fractions_of_the_image_the_model_saw():
    # 200/800 = 0.25, 150/600 = 0.25, 600/800 = 0.75, 450/600 = 0.75: the model's frame, whatever the image's size.
    assert image_fractions(read_photo_box(GOOD)) == (0.25, 0.25, 0.75, 0.75)
    odd = read_photo_box(GOOD | {'width': 1000, 'height': 400, 'left': 100, 'top': 0, 'right': 1000, 'bottom': 300})
    assert image_fractions(odd) == (0.1, 0.0, 1.0, 0.75)


def test_a_page_box_maps_onto_an_image_drawn_exactly_over_the_page():
    # A 600 x 800 pt page, its image drawn over all of it: the page's fractions are the image's.
    page = PageImage(page=(0, 0, 600, 800), image=(0, 0, 600, 800))
    box = PhotoBox(1, 300, 400, 75, 100, 225, 300)
    assert page_image_fractions(box, page) == pytest.approx((0.25, 0.25, 0.75, 0.75))


def test_a_page_box_maps_onto_an_image_overhanging_the_page():
    # The image is drawn from (-10, -10) to (610, 810): 620 x 820 pt, 10 pt past every edge of the page.
    # The box is a quarter in from each side of the 300 x 400 frame: page x 150..450, and from the top,
    # page y 800 - 200 = 600 down to 800 - 600 = 200. On the image (its top at y 810):
    #   left (150 + 10) / 620, right (450 + 10) / 620; top (810 - 600) / 820, bottom (810 - 200) / 820.
    page = PageImage(page=(0, 0, 600, 800), image=(-10, -10, 610, 810))
    box = PhotoBox(1, 300, 400, 75, 100, 225, 300)
    assert page_image_fractions(box, page) == pytest.approx((160 / 620, 210 / 820, 460 / 620, 610 / 820))


def test_a_page_box_on_an_offset_crop_box():
    # The visible page (its crop box) is 100..500 x 200..700; the image covers 100..500 x 200..700 exactly.
    # A box over the frame's right half, top to bottom, is the image's right half.
    page = PageImage(page=(100, 200, 500, 700), image=(100, 200, 500, 700))
    box = PhotoBox(1, 400, 500, 200, 0, 400, 500)
    assert page_image_fractions(box, page) == pytest.approx((0.5, 0.0, 1.0, 1.0))


# ---- the frame's shape (#220 review) ----


@pytest.mark.parametrize(
    ('frame', 'real', 'matches'),
    [
        ((200, 150), (4000, 3000), True),  # 4:3 seen at a twentieth
        ((800, 600), (400.0, 300.0), True),  # a page seen at 2x
        ((210, 150), (4000, 3000), True),  # 1.4 against 1.333: 5% off
        ((150, 200), (4000, 3000), False),  # seen turned: 0.75 against 1.333
        ((300, 150), (4000, 3000), False),  # 2.0 against 1.333: 50% off
        ((200, 150), (0, 3000), False),
    ],
)
def test_a_frame_must_have_the_shape_of_the_real_image(frame, real, matches):
    box = PhotoBox(None, frame[0], frame[1], 0, 0, frame[0], frame[1])
    assert frame_matches(box, *real) is matches
