"""Matching a parsed ingredient name to the catalogue (#43), against an invented catalogue.

Every expected score is worked out by hand from the trigram rule: a name's words, each padded as `"  word "`,
give their three-letter windows (a word of n letters gives n + 1); the score is twice the trigrams shared over
the sum of both counts (Dice), rounded to two places.
"""

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.draft import validate_draft
from recipeasy.domain.ingredient_matching import (
    Candidate,
    CatalogueEntry,
    IngredientIndex,
    IngredientMatch,
    match_draft,
)
from recipeasy.domain.ingredient_parser import Confidence

HIGH, MEDIUM, LOW = Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW


def _id(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


EGG, YOLK, TOMATO, RASPBERRY, CHERRIES, BAY_LEAF = _id(1), _id(2), _id(3), _id(4), _id(5), _id(6)
BUTTER, SALTED_BUTTER, CREME_FRAICHE, AP_FLOUR, BREAD_FLOUR, CAKE_FLOUR = (
    _id(7),
    _id(8),
    _id(9),
    _id(10),
    _id(11),
    _id(12),
)
ICING_SUGAR, PATE, PATE_PASTRY, WALNUTS, BASIL, FRESH_THYME, THYME = (_id(n) for n in range(13, 20))
GREEN, GREENS = _id(20), _id(21)

CATALOGUE = [
    CatalogueEntry(EGG, 'Egg', ('whole egg',)),
    CatalogueEntry(YOLK, 'Egg yolk'),
    CatalogueEntry(TOMATO, 'Tomato'),
    CatalogueEntry(RASPBERRY, 'Raspberry'),
    CatalogueEntry(CHERRIES, 'Cherries'),
    CatalogueEntry(BAY_LEAF, 'Bay leaf'),
    CatalogueEntry(BUTTER, 'Butter', ('unsalted butter',)),
    CatalogueEntry(SALTED_BUTTER, 'Salted butter'),
    CatalogueEntry(CREME_FRAICHE, 'Crème fraîche'),
    CatalogueEntry(AP_FLOUR, 'All-purpose flour', ('plain flour',)),
    CatalogueEntry(BREAD_FLOUR, 'Bread flour'),
    CatalogueEntry(CAKE_FLOUR, 'Cake flour'),
    CatalogueEntry(ICING_SUGAR, "Confectioners' sugar", ('icing sugar',)),
    CatalogueEntry(PATE, 'Pâté'),
    CatalogueEntry(PATE_PASTRY, 'Pâte'),
    CatalogueEntry(WALNUTS, 'Walnuts', ('walnut',)),
    CatalogueEntry(BASIL, 'Basil'),
    CatalogueEntry(FRESH_THYME, 'Fresh thyme'),
    CatalogueEntry(THYME, 'Thyme'),
    CatalogueEntry(GREEN, 'Green'),
    CatalogueEntry(GREENS, 'Greens'),
]


@pytest.fixture(scope='module')
def index():
    return IngredientIndex(CATALOGUE)


def matched(ingredient_id: str, confidence: Confidence = HIGH) -> IngredientMatch:
    return IngredientMatch(ingredient_id, confidence, (), None)


# ---- matches ----


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        pytest.param('Egg', EGG, id='the name'),
        pytest.param('whole egg', EGG, id='an alias'),
        pytest.param('  EGG ', EGG, id='case and spacing'),
        pytest.param('icing sugar', ICING_SUGAR, id='an alias of another name'),
        pytest.param('unsalted butter', BUTTER, id='unsalted is an alias of butter'),
        pytest.param('salted butter', SALTED_BUTTER, id='salted butter is its own ingredient'),
        pytest.param('fresh thyme', FRESH_THYME, id='fresh thyme is its own ingredient'),
        pytest.param('thyme', THYME, id='thyme is not fresh thyme'),
        pytest.param('greens', GREENS, id='an exact name beats the singular of it'),
        pytest.param('green', GREEN, id='and the other way'),
    ],
)
def test_a_name_or_alias_matches_with_high_confidence(index, name, expected):
    assert index.match(name) == matched(expected)


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        pytest.param('eggs', EGG, id='eggs'),
        pytest.param('egg yolks', YOLK, id='the last word of two'),
        pytest.param('tomatoes', TOMATO, id='-oes'),
        pytest.param('raspberries', RASPBERRY, id='-ies'),
        pytest.param('cherry', CHERRIES, id='a singular of a plural name'),
        pytest.param('bay leaves', BAY_LEAF, id='-ves'),
        pytest.param('whole eggs', EGG, id='the plural of an alias'),
        pytest.param('CRÈME-FRAÎCHE', CREME_FRAICHE, id='a hyphen for a space'),
        pytest.param('confectioners sugar', ICING_SUGAR, id='without the apostrophe'),
        pytest.param('Confectioner’s sugar', ICING_SUGAR, id='a curly apostrophe, elsewhere'),
        pytest.param('all purpose flour', AP_FLOUR, id='a space for a hyphen'),
    ],
)
def test_plurals_accents_and_punctuation_match_with_high_confidence(index, name, expected):
    assert index.match(name) == matched(expected)


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        pytest.param('ripe tomatoes', TOMATO, id='ripe'),
        pytest.param('large eggs', EGG, id='a size, and a plural'),
        pytest.param('softened butter', BUTTER, id='a preparation'),
        pytest.param('melted unsalted butter', BUTTER, id='unsalted kept: it is in the alias'),
        pytest.param('melted salted butter', SALTED_BUTTER, id='salted kept: it is in the name'),
        pytest.param('chopped fresh thyme', FRESH_THYME, id='a preparation dropped, fresh kept'),
        pytest.param('finely chopped walnuts', WALNUTS, id='two preparation words'),
    ],
)
def test_a_name_matching_once_harmless_modifiers_are_dropped_is_medium(index, name, expected):
    assert index.match(name) == matched(expected, MEDIUM)


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        pytest.param('creme fraiche', CREME_FRAICHE, id='accents dropped from the name'),
        pytest.param('Creme-Fraiche', CREME_FRAICHE, id='and punctuation'),
    ],
)
def test_a_name_matching_only_without_accents_is_medium(index, name, expected):
    # "rose" may well not be "Rosé": the cook confirms.
    assert index.match(name) == matched(expected, MEDIUM)


