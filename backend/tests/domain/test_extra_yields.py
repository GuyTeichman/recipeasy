"""Extra yields (#257): the same batch stated in other terms, beside the main yield.

A buttercream that makes "1 batch", or "6 cups", or "30 cupcakes" (to frost); a cake batter that makes "2 layers"
in an 8-inch round, or "18 cupcakes" in a muffin tin. Every expected value is worked out by hand in a comment next to
it, not taken from the code. Sample recipes are invented.
"""

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.recipe import MAX_EXTRA_YIELDS, ExtraYield, IngredientLine, Recipe, validate_recipe
from recipeasy.domain.scaling import (
    FlagReason,
    FlagTarget,
    IncompatibleYieldError,
    NoYieldError,
    ScalingFlag,
    scale,
    scale_to_yield,
    sub_recipe_factor,
)

US_CUP_ML = 236.5882365  # the unit table's US cup


def approx(value):
    return pytest.approx(value, rel=1e-12)


def buttercream(**changes) -> Recipe:
    """Invented: 1 batch of vanilla buttercream, also 6 cups, also enough to frost 30 cupcakes."""
    fields = {
        'id': 'r-cream',
        'title': 'Vanilla buttercream',
        'yield_quantity': 1,
        'yield_unit': 'batch',
        'extra_yields': (
            ExtraYield(quantity=6, unit='cups'),
            ExtraYield(quantity=30, unit='cupcakes', note='to frost'),
        ),
        'lines': (
            IngredientLine(
                id='l-butter', position=0, quantity=250, unit='g', quantity_text='250 g', ingredient_id='i-butter'
            ),
        ),
    }
    return Recipe(**(fields | changes))


def cake(**changes) -> Recipe:
    """Invented: a vanilla cake batter, 2 layers in an 8-inch round, or 18 cupcakes in a muffin tin."""
    fields = {
        'id': 'r-cake',
        'title': 'Vanilla cake',
        'yield_quantity': 2,
        'yield_unit': 'layers',
        'tin_size': '8″ round',
        'extra_yields': (ExtraYield(quantity=18, unit='cupcakes', tin='muffin tin'),),
        'lines': (
            IngredientLine(id='l-eggs', position=0, quantity=3, unit=None, quantity_text='3', ingredient_id='i-egg'),
        ),
    }
    return Recipe(**(fields | changes))


# ---- a sub-recipe line's factor ----


def test_an_amount_in_an_extra_yield_unit_is_a_share_of_that_yield():
    # "3 cups" of a buttercream yielding 1 batch, or 6 cups: the main yield cannot take cups, the extra one can: 3/6.
    factor = sub_recipe_factor(3, 'cups', yield_quantity=1, yield_unit='batch', extra_yields=((6, 'cups'),))
    assert factor == approx(0.5)


def test_a_free_text_extra_yield_takes_its_own_word():
    # "18 cupcakes" of a cake yielding 2 layers, or 18 cupcakes: the whole batch.
    factor = sub_recipe_factor(18, 'cupcakes', yield_quantity=2, yield_unit='layers', extra_yields=((18, 'cupcakes'),))
    assert factor == 1


def test_a_converted_amount_uses_an_extra_yield():
    # 250 ml of a sauce yielding 1 batch, or 2 US cups (473.176473 ml): 250 / 473.176473 = 0.528344…
    factor = sub_recipe_factor(250, 'ml', yield_quantity=1, yield_unit='batch', extra_yields=((2, 'cup'),))
    assert factor == approx(250 / (2 * US_CUP_ML))


def test_the_main_yield_comes_before_an_extra_yield():
    # A sauce yielding 1 l, or 4 cups (946.35 ml): 500 ml is half the main yield, never 500/946.35 = 0.528.
    factor = sub_recipe_factor(500, 'ml', yield_quantity=1, yield_unit='l', extra_yields=((4, 'cups'),))
    assert factor == approx(0.5)


def test_extra_yields_are_tried_in_list_order():
    # A filling yielding 2 layers, or 2 cups (473.18 ml), or 0.5 l: 250 ml takes the cups, 250/473.18, not 250/500.
    factor = sub_recipe_factor(250, 'ml', yield_quantity=2, yield_unit='layers', extra_yields=((2, 'cups'), (0.5, 'l')))
    assert factor == approx(250 / (2 * US_CUP_ML))


