"""The sample-data seed (`recipeasy-seed`): invented recipes in a throwaway data dir.

Expected values come from the seed's recipe specs as written by hand (the invented recipes), and
are checked through the real app over the seeded dir, the way a developer would see them.
"""

import io
import sqlite3

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from recipeasy import db, seed
from recipeasy.main import create_app

EXPECTED_TITLES = ['Cocoa breakfast pancakes', 'Lemon thyme drizzle loaf', 'Plain oat biscuits']


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'seeded'


@pytest.fixture
def seeded(data_dir):
    assert seed.main(['--data-dir', str(data_dir)]) == 0
    return data_dir


@pytest.fixture
def client(seeded):
    with TestClient(create_app(data_dir=seeded)) as test_client:
        yield test_client


def recipe_by_title(client, title):
    summaries = client.get('/api/recipes').json()
    [summary] = [s for s in summaries if s['title'] == title]
    response = client.get(f'/api/recipes/{summary["id"]}')
    assert response.status_code == 200
    return response.json()


def line_for(recipe, ingredient_name):
    [line] = [line for line in recipe['lines'] if line['ingredient_name'] == ingredient_name]
    return line


def snapshot(data_dir):
    """Every row of every table, plus the photo files: what 'unchanged' means for a data dir."""
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        rows = {t: sorted(map(repr, conn.execute(f'SELECT * FROM "{t}"'))) for t in tables}
    finally:
        conn.close()
    photo_dir = data_dir / 'photos'
    files = sorted((p.name, p.read_bytes()) for p in photo_dir.iterdir()) if photo_dir.is_dir() else []
    return rows, files


def test_seeds_the_expected_recipes_into_an_empty_dir(client):
    titles = [s['title'] for s in client.get('/api/recipes').json()]

    assert titles == EXPECTED_TITLES


def test_plain_recipe(client):
    recipe = recipe_by_title(client, 'Plain oat biscuits')

    assert recipe['yield_quantity'] == 16
    assert recipe['yield_unit'] == 'biscuits'
    assert [line['ingredient_name'] for line in recipe['lines']] == [
        'Rolled oats',
        'All-purpose flour',
        'Butter',
        'Brown sugar',
        'Honey',
        'Baking soda',
        'Salt',
    ]
    oats = line_for(recipe, 'Rolled oats')
    assert (oats['quantity_text'], oats['quantity'], oats['unit']) == ('150 g', 150, 'g')
    assert (oats['normalised_quantity'], oats['normalised_unit']) == (150, 'g')
    # "a pinch" is unmeasured: no quantity, so nothing to normalise.
    salt = line_for(recipe, 'Salt')
    assert (salt['quantity_text'], salt['quantity'], salt['unit']) == ('a pinch', None, None)
    assert salt['normalised_quantity'] is None
    assert len(recipe['steps']) == 4
    assert all(not s['input_line_ids'] and not s['input_step_ids'] for s in recipe['steps'])
    assert recipe['photo_url'] is None


def test_recipe_with_step_inputs_groups_optional_and_free_text_unit(client):
    recipe = recipe_by_title(client, 'Lemon thyme drizzle loaf')
    lines = {line['id']: line for line in recipe['lines']}
    steps = recipe['steps']

    assert {line['group_label'] for line in recipe['lines']} == {'Cake', 'Drizzle'}
    # 3 medium eggs: counted, sized; 3 × 44 g (the seeded USDA medium-egg weight) = 132 g.
    eggs = line_for(recipe, 'Egg')
    assert (eggs['quantity'], eggs['unit'], eggs['item_size']) == (3, None, 'm')
    assert (eggs['normalised_quantity'], eggs['normalised_unit']) == (132, 'g')
    # "3 lemons": a bare count of a new ingredient with no known weight, so its weight stays unknown.
    lemons = line_for(recipe, 'Lemon')
    assert (lemons['quantity_text'], lemons['quantity'], lemons['unit']) == ('3', 3, None)
    assert lemons['normalised_quantity'] is None
    thyme = line_for(recipe, 'Fresh thyme')
    assert (thyme['quantity_text'], thyme['quantity'], thyme['unit']) == ('2 sprigs', 2, 'sprigs')
    assert thyme['normalised_quantity'] is None
    vanilla = line_for(recipe, 'Vanilla extract')
    assert vanilla['optional'] is True
    assert sum(line['optional'] for line in recipe['lines']) == 1

    # The first step rubs the zest into the sugar; the last pours the drizzle over the baked loaf.
    first, bake, drizzle, last = steps[0], steps[4], steps[5], steps[-1]
    assert {lines[i]['ingredient_name'] for i in first['input_line_ids']} == {'Granulated sugar', 'Lemon'}
    assert steps[1]['input_step_ids'] == [first['id']]
    assert (bake['duration_s'], bake['temperature'], bake['temperature_unit']) == (50 * 60, 180, 'C')
    assert {lines[i]['ingredient_name'] for i in drizzle['input_line_ids']} == {'Powdered sugar', 'Fresh thyme'}
    assert last['input_step_ids'] == [bake['id'], drizzle['id']]

    assert (recipe['work_time_s'], recipe['total_time_s'], recipe['complexity']) == (25 * 60, 90 * 60, 4)
    assert recipe['tin_size'] == '900 g loaf tin'
    assert recipe['source'] == 'https://example.com/recipes/lemon-thyme-drizzle-loaf'
    assert 'thyme' in recipe['notes']
    assert {(t['name'], t['kind']) for t in recipe['tags']} == {('Cake', 'type'), ('Afternoon tea', 'occasion')}


