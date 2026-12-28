"""The number of a shown amount, the text without its unit's label, as ranges and counts put it together (#368).

A range's text is its low end's number joined to its high end ("3–4½ eggs"), and a count the name follows is the
number alone ("2–3" of Egg). These pin both, end by end, for every kind of amount that is joined that way: kitchen
fractions, "less than" ends, metric ends in one unit or two, bare counts, free-text and Hebrew units. Expected
values are worked out by hand from the rules in `display`'s docstring (counts whole or ½, spoons on ⅛ ¼ ½ ¾, cups
also on ⅓ ⅔, metric to 0.01 kg once 1000 g or more).
"""

import pytest

from recipeasy.domain.display import (
    DisplayPreference,
    DisplayQuantity,
    DisplayRange,
    display_free_text,
    display_line,
    display_multiple,
    name_follows_count,
)
from recipeasy.domain.recipe import IngredientLine

AS_ENTERED = DisplayPreference.AS_ENTERED


def line(quantity, unit, quantity_text, scaled_by=1.0) -> IngredientLine:
    return IngredientLine(
        id='l1',
        position=0,
        quantity_text=quantity_text,
        quantity=quantity,
        unit=unit,
        ingredient_id='i1',
        scaled_by=scaled_by,
    )


def ends(shown: DisplayQuantity | DisplayRange) -> tuple[str, str, str]:
    assert isinstance(shown, DisplayRange)
    return shown.text, shown.low.text, shown.high.text


@pytest.mark.parametrize(
    ('found', 'expected'),
    [
        # "1-2 eggs" x 1.5: 1.5 and 3 eggs, the label once, from the high end.
        (line(3, 'egg', '1-2', 1.5), ('1½–3 eggs', '1½ eggs', '3 eggs')),
        # "½-1 cup": both on the cup grid; the label follows the high end, singular at 1.
        (line(1, 'cup', '1/2-1'), ('½–1 cup', '½ cup', '1 cup')),
        # "⅓-⅔ cup" x 2: ⅔ and 1⅓ cups, the thirds kept exact.
        (line(4 / 3, 'cup', '1/3-2/3', 2), ('⅔–1⅓ cups', '⅔ cup', '1⅓ cups')),
        # "1-1 egg": one amount, not "1–1 egg".
        (line(1, 'egg', '1-1'), ('1 egg', '1 egg', '1 egg')),
        # "1-2 tsp" x 0.05: 0.05 tsp is under ⅛ ("<⅛ tsp", amount ⅛), 0.1 tsp snaps to ⅛: "<⅛–⅛ tsp" says "⅛ tsp".
        (line(0.1, 'tsp', '1-2', 0.05), ('⅛ tsp', '<⅛ tsp', '⅛ tsp')),
        # "1-4 tsp" x 0.05: 0.05 is "<⅛", 0.2 snaps to ¼ (0.05 from it, 0.075 from ⅛): the "<" stays on the low end.
        (line(0.2, 'tsp', '1-4', 0.05), ('<⅛–¼ tsp', '<⅛ tsp', '¼ tsp')),
        # 900-1200 g: the high end is 1.2 kg, the low end shown in kg too, 0.9.
        (line(1200, 'g', '900-1200'), ('0.9–1.2 kg', '0.9 kg', '1.2 kg')),
        # 1-1000 g: 1 g is 0.00 kg, so it keeps its own unit and each end its label.
        (line(1000, 'g', '1-1000'), ('1 g–1 kg', '1 g', '1 kg')),
        # A bare count, "2-3" lemons x 1.5: 3 to 4.5, with no label at all.
        (line(4.5, None, '2-3', 1.5), ('3–4½', '3', '4½')),
        # Hebrew units: כוסות is the Israeli cup, its label English like every table unit's.
        (line(2, 'כוסות', '1-2'), ('1–2 Israeli cups', '1 Israeli cup', '2 Israeli cups')),
        # כפיות, the Israeli teaspoon, x 0.5: ½ and ¾ tsp.
        (line(0.75, 'כפיות', '1-1.5', 0.5), ('½–¾ tsp', '½ tsp', '¾ tsp')),
    ],
)
def test_a_range_joins_its_low_number_to_its_high_end(found, expected):
    assert ends(display_line(found, AS_ENTERED)) == expected


@pytest.mark.parametrize(
    ('found', 'expected'),
    [
        # A free-text unit once scaled, as a count: "2-4 sprigs" x 0.5 is 1 to 2.
        (line(2, 'sprigs', '2-4', 0.5), ('1–2 sprigs', '1 sprigs', '2 sprigs')),
        # "2-2.4 sprigs" x 0.5: 1 and 1.2, which rounds to 1: one amount.
        (line(1.2, 'sprigs', '2-2.4', 0.5), ('1 sprigs', '1 sprigs', '1 sprigs')),
        # "1-2 pinch" x 0.25: 0.25 is nearer ½ than 0 (a tie goes to the larger), 0.5 is ½: one amount.
        (line(0.5, 'pinch', '1-2', 0.25), ('½ pinch', '½ pinch', '½ pinch')),
        # "1-2 pinch" x 0.2: 0.2 is under ½, "<½", against ½: two numbers, the "<" kept.
        (line(0.4, 'pinch', '1-2', 0.2), ('<½–½ pinch', '<½ pinch', '½ pinch')),
        # A Hebrew free-text unit (bunches), kept as typed: "1-2" x 1.5 is 1½ to 3.
        (line(3, 'צרורות', '1-2', 1.5), ('1½–3 צרורות', '1½ צרורות', '3 צרורות')),
    ],
)
def test_a_free_text_range_joins_its_numbers_the_same_way(found, expected):
    assert ends(display_line(found, AS_ENTERED)) == expected