# ---- never claimed ----


def test_a_name_two_ingredients_share_once_folded_is_not_matched_but_both_are_offered(index):
    # "pate" is both "Pâté" and "Pâte" without accents: which one the page meant is the cook's to say.
    assert index.match('pate') == IngredientMatch(None, LOW, (Candidate(PATE_PASTRY, 1.0), Candidate(PATE, 1.0)), None)


def test_a_name_that_is_only_similar_is_never_matched_only_suggested(index):
    # "basel" against "basil": 6 trigrams each, 3 shared ("  b", " ba", "bas"): 6 / 12 = 0.5.
    assert index.match('basel') == IngredientMatch(None, LOW, (Candidate(BASIL, 0.5),), 'Basel')


def test_suggestions_are_the_best_score_of_each_ingredient_best_first(index):
    # "flour" has 6 trigrams, all in each of these. "cake flour" 5 + 6 = 11: 12 / 17 = 0.71. "plain flour" (an
    # alias) 6 + 6: 12 / 18 = 0.67, better than "all-purpose flour" itself (4 + 8 + 6 = 18: 12 / 24 = 0.5).
    # "bread flour" 6 + 6: 0.67. A tie is ordered by name.
    assert index.match('flour') == IngredientMatch(
        None,
        LOW,
        (Candidate(CAKE_FLOUR, 0.71), Candidate(AP_FLOUR, 0.67), Candidate(BREAD_FLOUR, 0.67)),
        'Flour',
    )


def test_fresh_is_never_dropped(index):
    # Fresh pasta and fresh yeast are other products than dried: "fresh basil" only suggests Basil. "fresh basil"
    # 6 + 6 = 12 trigrams: Basil shares its 6, 12 / 18 = 0.67; "fresh thyme" shares "fresh", 12 / 24 = 0.5.
    assert index.match('fresh basil') == IngredientMatch(
        None, LOW, (Candidate(BASIL, 0.67), Candidate(FRESH_THYME, 0.5)), 'Fresh basil'
    )


