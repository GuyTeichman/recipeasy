"""REST endpoints for variants: /api/recipes/{recipe_id}/variants, their resolved view, and lines naming one.

Every test drives a real app over a really migrated database and builds its state through the API
(ingredients, a base recipe, its variants, then base edits), with an invented pound cake. Expected
values are worked out by hand in comments, not read from the code. Only the unreadable-row tests
write to the database directly: no API can store a patch from a newer Recipeasy.
"""

import json
import sqlite3
import uuid

import pytest
from helpers import new_id, post

from recipeasy import db


@pytest.fixture
def database(tmp_path):
    """A second connection to the app's database, for what no endpoint can do (store a newer patch)."""
    conn = sqlite3.connect(tmp_path / db.DATABASE_FILENAME)
    yield conn
    conn.close()


def put(client, path, body):
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def pantry(client):
    return {
        name: post(client, '/api/ingredients', {'name': name})
        for name in ('Hazelnut flour', 'Brown butter', 'Muscovado', 'Cocoa nibs', 'Lime zest')
    }


@pytest.fixture
def cake(client, pantry):
    """Hazelnut pound cake: 200 g flour, 200 g butter, 150 g sugar; two steps; tag 'Cake'."""
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Hazelnut pound cake',
            'yield_quantity': 1,
            'yield_unit': 'cake',
            'work_time_s': 1200,
            'lines': [
                {'ingredient_id': pantry['Hazelnut flour']['id'], 'quantity': 200, 'unit': 'g'},
                {'ingredient_id': pantry['Brown butter']['id'], 'quantity': 200, 'unit': 'g'},
                {'ingredient_id': pantry['Muscovado']['id'], 'quantity': 150, 'unit': 'g'},
            ],
            'steps': [
                {'text': 'Cream the butter and sugar.', 'input_lines': [1, 2]},
                {'text': 'Fold in the flour; bake 50 min.', 'input_lines': [0], 'input_steps': [0]},
            ],
            'tags': [{'name': 'Cake', 'kind': 'type'}],
        },
    )


def variants_path(recipe) -> str:
    return f'/api/recipes/{recipe["id"]}/variants'


def line_ids(recipe) -> list[str]:
    return [line['id'] for line in recipe['lines']]


def rescale(line_id, factor):
    return {'op': 'rescale_line', 'line_id': line_id, 'factor': factor}


def replace_body(recipe, **changes):
    """A full PUT body for a stored recipe: every field, with lines and steps keeping their ids."""
    derived = ('ingredient_name', 'normalised_quantity', 'normalised_unit', 'scaled_by', 'sub_recipe_factor')
    lines = [{k: v for k, v in line.items() if k not in derived} for line in recipe['lines']]
    line_index = {line['id']: index for index, line in enumerate(recipe['lines'])}
    step_index = {step['id']: index for index, step in enumerate(recipe['steps'])}
    steps = [
        {
            'id': step['id'],
            'text': step['text'],
            'duration_s': step['duration_s'],
            'temperature': step['temperature'],
            'temperature_unit': step['temperature_unit'],
            'input_lines': [line_index[i] for i in step['input_line_ids'] if i in line_index],
            'input_steps': [step_index[i] for i in step['input_step_ids']],
            # Each portion as the text the response gives for it, by the index of its input (#76).
            'portions': [
                {'line': line_index[i], 'text': p['text']}
                if i in line_index
                else {'step': step_index[i], 'text': p['text']}
                for i, p in step['portions'].items()
                if i in line_index or i in step_index
            ],
        }
        for step in recipe['steps']
    ]
    keys = (
        'title',
        'description',
        'yield_quantity',
        'yield_unit',
        'yield_label',
        'work_time_s',
        'total_time_s',
        'complexity',
        'tin_size',
        'source',
        'notes',
        'region',
        'region_inferred',
        'servings_low',
        'servings_high',
        'measured_weight_g',
    )
    body = {key: recipe[key] for key in keys}
    body |= {'lines': lines, 'steps': steps, 'tags': [{'name': t['name'], 'kind': t['kind']} for t in recipe['tags']]}
    return body | changes


def without_line(recipe, line_id):
    """A PUT body for the recipe with one line gone, and the step inputs that pointed at it."""
    return replace_body({**recipe, 'lines': [line for line in recipe['lines'] if line['id'] != line_id]})


def error_of(response, status=422):
    assert response.status_code == status, response.text
    return response.json()['detail']


# ---- create and read ----


def test_create_returns_the_stored_variant_with_every_field(client, cake):
    flour, butter, _ = line_ids(cake)
    ops = [rescale(butter, 1.5), {'op': 'set_meta', 'work_time_s': 1800}]
    response = client.post(variants_path(cake), json={'name': 'Extra rich', 'operations': ops})
    assert response.status_code == 201, response.text
    variant = response.json()
    uuid.UUID(variant['id'])
    assert variant['base_recipe_id'] == cake['id']
    assert variant['name'] == 'Extra rich'
    assert variant['status'] == 'ok'
    # Only the fields each operation was given: set_meta sets work_time_s alone, so the other two are absent.
    assert variant['operations'] == ops
    assert variant['created_at'] and variant['updated_at']
    assert client.get(f'{variants_path(cake)}/{variant["id"]}').json() == variant


def test_a_line_body_is_returned_normalised(client, cake, pantry):
    flour = line_ids(cake)[0]
    nibs = pantry['Cocoa nibs']['id']
    added = {'id': new_id(), 'ingredient_id': nibs, 'quantity_text': '30', 'unit': 'g'}
    variant = post(
        client,
        variants_path(cake),
        {'name': 'Nibbed', 'operations': [{'op': 'add_line', 'after_line_id': flour, 'line': added}]},
    )
    # The quantity left out is read from the text and stored explicitly.
    assert variant['operations'] == [{'op': 'add_line', 'after_line_id': flour, 'line': added | {'quantity': 30}}]