def test_the_measured_weight_comes_before_an_extra_yield():
    # A sponge yielding 2 layers, weighed at 1200 g, with an extra yield of 1 kg: 400 g is 400/1200 = 1/3, not 0.4.
    factor = sub_recipe_factor(
        400, 'g', yield_quantity=2, yield_unit='layers', measured_weight_g=1200, extra_yields=((1, 'kg'),)
    )
    assert factor == approx(1 / 3)


def test_a_weight_main_yield_comes_before_an_extra_weight():
    # A dough yielding 1 kg, or 2 lb (907.18 g): 500 g is half the main yield.
    factor = sub_recipe_factor(500, 'g', yield_quantity=1, yield_unit='kg', extra_yields=((2, 'lb'),))
    assert factor == approx(0.5)


def test_an_amount_no_yield_fits_is_refused_never_guessed():
    # Grams of a buttercream yielding a batch, 6 cups or 30 cupcakes, never weighed: no yield converts them.
    with pytest.raises(IncompatibleYieldError):
        sub_recipe_factor(100, 'g', yield_quantity=1, yield_unit='batch', extra_yields=((6, 'cups'), (30, 'cupcakes')))


def test_a_label_main_yield_still_lets_an_extra_yield_take_an_amount():
    # A trifle "One big bowl", or 3 l: 750 ml is 0.25 of it.
    factor = sub_recipe_factor(750, 'ml', yield_quantity=None, yield_unit=None, extra_yields=((3, 'l'),))
    assert factor == approx(0.25)


def test_a_label_main_yield_and_no_fitting_extra_yield_is_incompatible():
    with pytest.raises(IncompatibleYieldError):
        sub_recipe_factor(2, 'cupcakes', yield_quantity=None, yield_unit=None, extra_yields=((3, 'l'),))


def test_no_yield_at_all_is_still_no_yield():
    with pytest.raises(NoYieldError):
        sub_recipe_factor(2, 'cups', yield_quantity=None, yield_unit=None, extra_yields=())


def test_a_multiple_needs_no_yield_whatever_the_extra_yields():
    assert sub_recipe_factor(2, 'x', yield_quantity=1, yield_unit='batch', extra_yields=((6, 'cups'),)) == 2


# ---- scaling ----


def test_every_yield_scales_with_the_recipe():
    # ×1.5: 1 batch is 1.5 batches, 6 cups 9 cups, 30 cupcakes 45 cupcakes; notes and tins as written.
    scaled = scale(buttercream(), 1.5, leavening_ingredient_ids=()).recipe
    assert scaled.yield_quantity == approx(1.5)
    assert scaled.extra_yields == (
        ExtraYield(quantity=9, unit='cups'),
        ExtraYield(quantity=45, unit='cupcakes', note='to frost'),
    )


def test_a_count_extra_yield_that_stops_being_whole_is_flagged():
    # ×1.25: 2 layers are 2.5 (flagged on the recipe), 18 cupcakes 22.5 (flagged on that extra yield), and both
    # tins are flagged: the 8″ round on the recipe, the muffin tin on its extra yield.
    result = scale(cake(), 1.25, leavening_ingredient_ids=())
    assert result.recipe.extra_yields[0].quantity == approx(22.5)
    assert result.flags_for('r-cake') == (
        ScalingFlag(FlagTarget.RECIPE, 'r-cake', FlagReason.FRACTIONAL_COUNT),
        ScalingFlag(FlagTarget.RECIPE, 'r-cake', FlagReason.TIN_SIZE),
        ScalingFlag(FlagTarget.EXTRA_YIELD, 'r-cake', FlagReason.FRACTIONAL_COUNT, index=0),
        ScalingFlag(FlagTarget.EXTRA_YIELD, 'r-cake', FlagReason.TIN_SIZE, index=0),
    )


def test_a_whole_count_extra_yield_is_not_flagged_but_its_tin_is():
    # ×2: 4 layers, 36 cupcakes, both whole; only the tins are flagged.
    result = scale(cake(), 2, leavening_ingredient_ids=())
    reasons = [(flag.target, flag.reason, flag.index) for flag in result.flags_for('r-cake')]
    assert reasons == [
        (FlagTarget.RECIPE, FlagReason.TIN_SIZE, None),
        (FlagTarget.EXTRA_YIELD, FlagReason.TIN_SIZE, 0),
    ]