def test_a_proposed_name_is_never_longer_than_a_draft_name(index):
    # "ß" capitalises to "SS": 200 characters would become 201.
    name = 'ß' + 'q' * 199
    assert index.match(name).new_ingredient_name == 'SS' + 'q' * 198


def test_a_word_that_changes_the_ingredient_is_not_dropped(index):
    # "ground walnuts" is not walnuts. Its 7 + 8 = 15 trigrams share 8 with "walnuts": 16 / 23 = 0.70 (and 6 of
    # the alias "walnut"'s 7: 12 / 22 = 0.55).
    assert index.match('ground walnuts') == IngredientMatch(None, LOW, (Candidate(WALNUTS, 0.7),), 'Ground walnuts')


def test_an_unknown_name_proposes_a_new_ingredient_without_its_modifiers(index):
    assert index.match('dragonfruit') == IngredientMatch(None, LOW, (), 'Dragonfruit')
    assert index.match('finely-chopped dragonfruit, ') == IngredientMatch(None, LOW, (), 'Dragonfruit')
    assert index.match('chopped') == IngredientMatch(None, LOW, (), 'Chopped')  # nothing but modifiers


@pytest.mark.parametrize(
    ('name', 'proposed'),
    [
        # How much, left on the name by a line the parser could not read whole (#384): never part of a new name.
        ('Heaped tbsp glimmer sugar', 'Glimmer sugar'),
        ('heaping tablespoons glimmer sugar', 'Glimmer sugar'),
        ('a heaped tablespoon of glimmer sugar', 'Glimmer sugar'),
        ('1 rounded tsp zorble powder', 'Zorble powder'),
        ('scant ½ cup zorble milk', 'Zorble milk'),
        ('2 x 400 g tins of coconut milk', 'Coconut milk'),
        ('2x400g tins coconut milk', 'Coconut milk'),
        ('1 1/2 fl oz zorble syrup', 'Zorble syrup'),
        ('200g zorble flakes', 'Zorble flakes'),
        ('3 cloves black garlic', 'Black garlic'),
        ('tbsp. glimmer sugar', 'Glimmer sugar'),  # a spoon is never a food's first word
        # A unit in the plural is a measure, not a food's first word: its number was lost.
        ('Cups zorble butter', 'Zorble butter'),
        ('Grams zorble flour', 'Zorble flour'),
        ('Ounces zorble cheese', 'Zorble cheese'),
        ('Tablespoons zorble sugar', 'Zorble sugar'),
        ('כוסות קמח זורבל', 'קמח זורבל'),
        # A bracketed amount, anywhere.
        ('(400 g) coconut cream', 'Coconut cream'),
        ('coconut cream (about 400 ml)', 'Coconut cream'),
        ('zorble [2 cups] flour', 'Zorble flour'),
        # Hebrew: "a heaped spoon of sugar", "level spoon", "2 cups of zorble flour".
        ('כף גדושה זורבל', 'זורבל'),
        ('גדושה זורבל', 'זורבל'),
        ('כפית שטוחה זורבל', 'זורבל'),
        ('2 כוסות של קמח זורבל', 'קמח זורבל'),
        ('כף מחוקה זורבל', 'זורבל'),  # level
        ('2 כוסות גדושות זורבל', 'זורבל'),  # heaped cups
        ('גדוש זורבל', 'זורבל'),  # heaped, masculine, its cup already read
        # A container after a bracketed amount, as after a number.
        ('(15-ounce) cans zorble beans', 'Zorble beans'),
        ('(14 oz) (15 oz) can zorble beans', 'Zorble beans'),
    ],
)
def test_a_proposed_name_drops_how_much(index, name, proposed):
    assert index.match(name).new_ingredient_name == proposed


