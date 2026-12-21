"""The shelf layout's rules (#285), without a database."""

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.shelves import ShelfLayout, check_layout, decode, encode

CAKES = 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'
SAUCES = 'e4a4a1d2-7b61-4c0e-9a51-6f1c2f5d8b37'


def test_a_layout_is_stored_as_compact_json_and_read_back():
    layout = ShelfLayout((SAUCES, 'untagged'), (CAKES,))
    stored = encode(layout)
    assert stored == f'{{"order":["{SAUCES}","untagged"],"hidden":["{CAKES}"]}}'
    assert decode(stored) == layout


@pytest.mark.parametrize(
    'stored',
    ['', 'not json', '[]', '{"order": []}', '{"order": [1], "hidden": []}', '{"order": ["Cakes"], "hidden": []}'],
)
def test_a_stored_value_it_cannot_read_reads_as_unset(stored):
    # Unset shows the default layout, which hides nothing: never a shelf lost to a bad value.
    assert decode(stored) is None


def test_known_drops_the_shelves_of_tags_that_are_gone_but_keeps_untagged():
    layout = ShelfLayout((SAUCES, 'untagged', CAKES), (SAUCES,))
    assert layout.known({CAKES}) == ShelfLayout(('untagged', CAKES), ())
    assert ShelfLayout().is_empty and not layout.is_empty


@pytest.mark.parametrize(
    ('layout', 'loc'),
    [
        (ShelfLayout(('Cakes',)), ('order', 0)),
        (ShelfLayout((), (CAKES, SAUCES, CAKES)), ('hidden', 2)),
    ],
)
def test_check_layout_names_the_bad_entry(layout, loc):
    with pytest.raises(InvalidFieldError) as error:
        check_layout(layout)
    assert error.value.loc == loc