def test_operations_default_to_empty(client, cake):
    variant = post(client, variants_path(cake), {'name': 'Plain'})
    assert variant['operations'] == []


def test_list_gives_each_variant_with_its_status_and_stale_count_ordered_by_name(client, cake):
    flour = line_ids(cake)[0]
    zesty = post(client, variants_path(cake), {'name': 'zesty', 'operations': [rescale(flour, 0.9)]})
    brown = post(client, variants_path(cake), {'name': 'Brown sugar'})
    # Neither changes an ingredient, so each has the tags the base's own page gives.
    cake_tags = client.get(f'/api/recipes/{cake["id"]}/view').json()['derived_tags']
    assert cake_tags is not None
    response = client.get(variants_path(cake))
    assert response.status_code == 200
    assert response.json() == [
        {
            'id': brown['id'],
            'name': 'Brown sugar',
            'status': 'ok',
            'stale_operation_count': 0,
            'change_count': 0,
            'derived_tags': cake_tags,
            'unreadable_reason': None,
            'photo_url': None,
            'created_at': brown['created_at'],
            'updated_at': brown['updated_at'],
        },
        {
            'id': zesty['id'],
            'name': 'zesty',
            'status': 'ok',
            'stale_operation_count': 0,
            'change_count': 1,
            'derived_tags': cake_tags,
            'unreadable_reason': None,
            'photo_url': None,
            'created_at': zesty['created_at'],
            'updated_at': zesty['updated_at'],
        },
    ]


def test_list_counts_each_detail_and_each_line_once_as_the_editor_does(client, cake):
    flour, butter, _ = line_ids(cake)
    operations = [
        {'op': 'set_meta', 'work_time_s': 900, 'total_time_s': 1800, 'complexity': 3},  # 3
        rescale(flour, 0.9),  # 4
        rescale(flour, 0.8),
        {'op': 'remove_line', 'line_id': butter},  # 5
    ]
    post(client, variants_path(cake), {'name': 'Quick', 'operations': operations})
    [listed] = client.get(variants_path(cake)).json()
    assert listed['change_count'] == 5


def test_list_of_a_recipe_without_variants_is_empty(client, cake):
    assert client.get(variants_path(cake)).json() == []


def test_list_counts_operations_a_base_edit_left_stale_and_shows_needs_review(client, cake):
    flour, butter, sugar = line_ids(cake)
    variant = post(
        client,
        variants_path(cake),
        {
            'name': 'Less sugar',
            'operations': [rescale(sugar, 0.5), rescale(flour, 1.1), {'op': 'remove_line', 'line_id': sugar}],
        },
    )
    # The base loses its sugar line: ops 0 and 2 target it, op 1 still applies.
    put(client, f'/api/recipes/{cake["id"]}', without_line(cake, sugar))
    [listed] = client.get(variants_path(cake)).json()
    assert listed['id'] == variant['id']
    assert listed['stale_operation_count'] == 2
    assert listed['change_count'] == 1
    assert listed['derived_tags'] is None
    # The base edit recorded it.
    assert listed['status'] == 'needs_review'


def test_unknown_recipe_is_404_for_list_and_create(client):
    missing = f'/api/recipes/{new_id()}/variants'
    assert client.get(missing).status_code == 404
    assert client.post(missing, json={'name': 'Ghost'}).status_code == 404


def test_unknown_variant_is_404(client, cake):
    path = f'{variants_path(cake)}/{new_id()}'
    assert client.get(path).status_code == 404
    assert client.get(f'{path}/view').status_code == 404
    assert client.put(path, json={'name': 'Ghost', 'operations': []}).status_code == 404
    assert client.delete(path).status_code == 404


def test_a_variant_is_not_found_under_another_recipe(client, cake):
    other = post(client, '/api/recipes', {'title': 'Lime curd'})
    variant = post(client, variants_path(cake), {'name': 'Extra rich'})
    path = f'{variants_path(other)}/{variant["id"]}'
    assert client.get(path).status_code == 404
    assert client.get(f'{path}/view').status_code == 404
    assert client.put(path, json={'name': 'Moved', 'operations': []}).status_code == 404
    assert client.delete(path).status_code == 404
    # Still there, unchanged, under its own base.
    assert client.get(f'{variants_path(cake)}/{variant["id"]}').json() == variant


# ---- validation on save ----


def test_a_target_the_base_does_not_have_is_a_422_at_that_operation(client, cake):
    flour = line_ids(cake)[0]
    ghost = new_id()
    response = client.post(
        variants_path(cake), json={'name': 'Ghostly', 'operations': [rescale(flour, 2), rescale(ghost, 2)]}
    )
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 1, 'line_id']
    assert ghost in error['msg']
    assert client.get(variants_path(cake)).json() == []  # nothing stored


