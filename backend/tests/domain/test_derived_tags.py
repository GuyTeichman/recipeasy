"""Derived diet and allergen tags (#35), worked out by hand from the design doc's tables.

Each ingredient is a set of recorded flags; a flag left out is unknown. `clean(...)` is an ingredient
with every flag recorded *no* except the ones named, which are *yes*: so a row's expected value
follows from the named flags alone. Expected values come from the design doc's "Fails when" column,
not from the code.
"""

from itertools import product

import pytest

from recipeasy.domain.derived_tags import (
    FLAG_KEYS,
    STRICTNESS_CHAINS,
    TAG_KEYS,
    DerivedTags,
    FlaggedIngredient,
    TagValue,
    derive,
    tag_definitions,
)


def clean(*yes: str, optional: bool = False) -> FlaggedIngredient:
    """An ingredient with every flag recorded: the named ones yes, every other no."""
    return FlaggedIngredient({key: key in yes for key in FLAG_KEYS}, optional=optional)


def partly(optional: bool = False, **flags: bool) -> FlaggedIngredient:
    """An ingredient with only these flags recorded; the rest are unknown."""
    return FlaggedIngredient(flags, optional=optional)


def values(tags: DerivedTags) -> dict[str, str]:
    return {key: found.value for key, found in tags.tags.items()}


ALL_TAGS = (
    'vegetarian',
    'pescatarian',
    'vegan',
    'gluten_free',
    'dairy_free',
    'egg_free',
    'peanut_free',
    'tree_nut_free',
    'soy_free',
    'sesame_free',
    'fish_free',
    'shellfish_free',
    'alcohol_free',
    'kosher',
    'kosher_for_passover',
    'halal',
)


def test_the_seventeen_flags_and_sixteen_tags_of_the_design_doc():
    assert FLAG_KEYS == (
        'meat',
        'fish',
        'shellfish',
        'slaughter_byproduct',
        'animal_derived',
        'dairy',
        'egg',
        'gluten',
        'peanut',
        'tree_nut',
        'soy',
        'sesame',
        'alcohol',
        'not_kosher',
        'not_halal',
        'chametz',
        'kitniyot',
    )
    assert TAG_KEYS == ALL_TAGS


def test_an_ingredient_with_every_flag_no_is_yes_for_every_tag_and_parve():
    derived = derive([clean()], kitniyot=True)
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'yes')
    assert all(not found.optional_only for found in derived.tags.values())
    assert derived.kosher_label == 'parve'


