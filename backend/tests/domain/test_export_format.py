"""The export document (#49): version upgrades, and the checks across the whole document, without a database."""

import copy

import pytest

from recipeasy.domain import export_format
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.export_format import upgrade, validate

CAKE = '11111111-1111-4111-8111-111111111111'
CREAM = '22222222-2222-4222-8222-222222222222'
LINE = '33333333-3333-4333-8333-333333333333'
STEP_1 = '44444444-4444-4444-8444-444444444444'
STEP_2 = '55555555-5555-4555-8555-555555555555'
VARIANT = '66666666-6666-4666-8666-666666666666'
FLOUR = '77777777-7777-4777-8777-777777777777'
NUTS = '88888888-8888-4888-8888-888888888888'
SPREADS = '99999999-9999-4999-8999-999999999999'
WHEN = '2026-01-02T03:04:05.678Z'


def recipe(recipe_id: str, title: str, **fields) -> dict:
    return {'id': recipe_id, 'title': title, 'created_at': WHEN, 'updated_at': WHEN} | fields


def document(**fields) -> dict:
    """A small valid document: Invented cake (one flour line, two steps) using Invented cream, which has a variant."""
    return {
        'format': 'recipeasy-export',
        'format_version': 1,
        'schema_version': 14,
        'app_version': '0.1.0',
        'exported_at': WHEN,
        'categories': [{'id': NUTS, 'name': 'Nuts'}, {'id': SPREADS, 'name': 'Spreads', 'parent_id': NUTS}],
        'ingredients': [{'id': FLOUR, 'name': 'Flour', 'created_at': WHEN, 'updated_at': WHEN}],
        'recipes': [
            recipe(
                CAKE,
                'Invented cake',
                lines=[{'id': LINE, 'position': 0, 'ingredient_id': FLOUR, 'quantity': 100, 'unit': 'g'}],
                steps=[
                    {'id': STEP_1, 'position': 0, 'text': 'Sift.', 'inputs': [{'line_id': LINE}]},
                    {'id': STEP_2, 'position': 1, 'text': 'Bake.', 'inputs': [{'from_step_id': STEP_1}]},
                ],
            ),
            recipe(CREAM, 'Invented cream'),
        ],
        'variants': [
            {
                'id': VARIANT,
                'base_recipe_id': CREAM,
                'name': 'Light',
                'format_version': 1,
                'operations': [],
                'created_at': WHEN,
                'updated_at': WHEN,
            }
        ],
    } | fields


def refusal(doc) -> str:
    with pytest.raises(InvalidFieldError) as caught:
        validate(doc)
    return caught.value.message


def test_a_valid_document_reads_with_defaults_for_what_it_leaves_out():
    parsed = validate(document())
    assert parsed.settings.kitniyot == 'on' and parsed.settings.kitchen_region is None
    assert parsed.tags == [] and parsed.files == {}
    cake = parsed.recipes[0]
    assert (cake.region, cake.region_inferred, cake.lines[0].optional) == (None, False, False)


# ---- versions ----


def test_upgrades_run_one_version_at_a_time_and_leave_the_input_alone(monkeypatch):
    monkeypatch.setattr(export_format, 'FORMAT_VERSION', 3)
    steps = {
        1: lambda doc: doc | {'trail': [*doc.get('trail', []), 'one-to-two']},
        2: lambda doc: doc | {'trail': [*doc['trail'], 'two-to-three']},
    }
    old = {'format': 'recipeasy-export', 'format_version': 1}
    kept = copy.deepcopy(old)
    assert upgrade(old, steps=steps) == {
        'format': 'recipeasy-export',
        'format_version': 3,
        'trail': ['one-to-two', 'two-to-three'],
    }
    assert upgrade({'format': 'recipeasy-export', 'format_version': 2, 'trail': []}, steps=steps)['trail'] == [
        'two-to-three'
    ]
    assert old == kept