@pytest.mark.parametrize(
    ('name', 'proposed'),
    [
        # A unit's word with no amount before it may be the food's own: gram flour, pound cake, cup cakes.
        ('gram flour', 'Gram flour'),
        ('pound cake crumbs', 'Pound cake crumbs'),
        ('cup cakes', 'Cup cakes'),
        ('00 flour', '00 flour'),  # a grade of flour, not an amount
        ('5-spice zorble', '5-spice zorble'),
        ('80/20 ground zorble', '80/20 ground zorble'),  # a ratio of the product, not an amount
        ('T55 zorble flour', 'T55 zorble flour'),
        ('7up', '7up'),
        # A count that is the ingredient stays (3 egg yolks), and so does a bracket with no amount in it.
        ('3 egg yolks', 'Egg yolks'),
        ('6 whole zorbles', 'Whole zorbles'),
        ('zorble (optional)', 'Zorble (optional)'),
        # Nothing left once the amount is dropped: the name as written, as for nothing but modifiers.
        ('2 tbsp', '2 tbsp'),
        ('level best zorble sauce', 'Level best zorble sauce'),  # "level" without a measure after it
    ],
)
def test_a_proposed_name_keeps_what_may_be_the_food(index, name, proposed):
    assert index.match(name).new_ingredient_name == proposed


@pytest.mark.parametrize('name', ['', '   ', '​', '!!', '"\'-'])
def test_a_blank_name_matches_nothing_and_proposes_nothing(index, name):
    assert index.match(name) == IngredientMatch(None, LOW, (), None)


def test_an_empty_catalogue_matches_nothing():
    assert IngredientIndex([]).match('eggs') == IngredientMatch(None, LOW, (), 'Eggs')


# ---- hostile names ----


def test_a_name_longer_than_a_draft_name_is_not_read():
    long = 'egg ' * 100
    assert IngredientIndex(CATALOGUE).match(long) == IngredientMatch(None, LOW, (), None)


def test_a_short_name_that_unfolds_past_twice_a_draft_name_is_not_read():
    # U+FDFA is one character that NFKC spells as 18: 30 of them fold to 30 * 18 + 29 spaces, past 400.
    assert IngredientIndex(CATALOGUE).match('\ufdfa' * 30) == IngredientMatch(None, LOW, (), None)


def test_controls_and_invisible_characters_do_not_hide_a_match(index):
    assert index.match('eg​gs­') == matched(EGG)


def test_matching_a_full_hostile_draft_against_a_large_catalogue_is_fast():
    # 2 000 invented ingredients with two aliases each, and 500 distinct 200-character names, each made of
    # trigrams the catalogue is full of: the most work a draft can ask for.
    catalogue = [
        CatalogueEntry(_id(n), f'ingredient {n} flour', (f'alias {n} sugar', f'other {n} butter')) for n in range(2000)
    ]
    names = [(f'{n} flour sugar butter ' * 20)[:200] for n in range(500)]
    with cpu_time_under(10):
        index = IngredientIndex(catalogue)
        results = [index.match(name) for name in names]
    assert all(result.ingredient_id is None for result in results)
    assert all(len(result.candidates) <= 5 for result in results)


# ---- the draft ----


def line(text: str, name: str | None, **parts) -> dict:
    return {'text': text, 'name': name} | parts


def test_a_draft_gets_its_matches_and_still_validates(index):
    draft = validate_draft(
        {
            'lines': [
                line('3 large eggs', 'eggs', item_size='l'),
                line('50 g softened butter', 'softened butter'),
                line('200 g flour', 'flour'),
                line('1 ½ cups (180 g) basil', 'basil', confidence={'name': 'medium'}),
                line('a little of this', None, status='unparsed'),
                line('2 x sponge', 'sponge', sub_recipe_id=PATE),
                line('1 pat butter', 'butter', ingredient_id=SALTED_BUTTER),
            ]
        }
    )
    lines = validate_draft(match_draft(draft, index))['lines']
    keys = ('ingredient_id', 'candidates', 'new_ingredient_name', 'confidence')
    assert [{key: entry[key] for key in keys} for entry in lines] == [
        {'ingredient_id': EGG, 'candidates': [], 'new_ingredient_name': None, 'confidence': {}},
        {
            'ingredient_id': BUTTER,
            'candidates': [],
            'new_ingredient_name': None,
            'confidence': {'ingredient': 'medium'},
        },
        {
            'ingredient_id': None,
            'candidates': [
                {'ingredient_id': CAKE_FLOUR, 'score': 0.71},
                {'ingredient_id': AP_FLOUR, 'score': 0.67},
                {'ingredient_id': BREAD_FLOUR, 'score': 0.67},
            ],
            'new_ingredient_name': 'Flour',
            'confidence': {'ingredient': 'low'},
        },
        # A name read with an assumption makes the match no surer than it.
        {
            'ingredient_id': BASIL,
            'candidates': [],
            'new_ingredient_name': None,
            'confidence': {'name': 'medium', 'ingredient': 'medium'},
        },
        # Unparsed, a sub-recipe, and an ingredient already chosen are left as they are.
        {'ingredient_id': None, 'candidates': [], 'new_ingredient_name': None, 'confidence': {}},
        {'ingredient_id': None, 'candidates': [], 'new_ingredient_name': None, 'confidence': {}},
        {'ingredient_id': SALTED_BUTTER, 'candidates': [], 'new_ingredient_name': None, 'confidence': {}},
    ]
    # Nothing else on a line changes.
    assert lines[0]['item_size'] == 'l' and lines[0]['name'] == 'eggs' and lines[0]['text'] == '3 large eggs'