# Each row: the tag, the ingredients (each a tuple of its yes flags, every other flag recorded no), and
# the value the design doc's "Fails when" column gives. Kitniyot setting on.
TABLE = [
    # Vegetarian: fails on meat, fish, shellfish, slaughter_byproduct.
    ('vegetarian', [('meat', 'animal_derived')], 'no'),
    ('vegetarian', [('fish', 'animal_derived')], 'no'),
    ('vegetarian', [('shellfish', 'animal_derived')], 'no'),
    ('vegetarian', [('slaughter_byproduct', 'animal_derived')], 'no'),
    ('vegetarian', [('dairy', 'animal_derived')], 'yes'),
    ('vegetarian', [('egg', 'animal_derived')], 'yes'),
    ('vegetarian', [('animal_derived',)], 'yes'),  # honey
    # Pescatarian: fails on meat, slaughter_byproduct only.
    ('pescatarian', [('meat', 'animal_derived')], 'no'),
    ('pescatarian', [('slaughter_byproduct', 'animal_derived')], 'no'),
    ('pescatarian', [('fish', 'animal_derived')], 'yes'),
    ('pescatarian', [('shellfish', 'animal_derived')], 'yes'),
    ('pescatarian', [('dairy', 'animal_derived')], 'yes'),
    # Vegan: fails on animal_derived and the six flags that imply it.
    ('vegan', [('animal_derived',)], 'no'),
    ('vegan', [('meat', 'animal_derived')], 'no'),
    ('vegan', [('dairy',)], 'no'),  # a stale animal_derived = no next to dairy still fails
    ('vegan', [('egg',)], 'no'),
    ('vegan', [('fish',)], 'no'),
    ('vegan', [('shellfish',)], 'no'),
    ('vegan', [('slaughter_byproduct',)], 'no'),
    ('vegan', [('meat',)], 'no'),
    ('vegan', [('alcohol',), ('gluten', 'chametz')], 'yes'),
    # The "free" tags: fail on their own flag only.
    ('gluten_free', [('gluten', 'chametz')], 'no'),
    ('gluten_free', [('chametz',)], 'yes'),
    ('dairy_free', [('dairy', 'animal_derived')], 'no'),
    ('dairy_free', [('egg', 'animal_derived')], 'yes'),
    ('egg_free', [('egg', 'animal_derived')], 'no'),
    ('egg_free', [('dairy', 'animal_derived')], 'yes'),
    ('peanut_free', [('peanut', 'kitniyot')], 'no'),
    ('peanut_free', [('tree_nut',)], 'yes'),
    ('tree_nut_free', [('tree_nut',)], 'no'),
    ('tree_nut_free', [('peanut',)], 'yes'),
    ('soy_free', [('soy', 'kitniyot')], 'no'),
    ('soy_free', [('kitniyot',)], 'yes'),
    ('sesame_free', [('sesame',)], 'no'),
    ('sesame_free', [('tree_nut',)], 'yes'),
    ('fish_free', [('fish', 'animal_derived')], 'no'),
    ('fish_free', [('shellfish', 'animal_derived')], 'yes'),
    ('shellfish_free', [('shellfish', 'animal_derived')], 'no'),
    ('shellfish_free', [('fish', 'animal_derived')], 'yes'),
    ('alcohol_free', [('alcohol',)], 'no'),
    ('alcohol_free', [('not_halal',)], 'yes'),
    # Kosher: not_kosher or shellfish, or meat with dairy, or meat with fish (on different ingredients).
    ('kosher', [('not_kosher',)], 'no'),
    ('kosher', [('shellfish', 'animal_derived')], 'no'),
    ('kosher', [('meat', 'animal_derived'), ('dairy', 'animal_derived')], 'no'),
    ('kosher', [('meat', 'animal_derived'), ('fish', 'animal_derived')], 'no'),
    ('kosher', [('meat', 'animal_derived')], 'yes'),
    ('kosher', [('dairy', 'animal_derived')], 'yes'),
    ('kosher', [('fish', 'animal_derived'), ('dairy', 'animal_derived')], 'yes'),
    ('kosher', [('fish', 'animal_derived'), ('egg', 'animal_derived')], 'yes'),
    ('kosher', [('alcohol',)], 'yes'),
    ('kosher', [('not_halal',)], 'yes'),
    # Kosher for Passover: Kosher's rules, plus chametz, plus kitniyot while the setting is on.
    ('kosher_for_passover', [('chametz',)], 'no'),
    ('kosher_for_passover', [('kitniyot',)], 'no'),
    ('kosher_for_passover', [('not_kosher',)], 'no'),
    ('kosher_for_passover', [('meat', 'animal_derived'), ('dairy', 'animal_derived')], 'no'),
    ('kosher_for_passover', [('meat', 'animal_derived')], 'yes'),
    ('kosher_for_passover', [('gluten',)], 'yes'),  # gluten alone is not chametz (the flags are classified directly)
    # Halal: not_halal or alcohol.
    ('halal', [('not_halal',)], 'no'),
    ('halal', [('alcohol',)], 'no'),
    ('halal', [('meat', 'animal_derived')], 'yes'),
    ('halal', [('not_kosher',)], 'yes'),
    ('halal', [('meat', 'animal_derived'), ('dairy', 'animal_derived')], 'yes'),
]


@pytest.mark.parametrize(('tag', 'ingredients', 'expected'), TABLE)
def test_each_tag_fails_exactly_on_its_rule(tag, ingredients, expected):
    derived = derive([clean(*yes) for yes in ingredients], kitniyot=True)
    assert derived.tags[tag] == TagValue(expected, optional_only=False)