@pytest.mark.parametrize(
    ('doc', 'message'),
    [
        ([], 'is not a JSON object, so not a Recipeasy export'),
        ({'format': 'other'}, "format: is not 'recipeasy-export', so this is not a Recipeasy export"),
        ({'format': 'recipeasy-export', 'format_version': 0}, 'format_version: 0 is no export format version'),
        ({'format': 'recipeasy-export', 'format_version': '1'}, "format_version: '1' is no export format version"),
        ({'format': 'recipeasy-export', 'format_version': True}, 'format_version: True is no export format version'),
        (
            {'format': 'recipeasy-export', 'format_version': 2},
            'format_version: export format version 2 is newer than this Recipeasy reads (1); upgrade Recipeasy to '
            'import it',
        ),
    ],
)
def test_what_is_no_known_version_is_refused(doc, message):
    assert refusal(doc) == message


# ---- shapes ----


def test_a_value_of_the_wrong_json_type_is_refused_not_coerced():
    doc = document()
    doc['recipes'][0]['lines'][0]['quantity'] = '100'
    assert refusal(doc) == 'recipes.0.lines.0.quantity: Input should be a valid number'


def test_ids_must_be_lowercase_uuids_used_once():
    doc = document()
    doc['recipes'][1]['id'] = CREAM.replace('2', 'A')
    assert refusal(doc).startswith('recipes.1.id: String should match pattern')
    doc = document()
    doc['variants'][0]['id'] = CAKE
    assert refusal(doc) == f'variants.0.id: id {CAKE} is used twice (also at recipes.0.id)'


def test_items_are_listed_in_their_order():
    doc = document()
    doc['recipes'][0]['steps'][1]['position'] = 2
    assert refusal(doc) == 'recipes.0.steps.1.position: is 2; items are listed in order, from 0'


# ---- references ----


def test_a_step_input_must_be_an_earlier_step_of_its_recipe():
    doc = document()
    steps = doc['recipes'][0]['steps']
    steps[0]['inputs'] = [{'from_step_id': STEP_2}]
    steps[1]['inputs'] = []
    assert refusal(doc) == 'recipes.0.steps.0.inputs.0.from_step_id: names no earlier step of this recipe'


def test_a_sub_recipe_variant_must_be_of_that_sub_recipe():
    doc = document()
    doc['recipes'][0]['lines'].append(
        {'id': '12121212-1212-4212-8212-121212121212', 'position': 1, 'sub_recipe_id': CAKE}
    )
    assert refusal(doc) == 'recipes.0.lines.1.sub_recipe_id: a recipe cannot be a sub-recipe of itself'
    doc['recipes'][0]['lines'][1] |= {'sub_recipe_id': CREAM, 'sub_recipe_variant_id': VARIANT}
    validate(doc)
    doc['recipes'][1]['lines'] = [{'id': '13131313-1313-4313-8313-131313131313', 'position': 0, 'ingredient_id': FLOUR}]
    doc['variants'][0]['base_recipe_id'] = CAKE
    assert refusal(doc) == "recipes.0.lines.1.sub_recipe_variant_id: is not a variant of the line's sub-recipe"


def test_a_patch_line_must_name_an_ingredient_in_the_export():
    doc = document()
    doc['variants'][0]['operations'] = [
        {'op': 'add_line', 'after_line_id': None, 'line': {'id': LINE, 'ingredient_id': NUTS}}
    ]
    assert refusal(doc) == 'variants.0.operations.0.line.ingredient_id: names no ingredient in the export'


def test_a_category_under_itself_is_refused():
    doc = document()
    doc['categories'][0]['parent_id'] = SPREADS
    assert refusal(doc) == 'categories.0.parent_id: the category ends up under itself'


