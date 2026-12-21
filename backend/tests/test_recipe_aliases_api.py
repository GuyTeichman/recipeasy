"""Recipe aliases (#268) through the recipe API and search: stored in order, kept by a client that sends none,
refused where they would make a name ambiguous, and found by a search.

State is built through the API with invented recipes: a vegan chocolate cake also known as "Depression cake" and
"Wacky cake", and a Swiss meringue buttercream known as "SMBC". Expected values are worked out by hand.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, body):
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def put_body(recipe, **changes):
    """A full PUT body for a stored recipe with no lines, steps or tags; aliases left out unless given."""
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


def refused_at(response) -> tuple[list, str]:
    assert response.status_code == 422, response.text
    [error] = response.json()['detail']
    return error['loc'], error['msg']


@pytest.fixture
def cake(client):
    return post(client, {'title': 'Vegan chocolate cake', 'aliases': ['Depression cake', 'Wacky cake']})


def test_a_recipe_is_stored_and_read_with_its_aliases_in_order(client, cake):
    assert cake['aliases'] == ['Depression cake', 'Wacky cake']
    assert client.get(f'/api/recipes/{cake["id"]}').json()['aliases'] == ['Depression cake', 'Wacky cake']
    [listed] = client.get('/api/recipes').json()
    assert listed['aliases'] == ['Depression cake', 'Wacky cake']
    # A recipe with none reads [].
    plain = post(client, {'title': 'Plain sponge'})
    assert plain['aliases'] == []


def test_a_put_without_aliases_keeps_them_one_with_aliases_replaces_them_and_each_save_is_a_revision(client, cake):
    url = f'/api/recipes/{cake["id"]}'
    assert cake['revision'] == 1
    kept = client.put(url, json=put_body(cake, notes='Moist.', expected_revision=1))
    assert kept.status_code == 200, kept.text
    assert (kept.json()['aliases'], kept.json()['revision']) == (['Depression cake', 'Wacky cake'], 2)

    reordered = client.put(url, json=put_body(cake, aliases=['Wacky cake', 'Crazy cake'], expected_revision=2))
    assert (reordered.json()['aliases'], reordered.json()['revision']) == (['Wacky cake', 'Crazy cake'], 3)

    # A save that started from revision 2 is refused, whatever its aliases.
    stale = client.put(url, json=put_body(cake, aliases=[], expected_revision=2))
    assert stale.status_code == 409
    assert client.get(url).json()['aliases'] == ['Wacky cake', 'Crazy cake']

    cleared = client.put(url, json=put_body(cake, aliases=[], expected_revision=3))
    assert (cleared.json()['aliases'], cleared.json()['revision']) == ([], 4)


def test_an_alias_another_recipe_has_is_refused_as_names_fold(client, cake):
    # "WACKY-CAKE" folds to "wacky cake", which the cake already has.
    loc, msg = refused_at(client.post('/api/recipes', json={'title': 'Crazy cake', 'aliases': ['SMBC', 'WACKY-CAKE']}))
    assert loc == ['body', 'aliases', 1]
    assert 'Vegan chocolate cake' in msg
    assert [recipe['title'] for recipe in client.get('/api/recipes').json()] == ['Vegan chocolate cake']


def test_an_alias_that_is_another_recipes_title_is_refused(client, cake):
    loc, msg = refused_at(
        client.post('/api/recipes', json={'title': 'Chocolate cake', 'aliases': ['Vegan Chocolate Cake']})
    )
    assert loc == ['body', 'aliases', 0]
    assert 'Vegan chocolate cake' in msg


def test_a_title_that_is_another_recipes_alias_is_refused_on_create_and_on_edit(client, cake):
    loc, _ = refused_at(client.post('/api/recipes', json={'title': 'Depression Cake'}))
    assert loc == ['body', 'title']
    other = post(client, {'title': 'Chocolate loaf'})
    loc, msg = refused_at(client.put(f'/api/recipes/{other["id"]}', json=put_body(other, title='wacky cake')))
    assert loc == ['body', 'title']
    assert 'Vegan chocolate cake' in msg
    assert client.get(f'/api/recipes/{other["id"]}').json()['title'] == 'Chocolate loaf'


def test_titles_may_still_repeat_and_a_recipe_may_keep_its_own_aliases_on_edit(client, cake):
    # Two recipes of one title were allowed before aliases, and still are.
    post(client, {'title': 'Vegan chocolate cake'})
    edited = client.put(
        f'/api/recipes/{cake["id"]}', json=put_body(cake, title='Vegan cocoa cake', aliases=['Wacky cake'])
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()['title'], edited.json()['aliases']) == ('Vegan cocoa cake', ['Wacky cake'])


def test_an_alias_is_free_again_once_its_recipe_is_deleted_or_drops_it(client, cake):
    client.put(f'/api/recipes/{cake["id"]}', json=put_body(cake, aliases=['Wacky cake']))
    depression = post(client, {'title': 'Depression cake'})
    assert depression['aliases'] == []
    assert client.delete(f'/api/recipes/{cake["id"]}').status_code == 204
    assert post(client, {'title': 'Crazy cake', 'aliases': ['Wacky cake']})['aliases'] == ['Wacky cake']


def test_the_api_caps_aliases_at_ten_of_200_characters(client):
    loc, _ = refused_at(
        client.post('/api/recipes', json={'title': 'Cake', 'aliases': [f'Cake {n}' for n in range(11)]})
    )
    assert loc[:2] == ['body', 'aliases']
    loc, _ = refused_at(client.post('/api/recipes', json={'title': 'Cake', 'aliases': ['x' * 201]}))
    assert loc[:3] == ['body', 'aliases', 0]
    loc, _ = refused_at(client.post('/api/recipes', json={'title': 'Cake', 'aliases': ['  ']}))
    assert loc == ['body', 'aliases', 0]


def search(client, q):
    response = client.get('/api/search', params={'q': q})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_search_finds_a_recipe_by_its_alias_and_says_which_alias_matched(client, cake):
    post(client, {'title': 'Swiss meringue buttercream', 'aliases': ['SMBC']})
    [hit] = search(client, 'wacky')
    assert (hit['recipe_id'], hit['title'], hit['matched_alias']) == (cake['id'], 'Vegan chocolate cake', 'Wacky cake')
    # A prefix, as every search word is; "dep" starts only "Depression".
    assert [h['matched_alias'] for h in search(client, 'dep')] == ['Depression cake']
    # Found by its title: no alias is named, though "cake" is in both of its aliases too.
    [by_title] = search(client, 'vegan cake')
    assert by_title['matched_alias'] is None
    # A word in the title and a word only in an alias: the alias that holds it is named.
    [both] = search(client, 'chocolate wacky')
    assert both['matched_alias'] == 'Wacky cake'
    [smbc] = search(client, 'smbc')
    assert (smbc['title'], smbc['matched_alias']) == ('Swiss meringue buttercream', 'SMBC')
    # No query: every recipe, none naming an alias.
    assert [h['matched_alias'] for h in search(client, '')] == [None, None]


def test_an_alias_ranks_like_a_title(client, cake):
    # "wacky" in another recipe's steps only: the alias match, weighted like a title, ranks first.
    post(client, {'title': 'Marble loaf', 'steps': [{'text': 'Swirl in a wacky pattern.'}]})
    assert [hit['title'] for hit in search(client, 'wacky')] == ['Vegan chocolate cake', 'Marble loaf']


def test_a_variant_of_a_recipe_is_found_by_its_bases_alias_and_its_own_name(client, cake):
    variant = client.post(f'/api/recipes/{cake["id"]}/variants', json={'name': 'Gluten-free'})
    assert variant.status_code == 201, variant.text
    hits = search(client, 'wacky')
    assert [(hit['variant_name'], hit['matched_alias']) for hit in hits] == [
        (None, 'Wacky cake'),
        ('Gluten-free', 'Wacky cake'),
    ]


def test_a_renamed_alias_is_searched_by_its_new_name_only(client, cake):
    client.put(f'/api/recipes/{cake["id"]}', json=put_body(cake, aliases=['Crazy cake']))
    assert search(client, 'wacky') == []
    assert [hit['matched_alias'] for hit in search(client, 'crazy')] == ['Crazy cake']


def test_a_title_renamed_to_a_kept_alias_is_refused_at_the_title(client, cake):
    # A PUT that leaves aliases out (a client from before them) keeps "Wacky cake": a title of the same name is
    # refused where that client can show it, on the title, never on a field it does not have.
    response = client.put(f'/api/recipes/{cake["id"]}', json=put_body(cake, title='Wacky Cake'))
    loc, msg = refused_at(response)
    assert loc == ['body', 'title']
    assert msg == "'Wacky Cake' is already another name of this recipe: remove it there first"
    # Sent with the aliases, the same clash is the alias's, as before.
    response = client.put(f'/api/recipes/{cake["id"]}', json=put_body(cake, title='Wacky Cake', aliases=['Wacky cake']))
    assert refused_at(response)[0] == ['body', 'aliases', 0]


def test_an_alias_is_stored_without_the_spaces_around_it(client):
    recipe = post(client, {'title': 'Plain sponge', 'aliases': ['  Victoria sponge  ', '\tSandwich cake\n']})
    assert recipe['aliases'] == ['Victoria sponge', 'Sandwich cake']
    # The 200-character cap counts the name, not the spaces around it.
    padded = '  ' + 'v' * 200 + '  '
    assert post(client, {'title': 'Long sponge', 'aliases': [padded]})['aliases'] == ['v' * 200]