# ---- unknown, never yes ----


def test_one_unclassified_ingredient_makes_every_unfailed_tag_unknown():
    mystery_spice = partly()
    derived = derive([clean(), mystery_spice], kitniyot=True)
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'unknown')
    assert derived.kosher_label == 'unknown'


def test_a_recorded_yes_still_gives_no_beside_an_unclassified_ingredient():
    butter = clean('dairy', 'animal_derived')
    derived = derive([butter, partly()], kitniyot=True)
    # Fails on butter's recorded dairy: vegan, dairy free. Every other tag: unknown, because of the spice.
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'unknown') | {'vegan': 'no', 'dairy_free': 'no'}
    # Dairy is recorded, but the spice's meat is not recorded no: not "dairy", unknown.
    assert derived.kosher_label == 'unknown'


def test_a_tag_needs_only_the_flags_it_reads_recorded():
    # The spice records only gluten (no) and alcohol (no): gluten free and alcohol free can read yes.
    spice = partly(gluten=False, alcohol=False)
    derived = derive([clean(), spice], kitniyot=True)
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'unknown') | {'gluten_free': 'yes', 'alcohol_free': 'yes'}


def test_vegan_yes_needs_all_seven_flags_recorded_no():
    # animal_derived recorded no, but egg unknown: not yes.
    almost = clean()
    flags = dict(almost.flags)
    del flags['egg']
    derived = derive([FlaggedIngredient(flags)], kitniyot=True)
    assert derived.tags['vegan'].value == 'unknown'
    assert derived.tags['vegetarian'].value == 'yes'  # reads no egg
    assert derived.tags['egg_free'].value == 'unknown'


def test_no_ingredients_is_unknown_for_every_tag():
    derived = derive([], kitniyot=True)
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'unknown')
    assert derived.kosher_label == 'unknown'


def test_an_incomplete_tree_caps_every_tag_at_unknown_but_keeps_a_recorded_no():
    # A sub-recipe with no lines: its contents are unknown, not empty.
    assert values(derive([clean()], kitniyot=True, complete=False)) == dict.fromkeys(ALL_TAGS, 'unknown')
    derived = derive([clean('dairy', 'animal_derived')], kitniyot=True, complete=False)
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'unknown') | {'vegan': 'no', 'dairy_free': 'no'}
    assert derived.kosher_label == 'unknown'  # "dairy" needs meat recorded no everywhere


# ---- optional lines ----


def test_a_tag_failing_only_on_an_optional_ingredient_is_no_with_optional_only():
    walnuts = clean('tree_nut', optional=True)
    derived = derive([clean(), walnuts], kitniyot=True)
    assert derived.tags['tree_nut_free'] == TagValue('no', optional_only=True)
    assert values(derived) == dict.fromkeys(ALL_TAGS, 'yes') | {'tree_nut_free': 'no'}
    assert sum(found.optional_only for found in derived.tags.values()) == 1


def test_a_tag_failing_on_a_required_ingredient_too_is_not_optional_only():
    derived = derive([clean('tree_nut'), clean('tree_nut', optional=True)], kitniyot=True)
    assert derived.tags['tree_nut_free'] == TagValue('no', optional_only=False)


def test_kosher_failing_only_with_the_optional_cheese_is_optional_only():
    brisket = clean('meat', 'animal_derived')
    cheese = clean('dairy', 'animal_derived', optional=True)
    derived = derive([brisket, cheese], kitniyot=True)
    assert derived.tags['kosher'] == TagValue('no', optional_only=True)
    assert derived.tags['kosher_for_passover'] == TagValue('no', optional_only=True)
    assert derived.tags['dairy_free'] == TagValue('no', optional_only=True)
    assert derived.tags['vegetarian'] == TagValue('no', optional_only=False)  # the brisket is required
    assert derived.kosher_label == 'meat_and_dairy'  # optional lines count


# ---- kitniyot ----


def test_cornstarch_is_not_kosher_for_passover_while_the_kitniyot_setting_is_on():
    cornstarch = clean('kitniyot')
    assert derive([cornstarch], kitniyot=True).tags['kosher_for_passover'].value == 'no'
    assert derive([cornstarch], kitniyot=False).tags['kosher_for_passover'].value == 'yes'