@pytest.mark.parametrize(
    ('make_op', 'loc'),
    [
        (lambda ids, ghost: {'op': 'remove_step', 'step_id': ghost}, ['step_id']),
        (lambda ids, ghost: {'op': 'add_tag', 'tag_id': ghost}, ['tag_id']),
        (
            lambda ids, ghost: {'op': 'add_step', 'after_step_id': ghost, 'step': {'id': new_id(), 'text': 'Glaze.'}},
            ['after_step_id'],
        ),
        (
            lambda ids, ghost: {
                'op': 'add_step',
                'after_step_id': None,
                'step': {'id': new_id(), 'text': 'Glaze.', 'input_line_ids': [ghost]},
            },
            ['step', 'input_line_ids', 0],
        ),
        (
            # The base already has this line id.
            lambda ids, ghost: {
                'op': 'add_line',
                'after_line_id': None,
                'line': {'id': ids['flour'], 'ingredient_id': ids['nibs'], 'quantity': 5, 'unit': 'g'},
            },
            ['line', 'id'],
        ),
        (
            # Added first, it takes from the cream step, which then comes after it.
            lambda ids, ghost: {
                'op': 'add_step',
                'after_step_id': None,
                'step': {'id': new_id(), 'text': 'Toast the flour.', 'input_step_ids': [ids['cream']]},
            },
            ['step', 'input_step_ids', 0],
        ),
        (
            lambda ids, ghost: {
                'op': 'replace_step',
                'step_id': ids['cream'],
                'step': {'text': 'Cream it all.', 'input_line_ids': [ids['flour'], ghost]},
            },
            ['step', 'input_line_ids', 1],
        ),
        (
            # flour is an ingredient line: it has no sub-recipe variant to switch.
            lambda ids, ghost: {'op': 'switch_sub_variant', 'line_id': ids['flour'], 'variant_id': None},
            ['line_id'],
        ),
    ],
)
def test_each_kind_of_target_is_checked_against_the_base(client, cake, pantry, make_op, loc):
    ids = {'flour': line_ids(cake)[0], 'nibs': pantry['Cocoa nibs']['id'], 'cream': cake['steps'][0]['id']}
    response = client.post(variants_path(cake), json={'name': 'Odd', 'operations': [make_op(ids, new_id())]})
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 0, *loc]


def test_a_target_an_earlier_operation_removed_is_a_422(client, cake):
    sugar = line_ids(cake)[2]
    response = client.post(
        variants_path(cake),
        json={'name': 'Sugarless', 'operations': [{'op': 'remove_line', 'line_id': sugar}, rescale(sugar, 2)]},
    )
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 1, 'line_id']


def test_an_unknown_op_is_a_422_under_operations(client, cake):
    response = client.post(variants_path(cake), json={'name': 'Odd', 'operations': [{'op': 'paint_it_blue'}]})
    [error] = error_of(response)
    assert error['loc'][:3] == ['body', 'operations', 0]


def test_a_value_of_the_wrong_type_is_refused_not_coerced(client, cake):
    flour = line_ids(cake)[0]
    response = client.post(variants_path(cake), json={'name': 'Odd', 'operations': [rescale(flour, '2')]})
    errors = error_of(response)
    assert errors[0]['loc'][:3] == ['body', 'operations', 0]


def test_a_line_body_naming_a_missing_ingredient_is_a_422_at_that_field(client, cake):
    body = {'id': new_id(), 'ingredient_id': new_id(), 'quantity': 5, 'unit': 'g'}
    response = client.post(
        variants_path(cake),
        json={'name': 'Odd', 'operations': [{'op': 'add_line', 'after_line_id': None, 'line': body}]},
    )
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 0, 'line', 'ingredient_id']


def test_a_line_body_breaking_the_line_rules_is_a_422_at_that_field(client, cake, pantry):
    # '2-3' is a range of 3, not 5.
    body = {'id': new_id(), 'ingredient_id': pantry['Lime zest']['id'], 'quantity_text': '2-3', 'quantity': 5}
    response = client.post(
        variants_path(cake),
        json={'name': 'Odd', 'operations': [{'op': 'add_line', 'after_line_id': None, 'line': body}]},
    )
    [error] = error_of(response)
    assert error['loc'][:4] == ['body', 'operations', 0, 'line']


def test_a_blank_name_is_a_422_and_a_taken_one_a_409(client, cake):
    [error] = error_of(client.post(variants_path(cake), json={'name': ' ​ '}))
    assert error['loc'] == ['body', 'name']
    post(client, variants_path(cake), {'name': 'Extra rich'})
    response = client.post(variants_path(cake), json={'name': 'extra  RICH'})
    assert error_of(response, 409) == "'Hazelnut pound cake' already has a variant named 'Extra rich'"


def test_an_unknown_body_field_is_refused(client, cake):
    response = client.post(variants_path(cake), json={'name': 'Odd', 'status': 'needs_review'})
    [error] = error_of(response)
    assert error['loc'] == ['body', 'status']


# ---- update ----


def test_update_replaces_name_and_operations(client, cake):
    flour, butter, _ = line_ids(cake)
    variant = post(client, variants_path(cake), {'name': 'Extra rich', 'operations': [rescale(butter, 1.5)]})
    ops = [rescale(flour, 0.8), {'op': 'set_meta', 'complexity': 4}]
    updated = put(client, f'{variants_path(cake)}/{variant["id"]}', {'name': 'Lighter', 'operations': ops})
    assert (updated['id'], updated['base_recipe_id'], updated['name'], updated['operations'], updated['status']) == (
        variant['id'],
        cake['id'],
        'Lighter',
        ops,
        'ok',
    )
    assert updated['created_at'] == variant['created_at']
    assert updated['updated_at'] >= variant['updated_at']
    assert client.get(f'{variants_path(cake)}/{variant["id"]}').json() == updated


def test_update_requires_both_fields(client, cake):
    variant = post(client, variants_path(cake), {'name': 'Extra rich'})
    [error] = error_of(client.put(f'{variants_path(cake)}/{variant["id"]}', json={'name': 'Lighter'}))
    assert error['loc'] == ['body', 'operations']


def test_update_validates_targets_and_leaves_the_stored_variant_alone(client, cake):
    butter = line_ids(cake)[1]
    variant = post(client, variants_path(cake), {'name': 'Extra rich', 'operations': [rescale(butter, 1.5)]})
    path = f'{variants_path(cake)}/{variant["id"]}'
    response = client.put(path, json={'name': 'Broken', 'operations': [rescale(new_id(), 2)]})
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 0, 'line_id']
    assert client.get(path).json() == variant


def test_update_to_a_name_taken_by_a_sibling_is_a_409(client, cake):
    post(client, variants_path(cake), {'name': 'Extra rich'})
    other = post(client, variants_path(cake), {'name': 'Lighter'})
    response = client.put(f'{variants_path(cake)}/{other["id"]}', json={'name': 'Extra Rich', 'operations': []})
    assert response.status_code == 409


