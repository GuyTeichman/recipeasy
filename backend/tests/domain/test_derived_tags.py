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
    IMPLIES,
    TAG_KEYS,
    CheckedIngredient,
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


# ---- implied tags (#409): which tags a list leaves out ----


def test_the_implications_are_exactly_these():
    assert IMPLIES == {
        'vegan': ('vegetarian', 'dairy_free', 'egg_free'),
        'vegetarian': ('pescatarian', 'fish_free', 'shellfish_free'),
        'kosher_for_passover': ('kosher',),
    }


PAIRS = [(stricter, looser) for stricter, implied in IMPLIES.items() for looser in implied]


@pytest.mark.parametrize(('stricter', 'looser'), PAIRS)
@pytest.mark.parametrize('kitniyot', [True, False])
def test_a_stricter_tag_never_reads_yes_unless_the_one_it_implies_does(stricter, looser, kitniyot):
    # Each combination of yes, no and unrecorded over the flags the two read, complete or not.
    definitions = {tag.key: tag for tag in tag_definitions(kitniyot=kitniyot)}
    reads = sorted({*definitions[stricter].reads, *definitions[looser].reads})
    stricter_yes = 0
    for recorded in product((True, False, None), repeat=len(reads)):
        flags = {flag: value for flag, value in zip(reads, recorded, strict=True) if value is not None}
        for complete in (True, False):
            tags = derive([FlaggedIngredient(flags)], kitniyot=kitniyot, complete=complete).tags
            if tags[stricter].value == 'yes':
                stricter_yes += 1
                # A plain yes: it carries no optional-only mark a list would lose.
                assert tags[looser] == TagValue('yes'), (flags, complete)
    assert stricter_yes  # not vacuous


@pytest.mark.parametrize(('stricter', 'looser'), PAIRS)
def test_an_implied_tag_carries_no_sourcing_caveat_its_stricter_one_lacks(stricter, looser):
    sourcing = {tag.key: tag.assumes_sourcing for tag in tag_definitions(kitniyot=True)}
    assert sourcing[stricter] or not sourcing[looser]


Y, N, U = 'yes', 'no', 'unknown'
BY_VEGETARIAN = {'pescatarian', 'fish_free', 'shellfish_free'}
BY_VEGAN = {'vegetarian', 'dairy_free', 'egg_free', 'pescatarian', 'fish_free', 'shellfish_free'}

# Vegan, vegetarian, pescatarian, and the tags a list leaves out: every combination, by hand. Derivation cannot give
# all of them (vegan yes beside vegetarian no); the rule is still the same: only a stricter yes hides anything.
DIET_TABLE = [
    (Y, Y, Y, BY_VEGAN),
    (Y, Y, N, BY_VEGAN),
    (Y, Y, U, BY_VEGAN),
    (Y, N, Y, BY_VEGAN),
    (Y, N, N, BY_VEGAN),
    (Y, N, U, BY_VEGAN),
    (Y, U, Y, BY_VEGAN),
    (Y, U, N, BY_VEGAN),
    (Y, U, U, BY_VEGAN),
    (N, Y, Y, BY_VEGETARIAN),
    (N, Y, N, BY_VEGETARIAN),
    (N, Y, U, BY_VEGETARIAN),
    (N, N, Y, set()),
    (N, N, N, set()),
    (N, N, U, set()),
    (N, U, Y, set()),
    (N, U, N, set()),
    (N, U, U, set()),
    (U, Y, Y, BY_VEGETARIAN),
    (U, Y, N, BY_VEGETARIAN),
    (U, Y, U, BY_VEGETARIAN),
    (U, N, Y, set()),
    (U, N, N, set()),
    (U, N, U, set()),
    (U, U, Y, set()),
    (U, U, N, set()),
    (U, U, U, set()),
]


@pytest.mark.parametrize('free', [Y, N, U])
@pytest.mark.parametrize(('vegan', 'vegetarian', 'pescatarian', 'implied'), DIET_TABLE)
def test_only_a_stricter_yes_implies_a_looser_tag(vegan, vegetarian, pescatarian, implied, free):
    # The "free" tags' own value never matters, and the others follow from no tag here.
    others = ('gluten_free', 'peanut_free', 'tree_nut_free', 'soy_free', 'sesame_free', 'alcohol_free')
    found = {'vegetarian': vegetarian, 'pescatarian': pescatarian, 'vegan': vegan}
    found |= dict.fromkeys(('dairy_free', 'egg_free', 'fish_free', 'shellfish_free', *others), free)
    assert DerivedTags({key: TagValue(value) for key, value in found.items()}, 'parve').implied == implied