def test_a_volume_extra_yield_is_never_flagged_as_a_count():
    # ×1.25: 6 cups are 7.5 cups, a volume, so not flagged; 30 cupcakes are 37.5, flagged; 1 batch is 1.25 batches,
    # free text, flagged on the recipe.
    flags = scale(buttercream(), 1.25, leavening_ingredient_ids=()).flags_for('r-cream')
    assert [(flag.target, flag.index) for flag in flags] == [(FlagTarget.RECIPE, None), (FlagTarget.EXTRA_YIELD, 1)]


def test_unscaled_nothing_is_flagged():
    assert scale(cake(), 1, leavening_ingredient_ids=()).flags == ()


def test_scaling_to_an_extra_yield():
    # 36 cupcakes of a cake making 18 cupcakes is ×2; its main yield is then 4 layers.
    result = scale_to_yield(cake(), 36, 'cupcakes', leavening_ingredient_ids=())
    assert result.factor == 2
    assert result.recipe.yield_quantity == 4


def test_scaling_to_a_target_the_main_yield_takes_uses_the_main_yield():
    # A sauce yielding 1 l, or 2 jars: 1.5 l is ×1.5 by the main yield.
    sauce = Recipe(
        id='r', title='Sauce', yield_quantity=1, yield_unit='l', extra_yields=(ExtraYield(quantity=2, unit='jars'),)
    )
    assert scale_to_yield(sauce, 1.5, 'l', leavening_ingredient_ids=()).factor == approx(1.5)


def test_scaling_to_a_target_no_yield_takes_is_refused():
    with pytest.raises(IncompatibleYieldError):
        scale_to_yield(cake(), 500, 'g', leavening_ingredient_ids=())


def test_a_share_of_a_free_text_extra_yield_is_not_flagged_as_a_count():
    # A tray of cupcakes taking "18 cupcakes" of the cake (×1), scaled ×1.25: 22.5 cupcakes of batter is a share of
    # the batch, so the line is not flagged as a fractional count (the cake's own lines are, if they need it).
    line = IngredientLine(
        id='l-cake',
        position=0,
        quantity=18,
        unit='cupcakes',
        quantity_text='18 cupcakes',
        sub_recipe_id='r-cake',
        sub_recipe_yield_quantity=2,
        sub_recipe_yield_unit='layers',
        sub_recipe_extra_yields=((18, 'cupcakes'),),
    )
    tray = Recipe(id='r-tray', title='Cupcake tray', lines=(line,))
    assert scale(tray, 1.25, leavening_ingredient_ids=()).flags == ()


# ---- saving ----


def test_a_valid_recipe_with_extra_yields_passes():
    validate_recipe(buttercream())
    validate_recipe(cake())
    # A label main yield takes extra yields too.
    validate_recipe(cake(yield_quantity=None, yield_unit=None, yield_label='One cake'))


@pytest.mark.parametrize(
    ('extra', 'field', 'why'),
    [
        (ExtraYield(quantity=0, unit='cups'), 'quantity', 'above 0'),
        (ExtraYield(quantity=float('inf'), unit='cups'), 'quantity', 'above 0'),
        (ExtraYield(quantity=float('nan'), unit='cups'), 'quantity', 'above 0'),
        (ExtraYield(quantity=2, unit=' '), 'unit', 'blank'),
        (ExtraYield(quantity=2, unit='​'), 'unit', 'blank'),
        (ExtraYield(quantity=2, unit='cups', note=' '), 'note', 'blank'),
        (ExtraYield(quantity=2, unit='cups', tin=''), 'tin', 'blank'),
        (ExtraYield(quantity=2, unit='c' * 201), 'unit', '200'),
        (ExtraYield(quantity=2, unit='cups', note='n' * 201), 'note', '200'),
        (ExtraYield(quantity=2, unit='cups', tin='t' * 201), 'tin', '200'),
        # A line in batches is a multiple, or a share of the main yield's batches: an extra yield in them is never used.
        (ExtraYield(quantity=2, unit='batches'), 'unit', 'multiple'),
        (ExtraYield(quantity=2, unit='x'), 'unit', 'multiple'),
    ],
)
def test_a_bad_extra_yield_is_refused_naming_its_field(extra, field, why):
    recipe = buttercream(extra_yields=(ExtraYield(quantity=6, unit='cups'), extra))
    with pytest.raises(InvalidFieldError) as raised:
        validate_recipe(recipe)
    assert raised.value.loc == ('extra_yields', 1, field)
    assert why in raised.value.message