# ---- stored plurals (#124) ----

LOAF, EGG_HE, KNIFE = _id(90), _id(91), _id(92)


def test_a_stored_plural_matches_as_its_ingredient_with_high_confidence():
    # "loaves of bread" ends in "bread": no English rule reads it back, only the stored plural does.
    plain = IngredientIndex([CatalogueEntry(LOAF, 'Loaf of bread')])
    assert plain.match('loaves of bread').ingredient_id is None
    stored = IngredientIndex(
        [
            CatalogueEntry(LOAF, 'Loaf of bread', plural_name='Loaves of bread'),
            CatalogueEntry(EGG_HE, 'ביצה', plural_name='ביצים'),
        ]
    )
    assert stored.match('Loaves of bread') == IngredientMatch(LOAF, HIGH, (), None)
    assert stored.match('loaves  of bread,') == IngredientMatch(LOAF, HIGH, (), None)
    assert stored.match('ביצים') == IngredientMatch(EGG_HE, HIGH, (), None)
    assert stored.match('loaf of bread') == IngredientMatch(LOAF, HIGH, (), None)


def test_plurals_are_read_back_by_the_rules_the_view_writes_them_with():
    # inflection's irregulars: "knives" is not "knive" + s, nor read as anything by the suffix rules alone.
    index = IngredientIndex([CatalogueEntry(KNIFE, 'Palette knife')])
    assert index.match('palette knives') == IngredientMatch(KNIFE, HIGH, (), None)


# ---- Hebrew plurals folded (#179) ----

APPLE_HE, LEMON_HE, TOMATO_HE, TEA_HE, STRAWBERRY_HE, WATER_HE, OLIVE_HE, OLIVES_PICKLED = (
    _id(n) for n in range(93, 101)
)
MASH_HE, FRUIT_HE, MATZO_A, MATZO_B = (_id(n) for n in range(101, 105))


def test_a_hebrew_plural_matches_its_singular_and_the_other_way_round_for_the_cook_to_check():
    # Worked by hand: תפוחים less ים is תפוח; לימונים less ים is לימונ, final ן; עגבניות less ות, plus ה.
    # Medium, not high: a rule this blunt can turn an irregular plural into another word (#179 review).
    index = IngredientIndex(
        [
            CatalogueEntry(APPLE_HE, 'תפוח'),
            CatalogueEntry(LEMON_HE, 'לימון'),
            CatalogueEntry(TOMATO_HE, 'עגבניה'),
            CatalogueEntry(OLIVE_HE, 'זיתים'),  # a catalogue name in the plural folds too
        ]
    )
    assert index.match('תפוחים') == IngredientMatch(APPLE_HE, MEDIUM, (), None)
    assert index.match('לימונים') == IngredientMatch(LEMON_HE, MEDIUM, (), None)
    assert index.match('עגבניות') == IngredientMatch(TOMATO_HE, MEDIUM, (), None)
    assert index.match('זית') == IngredientMatch(OLIVE_HE, MEDIUM, (), None)
    assert index.match('תפוח') == IngredientMatch(APPLE_HE, HIGH, (), None)  # its own name: still high
    # Only the last word folds, as in English: "מיץ לימונים" is "מיץ לימון", not a lemon.
    assert index.match('מיץ לימונים').ingredient_id is None


