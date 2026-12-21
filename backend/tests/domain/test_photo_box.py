"""Where a model says the dish photo is (#220), read strictly and mapped onto the image to crop.

Every expected value is worked by hand from the boxes below, never from the code's output.
"""

import math

import pytest

from recipeasy.domain.photo_box import (
    PageImage,
    PhotoBox,
    box_on_page,
    frame_matches,
    holding_image,
    image_fractions,
    page_image_fractions,
    photo_box_problem,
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
        GOOD | {'right': 220},  # 20 px wide: under 5% of the short side (600 x 0.05 = 30), a speck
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


# ---- a tall image (#246): a speck is measured against the frame's short side ----


def test_a_photo_in_a_tall_screenshot_is_not_taken_for_a_speck():
    # A 976 x 4096 screenshot seen at 614 x 2576 (the API's resize). A 200 x 150 thumbnail of the dish: 150 is 5.8%
    # of the height, but past 5% of the short side (614 x 0.05 = 30.7). Before, 5% of 2576 (128.8) was asked of it.
    tall = {'page': None, 'width': 614, 'height': 2576, 'left': 20, 'top': 300, 'right': 220, 'bottom': 410}
    # 110 tall: under 128.8, over 30.7.
    assert read_photo_box(tall) == PhotoBox(None, 614, 2576, 20, 300, 220, 410)


def test_a_speck_in_a_tall_screenshot_is_still_refused():
    # 30 x 30 in 614 x 2576: under 30.7 each way.
    speck = {'page': None, 'width': 614, 'height': 2576, 'left': 20, 'top': 300, 'right': 50, 'bottom': 330}
    assert read_photo_box(speck) is None


@pytest.mark.parametrize(
    ('value', 'reason'),
    [
        (None, None),
        (GOOD, None),
        ('the top half', 'not an object with page, width, height, left, top, right and bottom'),
        (GOOD | {'width': 0}, 'its frame is not whole pixels from 1 to 10000'),
        (GOOD | {'page': 0}, 'its page is not a whole number from 1 to 2000'),
        (GOOD | {'right': 801}, 'its edges are not whole pixels inside its 800 x 600 frame'),
        (GOOD | {'right': 220}, 'it is 20 x 300 pixels in a frame of 800 x 600: too small to be the dish'),
    ],
)
def test_why_a_box_is_refused_is_said_in_numbers_only(value, reason):
    assert photo_box_problem(value) == reason


# ---- a page drawing text and images (#246): the image that holds the box ----

# A 600 x 800 pt page seen as a 300 x 400 frame (half size). Its photo is drawn from x 100..500, y 400..700 (y up):
# in the frame, x 50..250 and, from the top, (800 - 700) / 2 = 50 down to (800 - 400) / 2 = 200.
PAGE = (0.0, 0.0, 600.0, 800.0)
PHOTO = (100.0, 400.0, 500.0, 700.0)


def test_a_box_maps_onto_the_page_in_points():
    box = PhotoBox(1, 300, 400, 50, 50, 250, 200)
    assert box_on_page(box, PAGE) == pytest.approx((100.0, 400.0, 500.0, 700.0))
    # On a crop box offset to (100, 200)..(400, 600): 300 x 400 pt, the frame's own size: x + 100, y from 600 down.
    assert box_on_page(box, (100.0, 200.0, 400.0, 600.0)) == pytest.approx((150.0, 400.0, 350.0, 550.0))


def test_the_image_that_holds_the_box_is_found():
    box = PhotoBox(1, 300, 400, 50, 50, 250, 200)  # exactly over the photo
    banner = (0.0, 750.0, 600.0, 800.0)  # a logo strip along the top, not under the box
    assert holding_image(box, PAGE, [banner, PHOTO]) == 1


def test_a_box_mostly_on_the_photo_is_held_by_it():
    # The model's box runs 25 frame px (50 pt) below the photo, over its caption: page y 350..700, x 100..500.
    # 300 of its 350 pt height lies on the photo: 6/7 = 0.857, past 0.7.
    box = PhotoBox(1, 300, 400, 50, 50, 250, 225)
    assert holding_image(box, PAGE, [PHOTO]) == 0


def test_a_box_mostly_off_every_image_is_held_by_none():
    # Page y 100..700: 300 of its 600 pt height on the photo, a half: under 0.7.
    box = PhotoBox(1, 300, 400, 50, 50, 250, 350)
    assert holding_image(box, PAGE, [PHOTO]) is None
    # Split across two images side by side, half on each: neither holds most of it.
    left, right = (100.0, 400.0, 300.0, 700.0), (300.0, 400.0, 500.0, 700.0)
    assert holding_image(PhotoBox(1, 300, 400, 50, 50, 250, 200), PAGE, [left, right]) is None
    assert holding_image(PhotoBox(1, 300, 400, 50, 50, 250, 200), PAGE, []) is None


def test_of_two_images_holding_the_box_the_one_drawn_last_is_on_top():
    # A background drawn over the whole page first, the photo over it after: the cook sees the photo.
    box = PhotoBox(1, 300, 400, 50, 50, 250, 200)
    assert holding_image(box, PAGE, [PAGE, PHOTO]) == 1
    # Drawn the other way round, the background hides the photo: it is what the model saw there.
    assert holding_image(box, PAGE, [PHOTO, PAGE]) == 1


def test_the_crop_is_the_part_of_the_photo_under_the_box():
    # The box of `test_a_box_mostly_on_the_photo_is_held_by_it`: page x 100..500, y 350..700, over the photo
    # 100..500 x 400..700: all its width; from its top (700) down to 400, the photo's bottom; clamped there.
    box = PhotoBox(1, 300, 400, 50, 50, 250, 225)
    assert page_image_fractions(box, PageImage(PAGE, PHOTO)) == pytest.approx((0.0, 0.0, 1.0, 1.0))
    # A box over the photo's top left quarter: frame x 50..150, y 50..125 → page x 100..300, y 550..700.
    quarter = PhotoBox(1, 300, 400, 50, 50, 150, 125)
    assert page_image_fractions(quarter, PageImage(PAGE, PHOTO)) == pytest.approx((0.0, 0.0, 0.5, 0.5))
