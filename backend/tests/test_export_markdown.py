"""The export's Markdown (#49): one readable file per recipe and named variant, and an index.

The golden files in `fixtures/markdown/` were written by hand from the invented library below, not copied from the
output; `{…}` in them stands for what each run mints (the first 8 characters of an id, a photo's new name).
"""

import io
import json
import sqlite3
import uuid
import zipfile
from pathlib import Path

import pytest
from export_library import build_library
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.domain.export_markdown import RecipeFile, file_names, recipe_markdown
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, Step
from recipeasy.main import create_app

GOLDEN = Path(__file__).parent / 'fixtures' / 'markdown'
LINE = {
    'group_label': None,
    'item_size': None,
    'ingredient_id': None,
    'sub_recipe_variant_id': None,
    'optional': False,
    'prep_note': None,
}
NOTES = 'Keep it cool.\n\n# Not a heading\nServe [cold](javascript:alert(1)) <b>chilled</b>'


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def entries(client) -> dict[str, str]:
    response = client.get('/api/export')
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: archive.read(name).decode('utf-8') for name in archive.namelist() if name.startswith('markdown/')}


@pytest.fixture
def library(tmp_path):
    """The export library, plus a needs-review variant "Party" of the layer cake.

    Party rescales the pound cake 1.5× and sets servings 12–16 (both apply), then replaces the buttercream line and
    adds a step after the stacking step; an edit of the layer cake then replaces that line and that step with new
    ones, so those two changes are stale.
    """
    with TestClient(create_app(data_dir=tmp_path / 'data')) as client:
        lib = build_library(client)
        layer = lib['layer']
        pound_line, cream_line = (line['id'] for line in layer['lines'])
        party = ok(
            client.post(
                f'/api/recipes/{layer["id"]}/variants',
                json={
                    'name': 'Party',
                    'operations': [
                        {'op': 'rescale_line', 'line_id': pound_line, 'factor': 1.5},
                        {'op': 'set_meta', 'servings_low': 12, 'servings_high': 16},
                        {
                            'op': 'replace_line',
                            'line_id': cream_line,
                            'line': {'sub_recipe_id': lib['cream']['id'], 'quantity': 300, 'unit': 'g'},
                        },
                        {
                            'op': 'add_step',
                            'after_step_id': layer['steps'][0]['id'],
                            'step': {'id': str(uuid.uuid4()), 'text': 'Dust with icing sugar.'},
                        },
                    ],
                },
            ),
            201,
        )
        ok(
            client.put(
                f'/api/recipes/{layer["id"]}',
                json={
                    'title': 'Layer cake',
                    'description': 'Two layers, one *filling*.',
                    'yield_quantity': None,
                    'yield_unit': None,
                    'yield_label': '1 cake',
                    'work_time_s': None,
                    'total_time_s': None,
                    'complexity': None,
                    'tin_size': None,
                    'servings_low': None,
                    'servings_high': None,
                    'measured_weight_g': None,
                    'source': None,
                    'notes': NOTES,
                    'region': None,
                    'region_inferred': False,
                    'lines': [
                        LINE
                        | {
                            'id': pound_line,
                            'sub_recipe_id': lib['pound']['id'],
                            'quantity_text': '2',
                            'quantity': 2,
                            'unit': 'x',
                        },
                        LINE
                        | {'sub_recipe_id': lib['cream']['id'], 'quantity_text': '250', 'quantity': 250, 'unit': 'g'},
                    ],
                    'steps': [
                        {
                            'text': 'Stack the layers.\nChill them for an hour.',
                            'duration_s': 5400,
                            'temperature': None,
                            'temperature_unit': None,
                            'input_lines': [0, 1],
                            'input_steps': [],
                            'portions': [],
                        }
                    ],
                    'tags': [{'name': 'Cake', 'kind': 'type'}],
                },
            )
        )
        variant = ok(client.get(f'/api/recipes/{layer["id"]}/variants/{party["id"]}'))
        assert variant['status'] == 'needs_review'
        yield client, lib | {'party': party}, tmp_path / 'data'


def golden(name: str, **values: str) -> str:
    text = (GOLDEN / name).read_bytes().decode('utf-8')
    for key, value in values.items():
        text = text.replace('{' + key + '}', value)
    return text


def photo_name(data_dir: Path, recipe_id: str) -> str:
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute('SELECT photo FROM recipe WHERE id = ?', (recipe_id,)).fetchone()[0].removeprefix('photos/')
    finally:
        conn.close()