def test_a_hebrew_false_friend_is_never_folded_into_a_match():
    # תות (strawberry) ends in ות but is singular: folding it would make it תה (tea). Three letters: not folded.
    # מים (water) would lose most of itself.
    index = IngredientIndex(
        [CatalogueEntry(TEA_HE, 'תה'), CatalogueEntry(STRAWBERRY_HE, 'תות'), CatalogueEntry(WATER_HE, 'מים')]
    )
    assert index.match('תות') == IngredientMatch(STRAWBERRY_HE, HIGH, (), None)
    assert index.match('תותים') == IngredientMatch(STRAWBERRY_HE, MEDIUM, (), None)
    assert index.match('מים') == IngredientMatch(WATER_HE, HIGH, (), None)
    assert index.match('מ').ingredient_id is None


def test_a_hebrew_word_whose_folded_and_unfolded_forms_name_two_ingredients_is_not_matched():
    # The catalogue has זית (olive) and, as an ingredient of its own, זיתים (pickled olives, by its name).
    # "זיתים" is one by its name and the other once folded: which the page meant is the cook's to say (rule 7).
    index = IngredientIndex([CatalogueEntry(OLIVE_HE, 'זית'), CatalogueEntry(OLIVES_PICKLED, 'זיתים')])
    found = index.match('זיתים')
    assert found.ingredient_id is None
    assert {c.ingredient_id for c in found.candidates} == {OLIVE_HE, OLIVES_PICKLED}
    # And the singular, which the plural ingredient's name also folds to.
    assert index.match('זית').ingredient_id is None


def test_a_known_irregular_plural_is_not_folded_into_another_word():
    # פירות is fruit (plural of פרי); the ות rule would read it as פירה, mashed potatoes.
    index = IngredientIndex([CatalogueEntry(MASH_HE, 'פירה'), CatalogueEntry(FRUIT_HE, 'פרי', plural_name='פירות')])
    assert index.match('פירות') == IngredientMatch(FRUIT_HE, HIGH, (), None)
    assert index.match('פירה') == IngredientMatch(MASH_HE, HIGH, (), None)
    assert IngredientIndex([CatalogueEntry(MASH_HE, 'פירה')]).match('פירות').ingredient_id is None


def test_hebrew_names_differing_only_in_punctuation_are_not_tied_by_the_plural_check():
    # Only a Hebrew fold joins names in the check, not punctuation: each exact name is its own (#179 review).
    index = IngredientIndex([CatalogueEntry(MATZO_A, 'קמח-מצה'), CatalogueEntry(MATZO_B, 'קמח מצה')])
    assert index.match('קמח-מצה') == IngredientMatch(MATZO_A, HIGH, (), None)
    assert index.match('קמח מצה') == IngredientMatch(MATZO_B, HIGH, (), None)


def test_a_hebrew_name_spelled_like_one_ingredient_and_folding_to_another_is_not_matched():
    # "זיתים," is זיתים by spelling (tier 2) and זית once folded: two ingredients, so neither.
    index = IngredientIndex([CatalogueEntry(OLIVE_HE, 'זית'), CatalogueEntry(OLIVES_PICKLED, 'זיתים')])
    found = index.match('זיתים,')
    assert found.ingredient_id is None
    assert {c.ingredient_id for c in found.candidates} == {OLIVE_HE, OLIVES_PICKLED}


def test_a_stored_hebrew_plural_still_matches_as_stored():
    # A stored plural (#124) covers the irregular ones: ביצה/ביצים folds to ביצ (final ץ), no word, harmless.
    index = IngredientIndex([CatalogueEntry(EGG_HE, 'ביצה', plural_name='ביצים')])
    assert index.match('ביצים') == IngredientMatch(EGG_HE, HIGH, (), None)
    assert index.match('ביצה') == IngredientMatch(EGG_HE, HIGH, (), None)
