"""Search text (#36): normalisation, the full-text query built from what the cook types, and what a row indexes.

Expected values are worked out by hand from the rules in the design doc's Search section. Recipes are
invented, and trees are built by `resolution.resolve`, so the input is the real resolved shape.
"""

import pytest

from recipeasy.domain.catalogue import Ingredient, Tag
from recipeasy.domain.patch import AddTag, ReplaceStep, StepBody
from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.resolved import problem_row, resolved_row
from recipeasy.domain.search import SearchText, match_expression, normalise
from recipeasy.domain.variant import Variant

# ---- normalisation ----


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('Crème brûlée', 'creme brulee'),  # accents dropped, lower case
        ('CRÈME', 'creme'),
        ('Crème', 'creme'),  # a decomposed accent too
        ('Straße', 'strasse'),  # casefold, not lower()
        ('ﬁg', 'fig'),  # the ligature unfolds (compatibility form)
        ('İstanbul', 'istanbul'),  # casefolding İ adds a combining dot, dropped too
        ('choco­late', 'chocolate'),  # a soft hyphen pasted from the web does not split the word
        ('עוּגַת שׁוֹקוֹלָד', 'עוגת שוקולד'),  # niqqud (vowel points, shin dot) dropped
        ('בְּרֵאשִׁ֖ית', 'בראשית'),  # a cantillation mark too
        ('עוגת שוקולד', 'עוגת שוקולד'),  # plain Hebrew unchanged
        ('', ''),
    ],
)
def test_normalise_drops_marks_and_case(text, expected):
    assert normalise(text) == expected


# ---- the query ----


@pytest.mark.parametrize(
    ('query', 'expected'),
    [
        ('choc', '"choc"*'),
        ('  Crème   BRÛLÉE ', '"creme"* "brulee"*'),  # every term must match, each as a prefix
        ('שׁוֹקוֹ', '"שוקו"*'),
        ('half-and-half', '"half"* "and"* "half"*'),  # split where the index splits words
        ('250g', '"250g"*'),
    ],
)
def test_each_term_is_quoted_and_matched_as_a_prefix(query, expected):
    assert match_expression(query) == expected


@pytest.mark.parametrize('query', ['', '   ', '"', '""', 'NEAR(', '-', '*', '(', ')', ':', '^', '"x', 'a" OR "b'])
def test_raw_input_never_reaches_the_index_syntax(query):
    # Quotes, operators and brackets are not word characters: they never appear in the expression, so FTS5
    # syntax cannot be typed in. With no word left there is nothing to match on.
    expression = match_expression(query)
    if expression is not None:
        assert '(' not in expression and ':' not in expression and '^' not in expression
        assert all(part.startswith('"') and part.endswith('"*') for part in expression.split(' '))


def test_operators_typed_as_words_are_quoted_terms():
    # NEAR, OR, AND and NOT are only operators unquoted; quoted they are ordinary words to look for.
    assert match_expression('NEAR(') == '"near"*'
    assert match_expression('a" OR "b') == '"a"* "or"* "b"*'
    assert match_expression('-x') == '"x"*'
    assert match_expression('"') is None
    assert match_expression('') is None


# ---- what a row indexes ----


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


HAZELNUT, BUTTER, SUGAR, COCOA = uid(1), uid(2), uid(3), uid(4)
CREAM, CAKE, MOUSSE = uid(11), uid(12), uid(13)
CAKE_TAG, PARTY_TAG = uid(21), uid(22)
TAGS = {CAKE_TAG: Tag(CAKE_TAG, 'Gâteau', 'type'), PARTY_TAG: Tag(PARTY_TAG, 'Party', 'occasion')}
INGREDIENTS = {
    HAZELNUT: Ingredient(HAZELNUT, 'Hazelnuts', aliases=('Filberts', 'Cobnuts')),
    BUTTER: Ingredient(BUTTER, 'Butter'),
    SUGAR: Ingredient(SUGAR, 'Icing sugar', aliases=('Powdered sugar',)),
}