def test_the_layer_cake_and_its_needs_review_variant_read_as_written_by_hand(library):
    client, lib, data_dir = library
    files = entries(client)
    ids = {key: lib[key]['id'][:8] for key in ('layer', 'pound', 'cream', 'party')}
    values = ids | {'photo': photo_name(data_dir, lib['layer']['id'])}
    assert files[f'markdown/layer-cake-{ids["layer"]}.md'] == golden('layer-cake.md', **values)
    assert files[f'markdown/layer-cake-party-{ids["party"]}.md'] == golden('layer-cake-party.md', **values)


def test_the_index_lists_each_recipe_with_its_variants(library):
    client, lib, _ = library
    ids = {key: lib[key]['id'][:8] for key in ('layer', 'pound', 'cream', 'party', 'hazelnut')}
    assert entries(client)['markdown/index.md'] == (
        '# Recipeasy export\n'
        '\n'
        'Every recipe, with its variants under it. These files are for reading; `recipeasy.json` holds the data.\n'
        '\n'
        f'- [Buttercream](buttercream-{ids["cream"]}.md)\n'
        f'  - [Hazelnut](buttercream-hazelnut-{ids["hazelnut"]}.md)\n'
        f'- [Layer cake](layer-cake-{ids["layer"]}.md)\n'
        f'  - [Party](layer-cake-party-{ids["party"]}.md) (needs review)\n'
        f'- [Pound cake](pound-cake-{ids["pound"]}.md)\n'
    )


def test_lines_show_as_typed_with_their_grams(library):
    client, lib, _ = library
    files = entries(client)
    pound = files[f'markdown/pound-cake-{lib["pound"]["id"][:8]}.md']
    # 1 US cup is 236.588 ml: sugar at 0.845 g/ml is 199.9 g, flour at 0.528 is 249.8 g, butter at 0.95 is 224.8 g;
    # 4 large US eggs at 50 g are 200 g. Names read as the recipe view shows them (#124): a plain sentence-case name
    # starts lower case, and one that follows its count is plural above 1 ("4 large eggs", not "4 large Egg").
    assert (
        '## Ingredients\n\n'
        '- 1 cup granulated sugar (200 g)\n'
        '- 2 cups all-purpose flour (250 g)\n'
        '- 1 cup butter (225 g)\n'
        '- 4 large eggs (200 g)\n'
    ) in pound
    assert '- Region: US (inferred)\n' in pound
    assert '1. Bake for an hour. (350 °F)\n' in pound
    cream = files[f'markdown/buttercream-{lib["cream"]["id"][:8]}.md']
    # Grouped lines, a line typed in grams (no brackets), an unmeasured optional line, and a step photo.
    assert '### Base\n\n- 250 g butter\n' in cream
    assert '- a pinch mystery spice, ground (optional)\n' in cream
    assert '1. Beat the butter until pale. (5 min)\n   ![Pale and fluffy](../photos/' in cream
    hazelnut = files[f'markdown/buttercream-hazelnut-{lib["hazelnut"]["id"][:8]}.md']
    assert '- 200 g hazelnut paste\n' in hazelnut
    assert '- Tags: Picnic\n' in hazelnut
    assert 'Needs review' not in hazelnut


def test_no_derived_diet_or_allergen_tag_is_written(library):
    client, _, _ = library
    # The hazelnut buttercream contains tree nuts; a file that outlives the app must not claim anything about it.
    for name, text in entries(client).items():
        lowered = text.lower()
        assert not any(word in lowered for word in ('tree nut', 'tree_nut', 'vegan', 'gluten', 'kosher')), name


def test_a_variant_that_cannot_be_read_has_no_file_and_is_listed_as_unreadable(library):
    client, lib, data_dir = library
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        with conn:
            conn.execute(
                'UPDATE variant SET format_version = 9, operations = ? WHERE id = ?',
                (json.dumps([{'op': 'paint_it'}]), lib['hazelnut']['id']),
            )
    finally:
        conn.close()
    files = entries(client)
    assert not any('hazelnut' in name for name in files)
    assert (
        '  - Hazelnut: unreadable (made by a newer Recipeasy, or damaged), so not shown here\n'
        in files['markdown/index.md']
    )
    # The three recipes and Party.
    assert len([name for name in files if name != 'markdown/index.md']) == 4