def test_halal_kosher_and_pescatarian_imply_nothing():
    found = dict.fromkeys(
        ('halal', 'alcohol_free', 'kosher', 'shellfish_free', 'pescatarian', 'fish_free'), TagValue(Y)
    )
    assert DerivedTags(found, 'parve').implied == set()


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
    # Optional honey: vegan is no, optional only; vegetarian yes covers what it implies, not dairy or egg free.
    tags = derive([clean(), clean('animal_derived', optional=True)], kitniyot=True)
    assert tags.tags['vegan'] == TagValue('no', optional_only=True)
    assert tags.implied == BY_VEGETARIAN | {'kosher'}


# ---- "Depends" (#234): no with a suitable product, and the check list naming it ----


def depending(ingredient_id: str, name: str, *depends: str, yes: tuple[str, ...] = (), optional: bool = False):
    """An ingredient with every flag recorded: `yes` yes, the rest no, the `depends` ones no only with a suitable
    product of it (they read no, and are named on the check list)."""
    flags = {key: key in yes for key in FLAG_KEYS}
    return FlaggedIngredient(
        flags, optional=optional, ingredient_id=ingredient_id, name=name, depends=frozenset(depends)
    )


DARK = ('dc', 'Dark chocolate', 'dairy', 'animal_derived', 'soy', 'kitniyot')
CHECK_DC_DAIRY = CheckedIngredient('dc', 'Dark chocolate', ('dairy',))


def test_depends_reads_as_no_for_every_tag_and_the_label():
    # Dark chocolate whose milk and soy depend on the brand, wheat flour and olive oil: worked out with plain no.
    mixed = [depending(*DARK), clean('gluten', 'chametz'), clean()]
    plain = [clean(), clean('gluten', 'chametz'), clean()]
    for kitniyot in (True, False):
        with_depends = derive(mixed, kitniyot=kitniyot)
        without = derive(plain, kitniyot=kitniyot)
        assert values(with_depends) == values(without)
        assert with_depends.kosher_label == without.kosher_label == 'parve'


def test_a_yes_tag_names_the_ingredients_it_needs_a_suitable_product_of():
    derived = derive([depending(*DARK), clean('gluten', 'chametz'), clean()], kitniyot=True)
    tags = derived.tags
    assert tags['dairy_free'] == TagValue('yes', check=(CHECK_DC_DAIRY,))
    assert tags['soy_free'] == TagValue('yes', check=(CheckedIngredient('dc', 'Dark chocolate', ('soy',)),))
    # Vegan reads both of its animal flags that depend, in the flags' order.
    assert tags['vegan'] == TagValue(
        'yes', check=(CheckedIngredient('dc', 'Dark chocolate', ('animal_derived', 'dairy')),)
    )
    # Vegetarian reads none of them; the flour makes gluten free and Passover no, and a no names no check.
    assert tags['vegetarian'] == TagValue('yes')
    assert tags['gluten_free'] == TagValue('no')
    assert tags['kosher_for_passover'] == TagValue('no')
    # Kosher reads dairy, but milk in the chocolate fails it only beside meat: nothing to check here.
    assert tags['kosher'] == TagValue('yes')
    # Parve needs dairy no everywhere: milk in the chocolate would make it dairy.
    assert derived.kosher_label == 'parve'
    assert derived.kosher_label_check == (CHECK_DC_DAIRY,)


def test_a_tag_a_recorded_fact_already_rules_out_has_no_check():
    derived = derive([depending(*DARK), clean('dairy', 'animal_derived')], kitniyot=True)  # with butter
    assert derived.tags['dairy_free'] == TagValue('no')
    assert derived.tags['vegan'] == TagValue('no')
    assert derived.tags['soy_free'] == TagValue('yes', check=(CheckedIngredient('dc', 'Dark chocolate', ('soy',)),))
    # Dairy: no ingredient's meat depends on the product.
    assert (derived.kosher_label, derived.kosher_label_check) == ('dairy', ())


def test_an_unknown_tag_has_no_check():
    derived = derive([depending(*DARK), partly()], kitniyot=True)  # an ingredient nobody classified
    assert derived.tags['dairy_free'] == TagValue('unknown')
    assert (derived.kosher_label, derived.kosher_label_check) == ('unknown', ())


