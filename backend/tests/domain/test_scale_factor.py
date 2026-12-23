"""The factor a cook asks for, directly or as a target yield (`scale_factor`), and where a bad one is refused.

Expected values are worked out by hand; the recipe is invented.
"""

import pytest

from recipeasy.domain.recipe import Recipe
from recipeasy.domain.scaling import BadScaleError, scale_factor

COOKIES = Recipe(id='r-cookies', title='Sample cookies', yield_quantity=24, yield_unit='cookies')


def asked(factor=None, yield_amount=None, yield_unit=None, **where):
    return scale_factor(COOKIES, factor, yield_amount, yield_unit, leavening_ingredient_ids=(), **where)


def test_a_factor_is_taken_as_given_and_nothing_asked_is_once():
    assert asked(factor=1.5) == 1.5
    assert asked() == 1


def test_a_target_yield_gives_its_factor():
    assert asked(yield_amount=36) == 1.5  # 36 / 24
    assert asked(yield_amount=6, yield_unit='cookies') == 0.25  # 6 / 24


@pytest.mark.parametrize(
    ('scale', 'field', 'message'),
    [
        ({'factor': 2, 'yield_amount': 12}, 'yield_amount', 'give a factor or a target yield, not both'),
        ({'yield_unit': 'cookies'}, 'yield_unit', 'a yield unit needs a yield amount'),
    ],
)
def test_a_scale_that_contradicts_itself_is_refused_at_its_parameter(scale, field, message):
    with pytest.raises(BadScaleError) as refused:
        asked(**scale, at=('recipes', 2))
    assert (refused.value.loc, refused.value.message) == (('recipes', 2, field), message)


@pytest.mark.parametrize(
    'scale', [{'yield_amount': 1e9}, {'yield_amount': 5e-324}, {'yield_amount': 100, 'yield_unit': 'g'}]
)
def test_a_target_too_far_off_or_in_a_unit_the_yield_is_not_in_is_refused(scale):
    with pytest.raises(BadScaleError) as refused:
        asked(**scale)
    assert refused.value.loc == ('yield_amount',)