def test_file_names_are_readable_never_paths_and_never_clash():
    one, two = '0123abcd-0000-4000-8000-000000000001', '0123abcd-0000-4000-8000-000000000002'
    names = file_names(
        [
            (one, '  Crème brûlée / "best"  '),
            (two, '../../etc/passwd'),
            ('ffffffff-0000-4000-8000-000000000003', 'עוגת שוקולד'),
            ('eeeeeeee-0000-4000-8000-000000000004', '!!!'),
        ]
    )
    assert names == {
        one: 'crème-brûlée-best-0123abcd.md',
        two: 'etc-passwd-0123abcd.md',
        'ffffffff-0000-4000-8000-000000000003': 'עוגת-שוקולד-ffffffff.md',
        'eeeeeeee-0000-4000-8000-000000000004': 'recipe-eeeeeeee.md',
    }
    clash = file_names([(one, 'Cake'), (two, 'Cake')])
    assert clash == {one: 'cake-0123abcd.md', two: f'cake-{two}.md'}


def test_a_rescaled_line_shows_its_new_amount_not_the_bases_typed_one(library):
    client, lib, _ = library
    pound = lib['pound']
    sugar, _, _, eggs = (line['id'] for line in pound['lines'])
    double = ok(
        client.post(
            f'/api/recipes/{pound["id"]}/variants',
            json={
                'name': 'Bigger',
                'operations': [
                    {'op': 'rescale_line', 'line_id': sugar, 'factor': 2},
                    {'op': 'rescale_line', 'line_id': eggs, 'factor': 1.5},
                ],
            },
        ),
        201,
    )
    page = entries(client)[f'markdown/pound-cake-bigger-{double["id"][:8]}.md']
    # 2 US cups of sugar at 0.845 g/ml: 399.8 g; 6 large US eggs at 50 g: 300 g. The base's "1" and "4" are stale.
    assert '- 2 cups granulated sugar (400 g)\n' in page
    assert '- 6 large eggs (300 g)\n' in page
    assert '- 2 cups all-purpose flour (250 g)\n' in page  # untouched: as typed


def test_a_line_taking_an_unreadable_variant_does_not_fail_the_export(library):
    client, lib, data_dir = library
    tart = ok(
        client.post(
            '/api/recipes',
            json={
                'title': 'Tart',
                'lines': [
                    {
                        'sub_recipe_id': lib['cream']['id'],
                        'sub_recipe_variant_id': lib['hazelnut']['id'],
                        'quantity_text': '100',
                        'quantity': 100,
                        'unit': 'g',
                    }
                ],
            },
        ),
        201,
    )
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        with conn:
            conn.execute('UPDATE variant SET format_version = 9 WHERE id = ?', (lib['hazelnut']['id'],))
    finally:
        conn.close()
    files = entries(client)
    # The tart's page is its stored recipe; the line names the variant without a link, as it has no page.
    assert '- 100 g Buttercream: Hazelnut\n' in files[f'markdown/tart-{tart["id"][:8]}.md']
    assert (
        '  - Hazelnut: unreadable (made by a newer Recipeasy, or damaged), so not shown here\n'
        in files['markdown/index.md']
    )


def test_a_name_that_looks_like_markdown_stays_text():
    recipe = Recipe(
        id='r',
        title='Odd names',
        lines=(
            IngredientLine(id='a', position=0, ingredient_id='i1', ingredient_name='# Heading'),
            IngredientLine(id='b', position=1, ingredient_id='i2', ingredient_name='- nested'),
            IngredientLine(id='c', position=2, ingredient_id='i3', ingredient_name='1. listed'),
            IngredientLine(id='d', position=3, ingredient_id='i4', ingredient_name='1.5 kg sack'),
        ),
    )
    page = recipe_markdown(
        RecipeFile(recipe),
        links={},
        densities={},
    )
    assert '- \\# Heading\n- \\- nested\n- 1\\. listed\n- 1.5 kg sack\n' in page


def test_a_slug_keeps_combining_marks():
    assert file_names([('abcdef12-0000-4000-8000-000000000001', 'हलवा')]) == {
        'abcdef12-0000-4000-8000-000000000001': 'हलवा-abcdef12.md'
    }


