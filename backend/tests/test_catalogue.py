import uuid

import pytest

from recipeasy.domain.catalogue import Ingredient, IngredientCategory, ItemSize, ItemWeight, Tag


def new_id() -> str:
    return str(uuid.uuid4())


def test_item_sizes_are_each_and_s_to_xl():
    assert [s.value for s in ItemSize] == ['each', 's', 'm', 'l', 'xl']


def test_flag_without_a_value_is_unknown_never_no():
    flour = Ingredient(id=new_id(), name='Wheat flour', flags={'contains_gluten': True})
    assert flour.flag('contains_gluten') is True
    assert flour.flag('contains_nuts') is None  # no value recorded = unknown


def test_flag_recorded_as_no_reads_false():
    rice = Ingredient(id=new_id(), name='Rice', flags={'contains_gluten': False})
    assert rice.flag('contains_gluten') is False


def test_ingredient_defaults_leave_everything_unknown():
    egg = Ingredient(id=new_id(), name='Egg')
    assert egg.category_id is None
    assert egg.density_g_per_ml is None
    assert egg.default_item_size is None
    assert dict(egg.item_weights) == {}
    assert egg.aliases == ()
    assert dict(egg.flags) == {}


def test_ingredient_keeps_weight_per_item_size():
    egg = Ingredient(
        id=new_id(),
        name='Egg',
        default_item_size=ItemSize.M,
        item_weights={ItemSize.M: ItemWeight(53.0, 'invented'), ItemSize.L: ItemWeight(63.0)},
    )
    assert egg.item_weights[ItemSize.M, None].weight_g == 53.0
    assert egg.item_weights[ItemSize.M, None].source == 'invented'
    assert egg.item_weights[ItemSize.L, None].source is None


def test_ingredient_name_key_follows_name():
    assert Ingredient(id=new_id(), name='  Crème  Fraîche').name_key == 'crème fraîche'
    assert IngredientCategory(id=new_id(), name='NUTS').name_key == 'nuts'
    assert Tag(id=new_id(), name='Dessert', kind='type').name_key == 'dessert'


@pytest.mark.parametrize('weight', [0, -5])
def test_item_weight_must_be_positive(weight):
    with pytest.raises(ValueError):
        ItemWeight(weight)


def test_density_must_be_positive():
    with pytest.raises(ValueError):
        Ingredient(id=new_id(), name='Honey', density_g_per_ml=0)


def test_ingredient_is_not_a_leavening_unless_said_so():
    assert Ingredient(id=new_id(), name='Wheat flour').leavening is False
    assert Ingredient(id=new_id(), name='Baking soda', leavening=True).leavening is True


def test_ingredient_does_not_change_when_the_callers_dicts_do():
    weights = {ItemSize.M: ItemWeight(53.0)}
    flags = {'contains_gluten': False}
    egg = Ingredient(id=new_id(), name='Egg', item_weights=weights, flags=flags)
    weights[ItemSize.L] = ItemWeight(63.0)
    flags['contains_gluten'] = True
    assert dict(egg.item_weights) == {(ItemSize.M, None): ItemWeight(53.0)}
    assert egg.flag('contains_gluten') is False


def test_ingredient_mappings_are_read_only():
    egg = Ingredient(id=new_id(), name='Egg', flags={'animal_derived': True})
    with pytest.raises(TypeError):
        egg.flags['animal_derived'] = False  # type: ignore[index]
    with pytest.raises(TypeError):
        egg.item_weights[ItemSize.M] = ItemWeight(53.0)  # type: ignore[index]


def test_ingredients_compare_by_value_but_are_not_hashable():
    iid = new_id()
    a = Ingredient(id=iid, name='Egg', flags={'animal_derived': True})
    b = Ingredient(id=iid, name='Egg', flags={'animal_derived': True})
    assert a == b
    assert a != Ingredient(id=iid, name='Egg', flags={'animal_derived': False})
    with pytest.raises(TypeError):
        hash(a)


def test_categories_and_tags_are_hashable():
    assert len({IngredientCategory(id='c', name='Nuts'), IngredientCategory(id='c', name='Nuts')}) == 1
    assert len({Tag(id='t', name='Dessert', kind='type')}) == 1


def test_item_sizes_given_as_text_become_item_sizes():
    egg = Ingredient(id=new_id(), name='Egg', default_item_size='m', item_weights={'l': ItemWeight(63.0)})
    assert egg.default_item_size is ItemSize.M
    assert list(egg.item_weights) == [(ItemSize.L, None)]
    assert all(type(size) is ItemSize for size, _ in egg.item_weights)


def test_unknown_default_item_size_is_rejected():
    with pytest.raises(ValueError):
        Ingredient(id=new_id(), name='Egg', default_item_size='medium')


def test_unknown_item_weight_size_is_rejected():
    with pytest.raises(ValueError):
        Ingredient(id=new_id(), name='Egg', item_weights={'medium': ItemWeight(53.0)})


# ---- weight per item for a line: the line's size, else the ingredient's default, else EACH ----


def _sized_egg(**fields) -> Ingredient:
    return Ingredient(
        id=new_id(),
        name='Quail egg',
        item_weights={ItemSize.EACH: ItemWeight(9.0), ItemSize.M: ItemWeight(10.0), ItemSize.L: ItemWeight(12.0)},
        **fields,
    )


def test_weight_per_item_uses_the_lines_own_size_first():
    assert _sized_egg(default_item_size=ItemSize.L).weight_per_item(ItemSize.M) == 10.0


def test_weight_per_item_falls_back_to_the_ingredients_default_size():
    assert _sized_egg(default_item_size=ItemSize.L).weight_per_item(None) == 12.0


def test_weight_per_item_falls_back_to_each_without_a_default():
    assert _sized_egg().weight_per_item(None) == 9.0


def test_weight_per_item_for_a_size_with_no_weight_is_unknown_never_another_size():
    # Only s is missing here; a guess from a neighbouring size would be a claim the data can't support.
    assert _sized_egg(default_item_size=ItemSize.L).weight_per_item(ItemSize.S) is None
    assert Ingredient(id=new_id(), name='Lemon').weight_per_item(None) is None


def test_weight_per_item_accepts_a_size_given_as_text():
    # Recipe lines (recipe.IngredientLine) carry the size as a plain 'each'/'s'/... string.
    assert _sized_egg().weight_per_item('l') == 12.0