# ---- delete ----


def test_delete_removes_the_variant(client, cake):
    variant = post(client, variants_path(cake), {'name': 'Extra rich'})
    path = f'{variants_path(cake)}/{variant["id"]}'
    response = client.delete(path)
    assert response.status_code == 204
    assert client.get(path).status_code == 404
    assert client.get(variants_path(cake)).json() == []


# ---- the resolved view ----


def test_view_shows_the_variant_resolved_and_scaled_like_the_recipe_view(client, cake, pantry):
    flour, butter, sugar = line_ids(cake)
    nibs_line = new_id()
    variant = post(
        client,
        variants_path(cake),
        {
            'name': 'Nibbed',
            'operations': [
                rescale(butter, 1.5),
                {'op': 'remove_line', 'line_id': sugar},
                {
                    'op': 'add_line',
                    'after_line_id': flour,
                    'line': {'id': nibs_line, 'ingredient_id': pantry['Cocoa nibs']['id'], 'quantity': 30, 'unit': 'g'},
                },
                {'op': 'set_meta', 'work_time_s': 1500},
            ],
        },
    )
    response = client.get(f'{variants_path(cake)}/{variant["id"]}/view', params={'factor': 2})
    assert response.status_code == 200, response.text
    view = response.json()
    # Base's id and title, the variant named beside it.
    assert (view['id'], view['title'], view['factor'], view['units']) == (
        cake['id'],
        'Hazelnut pound cake',
        2,
        'metric_weight',
    )
    assert view['variant'] == {'id': variant['id'], 'name': 'Nibbed', 'status': 'ok', 'source': None}
    # Lines: flour 200 g x2 = 400 g; nibs 30 g x2 = 60 g, added after flour; butter 200 x1.5 x2 = 600 g; sugar gone.
    assert [(line['id'], line['name'], line['text']) for line in view['lines']] == [
        (flour, 'Hazelnut flour', '400 g'),
        (nibs_line, 'Cocoa nibs', '60 g'),
        (butter, 'Brown butter', '600 g'),
    ]
    # The step that took the sugar keeps only the butter.
    assert view['steps'][0]['input_line_ids'] == [butter]
    assert view['work_time_s'] == 1500
    assert view['yield_text'] == '2 cake'
    assert view['tags'] == [{'id': cake['tags'][0]['id'], 'name': 'Cake', 'kind': 'type'}]
    assert view['stale_operations'] == []


def test_view_takes_the_recipe_views_yield_and_units_params(client, cake):
    butter = line_ids(cake)[1]
    variant = post(client, variants_path(cake), {'name': 'Extra rich', 'operations': [rescale(butter, 1.5)]})
    path = f'{variants_path(cake)}/{variant["id"]}/view'
    # 3 cakes from a 1-cake recipe: factor 3; butter 200 x1.5 x3 = 900 g.
    view = client.get(path, params={'yield_amount': 3, 'units': 'as_entered'}).json()
    assert (view['factor'], view['units'], view['lines'][1]['text']) == (3, 'as_entered', '900 g')
    [error] = error_of(client.get(path, params={'factor': 2, 'yield_amount': 3}))
    assert error['loc'] == ['query', 'yield_amount']
    assert client.get(path, params={'factor': 0}).status_code == 422


def test_view_lists_the_variants_stale_operations_live(client, cake):
    flour, butter, sugar = line_ids(cake)
    ops = [rescale(sugar, 0.5), rescale(butter, 1.5)]
    variant = post(client, variants_path(cake), {'name': 'Less sugar', 'operations': ops})
    put(client, f'/api/recipes/{cake["id"]}', without_line(cake, sugar))
    view = client.get(f'{variants_path(cake)}/{variant["id"]}/view').json()
    assert view['stale_operations'] == [{'index': 0, 'operation': ops[0], 'missing_id': sugar, 'reason': 'missing'}]
    # The rest still applies: butter 200 x1.5 = 300 g.
    assert [line['text'] for line in view['lines']] == ['200 g', '300 g']
    assert view['variant']['status'] == 'needs_review'  # recorded by the base edit


def status_and_broken(client, recipe, variant_id):
    """The variant's stored status, with the place of each stale operation as the view reports it."""
    stored = client.get(f'{variants_path(recipe)}/{variant_id}').json()
    view = client.get(f'{variants_path(recipe)}/{variant_id}/view').json()
    return stored['status'], [s['index'] for s in view['stale_operations']]


def test_a_variant_a_base_edit_broke_can_be_renamed_fixed_bit_by_bit_and_not_broken_further(client, cake):
    flour, butter, sugar = line_ids(cake)
    ops = [rescale(sugar, 0.5), rescale(butter, 1.5), {'op': 'remove_line', 'line_id': sugar}]
    variant = post(client, variants_path(cake), {'name': 'Less sugar', 'operations': ops})
    put(client, f'/api/recipes/{cake["id"]}', without_line(cake, sugar))
    path = f'{variants_path(cake)}/{variant["id"]}'
    # Ops 0 and 2 target the sugar line the base no longer has.
    assert status_and_broken(client, cake, variant['id']) == ('needs_review', [0, 2])

    # Sent back exactly as read: accepted, nothing new is broken.
    stored = client.get(path).json()
    unchanged = put(client, path, {'name': stored['name'], 'operations': stored['operations']})
    assert (unchanged['status'], unchanged['operations']) == ('needs_review', ops)

    # Renamed, the broken ops kept: still needs review.
    renamed = put(client, path, {'name': 'Rich', 'operations': ops})
    assert (renamed['name'], renamed['status']) == ('Rich', 'needs_review')

    # One of the two fixed: still needs review, the other still broken (now at index 1).
    partly = put(client, path, {'name': 'Rich', 'operations': [rescale(butter, 1.5), ops[2]]})
    assert partly['status'] == 'needs_review'
    assert status_and_broken(client, cake, variant['id']) == ('needs_review', [1])

    # A new broken op beside the old one: refused at it, nothing stored.
    ghost = new_id()
    response = client.put(path, json={'name': 'Rich', 'operations': [rescale(butter, 1.5), ops[2], rescale(ghost, 2)]})
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 2, 'line_id']
    assert client.get(path).json() == partly

    # The rest fixed: ok again.
    fixed = put(client, path, {'name': 'Rich', 'operations': [rescale(butter, 1.5)]})
    assert fixed['status'] == 'ok'
    assert status_and_broken(client, cake, variant['id']) == ('ok', [])