def test_an_amount_typed_with_its_free_text_unit_names_the_unit_once():
    # #148: typed text that already ends in the line's unit word is not followed by the unit again.
    def herb(position, text, quantity, unit, name, scaled_by=1.0):
        return IngredientLine(
            id=f'l{position}',
            position=position,
            ingredient_id=f'i{position}',
            ingredient_name=name,
            quantity_text=text,
            quantity=quantity,
            unit=unit,
            scaled_by=scaled_by,
        )

    recipe = Recipe(
        id='r',
        title='Sample herb salad',
        lines=(
            herb(0, '2 sprigs', 2.0, 'sprigs', 'Sample thyme'),
            herb(1, '3 handfuls', 3.0, 'handfuls', 'Sample parsley'),
            herb(2, '1 sprig', 1.0, 'sprigs', 'Sample sage'),
            herb(3, '2-3 sprigs', 3.0, 'sprigs', 'Sample mint'),
            herb(4, '2', 2.0, 'sprigs', 'Sample dill'),
            # A patch rescaled it 1.5x: the base's typed "2 sprigs" is stale, 2 x 1.5 = 3 sprigs.
            herb(5, '2 sprigs', 3.0, 'sprigs', 'Sample basil', scaled_by=1.5),
            # Known units, stored by their id as the parser stores them: named once, by the typed word or the label.
            herb(6, '1 cup', 1.0, 'us_cup', 'Sample milk'),
            herb(7, '2 tablespoons', 2.0, 'us_tbsp', 'Sample oil'),
            herb(8, '2', 2.0, 'us_cup', 'Sample stock'),
        ),
    )
    page = recipe_markdown(RecipeFile(recipe), links={}, densities={})
    assert (
        '- 2 sprigs sample thyme\n'
        '- 3 handfuls sample parsley\n'
        '- 1 sprig sample sage\n'
        '- 2-3 sprigs sample mint\n'
        '- 2 sprigs sample dill\n'
        '- 3 sprigs sample basil\n'
        '- 1 cup sample milk\n'
        '- 2 tablespoons sample oil\n'
        '- 2 cups sample stock\n'
    ) in page


def test_a_line_names_its_ingredient_as_the_recipe_view_does():
    # #124, worked out by hand: a count followed by the name takes the plural above 1, the stored plural when there
    # is one; a unit that is the name's own noun is not said twice ("2 eggs" of Egg reads "2 eggs", not "2 egg Egg");
    # a name after any other amount stays singular, in line case; a proper name keeps its capitals.
    def counted(position, ingredient_id, name, text, quantity, unit=None, scaled_by=1.0):
        return IngredientLine(
            id=f'l{position}',
            position=position,
            ingredient_id=ingredient_id,
            ingredient_name=name,
            quantity_text=text,
            quantity=quantity,
            unit=unit,
            scaled_by=scaled_by,
        )

    recipe = Recipe(
        id='r',
        title='Sample picnic',
        lines=(
            counted(0, 'i-egg', 'Egg', '4', 4.0),
            counted(1, 'i-egg', 'Egg', '2 eggs', 2.0, 'egg'),
            counted(2, 'i-egg', 'Egg', '1', 1.0),
            counted(3, 'i-loaf', 'Test loaf of bread', '2', 2.0),
            counted(4, 'i-loaf', 'Test loaf of bread', '1', 1.0),
            counted(5, 'i-garlic', 'Garlic clove', '3 cloves', 3.0, 'clove'),
            counted(6, 'i-apple', 'Granny Smith apple', '2', 2.0),
            counted(7, 'i-flour', 'Plain flour', '200 g', 200.0, 'g'),
            # A patch rescaled 2 eggs by 1.5: 3, plural.
            counted(8, 'i-egg', 'Egg', '2', 3.0, scaled_by=1.5),
            # The same rescaled by 0.25: 0.5, "½ egg".
            counted(9, 'i-egg', 'Egg', '2', 0.5, scaled_by=0.25),
            # Unscaled bare counts keep their typed text, the name inflected by the count: ½ is singular, and an
            # unreadable range by its high end, 3.
            counted(10, 'i-egg', 'Egg', '1/2', 0.5),
            counted(11, 'i-egg', 'Egg', 'about 2-3', 3.0),
            # Typed with the unit that is the name's noun, unscaled: the typed text without that word, then the name,
            # so the noun is said once ("about 2-3 eggs", "1 1/2 eggs", "3 garlic cloves").
            counted(12, 'i-egg', 'Egg', 'about 2-3 eggs', 3.0, 'egg'),
            counted(13, 'i-egg', 'Egg', '1 1/2 eggs', 1.5, 'egg'),
            counted(14, 'i-garlic', 'Garlic clove', '3 cloves', 3.0, 'clove'),
            # The same unreadable ranges rescaled by 2: the typed text is stale, so 3 x 2 = 6, by its number, plural.
            counted(15, 'i-egg', 'Egg', 'about 2-3', 6.0, scaled_by=2.0),
            counted(16, 'i-egg', 'Egg', 'about 2-3 eggs', 6.0, 'egg', scaled_by=2.0),
        ),
    )
    page = recipe_markdown(
        RecipeFile(recipe),
        links={},
        densities={},
        plurals={'i-loaf': 'loaves of test bread', 'i-egg': None},
    )
    assert (
        '- 4 eggs\n'
        '- 2 eggs\n'
        '- 1 egg\n'
        '- 2 loaves of test bread\n'
        '- 1 test loaf of bread\n'
        '- 3 garlic cloves\n'
        '- 2 Granny Smith apples\n'
        '- 200 g plain flour\n'
        '- 3 eggs\n'
        '- ½ egg\n'
        '- 1/2 egg\n'
        '- about 2-3 eggs\n'
        '- about 2-3 eggs\n'
        '- 1 1/2 eggs\n'
        '- 3 garlic cloves\n'
        '- 6 eggs\n'
        '- 6 eggs\n'
    ) in page