@pytest.mark.parametrize(
    ('amount', 'unit_text', 'expected'),
    [
        (7.5, 'Cookies', '7½ Cookies'),  # the typed unit, never a table label
        (0.2, 'קורט', '<½ קורט'),  # a pinch, in Hebrew: under ½ is "<½"
        (2.25, 'bay leaves', '2½ bay leaves'),  # 2.25 ties between 2 and 2½: the larger
    ],
)
def test_a_free_text_amount_is_its_number_then_its_unit(amount, unit_text, expected):
    assert display_free_text(amount, unit_text).text == expected


@pytest.mark.parametrize(
    ('found', 'name', 'expected'),
    [
        # "2-3 eggs" x 1.5 of Egg: "3–4½", each end its number alone, counted by the high end.
        (line(4.5, 'egg', '2-3', 1.5), 'Egg', ('3–4½', '3', '4½', 4.5)),
        # "1-1 egg": one amount, so one number.
        (line(1, 'egg', '1-1'), 'Egg', ('1', '1', '1', 1)),
        # "1-4 pieces" x 0.1: 0.1 is "<½" (amount ½), 0.4 is ½: one amount, "<½–½" says "½".
        (line(0.4, 'piece', '1-4', 0.1), 'Lemon', ('½', '<½', '½', 0.5)),
        # "1-6 pieces" x 0.1: "<½" to ½ (0.6 nearer ½ than 1): the same, one number.
        (line(0.6, 'piece', '1-6', 0.1), 'Lemon', ('½', '<½', '½', 0.5)),
        # "1-8 cloves" x 0.1 of Garlic clove: "<½" to 1 (0.8 nearer 1).
        (line(0.8, 'clove', '1-8', 0.1), 'Garlic clove', ('<½–1', '<½', '1', 1)),
    ],
)
def test_a_counted_range_the_name_follows_is_its_numbers_alone(found, name, expected):
    named = name_follows_count(display_line(found, AS_ENTERED), name)
    assert named is not None
    shown, count = named
    assert isinstance(shown, DisplayRange)
    assert (shown.text, shown.low.text, shown.high.text, count) == expected


@pytest.mark.parametrize(
    ('found', 'name', 'expected'),
    [
        (line(0.2, 'egg', '0.2'), 'Egg', ('<½', 0.5)),  # "<½ egg" without its word
        (line(4.5, None, '3', 1.5), 'Lemon', ('4½', 4.5)),  # a bare count: already the number alone
        (line(2, 'sticks', '2'), 'Cinnamon stick', ('2', 2)),
    ],
)
def test_a_count_the_name_follows_is_its_number_alone(found, name, expected):
    named = name_follows_count(display_line(found, AS_ENTERED), name)
    assert named is not None
    assert (named[0].text, named[1]) == expected


@pytest.mark.parametrize(('amount', 'expected'), [(3, '3×'), (0.75, '0.75×'), (0.004, '<0.01×')])
def test_a_multiple_is_its_number_and_the_times_sign(amount, expected):
    assert display_multiple(amount).text == expected


@pytest.mark.parametrize(
    ('found', 'expected'),
    [
        (line(0.05, 'tsp', '1/20'), ('<⅛ tsp', '<⅛')),  # "less than" is part of the number
        (line(1.5, 'cup', '1 1/2'), ('1½ cups', '1½')),
        (line(3, 'egg', '1-2', 1.5), ('1½–3 eggs', '1½–3')),  # a range: both numbers
        (line(1, 'egg', '1-1'), ('1 egg', '1')),  # one amount: one number
        (line(1000, 'g', '1-1000'), ('1 g–1 kg', '1 g–1')),  # ends in two units: only the high end's label dropped
        (line(4.5, None, '2-3', 1.5), ('3–4½', '3–4½')),  # a bare count is its number already
        (line(1.125, 'lb', '1 lb 2 oz'), ('1 lb 2 oz', '1 lb 2 oz')),  # in two units: all of it
        (line(2.25, 'lb', '1 lb 2 oz', 2), ('2 lb 4 oz', '2 lb 4 oz')),  # 1.125 lb x 2 = 2 lb 4 oz
    ],
)
def test_the_number_is_the_text_without_its_label(found, expected):
    shown = display_line(found, AS_ENTERED)
    assert shown is not None
    assert (shown.text, shown.number) == expected


def test_a_multiple_and_a_free_text_amount_carry_their_number():
    assert display_multiple(2.5).number == '2.5×'  # the times sign is no label
    assert display_free_text(0.2, 'קורט').number == '<½'
