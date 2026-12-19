"""Shopping-list items grouped by their ingredient's top-level category (#178).

Invented categories: Dairy > Butter > Cultured butter, Baking, and Nuts. Each expected order is
worked out by hand: groups by category name (Baking, Dairy, Nuts), items by name inside each, and
items with no category last.
"""

from recipeasy.domain.catalogue import IngredientCategory, top_category
from recipeasy.domain.shopping import Amounts, ShoppingItem, by_category

DAIRY = IngredientCategory('c-dairy', 'Dairy')
BUTTER = IngredientCategory('c-butter', 'Butter', parent_id='c-dairy')
CULTURED = IngredientCategory('c-cultured', 'Cultured butter', parent_id='c-butter')
BAKING = IngredientCategory('c-baking', 'baking')  # lower case: compared by name key, so before Dairy
NUTS = IngredientCategory('c-nuts', 'Nuts')
CATEGORIES = {c.id: c for c in (DAIRY, BUTTER, CULTURED, BAKING, NUTS)}

NONE = Amounts(totals=(), parts=())


def item(ingredient_id: str, name: str) -> ShoppingItem:
    return ShoppingItem(ingredient_id=ingredient_id, name=name, required=NONE, optional=NONE, by_source=())


def test_a_category_sits_under_its_top_level_category():
    assert top_category('c-cultured', CATEGORIES) == DAIRY  # Cultured butter > Butter > Dairy
    assert top_category('c-butter', CATEGORIES) == DAIRY
    assert top_category('c-dairy', CATEGORIES) == DAIRY  # a top-level category is its own
    assert top_category(None, CATEGORIES) is None
    assert top_category('c-gone', CATEGORIES) is None  # a category no longer there: none


def test_a_broken_hierarchy_never_loops():
    # Saving refuses a cycle; a damaged table still must not hang the list. The walk stops where it
    # would revisit a category, or where a parent is missing, at the last category it reached.
    looped = {
        'a': IngredientCategory('a', 'A', parent_id='b'),
        'b': IngredientCategory('b', 'B', parent_id='a'),
        'c': IngredientCategory('c', 'C', parent_id='missing'),
    }
    assert top_category('a', looped) in (looped['a'], looped['b'])
    assert top_category('c', looped) == looped['c']


def test_items_are_grouped_by_top_level_category_alphabetically_with_uncategorised_last():
    of = {
        'i-walnut': NUTS,
        'i-cultured': DAIRY,  # under Cultured butter > Butter > Dairy, so in Dairy
        'i-milk': DAIRY,
        'i-flour': BAKING,
        'i-powder': BAKING,
        'i-salt': None,
        'i-apple': None,
    }
    items = [
        item('i-walnut', 'Walnuts'),
        item('i-milk', 'Whole milk'),
        item('i-cultured', 'Cultured butter'),
        item('i-salt', 'Salt'),
        item('i-powder', 'Baking powder'),
        item('i-flour', 'Plain flour'),
        item('i-apple', 'apple'),
    ]
    ordered = by_category(items, of.get)
    assert [(group.category, [i.name for i in group.items]) for group in ordered] == [
        (BAKING, ['Baking powder', 'Plain flour']),
        (DAIRY, ['Cultured butter', 'Whole milk']),
        (NUTS, ['Walnuts']),
        (None, ['apple', 'Salt']),  # by name key, so case does not decide
    ]


def test_two_categories_of_one_name_key_stay_two_groups():
    # Name keys are unique in the table, but the groups are kept apart by id, never merged by name.
    other = IngredientCategory('c-other-dairy', 'DAIRY')
    of = {'i-a': DAIRY, 'i-b': other, 'i-c': DAIRY}
    groups = by_category([item('i-a', 'A'), item('i-b', 'B'), item('i-c', 'C')], of.get)
    assert sorted(len(g.items) for g in groups) == [1, 2]


def test_no_items_no_groups():
    assert by_category([], lambda _: None) == ()