def test_the_export_names_a_counted_line_by_its_stored_plural(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'data')) as client:
        loaf = ok(
            client.post('/api/ingredients', json={'name': 'Test loaf of bread', 'plural_name': 'loaves of test bread'}),
            201,
        )
        picnic = ok(
            client.post(
                '/api/recipes',
                json={'title': 'Sample picnic', 'lines': [{'ingredient_id': loaf['id'], 'quantity_text': '2'}]},
            ),
            201,
        )
        page = entries(client)[f'markdown/sample-picnic-{picnic["id"][:8]}.md']
    assert '## Ingredients\n\n- 2 loaves of test bread\n' in page


def test_extra_yields_follow_what_it_makes():
    # Invented: a cake batter making 2 layers in an 8″ round, or 18 cupcakes in a muffin tin, or 1.2 l (to fill).
    recipe = Recipe(
        id='0b6f2d4e-3c5a-4f7e-9a1b-2c3d4e5f6a7b',
        title='Cake batter',
        yield_quantity=2,
        yield_unit='layers',
        tin_size='8″ round',
        extra_yields=(
            ExtraYield(quantity=18, unit='cupcakes', tin='muffin tin'),
            ExtraYield(quantity=1.2, unit='l', note='to fill', tin='loaf [tin]'),
        ),
    )
    page = recipe_markdown(RecipeFile(recipe), links={}, densities={})
    assert (
        '- Makes: 2 layers\n- Or makes: 18 cupcakes (muffin tin)\n- Or makes: 1.2 l (to fill; loaf \\[tin\\])\n' in page
    )
    assert 'Tin: 8″ round' in page


def test_a_recipes_file_names_its_aliases_under_its_title_and_a_variants_does_not():
    # Invented: a vegan chocolate cake also known as Depression cake and *Wacky* cake (its stars escaped).
    recipe = Recipe(
        id='5d1c6a2e-7b3f-4e8a-9c0d-1e2f3a4b5c6d',
        title='Vegan chocolate cake',
        aliases=('Depression cake', '*Wacky* cake'),
    )
    page = recipe_markdown(RecipeFile(recipe), links={}, densities={})
    assert page.startswith('# Vegan chocolate cake\n\nAlso known as: Depression cake, \\*Wacky\\* cake\n')
    variant = recipe_markdown(RecipeFile(recipe, variant_name='Gluten-free'), links={}, densities={})
    assert 'Also known as' not in variant


def untyped(position, quantity, unit, **fields):
    return IngredientLine(id=f'l{position}', position=position, quantity=quantity, unit=unit, **fields)


