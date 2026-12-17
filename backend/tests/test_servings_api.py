"""Servings and a measured weight (#75) through the recipe API, the scaled endpoint and the view.

State is built through the API with invented recipes. Every expected value is worked out by hand in the
comments, from the rounding rules in the design doc: servings round down, weights as any quantity.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.domain.patch import SetMeta
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.main import create_app
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as variant_repo


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, body):
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def put_body(recipe, **changes):
    """A full PUT body for a stored recipe with no lines or steps."""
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
        'servings_low',
        'servings_high',
        'measured_weight_g',
        'source',
        'notes',
        'region',
        'region_inferred',
    )
    return {key: recipe[key] for key in keys} | {'lines': [], 'steps': [], 'tags': []} | changes


@pytest.fixture
def sponge(client):
    """An invented sponge: 2 layers, serving 8-10, weighed at 1200 g."""
    return post(
        client,
        {
            'title': 'Sponge layers',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'servings_low': 8,
            'servings_high': 10,
            'measured_weight_g': 1200,
        },
    )


# ---- stored and edited ----


def test_servings_and_a_measured_weight_are_stored_and_read_back(client, sponge):
    assert (sponge['servings_low'], sponge['servings_high'], sponge['measured_weight_g']) == (8, 10, 1200)
    fetched = client.get(f'/api/recipes/{sponge["id"]}').json()
    assert (fetched['servings_low'], fetched['servings_high'], fetched['measured_weight_g']) == (8, 10, 1200)
    listed = client.get('/api/recipes').json()
    assert (listed[0]['servings_low'], listed[0]['servings_high'], listed[0]['measured_weight_g']) == (8, 10, 1200)


def test_a_new_recipe_has_no_servings_or_measured_weight_unless_given(client):
    created = post(client, {'title': 'Plain scones'})
    assert (created['servings_low'], created['servings_high'], created['measured_weight_g']) == (None, None, None)


def test_a_put_edits_and_clears_them(client, sponge):
    response = client.put(
        f'/api/recipes/{sponge["id"]}', json=put_body(sponge, servings_low=6, servings_high=None, measured_weight_g=900)
    )
    assert response.status_code == 200, response.text
    edited = response.json()
    assert (edited['servings_low'], edited['servings_high'], edited['measured_weight_g']) == (6, None, 900)


def test_a_put_must_send_them_so_none_is_erased_by_omission(client, sponge):
    body = put_body(sponge)
    for key in ('servings_low', 'servings_high', 'measured_weight_g'):
        del body[key]
    response = client.put(f'/api/recipes/{sponge["id"]}', json=body)
    assert response.status_code == 422
    missing = {tuple(e['loc']) for e in response.json()['detail'] if e['type'] == 'missing'}
    assert missing == {('body', 'servings_low'), ('body', 'servings_high'), ('body', 'measured_weight_g')}


@pytest.mark.parametrize(
    ('fields', 'loc'),
    [
        ({'servings_high': 10}, ('body', 'servings_high')),  # a high end needs a low one
        ({'servings_low': 10, 'servings_high': 8}, ('body', 'servings_high')),
        ({'servings_low': 0}, ('body', 'servings_low')),
        ({'servings_low': 2.5}, ('body', 'servings_low')),
        ({'servings_low': 10_001}, ('body', 'servings_low')),  # bounded, far past any kitchen
        ({'measured_weight_g': 0}, ('body', 'measured_weight_g')),
        ({'measured_weight_g': -100}, ('body', 'measured_weight_g')),
    ],
)
def test_bad_servings_or_measured_weight_are_a_422_naming_the_field(client, fields, loc):
    response = client.post('/api/recipes', json={'title': 'Fig loaf'} | fields)
    assert response.status_code == 422, response.text
    assert loc in {tuple(e['loc'][:2]) for e in response.json()['detail']}


# ---- a weight of a recipe with a counted yield ----


def test_a_weight_line_of_a_weighed_sub_recipe_reports_its_factor(client, sponge):
    trifle = post(
        client,
        {
            'title': 'Trifle',
            'lines': [{'sub_recipe_id': sponge['id'], 'quantity_text': '400', 'quantity': 400, 'unit': 'g'}],
        },
    )
    assert trifle['lines'][0]['sub_recipe_factor'] == pytest.approx(1 / 3)  # 400 g of 1200 g, to 10 digits


def test_removing_a_measured_weight_a_line_relies_on_is_a_409(client, sponge):
    post(client, {'title': 'Trifle', 'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 400, 'unit': 'g'}]})
    response = client.put(f'/api/recipes/{sponge["id"]}', json=put_body(sponge, measured_weight_g=None))
    assert response.status_code == 409
    assert 'Trifle' in response.json()['detail']


def test_the_scaled_endpoint_scales_servings_down_to_whole_ones_and_the_measured_weight(client, sponge):
    trifle = post(
        client,
        {
            'title': 'Trifle',
            'servings_low': 6,
            'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 400, 'unit': 'g'}],
        },
    )
    scaled = client.get(f'/api/recipes/{trifle["id"]}/scaled', params={'factor': 1.5}).json()
    assert (scaled['recipe']['servings_low'], scaled['recipe']['servings_high']) == (9, None)  # 6 x 1.5
    (node,) = scaled['sub_recipes']
    assert node['factor'] == pytest.approx(0.5)  # 1.5 x 400/1200
    # 8-10 x 0.5 = 4-5 servings; 1200 g x 0.5 = 600 g
    assert (node['recipe']['servings_low'], node['recipe']['servings_high']) == (4, 5)
    assert node['recipe']['measured_weight_g'] == pytest.approx(600)
    assert node['flags'] == []


# ---- the view ----


def test_the_view_shows_servings_and_the_measured_weight_scaled(client, sponge):
    view = client.get(f'/api/recipes/{sponge["id"]}/view', params={'factor': 1.5}).json()
    assert view['servings_text'] == '12–15'  # 8-10 x 1.5
    assert view['measured_weight_text'] == '1.8 kg'  # 1200 g x 1.5 = 1800 g
    assert (view['servings_low'], view['servings_high'], view['measured_weight_g']) == (12, 15, 1800)


def test_the_view_rounds_servings_down(client, sponge):
    view = client.get(f'/api/recipes/{sponge["id"]}/view', params={'factor': 0.25}).json()
    assert view['servings_text'] == '2'  # 8-10 x 0.25 = 2-2.5: both round down to 2
    assert view['measured_weight_text'] == '300 g'  # 1200 g x 0.25
    assert (view['servings_low'], view['servings_high']) == (2, 2.5)  # as the arithmetic gives them


def test_the_view_without_servings_or_a_measured_weight_shows_neither(client):
    plain = post(client, {'title': 'Plain scones'})
    view = client.get(f'/api/recipes/{plain["id"]}/view').json()
    assert (view['servings_text'], view['measured_weight_text']) == (None, None)


def test_the_view_scales_to_a_target_weight_through_the_measured_weight(client, sponge):
    response = client.get(f'/api/recipes/{sponge["id"]}/view', params={'yield_amount': 1800, 'yield_unit': 'g'})
    assert response.status_code == 200, response.text
    view = response.json()
    assert view['factor'] == pytest.approx(1.5)  # 1800 g of 1200 g
    assert view['yield_text'] == '3 layers'  # 2 layers x 1.5


def test_a_target_weight_of_an_unweighed_counted_yield_is_still_a_422(client):
    unweighed = post(client, {'title': 'Sponge layers', 'yield_quantity': 2, 'yield_unit': 'layers'})
    response = client.get(f'/api/recipes/{unweighed["id"]}/view', params={'yield_amount': 1800, 'yield_unit': 'g'})
    assert response.status_code == 422


def test_a_line_choosing_a_weighed_variant_reports_the_same_factor_as_scaling(client, tmp_path, sponge):
    # The variant 'Dense' weighs 800 g (the sponge 1200 g). Lines can't name a variant through this API yet,
    # so the variant and the trifle choosing it are stored through the repositories.
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    dense = variant_repo.create_variant(
        conn,
        Variant(
            id=str(uuid.uuid4()),
            base_recipe_id=sponge['id'],
            name='Dense',
            operations=(SetMeta(op='set_meta', measured_weight_g=800.0),),
        ),
    )
    line = IngredientLine(
        id=str(uuid.uuid4()),
        position=0,
        quantity_text='400 g',
        quantity=400,
        unit='g',
        sub_recipe_id=sponge['id'],
        sub_recipe_variant_id=dense.id,
    )
    trifle = recipe_repo.create_recipe(
        conn, Recipe(id=str(uuid.uuid4()), title='Trifle', lines=(line,)), minted_ids={line.id}
    )
    conn.close()

    stored = client.get(f'/api/recipes/{trifle.id}').json()
    scaled = client.get(f'/api/recipes/{trifle.id}/scaled', params={'factor': 1}).json()
    assert stored['lines'][0]['sub_recipe_factor'] == pytest.approx(0.5)  # 400 g of 800 g, not of 1200 g
    assert scaled['sub_recipes'][0]['factor'] == pytest.approx(0.5)


def test_the_scaled_endpoint_collapses_equal_whole_servings_to_one_number(client):
    loaf = post(client, {'title': 'Fig loaf', 'servings_low': 8, 'servings_high': 9})
    scaled = client.get(f'/api/recipes/{loaf["id"]}/scaled', params={'factor': 0.5}).json()
    # 8-9 x 0.5 = 4-4.5: both ends round down to 4, so one number, as the view shows "4"
    assert (scaled['recipe']['servings_low'], scaled['recipe']['servings_high']) == (4, None)