def test_with_the_setting_off_kitniyot_is_not_read():
    flags = {key: False for key in FLAG_KEYS if key != 'kitniyot'}
    rice_flour = FlaggedIngredient(flags)  # kitniyot unknown
    assert derive([rice_flour], kitniyot=True).tags['kosher_for_passover'].value == 'unknown'
    assert derive([rice_flour], kitniyot=False).tags['kosher_for_passover'].value == 'yes'


# ---- meat / dairy / parve ----


@pytest.mark.parametrize(
    ('ingredients', 'label'),
    [
        ([clean('meat', 'animal_derived'), clean()], 'meat'),
        ([clean('dairy', 'animal_derived'), clean()], 'dairy'),
        ([clean('meat', 'animal_derived'), clean('dairy', 'animal_derived')], 'meat_and_dairy'),
        ([clean('fish', 'animal_derived'), clean('egg', 'animal_derived')], 'parve'),
        # Meat, with an ingredient whose dairy is unknown: might be meat and dairy.
        ([clean('meat', 'animal_derived'), partly(meat=False)], 'unknown'),
        # Meat and dairy rest on recorded facts alone.
        ([clean('meat', 'animal_derived'), clean('dairy', 'animal_derived'), partly()], 'meat_and_dairy'),
        ([clean(), partly(meat=False)], 'unknown'),
        ([clean(), partly(meat=False, dairy=False)], 'parve'),
    ],
)
def test_the_kosher_label(ingredients, label):
    assert derive(ingredients, kitniyot=True).kosher_label == label


# ---- definitions ----


def test_tag_definitions_list_what_each_tag_reads_and_which_assume_sourcing():
    on = {d.key: d for d in tag_definitions(kitniyot=True)}
    off = {d.key: d for d in tag_definitions(kitniyot=False)}
    assert tuple(on) == ALL_TAGS
    assert on['vegan'].reads == ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'animal_derived', 'dairy', 'egg')
    assert on['kosher'].reads == ('meat', 'fish', 'shellfish', 'dairy', 'not_kosher')
    assert on['kosher_for_passover'].reads == (
        'meat',
        'fish',
        'shellfish',
        'dairy',
        'not_kosher',
        'chametz',
        'kitniyot',
    )
    assert off['kosher_for_passover'].reads == ('meat', 'fish', 'shellfish', 'dairy', 'not_kosher', 'chametz')
    assert on['halal'].reads == ('alcohol', 'not_halal')
    assert on['tree_nut_free'].reads == ('tree_nut',)
    assert on['tree_nut_free'].label == 'Tree-nut free'
    assert on['kosher_for_passover'].label == 'Kosher for Passover'
    assert {key for key, d in on.items() if d.assumes_sourcing} == {'kosher', 'kosher_for_passover', 'halal'}


# ---- strictness chains (#409): which tags a list leaves out ----


def test_the_chains_are_vegan_to_pescatarian_and_passover_to_kosher():
    assert STRICTNESS_CHAINS == (('vegan', 'vegetarian', 'pescatarian'), ('kosher_for_passover', 'kosher'))


@pytest.mark.parametrize('chain', STRICTNESS_CHAINS, ids=' > '.join)
@pytest.mark.parametrize('kitniyot', [True, False])
def test_a_stricter_tag_of_a_chain_never_reads_yes_unless_every_looser_one_does(chain, kitniyot):
    # Each combination of yes, no and unrecorded over the flags the chain reads, complete or not.
    reads = sorted({flag for tag in tag_definitions(kitniyot=kitniyot) if tag.key in chain for flag in tag.reads})
    strictest_yes = 0
    for recorded in product((True, False, None), repeat=len(reads)):
        flags = {flag: value for flag, value in zip(reads, recorded, strict=True) if value is not None}
        for complete in (True, False):
            tags = derive([FlaggedIngredient(flags)], kitniyot=kitniyot, complete=complete).tags
            for stricter, looser in zip(chain, chain[1:], strict=False):
                assert tags[stricter].value != 'yes' or tags[looser] == TagValue('yes'), (flags, complete)
            strictest_yes += tags[chain[0]].value == 'yes'
    assert strictest_yes  # not vacuous