def test_a_stale_op_cannot_be_brought_into_a_variant_from_elsewhere(client, cake):
    flour, butter, sugar = line_ids(cake)
    broken = post(client, variants_path(cake), {'name': 'Less sugar', 'operations': [rescale(sugar, 0.5)]})
    healthy = post(client, variants_path(cake), {'name': 'Rich'})
    put(client, f'/api/recipes/{cake["id"]}', without_line(cake, sugar))
    assert client.get(f'{variants_path(cake)}/{broken["id"]}').json()['status'] == 'needs_review'
    # The same op is new to the healthy variant, so it is refused there.
    response = client.put(
        f'{variants_path(cake)}/{healthy["id"]}', json={'name': 'Rich', 'operations': broken['operations']}
    )
    assert error_of(response)[0]['loc'] == ['body', 'operations', 0, 'line_id']


# ---- remove_tag that would change nothing ----


def test_removing_a_tag_that_does_not_exist_is_a_422(client, cake):
    response = client.post(
        variants_path(cake), json={'name': 'Odd', 'operations': [{'op': 'remove_tag', 'tag_id': new_id()}]}
    )
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 0, 'tag_id']


def test_removing_a_tag_the_base_does_not_carry_is_a_422(client, cake):
    other = post(client, '/api/recipes', {'title': 'Lime curd', 'tags': [{'name': 'Curd', 'kind': 'type'}]})
    curd_tag = other['tags'][0]['id']
    response = client.post(
        variants_path(cake), json={'name': 'Odd', 'operations': [{'op': 'remove_tag', 'tag_id': curd_tag}]}
    )
    [error] = error_of(response)
    assert error['loc'] == ['body', 'operations', 0, 'tag_id']
    assert 'Hazelnut pound cake' in error['msg']


def test_removing_the_same_tag_twice_is_a_422_at_the_second(client, cake):
    cake_tag = cake['tags'][0]['id']
    ops = [{'op': 'remove_tag', 'tag_id': cake_tag}, {'op': 'remove_tag', 'tag_id': cake_tag}]
    [error] = error_of(client.post(variants_path(cake), json={'name': 'Untagged', 'operations': ops}))
    # The first removed it; the second would change nothing.
    assert error['loc'] == ['body', 'operations', 1, 'tag_id']


def test_removing_a_tag_the_base_carries_or_the_patch_added_is_accepted(client, cake):
    other = post(client, '/api/recipes', {'title': 'Lime curd', 'tags': [{'name': 'Curd', 'kind': 'type'}]})
    curd_tag = other['tags'][0]['id']
    cake_tag = cake['tags'][0]['id']
    ops = [
        {'op': 'remove_tag', 'tag_id': cake_tag},
        {'op': 'add_tag', 'tag_id': curd_tag},
        {'op': 'remove_tag', 'tag_id': curd_tag},
    ]
    variant = post(client, variants_path(cake), {'name': 'Untagged', 'operations': ops})
    assert variant['operations'] == ops


def test_a_remove_tag_a_base_edit_left_without_effect_can_be_sent_back(client, cake):
    cake_tag = cake['tags'][0]['id']
    variant = post(
        client, variants_path(cake), {'name': 'Untagged', 'operations': [{'op': 'remove_tag', 'tag_id': cake_tag}]}
    )
    put(client, f'/api/recipes/{cake["id"]}', replace_body(cake, tags=[]))
    path = f'{variants_path(cake)}/{variant["id"]}'
    put(client, path, {'name': 'Renamed', 'operations': variant['operations']})


# ---- a recipe line naming a sub-recipe's variant ----


@pytest.fixture
def curd(client, pantry):
    """Lemon curd, 300 g, with a 'Lime' variant."""
    recipe = post(
        client,
        '/api/recipes',
        {
            'title': 'Lemon curd',
            'yield_quantity': 300,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': pantry['Muscovado']['id'], 'quantity': 100, 'unit': 'g'}],
        },
    )
    lime = post(
        client,
        variants_path(recipe),
        {
            'name': 'Lime',
            'operations': [
                {
                    'op': 'add_line',
                    'after_line_id': None,
                    'line': {'id': new_id(), 'ingredient_id': pantry['Lime zest']['id'], 'quantity': 5, 'unit': 'g'},
                }
            ],
        },
    )
    return recipe, lime


def tart_body(curd_id, variant_id):
    return {
        'title': 'Curd tart',
        'lines': [{'sub_recipe_id': curd_id, 'sub_recipe_variant_id': variant_id, 'quantity': 1}],
    }


def test_a_line_names_a_sub_recipe_variant_and_a_put_round_trips_it(client, curd):
    recipe, lime = curd
    tart = post(client, '/api/recipes', tart_body(recipe['id'], lime['id']))
    assert tart['lines'][0]['sub_recipe_variant_id'] == lime['id']
    # Sending back what was read keeps the variant (it used to come back null).
    updated = put(client, f'/api/recipes/{tart["id"]}', replace_body(tart, title='Lime curd tart'))
    assert updated['lines'][0]['sub_recipe_variant_id'] == lime['id']
    assert client.get(f'/api/recipes/{tart["id"]}').json()['lines'][0]['sub_recipe_variant_id'] == lime['id']
    # The recipe view resolves the line with the variant: the curd shows the lime zest it adds.
    view = client.get(f'/api/recipes/{tart["id"]}/view').json()
    assert [line['name'] for line in view['lines'][0]['sub_recipe']['lines']] == ['Lime zest', 'Muscovado']