def test_ranges_and_large_eggs(client):
    recipe = recipe_by_title(client, 'Cocoa breakfast pancakes')

    milk = line_for(recipe, 'Whole milk')
    # A range keeps its typed text; quantity holds the high end.
    assert (milk['quantity_text'], milk['quantity'], milk['unit']) == ('250-300 ml', 300, 'ml')
    eggs = line_for(recipe, 'Egg')
    assert (eggs['quantity'], eggs['item_size']) == (2, 'l')
    assert (eggs['normalised_quantity'], eggs['normalised_unit']) == (100, 'g')  # 2 × 50 g large
    syrup = line_for(recipe, 'Maple syrup')
    assert (syrup['quantity_text'], syrup['quantity'], syrup['unit']) == ('2-3 tbsp', 3, 'tbsp')
    assert recipe['yield_label'] == 'about 10 pancakes'


def test_seed_creates_new_catalogue_ingredients(client):
    names = {i['name'] for i in client.get('/api/ingredients').json()}

    assert {'Lemon', 'Fresh thyme', 'Egg', 'Rolled oats'} <= names
    lemon = client.get('/api/ingredients/lookup', params={'name': 'Lemon'}).json()
    # No invented weight: an unknown stays unknown (rule 7).
    assert lemon['item_weights'] == {}
    assert lemon['flags'] == {}


def test_the_photo_exists_and_is_served(client, seeded):
    recipe = recipe_by_title(client, 'Lemon thyme drizzle loaf')

    assert recipe['photo_url'] is not None
    response = client.get(recipe['photo_url'])
    assert response.status_code == 200
    assert response.headers['content-type'] == 'image/jpeg'
    image = Image.open(io.BytesIO(response.content))
    assert image.format == 'JPEG'
    assert image.size == (1200, 800)
    # Went through the upload pipeline: re-encoded with no metadata.
    assert not image.getexif()
    assert 'icc_profile' not in image.info
    assert len(list((seeded / 'photos').iterdir())) == 1


def test_only_one_recipe_has_a_photo(client):
    summaries = client.get('/api/recipes').json()

    assert [s['title'] for s in summaries if s['photo_url']] == ['Lemon thyme drizzle loaf']


def test_sources_are_only_example_com(client):
    for summary in client.get('/api/recipes').json():
        source = client.get(f'/api/recipes/{summary["id"]}').json()['source']
        assert source is None or source.startswith('https://example.com/')


def test_second_run_is_refused_and_leaves_the_data_unchanged(seeded, capsys):
    before = snapshot(seeded)
    capsys.readouterr()

    assert seed.main(['--data-dir', str(seeded)]) == 1

    assert 'already has recipes' in capsys.readouterr().err
    assert snapshot(seeded) == before


def test_refuses_a_database_with_any_recipe(data_dir, capsys):
    with TestClient(create_app(data_dir=data_dir)) as client:
        assert client.post('/api/recipes', json={'title': 'Invented soup'}).status_code == 201
    before = snapshot(data_dir)

    assert seed.main(['--data-dir', str(data_dir)]) == 1

    assert snapshot(data_dir) == before


def test_data_dir_is_required(capsys, tmp_path, monkeypatch):
    # Even with RECIPEASY_DATA_DIR set, there is no fallback to it.
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(tmp_path / 'env-data'))

    with pytest.raises(SystemExit) as exc:
        seed.main([])

    assert exc.value.code != 0
    assert '--data-dir' in capsys.readouterr().err
    assert not (tmp_path / 'env-data').exists()


def test_a_failure_part_way_leaves_no_recipes_and_no_photo(data_dir, monkeypatch):
    broken = [*seed.RECIPES, {'title': 'Broken', 'lines': [{'ingredient': 'No such ingredient', 'quantity': 1}]}]
    monkeypatch.setattr(seed, 'RECIPES', broken)

    with pytest.raises(LookupError):
        seed.main(['--data-dir', str(data_dir)])

    rows, files = snapshot(data_dir)
    assert rows['recipe'] == []
    assert files == []