def test_no_looser_tag_of_a_chain_carries_a_caveat_its_stricter_one_lacks():
    sourcing = {tag.key: tag.assumes_sourcing for tag in tag_definitions(kitniyot=True)}
    assert [[sourcing[key] for key in chain] for chain in STRICTNESS_CHAINS] == [[False] * 3, [True] * 2]


Y, N, U = 'yes', 'no', 'unknown'
VEGETARIAN_AND_PESCATARIAN = {'vegetarian', 'pescatarian'}

# Vegan, vegetarian, pescatarian, and the tags a list leaves out: every combination, by hand. Derivation cannot give
# all of them (vegan yes beside vegetarian no); the rule is still the same: only a stricter yes hides anything.
CHAIN_TABLE = [
    (Y, Y, Y, VEGETARIAN_AND_PESCATARIAN),
    (Y, Y, N, VEGETARIAN_AND_PESCATARIAN),
    (Y, Y, U, VEGETARIAN_AND_PESCATARIAN),
    (Y, N, Y, VEGETARIAN_AND_PESCATARIAN),
    (Y, N, N, VEGETARIAN_AND_PESCATARIAN),
    (Y, N, U, VEGETARIAN_AND_PESCATARIAN),
    (Y, U, Y, VEGETARIAN_AND_PESCATARIAN),
    (Y, U, N, VEGETARIAN_AND_PESCATARIAN),
    (Y, U, U, VEGETARIAN_AND_PESCATARIAN),
    (N, Y, Y, {'pescatarian'}),
    (N, Y, N, {'pescatarian'}),
    (N, Y, U, {'pescatarian'}),
    (N, N, Y, set()),
    (N, N, N, set()),
    (N, N, U, set()),
    (N, U, Y, set()),
    (N, U, N, set()),
    (N, U, U, set()),
    (U, Y, Y, {'pescatarian'}),
    (U, Y, N, {'pescatarian'}),
    (U, Y, U, {'pescatarian'}),
    (U, N, Y, set()),
    (U, N, N, set()),
    (U, N, U, set()),
    (U, U, Y, set()),
    (U, U, N, set()),
    (U, U, U, set()),
]


@pytest.mark.parametrize(('vegan', 'vegetarian', 'pescatarian', 'implied'), CHAIN_TABLE)
def test_only_a_stricter_yes_implies_a_looser_diet_tag(vegan, vegetarian, pescatarian, implied):
    # Dairy free and egg free follow from vegan too, but are allergen facts: never implied.
    found = {'vegetarian': vegetarian, 'pescatarian': pescatarian, 'vegan': vegan, 'dairy_free': Y, 'egg_free': Y}
    assert DerivedTags({key: TagValue(value) for key, value in found.items()}, 'parve').implied == implied


@pytest.mark.parametrize(
    ('passover', 'kosher', 'implied'),
    [
        (Y, Y, {'kosher'}),
        (Y, N, {'kosher'}),
        (Y, U, {'kosher'}),
        (N, Y, set()),
        (N, N, set()),
        (N, U, set()),
        (U, Y, set()),
        (U, N, set()),
        (U, U, set()),
    ],
)
def test_only_kosher_for_passover_yes_implies_kosher(passover, kosher, implied):
    found = {'kosher': kosher, 'kosher_for_passover': passover, 'shellfish_free': Y}
    assert DerivedTags({key: TagValue(value) for key, value in found.items()}, 'parve').implied == implied


def test_an_optional_only_no_hides_nothing():
    # Optional honey: vegan is no, optional only; vegetarian yes stands in for pescatarian alone.
    tags = derive([clean(), clean('animal_derived', optional=True)], kitniyot=True)
    assert tags.tags['vegan'] == TagValue('no', optional_only=True)
    assert tags.implied == {'pescatarian', 'kosher'}