@pytest.mark.parametrize(
    ('quantity', 'unit', 'shown'),
    [
        # As entered: the recipe page rounds these to 1 lb, ½ lb, 1 cup, ⅓ cup and 1.23 kg.
        (1.1, 'lb', '1.1 lb'),
        (0.4, 'lb', '0.4 lb'),
        # The unit is named as the page names it: singular up to 1. A word the page would swap for its own stays.
        (0.9, 'cups', '0.9 cup'),
        (0.4, 'cups', '0.4 cup'),
        (2, 'cup', '2 cups'),
        (1, 'cloves', '1 clove'),
        (2, 'uk_cup', '2 UK cups'),
        (2, 'grams', '2 grams'),
        (1234.5678, 'g', '1234.5678 g'),
        (3, 'כוסות', '3 כוסות'),
        (1.50, 'kg', '1.5 kg'),
        (0.001, 'kg', '0.001 kg'),
        (0.00001, 'kg', '0.00001 kg'),
        (1234567, 'crumbs', '1234567 crumbs'),
        (1234567.891, 'crumbs', '1234567.891 crumbs'),
        # No decimal is exactly a third, so a third is the fraction the cook meant; 0.33 is not one.
        (1 / 3, 'trays', '⅓ trays'),
        (5 / 3, 'cups', '1⅔ cups'),
        (0.33, 'cups', '0.33 cup'),
        (12345678901, 'g', '12345678901 g'),
        (123456789012.25, 'g', '123456789012.25 g'),
        (0.1 + 0.2, 'kg', '0.3 kg'),  # 0.30000000000000004 as a float
    ],
)
def test_a_yield_and_an_untyped_amount_keep_the_number_and_unit_entered(quantity, unit, shown):
    recipe = Recipe(
        id='r',
        title='Sample tart',
        yield_quantity=quantity,
        yield_unit=unit,
        extra_yields=(ExtraYield(quantity=quantity, unit=unit),),
        lines=(untyped(0, quantity, unit, ingredient_id='i', ingredient_name='Sample milk'),),
    )
    page = recipe_markdown(RecipeFile(recipe), links={}, densities={})
    assert f'- Makes: {shown}\n- Or makes: {shown}\n' in page
    assert f'- {shown} sample milk\n' in page


@pytest.mark.parametrize(
    ('quantity', 'shown'),
    [
        (1 / 3, '⅓×'),
        (2 / 3, '⅔×'),
        (0.25, '¼×'),
        (0.5, '½×'),
        (1.75, '1¾×'),
        (0.33, '0.33×'),  # typed so: not a third
        (0.4, '0.4×'),
        (1 / 7, '0.14×'),  # 0.142857…, to two decimals
        (2.0, '2×'),
        (1234567.0, '1234567×'),
        (2e10, '20000000000×'),  # a third is far within a relative error of it
        (0.001, '\\<0.01×'),  # escaped, as any "<" is
    ],
)
def test_a_multiple_is_an_exact_common_fraction_or_two_decimals(quantity, shown):
    recipe = Recipe(id='r', title='Sample trifle', lines=(untyped(0, quantity, 'x', sub_recipe_id='s'),))
    page = recipe_markdown(RecipeFile(recipe), links={('s', None): ('Sponge', 'sponge.md')}, densities={})
    assert f'- {shown} [Sponge](sponge.md)\n' in page


def test_a_yield_in_pieces_is_named_as_the_page_names_it():
    # Its own test: a line in pieces is a bare count, "2 lemons", with no unit written.
    recipe = Recipe(id='r', title='Sample tart', yield_quantity=2, yield_unit='Piece')
    assert '- Makes: 2 pieces\n' in recipe_markdown(RecipeFile(recipe), links={}, densities={})


def test_other_numbers_with_no_typed_text_and_a_temperature():
    eggs = {'ingredient_id': 'e', 'ingredient_name': 'Egg'}
    recipe = Recipe(
        id='r',
        title='Sample custard',
        lines=(
            untyped(0, 1.2, None, **eggs),  # above 1, so plural; the page would round it to 1
            untyped(1, 3.0, 'egg', **eggs),
            untyped(2, 2.0, 'us_cup', ingredient_id='i', ingredient_name='Sample milk'),  # an id, never shown
            untyped(3, 1 / 3, 'us_cup', ingredient_id='i', ingredient_name='Sample cream', quantity_text='1/3'),
        ),
        steps=(Step(id='st', position=0, text='Bake.', temperature=176.6666667, temperature_unit='C'),),
    )
    page = recipe_markdown(RecipeFile(recipe), links={}, densities={})
    assert '- 1.2 eggs\n- 3 eggs\n- 2 cups sample milk\n- 1/3 cup sample cream\n' in page
    assert '1. Bake. (176.67 °C)' in page