def test_a_recipe_choosing_a_variant_that_adds_the_recipe_is_refused():
    doc = document()
    # Invented cake takes Invented cream's variant Light, whose patch adds a line of Invented cake: a loop.
    doc['recipes'][0]['lines'].append(
        {'id': '12121212-1212-4212-8212-121212121212', 'position': 1, 'sub_recipe_id': CREAM}
    )
    validate(doc)
    doc['recipes'][0]['lines'][1]['sub_recipe_variant_id'] = VARIANT
    validate(doc)
    doc['variants'][0]['operations'] = [
        {'op': 'add_line', 'after_line_id': None, 'line': {'id': LINE, 'sub_recipe_id': CAKE}}
    ]
    assert refusal(doc) == 'recipes.0: contains itself through its sub-recipes or variants'


# ---- names ----


def test_a_name_and_an_alias_share_one_namespace():
    doc = document()
    doc['ingredients'].append(
        {
            'id': '14141414-1414-4414-8414-141414141414',
            'name': 'Plain flour',
            'aliases': ['FLOUR'],
            'created_at': WHEN,
            'updated_at': WHEN,
        }
    )
    assert refusal(doc) == (
        "ingredients.1.aliases.0: ingredient name or alias 'FLOUR' has the same name key as the one at "
        'ingredients.0.name'
    )


def test_two_variants_of_one_base_cannot_share_a_name():
    doc = document()
    doc['variants'].append(doc['variants'][0] | {'id': '15151515-1515-4515-8515-151515151515', 'name': ' light '})
    assert refusal(doc) == "variants.1.name: its original recipe already has a variant named ' light '"


def test_flags_are_checked_as_a_save_checks_them():
    doc = document()
    doc['ingredients'][0]['flags'] = {'gluten_ish': 'yes'}
    assert refusal(doc).startswith('ingredients.0.flags.gluten_ish: is no flag this Recipeasy knows')
    doc['ingredients'][0]['flags'] = {'dairy': 'yes', 'animal_derived': 'no'}
    assert refusal(doc) == 'ingredients.0.flags.animal_derived: animal_derived cannot be no while dairy is yes'


# ---- photos ----


def test_a_photo_must_be_listed_once_by_a_name_recipeasy_writes():
    name = 'photos/' + 'ab' * 16 + '.jpg'
    doc = document(files={name: {'sha256': 'f' * 64, 'size': 10}})
    assert refusal(doc) == f'files.{name}: no recipe, variant or step uses this file'
    doc['recipes'][0]['photo'] = name
    validate(doc)
    doc['recipes'][1]['photo'] = name
    assert refusal(doc) == f'recipes.1.photo: {name} is also used at recipes.0.photo; each photo has one owner'
    doc = document(files={'photos/x.jpg': {'sha256': 'f' * 64, 'size': 10}})
    assert refusal(doc).startswith('files.photos/x.jpg: is not a photo name Recipeasy writes')


# ---- measured_as (#169) ----


def ingredient_with(**fields) -> dict:
    doc = document()
    doc['ingredients'][0] |= fields
    return doc


@pytest.mark.parametrize(
    ('fields', 'expected'),
    [
        ({}, 'weigh'),  # an export from before #169 that said nothing: the default
        ({'display_as_count': False}, 'weigh'),
        ({'display_as_count': True}, 'count'),  # what 'count' replaced
        ({'measured_as': 'pour'}, 'pour'),
        ({'measured_as': 'count', 'display_as_count': True}, 'count'),
    ],
)
def test_how_an_ingredient_is_measured_is_read_from_either_field(fields, expected):
    assert validate(ingredient_with(**fields)).ingredients[0].measured == expected


def test_display_as_count_disagreeing_with_measured_as_is_refused():
    assert 'disagrees with measured_as' in refusal(ingredient_with(measured_as='pour', display_as_count=True))
    assert 'disagrees with measured_as' in refusal(ingredient_with(measured_as='count', display_as_count=False))


def test_an_unknown_way_of_measuring_is_refused():
    assert refusal(ingredient_with(measured_as='spoon')).startswith('ingredients.0.measured_as')