def test_an_optional_ingredient_is_checked_and_marked_optional():
    margarine = depending('m', 'Margarine', 'dairy', 'animal_derived', optional=True)
    derived = derive([clean(), margarine], kitniyot=True)
    check = (CheckedIngredient('m', 'Margarine', ('dairy',), optional=True),)
    assert derived.tags['dairy_free'] == TagValue('yes', check=check)


def test_each_ingredient_is_named_once_in_first_use_order():
    vinegar = depending('v', 'White vinegar', 'chametz')
    chips = depending('cc', 'Chocolate chips', 'dairy', 'animal_derived', 'soy', 'kitniyot')
    derived = derive([depending(*DARK), clean(), chips, vinegar], kitniyot=True)
    assert [found.ingredient_id for found in derived.tags['dairy_free'].check] == ['dc', 'cc']
    assert derived.tags['kosher_for_passover'].check == (
        CheckedIngredient('dc', 'Dark chocolate', ('kitniyot',)),
        CheckedIngredient('cc', 'Chocolate chips', ('kitniyot',)),
        CheckedIngredient('v', 'White vinegar', ('chametz',)),
    )


def test_kitniyot_is_checked_for_passover_only_while_the_setting_is_on():
    sugar = depending('ps', 'Powdered sugar', 'kitniyot')
    on = derive([sugar], kitniyot=True)
    assert on.tags['kosher_for_passover'] == TagValue(
        'yes', check=(CheckedIngredient('ps', 'Powdered sugar', ('kitniyot',)),)
    )
    off = derive([sugar], kitniyot=False)
    assert off.tags['kosher_for_passover'] == TagValue('yes')
    assert on.tags['halal'] == off.tags['halal'] == TagValue('yes')


def test_beside_meat_milk_in_the_chocolate_is_checked_for_kosher_and_the_meat_label():
    derived = derive([depending(*DARK), clean('meat', 'animal_derived')], kitniyot=True)
    assert derived.tags['kosher'] == TagValue('yes', check=(CHECK_DC_DAIRY,))
    assert (derived.kosher_label, derived.kosher_label_check) == ('meat', (CHECK_DC_DAIRY,))


def test_flags_that_fail_a_tag_only_together_are_named_together():
    # Invented: a stock whose meat and milk both depend on the brand. Either alone keeps it kosher; both do not.
    stock = depending('s', 'Test stock', 'meat', 'dairy', 'animal_derived')
    assert derive([stock], kitniyot=True).tags['kosher'] == TagValue(
        'yes', check=(CheckedIngredient('s', 'Test stock', ('meat', 'dairy')),)
    )


def test_two_ingredients_whose_depends_fail_kosher_only_together_are_both_named():
    # Invented: a stock whose meat depends on the brand, a sauce whose fish does. Either alone keeps it kosher; meat
    # with fish does not, so the yes rests on both products.
    stock = depending('s', 'Test stock', 'meat', 'animal_derived')
    sauce = depending('f', 'Test sauce', 'fish', 'animal_derived')
    assert derive([stock, sauce], kitniyot=True).tags['kosher'] == TagValue(
        'yes', check=(CheckedIngredient('s', 'Test stock', ('meat',)), CheckedIngredient('f', 'Test sauce', ('fish',)))
    )


def test_meat_in_one_ingredient_and_milk_in_another_are_both_named_for_kosher():
    stock = depending('s', 'Test stock', 'meat', 'animal_derived')
    derived = derive([stock, depending(*DARK)], kitniyot=True)
    assert derived.tags['kosher'] == TagValue(
        'yes', check=(CheckedIngredient('s', 'Test stock', ('meat',)), CHECK_DC_DAIRY)
    )
    # Kosher for Passover reads the same pairs, and the chocolate's kitniyot alone.
    assert derived.tags['kosher_for_passover'] == TagValue(
        'yes',
        check=(
            CheckedIngredient('s', 'Test stock', ('meat',)),
            CheckedIngredient('dc', 'Dark chocolate', ('dairy', 'kitniyot')),
        ),
    )


def test_only_the_ingredient_that_matters_is_named_for_kosher():
    # Chicken is meat for certain; the chocolate's milk would break kosher beside it, the vinegar's grain would not.
    vinegar = depending('v', 'White vinegar', 'chametz')
    derived = derive([clean('meat', 'animal_derived'), depending(*DARK), vinegar], kitniyot=True)
    assert derived.tags['kosher'] == TagValue('yes', check=(CHECK_DC_DAIRY,))
