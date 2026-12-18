"""`display.name_follows_count` (#124): when a line's count is followed directly by the ingredient's name.

Expected values are worked out by hand from the display rules (counts whole or ½, "<½" below that).
"""

import pytest

from recipeasy.domain.display import DisplayPreference, display_line, display_multiple, name_follows_count
from recipeasy.domain.recipe import IngredientLine


def line(quantity, unit=None, quantity_text=None, scaled_by=1.0) -> IngredientLine:
    return IngredientLine(
        id='l1',
        position=0,
        quantity_text=quantity_text,
        quantity=quantity,
        unit=unit,
        ingredient_id='i1',
        scaled_by=scaled_by,
    )


def follows(found: IngredientLine, name: str):
    shown = display_line(found, DisplayPreference.AS_ENTERED)
    named = name_follows_count(shown, name)
    return None if named is None else (named[0].text, named[1])


@pytest.mark.parametrize(
    ('found', 'name', 'expected'),
    [
        (line(3), 'Lemon', ('3', 3)),  # a bare count
        (line(2, 'piece'), 'Lemon', ('2', 2)),  # "2 pieces": the name says what the pieces are
        (line(2, 'egg'), 'Egg', ('2', 2)),  # the unit is the name's noun: said once
        (line(2, 'eggs'), 'Duck egg', ('2', 2)),  # by the last word, any spelling of the unit
        (line(3, 'clove'), 'Garlic clove', ('3', 3)),
        (line(1.5, 'egg'), 'EGG', ('1½', 1.5)),  # compared without case
        (line(0.2), 'Egg', ('<½', 0.5)),  # "<½": counted as the half it shows
        (line(2, quantity_text='1-2'), 'Egg', ('1–2', 2)),  # a range: by its high end
        (line(1, 'egg', quantity_text='½-1'), 'Egg', ('½–1', 1)),
    ],
)
def test_the_name_follows_these_counts(found, name, expected):
    assert follows(found, name) == expected


@pytest.mark.parametrize(
    ('found', 'name'),
    [
        (line(3, 'clove'), 'Garlic'),  # "3 cloves garlic": the unit carries the plural
        (line(2, 'egg'), 'Egg yolk'),  # "2 eggs egg yolk": the unit is not the name's noun
        (line(2, 'stick'), 'Butter'),
        (line(200, 'g'), 'Egg'),  # a weight
        (line(1, 'cup'), 'Egg'),
    ],
)
def test_the_name_does_not_follow_other_amounts(found, name):
    assert follows(found, name) is None


def test_a_multiple_is_never_a_count_of_anything():
    assert name_follows_count(display_multiple(2), 'Egg') is None