def test_the_view_names_the_sub_recipe_variant_a_line_uses(client, curd):
    recipe, lime = curd
    body = tart_body(recipe['id'], lime['id'])
    body['lines'].append({'sub_recipe_id': recipe['id'], 'quantity': 1})
    body['steps'] = [{'text': 'Fill.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '1/2'}]}]
    tart = post(client, '/api/recipes', body)
    view = client.get(f'/api/recipes/{tart["id"]}/view').json()
    limed, plain = view['lines']
    assert (limed['name'], limed['display_name']) == ('Lemon curd', 'Lemon curd (Lime)')
    assert (limed['sub_recipe']['id'], limed['sub_recipe']['title']) == (recipe['id'], 'Lemon curd')
    assert limed['sub_recipe']['variant'] == {'id': lime['id'], 'name': 'Lime'}
    # The step takes half of the curd as the line names it.
    [portion] = view['steps'][0]['portions'].values()
    assert (portion['text'], portion['display_name']) == ('½', 'Lemon curd (Lime)')
    # The same recipe on a line without a variant is itself.
    assert (plain['name'], plain['display_name']) == ('Lemon curd', 'Lemon curd')
    assert plain['sub_recipe']['variant'] is None


def test_the_view_names_a_sub_recipe_variant_at_every_level_and_one_a_variant_switches_to(client, curd):
    recipe, lime = curd
    tart = post(client, '/api/recipes', tart_body(recipe['id'], None))
    line_id = tart['lines'][0]['id']
    switch = {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': lime['id']}
    limed = post(client, variants_path(tart), {'name': 'Limed', 'operations': [switch]})
    [line] = client.get(f'{variants_path(tart)}/{limed["id"]}/view').json()['lines']
    assert line['display_name'] == 'Lemon curd (Lime)'
    assert line['sub_recipe']['variant'] == {'id': lime['id'], 'name': 'Lime'}
    # A platter of that variant: the tart is named as it is, and so is the curd inside it.
    platter = {'title': 'Platter', 'lines': tart_body(tart['id'], limed['id'])['lines']}
    platter = post(client, '/api/recipes', platter)
    [line] = client.get(f'/api/recipes/{platter["id"]}/view').json()['lines']
    assert line['display_name'] == 'Curd tart (Limed)'
    assert line['sub_recipe']['variant'] == {'id': limed['id'], 'name': 'Limed'}
    [inner] = line['sub_recipe']['lines']
    assert (inner['id'], inner['display_name']) == (line_id, 'Lemon curd (Lime)')


def test_a_line_without_a_variant_reads_null(client, curd):
    recipe, _ = curd
    tart = post(
        client, '/api/recipes', {'title': 'Curd tart', 'lines': [{'sub_recipe_id': recipe['id'], 'quantity': 1}]}
    )
    assert tart['lines'][0]['sub_recipe_variant_id'] is None


def test_a_put_line_must_say_its_variant(client, curd):
    recipe, lime = curd
    tart = post(client, '/api/recipes', tart_body(recipe['id'], lime['id']))
    body = replace_body(tart)
    del body['lines'][0]['sub_recipe_variant_id']
    [error] = error_of(client.put(f'/api/recipes/{tart["id"]}', json=body))
    assert error['loc'] == ['body', 'lines', 0, 'sub_recipe_variant_id']


def test_a_variant_of_another_recipe_is_a_422_on_the_line(client, cake, curd):
    recipe, _ = curd
    cake_variant = post(client, variants_path(cake), {'name': 'Extra rich'})
    [error] = error_of(client.post('/api/recipes', json=tart_body(recipe['id'], cake_variant['id'])))
    assert error['loc'] == ['body', 'lines', 0, 'sub_recipe_variant_id']
    assert error['msg'] == "'Extra rich' is a variant of 'Hazelnut pound cake', not of the sub-recipe 'Lemon curd'"


def test_an_unknown_variant_is_a_422_on_the_line(client, curd):
    recipe, _ = curd
    [error] = error_of(client.post('/api/recipes', json=tart_body(recipe['id'], new_id())))
    assert error['loc'] == ['body', 'lines', 0, 'sub_recipe_variant_id']


def test_an_ingredient_line_cannot_name_a_variant(client, curd, pantry):
    _, lime = curd
    line = {'ingredient_id': pantry['Lime zest']['id'], 'quantity': 5, 'unit': 'g', 'sub_recipe_variant_id': lime['id']}
    [error] = error_of(client.post('/api/recipes', json={'title': 'Zest', 'lines': [line]}))
    assert error['loc'] == ['body', 'lines', 0, 'sub_recipe_variant_id']


def test_deleting_a_variant_a_line_uses_is_a_409_naming_the_recipe(client, curd):
    recipe, lime = curd
    post(client, '/api/recipes', tart_body(recipe['id'], lime['id']))
    response = client.delete(f'{variants_path(recipe)}/{lime["id"]}')
    assert error_of(response, 409) == (
        "variant 'Lime' of 'Lemon curd' is used by 'Curd tart'; switch them to another variant first"
    )
    assert client.get(f'{variants_path(recipe)}/{lime["id"]}').status_code == 200


# ---- a stored patch this Recipeasy cannot read ----


def store_future_patch(database, variant_id):
    """What a newer Recipeasy might have written: format version 99, with an op this one does not know."""
    with database:
        database.execute(
            'UPDATE variant SET format_version = 99, operations = ? WHERE id = ?',
            (json.dumps([{'op': 'from_the_future'}]), variant_id),
        )


def test_an_unreadable_variant_is_listed_as_unreadable_beside_the_others(client, cake, database):
    readable = post(client, variants_path(cake), {'name': 'Extra rich'})
    future = post(client, variants_path(cake), {'name': 'Future'})
    store_future_patch(database, future['id'])
    listed = client.get(variants_path(cake))
    assert listed.status_code == 200
    assert [(v['change_count'], v['derived_tags'] is None) for v in listed.json()] == [(0, False), (None, True)]
    assert [(v['name'], v['status'], v['stale_operation_count'], v['unreadable_reason']) for v in listed.json()] == [
        ('Extra rich', 'ok', 0, None),
        (
            'Future',
            'unreadable',
            None,
            "variant 'Future' cannot be read: patch format version 99 is newer than this Recipeasy knows (1); "
            'upgrade Recipeasy to read it',
        ),
    ]
    assert client.get(f'{variants_path(cake)}/{readable["id"]}').status_code == 200


def test_reading_viewing_or_updating_an_unreadable_variant_is_a_409_saying_why(client, cake, database):
    future = post(client, variants_path(cake), {'name': 'Future'})
    store_future_patch(database, future['id'])
    path = f'{variants_path(cake)}/{future["id"]}'
    message = (
        "variant 'Future' cannot be read: patch format version 99 is newer than this Recipeasy knows (1); "
        'upgrade Recipeasy to read it'
    )
    assert error_of(client.get(path), 409) == message
    assert error_of(client.get(f'{path}/view'), 409) == message
    # Overwriting it would lose what the newer version stored.
    assert error_of(client.put(path, json={'name': 'Future', 'operations': []}), 409) == message


def test_an_unreadable_variant_can_still_be_deleted(client, cake, database):
    future = post(client, variants_path(cake), {'name': 'Future'})
    store_future_patch(database, future['id'])
    assert client.delete(f'{variants_path(cake)}/{future["id"]}').status_code == 204
    assert client.get(variants_path(cake)).json() == []


def test_editing_a_base_with_an_unreadable_variant_saves_and_marks_it_needs_review(client, cake, database):
    future = post(client, variants_path(cake), {'name': 'Future'})
    store_future_patch(database, future['id'])
    put(client, f'/api/recipes/{cake["id"]}', replace_body(cake, title='Hazelnut loaf'))
    stored = database.execute('SELECT status FROM variant WHERE id = ?', (future['id'],)).fetchone()[0]
    assert stored == 'needs_review'
    # Still listed as unreadable: that says more than the stored status.
    assert client.get(variants_path(cake)).json()[0]['status'] == 'unreadable'


# ---- a variant another variant's patch switches to ----


@pytest.fixture
def tart_with_switch(client, curd):
    """A curd tart whose 'Lime' variant switches its curd line to the curd's 'Lime' variant."""
    recipe, lime = curd
    tart = post(
        client, '/api/recipes', {'title': 'Curd tart', 'lines': [{'sub_recipe_id': recipe['id'], 'quantity': 1}]}
    )
    switch = {'op': 'switch_sub_variant', 'line_id': tart['lines'][0]['id'], 'variant_id': lime['id']}
    lime_tart = post(client, variants_path(tart), {'name': 'Lime', 'operations': [switch]})
    return recipe, lime, tart, lime_tart


def test_deleting_a_variant_another_variants_patch_switches_to_is_a_409(client, tart_with_switch):
    curd, lime, _, _ = tart_with_switch
    response = client.delete(f'{variants_path(curd)}/{lime["id"]}')
    assert error_of(response, 409) == (
        "variant 'Lime' of 'Lemon curd' is used by variant 'Lime' of 'Curd tart'; remove it from that variant first"
    )


def test_an_unreadable_switch_target_can_still_be_deleted_and_its_switchers_need_review(
    client, tart_with_switch, database
):
    curd, lime, tart, lime_tart = tart_with_switch
    store_future_patch(database, lime['id'])
    assert client.delete(f'{variants_path(curd)}/{lime["id"]}').status_code == 204
    # The tart's switch now names a variant that is gone.
    assert status_and_broken(client, tart, lime_tart['id']) == ('needs_review', [0])


# ---- a line body the stored version already had ----


@pytest.fixture
def glaze(client, pantry):
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Glaze',
            'yield_quantity': 1,
            'yield_unit': 'batch',
            'lines': [{'ingredient_id': pantry['Muscovado']['id'], 'quantity': 50, 'unit': 'g'}],
        },
    )


def glaze_contains_cake(client, glaze, cake):
    """Edit the glaze to take the cake (allowed: nothing stored contains the glaze yet, only a patch)."""
    body = replace_body(glaze)
    body['lines'].append(
        {
            'group_label': None,
            'quantity_text': None,
            'quantity': 1,
            'unit': None,
            'item_size': None,
            'ingredient_id': None,
            'sub_recipe_id': cake['id'],
            'sub_recipe_variant_id': None,
            'optional': False,
            'prep_note': None,
        }
    )
    put(client, f'/api/recipes/{glaze["id"]}', body)


def add_glaze(glaze):
    line = {'id': new_id(), 'sub_recipe_id': glaze['id'], 'quantity': 1}
    return {'op': 'add_line', 'after_line_id': None, 'line': line}


def test_a_line_body_kept_unchanged_is_not_rechecked_against_later_edits(client, cake, glaze):
    variant = post(client, variants_path(cake), {'name': 'Glazed', 'operations': [add_glaze(glaze)]})
    glaze_contains_cake(client, glaze, cake)
    path = f'{variants_path(cake)}/{variant["id"]}'
    stored = client.get(path).json()
    # Sent back as read (renamed): the glaze line is as stored, so the later glaze edit does not refuse it.
    resent = put(client, path, {'name': 'Glazed again', 'operations': stored['operations']})
    assert (resent['name'], resent['operations']) == ('Glazed again', stored['operations'])


def test_a_new_line_body_is_still_checked_for_a_cycle(client, cake, glaze):
    variant = post(client, variants_path(cake), {'name': 'Plain'})
    glaze_contains_cake(client, glaze, cake)
    path = f'{variants_path(cake)}/{variant["id"]}'
    response = client.put(path, json={'name': 'Plain', 'operations': [add_glaze(glaze)]})
    assert response.status_code == 409
    assert 'Glaze' in response.json()['detail']


def test_a_changed_line_body_is_checked_again(client, cake, glaze):
    op = add_glaze(glaze)
    variant = post(client, variants_path(cake), {'name': 'Glazed', 'operations': [op]})
    glaze_contains_cake(client, glaze, cake)
    changed = {**op, 'line': {**op['line'], 'quantity': 2}}
    response = client.put(f'{variants_path(cake)}/{variant["id"]}', json={'name': 'Glazed', 'operations': [changed]})
    assert response.status_code == 409


def test_an_unreadable_variant_a_recipe_line_uses_still_cannot_be_deleted(client, curd, database):
    recipe, lime = curd
    post(client, '/api/recipes', tart_body(recipe['id'], lime['id']))
    store_future_patch(database, lime['id'])
    response = client.delete(f'{variants_path(recipe)}/{lime["id"]}')
    assert error_of(response, 409) == (
        "variant 'Lime' of 'Lemon curd' is used by 'Curd tart'; switch them to another variant first"
    )


@pytest.mark.parametrize('page', ['view', 'shopping-list'])
def test_a_page_using_an_unreadable_variant_says_so_and_never_shows_the_plain_recipe(client, curd, database, page):
    recipe, lime = curd
    tart = post(client, '/api/recipes', tart_body(recipe['id'], lime['id']))
    store_future_patch(database, lime['id'])
    message = error_of(client.get(f'/api/recipes/{tart["id"]}/{page}'), 409)
    assert message.startswith("variant 'Lime' cannot be read: ")


# ---- the resolved form, for the variant editor ----


def test_resolved_gives_the_variant_as_a_stored_recipe_unscaled(client, cake, pantry):
    flour, butter, sugar = line_ids(cake)
    cream, bake = (step['id'] for step in cake['steps'])
    nibs_line, rest_step = new_id(), new_id()
    nibbed = client.post('/api/tags', json={'name': 'Nibbed', 'kind': 'other'}).json()
    variant = post(
        client,
        variants_path(cake),
        {
            'name': 'Nibbed',
            'operations': [
                {
                    'op': 'replace_line',
                    'line_id': butter,
                    'line': {'ingredient_id': pantry['Brown butter']['id'], 'quantity_text': '180 g', 'unit': 'g'},
                },
                {'op': 'remove_line', 'line_id': sugar},
                {
                    'op': 'add_line',
                    'after_line_id': flour,
                    'line': {'id': nibs_line, 'ingredient_id': pantry['Cocoa nibs']['id'], 'quantity': 30, 'unit': 'g'},
                },
                {'op': 'add_step', 'after_step_id': cream, 'step': {'id': rest_step, 'text': 'Rest 10 min.'}},
                {'op': 'remove_tag', 'tag_id': cake['tags'][0]['id']},
                {'op': 'add_tag', 'tag_id': nibbed['id']},
                {'op': 'set_meta', 'complexity': 4},
            ],
        },
    )
    response = client.get(f'{variants_path(cake)}/{variant["id"]}/resolved')
    assert response.status_code == 200, response.text
    resolved = response.json()
    # The base's own fields, under its id and title.
    assert (resolved['id'], resolved['title'], resolved['yield_quantity'], resolved['work_time_s']) == (
        cake['id'],
        'Hazelnut pound cake',
        1,
        1200,
    )
    assert resolved['complexity'] == 4
    # flour as stored; nibs added after it; butter replaced as typed (180 g), keeping its id; sugar gone.
    assert [
        (line['id'], line['ingredient_name'], line['quantity_text'], line['quantity'], line['unit'])
        for line in resolved['lines']
    ] == [
        (flour, 'Hazelnut flour', None, 200, 'g'),
        (nibs_line, 'Cocoa nibs', None, 30, 'g'),
        (butter, 'Brown butter', '180 g', 180, 'g'),
    ]
    # The creaming step loses the removed sugar; the new step sits after it.
    assert [(step['id'], step['text'], step['input_line_ids']) for step in resolved['steps']] == [
        (cream, 'Cream the butter and sugar.', [butter]),
        (rest_step, 'Rest 10 min.', []),
        (bake, 'Fold in the flour; bake 50 min.', [flour]),
    ]
    assert resolved['tags'] == [nibbed]


def test_resolved_leaves_out_stale_operations(client, cake):
    flour, butter, sugar = line_ids(cake)
    ops = [rescale(sugar, 0.5), rescale(butter, 1.5)]
    variant = post(client, variants_path(cake), {'name': 'Less sugar', 'operations': ops})
    put(client, f'/api/recipes/{cake["id"]}', without_line(cake, sugar))
    resolved = client.get(f'{variants_path(cake)}/{variant["id"]}/resolved').json()
    # butter 200 g x1.5 = 300 g; the text it was typed as is kept.
    assert [(line['id'], line['quantity']) for line in resolved['lines']] == [(flour, 200), (butter, 300)]


def test_resolved_is_404_for_another_recipes_variant_and_409_when_unreadable(client, cake, database):
    other = post(client, '/api/recipes', {'title': 'Plain loaf'})
    variant = post(client, variants_path(cake), {'name': 'Plain'})
    assert client.get(f'{variants_path(other)}/{variant["id"]}/resolved').status_code == 404
    store_future_patch(database, variant['id'])
    assert client.get(f'{variants_path(cake)}/{variant["id"]}/resolved').status_code == 409