@pytest.mark.parametrize(
    ('main', 'extras', 'index', 'other'),
    [
        # The same word twice: a line asking for "3 layers" could be taken from either.
        (('layers', 2), (('layers', 3),), 0, 'layers'),
        (('batch', 1), (('cupcakes', 18), ('Cupcakes ', 36)), 1, 'cupcakes'),
        # Singular and plural are one word, as they are to a line's amount.
        (('loaves', 2), (('loaf', 1),), 0, 'loaves'),
        # Units of one kind convert: "3 cups" of a batch making 1.5 l or 6 cups is 0.47 or 0.5 of it.
        (('l', 1.5), (('cups', 6),), 0, 'l'),
        (('layers', 2), (('cups', 6), ('ml', 1400)), 1, 'cups'),
        (('layers', 2), (('kg', 1), ('g', 900)), 1, 'kg'),
    ],
)
def test_two_yields_measured_alike_are_refused_as_ambiguous(main, extras, index, other):
    unit, quantity = main
    recipe = buttercream(
        yield_quantity=quantity,
        yield_unit=unit,
        extra_yields=tuple(ExtraYield(quantity=q, unit=u) for u, q in extras),
    )
    with pytest.raises(InvalidFieldError) as raised:
        validate_recipe(recipe)
    assert raised.value.loc == ('extra_yields', index, 'unit')
    assert repr(other) in raised.value.message


def test_yields_saved_before_singular_and_plural_were_one_word_still_load():
    recipe = buttercream(
        yield_quantity=24, yield_unit='cookies', extra_yields=(ExtraYield(quantity=12, unit='cookie'),)
    )
    validate_recipe(recipe, stored=True)


def test_a_line_takes_the_yield_in_its_exact_word_before_one_in_its_plural():
    # Such a pair is refused now, but one saved before keeps its amounts: 6 of the 12 "cookie", not of the 24 "cookies".
    factor = sub_recipe_factor(6, 'cookie', yield_quantity=24, yield_unit='cookies', extra_yields=((12, 'cookie'),))
    assert factor == 0.5
    # With no yield in its exact word, the main yield as ever comes first: 6 of 24.
    factor = sub_recipe_factor(6, 'cookie', yield_quantity=24, yield_unit='cookies', extra_yields=((3, 'l'),))
    assert factor == 0.25


def test_a_weight_beside_a_measured_weight_is_refused():
    # A weight is taken against the measured weight first: an extra yield in grams would never be used.
    recipe = cake(measured_weight_g=900, extra_yields=(ExtraYield(quantity=900, unit='g'),))
    with pytest.raises(InvalidFieldError) as raised:
        validate_recipe(recipe)
    assert raised.value.loc == ('extra_yields', 0, 'unit')
    assert 'measured weight' in raised.value.message
    # Different measures side by side are fine: layers, cupcakes, a volume and a weight.
    validate_recipe(
        cake(
            extra_yields=(
                ExtraYield(quantity=18, unit='cupcakes'),
                ExtraYield(quantity=1.4, unit='l'),
                ExtraYield(quantity=1, unit='kg'),
            )
        )
    )


def test_at_most_five_extra_yields():
    six = tuple(ExtraYield(quantity=n, unit=f'unit {n}') for n in range(1, MAX_EXTRA_YIELDS + 2))
    assert MAX_EXTRA_YIELDS == 5
    validate_recipe(buttercream(extra_yields=six[:5]))
    with pytest.raises(InvalidFieldError) as raised:
        validate_recipe(buttercream(extra_yields=six))
    assert raised.value.loc == ('extra_yields',)


def test_an_extra_yield_needs_a_main_yield():
    with pytest.raises(InvalidFieldError) as raised:
        validate_recipe(buttercream(yield_quantity=None, yield_unit=None))
    assert raised.value.loc == ('extra_yields',)
    assert 'main yield' in raised.value.message
