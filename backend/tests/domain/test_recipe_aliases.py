"""Recipe aliases (#268): the rules a recipe's own list of other names follows before it can be stored.

Collisions with other recipes need the database and are tested through the API; these are the recipe's own rules.
"""

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.recipe import MAX_ALIAS_LENGTH, MAX_ALIASES, Recipe, recipe_name_key, validate_recipe

CAKE_ID = '00000000-0000-4000-8000-000000000001'


def cake(*aliases: str, title: str = 'Vegan chocolate cake') -> Recipe:
    return Recipe(id=CAKE_ID, title=title, aliases=aliases)


def refusal(recipe: Recipe) -> InvalidFieldError:
    with pytest.raises(InvalidFieldError) as caught:
        validate_recipe(recipe)
    return caught.value


def test_a_recipe_may_have_other_names():
    validate_recipe(cake('Depression cake', 'Wacky cake'))


def test_the_limits_are_ten_aliases_of_at_most_200_characters():
    assert (MAX_ALIASES, MAX_ALIAS_LENGTH) == (10, 200)
    validate_recipe(cake(*(f'Cake number {n}' for n in range(10))))
    assert refusal(cake(*(f'Cake number {n}' for n in range(11)))).loc == ('aliases',)
    validate_recipe(cake('x' * 200))
    error = refusal(cake('Wacky cake', 'x' * 201))
    assert error.loc == ('aliases', 1)
    assert '200' in error.message


@pytest.mark.parametrize('blank', ['', '   ', '​', '!?', '—'])
def test_an_alias_with_no_letter_or_digit_is_refused(blank):
    assert refusal(cake('Wacky cake', blank)).loc == ('aliases', 1)


def test_an_alias_listed_twice_as_names_fold_is_refused():
    # "WACKY-cake" folds to "wacky cake": case and punctuation are not a different name.
    error = refusal(cake('Wacky cake', 'Depression cake', 'WACKY-cake'))
    assert error.loc == ('aliases', 2)


def test_an_alias_that_is_the_recipes_own_title_is_refused():
    error = refusal(cake('Vegan Chocolate Cake!', title='Vegan chocolate cake'))
    assert error.loc == ('aliases', 0)


def test_the_key_names_are_compared_by_folds_case_punctuation_and_accents_but_not_plurals():
    assert recipe_name_key('  Crème-Brûlée ') == 'creme brulee'
    assert recipe_name_key("Mom's  SMBC") == 'moms smbc'
    assert recipe_name_key('Wacky cakes') != recipe_name_key('Wacky cake')
    assert recipe_name_key('!?') == ''