def line(n: int, ingredient_id=None, sub_recipe_id=None) -> IngredientLine:
    return IngredientLine(
        id=uid(100 + n),
        position=n,
        quantity=1,
        unit='g' if ingredient_id else 'x',
        ingredient_id=ingredient_id,
        sub_recipe_id=sub_recipe_id,
    )


def step(n: int, text: str) -> Step:
    return Step(id=uid(200 + n), position=n, text=text)


PRALINE_CREAM = Recipe(
    id=CREAM,
    title='Praliné cream',
    lines=(line(0, BUTTER), line(1, SUGAR), line(2, HAZELNUT)),
    steps=(step(0, 'Toast the hazelnuts.'),),
    notes='Keeps a week.',
    tags=(TAGS[PARTY_TAG],),
)
LAYER_CAKE = Recipe(
    id=CAKE,
    title='Layer cake',
    description='A tall birthday cake.',
    lines=(line(3, sub_recipe_id=CREAM), line(4, COCOA)),  # cocoa is not in the catalogue
    steps=(step(1, 'Bake the layers.'), step(2, 'Fill with the cream.')),
    notes='Chill before slicing.',
    tags=(TAGS[CAKE_TAG],),
)
RECIPES = {r.id: r for r in (PRALINE_CREAM, LAYER_CAKE)}
LIBRARY = Library(recipe=RECIPES.get, variant=lambda _: None, ingredient=INGREDIENTS.get, tags=TAGS, variant_bases={})


def search_text(tree, variant_name) -> SearchText:
    return resolved_row(tree, variant_name=variant_name, ingredient=INGREDIENTS.get, kitniyot=True).search


def test_a_row_indexes_its_own_text_and_its_sub_recipes_ingredients_and_titles():
    text = search_text(resolve(LAYER_CAKE, None, LIBRARY), None)
    assert text == SearchText(
        title='layer cake',
        tags='gateau',  # the cake's own; the cream's Party tag does not pass up
        # The cream's title, then its ingredients each with its aliases; cocoa has no catalogue entry, so no name.
        ingredients='praline cream\nbutter\nicing sugar\npowdered sugar\nhazelnuts\nfilberts\ncobnuts',
        notes='a tall birthday cake.\nchill before slicing.',
        steps='bake the layers.\nfill with the cream.',  # its own steps; the cream's stay with the cream's row
    )


def test_a_variant_indexes_its_name_and_its_patched_steps_and_tags():
    variant = Variant(
        id=uid(31),
        base_recipe_id=CAKE,
        name='Café',
        operations=(
            ReplaceStep(op='replace_step', step_id=uid(202), step=StepBody(text='Fill with espresso cream.')),
            AddTag(op='add_tag', tag_id=PARTY_TAG),
        ),
    )
    text = search_text(resolve(LAYER_CAKE, variant, LIBRARY), 'Café')
    assert text == SearchText(
        title='layer cake\ncafe',
        tags='gateau\nparty',
        ingredients='praline cream\nbutter\nicing sugar\npowdered sugar\nhazelnuts\nfilberts\ncobnuts',
        notes='a tall birthday cake.\nchill before slicing.',
        steps='bake the layers.\nfill with espresso cream.',
    )


def test_a_row_with_nothing_but_a_title_indexes_only_it():
    bare = Recipe(id=MOUSSE, title='Mousse')
    assert search_text(resolve(bare, None, LIBRARY), None) == SearchText(
        title='mousse', tags='', ingredients='', notes='', steps=''
    )


def test_a_problem_row_indexes_only_its_names():
    unreadable = problem_row(CAKE, uid(31), title='Layer cake', variant_name='Café', problem='unreadable')
    assert unreadable.search == SearchText(title='layer cake\ncafe', tags='', ingredients='', notes='', steps='')
    assert problem_row(CAKE, None, title='Layer cake', variant_name=None, problem='unresolvable').search == SearchText(
        title='layer cake', tags='', ingredients='', notes='', steps=''
    )
