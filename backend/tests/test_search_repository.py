"""Full-text search over resolved recipes (#36), kept current by every save.

State is built through the repositories' own operations (create ingredients and recipes, add a variant,
edit a step, delete a variant) on a really migrated database, with invented recipes. Expected hits are
worked out by hand from what each recipe contains.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient, IngredientCategory, Tag
from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS
from recipeasy.domain.patch import AddLine, AddTag, RemoveLine, ReplaceStep, RescaleLine, StepBody
from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, resolved, search
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.repositories import variants as variant_repo


def new_id() -> str:
    return str(uuid.uuid4())


def ingredient(conn, name, *, aliases=(), flags=None) -> Ingredient:
    """A new catalogue ingredient; the names are invented or chosen to be absent from the seed catalogue."""
    return catalogue.create_ingredient(conn, Ingredient(new_id(), name, aliases=tuple(aliases), flags=flags or {}))


def grams(item: Ingredient, quantity=100, **fields) -> IngredientLine:
    return IngredientLine(
        id=new_id(),
        position=0,
        quantity_text=f'{quantity} g',
        quantity=quantity,
        unit='g',
        ingredient_id=item.id,
        **fields,
    )


def batches(sub: Recipe, count=1, **fields) -> IngredientLine:
    return IngredientLine(
        id=new_id(), position=0, quantity_text=f'{count}', quantity=count, unit='x', sub_recipe_id=sub.id, **fields
    )


def step(text) -> Step:
    return Step(id=new_id(), position=0, text=text)


def create(conn, title, lines=(), steps=(), **fields) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines), steps=tuple(steps), **fields)
    minted = {item.id for item in recipe.lines} | {item.id for item in recipe.steps}
    return recipe_repo.create_recipe(conn, recipe, minted_ids=minted)


def update(conn, recipe: Recipe, **changes) -> Recipe:
    edited = replace(recipe, **changes)
    stored = {line.id for line in recipe.lines} | {item.id for item in recipe.steps}
    minted = ({line.id for line in edited.lines} | {item.id for item in edited.steps}) - stored
    return recipe_repo.update_recipe(conn, edited, minted_ids=minted).recipe


def create_variant(conn, base: Recipe, name, operations=()) -> Variant:
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations))
    )


def found(conn, query) -> list[tuple[str, str | None]]:
    """The hits for `query`, in order, as (title, variant name)."""
    return [(hit.title, hit.variant_name) for hit in search.search(conn, query)]


# ---- matching ----


def test_accents_and_case_do_not_matter(conn):
    create(conn, 'Crème brûlée')
    create(conn, 'Lemon tart')
    assert found(conn, 'creme') == [('Crème brûlée', None)]
    assert found(conn, 'CRÈME') == [('Crème brûlée', None)]
    assert found(conn, 'brulee') == [('Crème brûlée', None)]


def test_a_word_matches_as_a_prefix_and_every_word_must_match(conn):
    create(conn, 'Chocolate cake')
    create(conn, 'Chocolate mousse')
    create(conn, 'Carrot cake')
    assert found(conn, 'choc') == [('Chocolate cake', None), ('Chocolate mousse', None)]
    assert found(conn, 'choc ca') == [('Chocolate cake', None)]
    assert found(conn, 'late') == []  # a prefix, not any substring


def test_hebrew_matches_by_prefix_with_or_without_niqqud(conn):
    create(conn, 'עוגת שוקולד')  # chocolate cake
    create(conn, 'עוּגַת גְּבִינָה')  # cheesecake, vowel-pointed
    assert found(conn, 'שוקו') == [('עוגת שוקולד', None)]
    assert found(conn, 'גבינה') == [('עוּגַת גְּבִינָה', None)]  # plain finds pointed
    assert found(conn, 'שׁוֹקוֹ') == [('עוגת שוקולד', None)]  # pointed finds plain
    assert set(found(conn, 'עוגת')) == {('עוגת שוקולד', None), ('עוּגַת גְּבִינָה', None)}


def test_an_ingredient_is_found_by_an_alias_and_through_a_sub_recipe(conn):
    tiger_nuts = ingredient(conn, 'Tiger nuts', aliases=['Chufa'])
    spread = ingredient(conn, 'Dairy-free spread')
    sponge = create(conn, 'Sponge', [grams(spread)])
    praline = create(conn, 'Praliné filling', [grams(tiger_nuts), grams(spread)])
    create(conn, 'Layer cake', [batches(sponge, 2), batches(praline)])
    # The filling holds tiger nuts itself; the layer cake through it. The sponge holds none.
    assert sorted(found(conn, 'chuf')) == [('Layer cake', None), ('Praliné filling', None)]
    assert sorted(found(conn, 'tiger')) == [('Layer cake', None), ('Praliné filling', None)]
    assert sorted(found(conn, 'spread')) == [('Layer cake', None), ('Praliné filling', None), ('Sponge', None)]
    # A sub-recipe's title is searchable through its parent.
    assert sorted(found(conn, 'praline')) == [('Layer cake', None), ('Praliné filling', None)]


def test_notes_description_steps_and_tags_are_searched(conn):
    create(
        conn,
        'Scones',
        steps=[step('Rub the butter into the flour.')],
        description='Best warm.',
        notes='Freeze unbaked.',
        tags=(Tag(new_id(), 'Teatime', 'occasion'),),
    )
    for query in ('rub', 'warm', 'unbaked', 'teatime'):
        assert found(conn, query) == [('Scones', None)], query


def test_a_sub_recipes_steps_and_notes_stay_with_its_own_row(conn):
    curd = create(conn, 'Lemon curd', steps=[step('Whisk over a bain-marie.')], notes='Strain it.')
    create(conn, 'Lemon tart', [batches(curd)])
    assert found(conn, 'bain') == [('Lemon curd', None)]
    assert found(conn, 'strain') == [('Lemon curd', None)]


def test_a_title_hit_ranks_above_a_step_hit(conn):
    # Created first, so an order by creation or title alone would put it first.
    create(conn, 'Apple crumble', steps=[step('Serve with ginger custard.')])
    create(conn, 'Ginger biscuits', steps=[step('Bake until golden.')])
    assert found(conn, 'ginger') == [('Ginger biscuits', None), ('Apple crumble', None)]


def test_with_no_words_every_row_is_listed_by_title_each_base_before_its_variants(conn):
    tart = create(conn, 'tart Tatin')
    create(conn, 'Éclairs')
    create(conn, 'Apple pie')
    create_variant(conn, tart, 'Pear')
    create_variant(conn, tart, 'banana')
    expected = [
        ('Apple pie', None),
        ('Éclairs', None),
        ('tart Tatin', None),
        ('tart Tatin', 'banana'),
        ('tart Tatin', 'Pear'),
    ]
    for query in ('', '   ', '"', '-', '()', '*:^'):
        assert found(conn, query) == expected, query


@pytest.mark.parametrize('query', ['"', 'NEAR(', '-x', 'a" OR "b', 'title:x', '*', 'x^', 'AND', '"unterminated'])
def test_query_syntax_typed_in_is_searched_as_plain_words_never_an_error(conn, query):
    create(conn, 'Near east salad')
    create(conn, 'Xmas pudding')
    search.search(conn, query)  # never raises
    assert found(conn, 'NEAR(') == [('Near east salad', None)]
    assert found(conn, '-x') == [('Xmas pudding', None)]
    assert found(conn, 'title:x') == []  # "title" and "x" both must match; no column filter


# ---- what a hit carries ----


def test_a_variant_is_its_own_hit_with_its_name_patched_text_and_tags(conn):
    sugar = ingredient(conn, 'Rock sugar')
    cardamom = ingredient(conn, 'Mahlab')
    sugar_line = grams(sugar)
    spice_line = grams(cardamom, 2)
    bun = create(
        conn,
        'Sweet buns',
        [sugar_line, spice_line],
        [step('Knead well.')],
        work_time_s=1800,
        total_time_s=7200,
        complexity=4,
        tags=(Tag(new_id(), 'Bread', 'type'),),
    )
    picnic_tag = tags_repo.ensure_tag(conn, 'Picnic', 'occasion')
    plain = create_variant(
        conn,
        bun,
        'Plain',
        [
            RemoveLine(op='remove_line', line_id=spice_line.id),
            ReplaceStep(op='replace_step', step_id=bun.steps[0].id, step=StepBody(text='Knead briefly.')),
            AddTag(op='add_tag', tag_id=picnic_tag.id),
        ],
    )
    # The variant's own name, its own step text and its own tag find it; the base's removed spice does not.
    assert found(conn, 'plain') == [('Sweet buns', 'Plain')]
    assert found(conn, 'briefly') == [('Sweet buns', 'Plain')]
    assert found(conn, 'picnic') == [('Sweet buns', 'Plain')]
    assert found(conn, 'mahlab') == [('Sweet buns', None)]
    assert found(conn, 'well') == [('Sweet buns', None)]

    [base_hit, variant_hit] = search.search(conn, 'sweet')
    assert (base_hit.recipe_id, base_hit.variant_id, base_hit.title, base_hit.variant_name) == (
        bun.id,
        None,
        'Sweet buns',
        None,
    )
    assert (base_hit.work_time_s, base_hit.total_time_s, base_hit.complexity, base_hit.problem) == (1800, 7200, 4, None)
    assert [(t.name, t.kind) for t in base_hit.tags] == [('Bread', 'type')]
    assert (variant_hit.recipe_id, variant_hit.variant_id, variant_hit.variant_name) == (bun.id, plain.id, 'Plain')
    assert (variant_hit.work_time_s, variant_hit.total_time_s, variant_hit.complexity) == (1800, 7200, 4)
    assert [(t.name, t.kind) for t in variant_hit.tags] == [('Bread', 'type'), ('Picnic', 'occasion')]


def test_a_hit_carries_its_derived_tags(conn):
    flags = {
        key: False
        for key in (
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
    }
    rice = ingredient(conn, 'Pudding rice', flags=flags | {'kitniyot': True})
    milk = ingredient(conn, 'Oat drink', flags=flags | {'gluten': True, 'chametz': True})
    create(conn, 'Rice pudding', [grams(rice), grams(milk)])
    [hit] = search.search(conn, 'rice')
    # Every flag recorded: gluten fails gluten free; chametz and kitniyot (setting on) fail Passover; rest yes.
    expected = {key: 'yes' for key in TAG_KEYS} | {'gluten_free': 'no', 'kosher_for_passover': 'no'}
    assert {key: value.value for key, value in hit.derived.tags.items()} == expected
    assert not any(value.optional_only for value in hit.derived.tags.values())
    assert hit.derived.kosher_label == 'parve'
    assert hit.derived == resolved.derived_tags(conn, hit.recipe_id, None)


def test_a_hit_whose_derived_tags_are_hidden_carries_none(conn):
    sugar = ingredient(conn, 'Demerara')
    sugar_line = grams(sugar)
    flapjack = create(conn, 'Flapjacks', [sugar_line, grams(ingredient(conn, 'Cane syrup'))])
    create_variant(conn, flapjack, 'Less sweet', [RescaleLine(op='rescale_line', line_id=sugar_line.id, factor=0.5)])
    update(conn, flapjack, lines=(flapjack.lines[1],))  # the sugar line is gone: the variant needs review
    hits = {hit.variant_name: hit for hit in search.search(conn, 'flapjacks')}
    assert hits['Less sweet'].derived is None  # hidden, never the base's
    assert hits[None].derived is not None
    assert hits[None].derived.tags['vegan'].value == 'unknown'  # nothing is classified


def test_an_unreadable_variant_is_found_by_its_names_only(conn):
    oats = ingredient(conn, 'Jumbo oats')
    porridge = create(conn, 'Porridge', [grams(oats)], [step('Stir.')])
    future = create_variant(conn, porridge, 'Overnight')
    conn.execute(
        'UPDATE variant SET format_version = 2, operations = ? WHERE id = ?', ('[{"op": "rename"}]', future.id)
    )  # as a newer Recipeasy would write it
    resolved.rebuild_all(conn)
    assert found(conn, 'overnight') == [('Porridge', 'Overnight')]
    assert found(conn, 'oats') == [('Porridge', None)]  # the unreadable row holds no ingredients
    assert found(conn, 'stir') == [('Porridge', None)]
    [hit] = search.search(conn, 'overnight')
    assert (hit.problem, hit.derived, hit.variant_id) == ('unreadable', None, future.id)


# ---- freshness ----


def test_editing_a_step_updates_the_results(conn):
    loaf = create(conn, 'Soda bread', steps=[step('Score a deep cross.')])
    assert found(conn, 'cross') == [('Soda bread', None)]
    update(conn, loaf, steps=(replace(loaf.steps[0], text='Dust with wholemeal.'),))
    assert found(conn, 'cross') == []
    assert found(conn, 'wholemeal') == [('Soda bread', None)]


def test_deleting_a_variant_or_a_recipe_removes_its_hits(conn):
    loaf = create(conn, 'Focaccia')
    rosemary = create_variant(conn, loaf, 'Rosemary')
    create(conn, 'Fougasse')
    assert found(conn, 'rosemary') == [('Focaccia', 'Rosemary')]
    variant_repo.delete_variant(conn, rosemary.id)
    assert found(conn, 'rosemary') == []
    assert found(conn, 'focaccia') == [('Focaccia', None)]
    recipe_repo.delete_recipe(conn, loaf.id)
    assert found(conn, 'focaccia') == []
    assert found(conn, '') == [('Fougasse', None)]


def test_renaming_an_ingredient_or_adding_an_alias_updates_its_recipes(conn):
    nuts = ingredient(conn, 'Cobnuts')
    create(conn, 'Nut roast', [grams(nuts)])
    catalogue.update_ingredient(conn, replace(nuts, aliases=('Kentish cobs',)))
    assert found(conn, 'kentish') == [('Nut roast', None)]


def test_the_index_matches_the_table_after_saves_and_rebuilds(conn):
    tart = create(conn, 'Bakewell tart', steps=[step('Spread the jam.')])
    create_variant(conn, tart, 'Cherry')
    update(conn, tart, title='Bakewell pudding')
    resolved.rebuild_all(conn)
    search.rebuild_index(conn)
    # FTS5's own check: every indexed row agrees with the content table.
    conn.execute("INSERT INTO resolved_fts (resolved_fts, rank) VALUES ('integrity-check', 1)")
    assert found(conn, 'bakewell') == [('Bakewell pudding', None), ('Bakewell pudding', 'Cherry')]
    assert found(conn, 'tart') == []


# ---- filters (#37) on rows whose contents are uncertain ----


def classified(conn, name, *yes) -> Ingredient:
    """An ingredient with every flag recorded: the named ones yes, the rest no."""
    return ingredient(conn, name, flags={key: key in yes for key in FLAG_KEYS})


def filtered(conn, query='', **filters) -> list[tuple[str, str | None]]:
    """The hits for `query` under these filters, in order, as (title, variant name)."""
    return [(hit.title, hit.variant_name) for hit in search.search(conn, query, search.Filters(**filters))]


def test_a_variant_needing_review_matches_no_derived_tag_and_no_exclusion(conn):
    oats = classified(conn, 'Porridge oats')
    sugar_line = grams(classified(conn, 'Light muscovado'))
    peanuts = classified(conn, 'Salted peanuts', 'peanut')
    flapjack = create(conn, 'Flapjacks', [sugar_line, grams(oats)])
    create_variant(conn, flapjack, 'Less sweet', [RescaleLine(op='rescale_line', line_id=sugar_line.id, factor=0.5)])
    # Every flag recorded no: both rows read vegan yes and use no peanuts, until the base drops the sugar line.
    assert filtered(conn, derived=('vegan',)) == [('Flapjacks', None), ('Flapjacks', 'Less sweet')]
    update(conn, flapjack, lines=(flapjack.lines[1],))  # the rescale is stale: the variant needs review

    # Its derived tags are hidden, so it reads vegan nowhere (rule 7), and its contents are uncertain, so
    # no exclusion may claim it is free of anything.
    assert filtered(conn, derived=('vegan',)) == [('Flapjacks', None)]
    assert filtered(conn, exclude_ingredients=(peanuts.id,)) == [('Flapjacks', None)]
    nuts = catalogue.create_category(conn, IngredientCategory(new_id(), 'Test legumes'))
    assert filtered(conn, exclude_categories=(nuts.id,)) == [('Flapjacks', None)]
    # What it does hold still counts towards an inclusion, and so do its tags and times.
    assert filtered(conn, ingredients=(oats.id,)) == [('Flapjacks', None), ('Flapjacks', 'Less sweet')]


def test_an_unreadable_variant_matches_only_by_its_names_and_no_filter(conn):
    oats = classified(conn, 'Pinhead oats')
    porridge = create(
        conn, 'Porridge', [grams(oats)], tags=(Tag(new_id(), 'Breakfast', 'type'),), work_time_s=600, complexity=1
    )
    breakfast = porridge.tags[0]
    future = create_variant(conn, porridge, 'Overnight')
    conn.execute(
        'UPDATE variant SET format_version = 2, operations = ? WHERE id = ?', ('[{"op": "rename"}]', future.id)
    )  # as a newer Recipeasy would write it
    resolved.rebuild_all(conn)
    other = catalogue.create_category(conn, IngredientCategory(new_id(), 'Test pulses'))
    assert set(filtered(conn, 'porridge')) == {('Porridge', None), ('Porridge', 'Overnight')}

    # Nothing is known of what it holds, its tags or its times: no filter of any kind matches it.
    for filters in (
        {'tags': (breakfast.id,)},
        {'exclude_tags': (breakfast.id,)},
        {'ingredients': (oats.id,)},
        {'exclude_ingredients': (oats.id,)},
        {'exclude_categories': (other.id,)},
        {'derived': ('vegan',)},
        {'max_work_time_s': 600},
        {'max_complexity': 10},
    ):
        assert ('Porridge', 'Overnight') not in filtered(conn, 'porridge', **filters), filters
    assert filtered(conn, 'porridge', exclude_categories=(other.id,)) == [('Porridge', None)]


def test_a_recipe_with_nothing_written_down_passes_no_exclusion(conn):
    # Its contents are unknown, not empty: no exclusion may claim it is free of anything.
    nuts = classified(conn, 'Test cobnuts', 'tree_nut')
    category = catalogue.create_category(conn, IngredientCategory(new_id(), 'Test seeds'))
    empty = create(conn, 'Birthday cake')
    create(conn, 'Cake stand', [batches(empty)])  # only an empty sub-recipe: nothing known either
    create(conn, 'Shortbread', [grams(classified(conn, 'Test rice flour'))])
    assert filtered(conn) == [('Birthday cake', None), ('Cake stand', None), ('Shortbread', None)]
    assert filtered(conn, exclude_ingredients=(nuts.id,)) == [('Shortbread', None)]
    assert filtered(conn, exclude_categories=(category.id,)) == [('Shortbread', None)]


# ---- exclusions need the whole tree's contents known (#132) ----


def contents_complete(conn) -> dict[tuple[str, str | None], int]:
    """Every row's stored `contents_complete`, by (title, variant name)."""
    return {
        (row['title'], row['variant_name']): row['contents_complete']
        for row in conn.execute('SELECT title, variant_name, contents_complete FROM resolved_recipe')
    }


def test_lines_beside_an_empty_sub_recipe_pass_no_exclusion_until_it_is_written(conn):
    flour, butter = (
        classified(conn, 'Test tart flour', 'gluten'),
        classified(conn, 'Test tart butter', 'dairy', 'animal_derived'),
    )
    hazelnuts = classified(conn, 'Test tart hazelnuts', 'tree_nut')
    nuts = catalogue.create_category(conn, IngredientCategory(new_id(), 'Test tart nuts'))
    filling = create(conn, 'Filling')
    tart = create(conn, 'Fruit tart', [grams(flour, 200), grams(butter), batches(filling)])
    jam_line = grams(classified(conn, 'Test quince jam'), 150)
    create_variant(
        conn,
        tart,
        'Apricot',
        [
            AddLine.model_validate(
                {
                    'op': 'add_line',
                    'after_line_id': None,
                    'line': {
                        'id': new_id(),
                        'quantity_text': '150 g',
                        'quantity': 150,
                        'unit': 'g',
                        'ingredient_id': jam_line.ingredient_id,
                    },
                }
            )
        ],
    )

    # Filling holds nothing written down, so what the tart holds is not fully known: even the variant that adds jam
    # to the tart itself still uses the empty Filling.
    assert contents_complete(conn) == {('Filling', None): 0, ('Fruit tart', None): 0, ('Fruit tart', 'Apricot'): 0}
    assert filtered(conn, exclude_ingredients=(hazelnuts.id,)) == []
    assert filtered(conn, exclude_categories=(nuts.id,)) == []
    # An inclusion still sees what is written down.
    assert filtered(conn, ingredients=(flour.id,)) == [('Fruit tart', None), ('Fruit tart', 'Apricot')]

    update(conn, filling, lines=(jam_line,))

    assert contents_complete(conn) == {('Filling', None): 1, ('Fruit tart', None): 1, ('Fruit tart', 'Apricot'): 1}
    every = [('Filling', None), ('Fruit tart', None), ('Fruit tart', 'Apricot')]
    assert filtered(conn, exclude_ingredients=(hazelnuts.id,)) == every
    assert filtered(conn, exclude_categories=(nuts.id,)) == every


def test_an_empty_optional_sub_recipe_still_leaves_the_contents_unknown(conn):
    # "Without hazelnuts" is at least as strict as tree-nut free, which an empty optional sub-recipe caps at unknown.
    hazelnuts = classified(conn, 'Test topping hazelnuts', 'tree_nut')
    topping = create(conn, 'Topping')
    create(conn, 'Plain sponge', [grams(classified(conn, 'Test sponge flour')), batches(topping, optional=True)])
    assert contents_complete(conn)[('Plain sponge', None)] == 0
    assert filtered(conn, exclude_ingredients=(hazelnuts.id,)) == []


def test_complete_and_incomplete_rows_across_the_ways_contents_go_missing(conn):
    flour, butter = (
        classified(conn, 'Test pound flour'),
        classified(conn, 'Test pound butter', 'dairy', 'animal_derived'),
    )
    sugar, eggs = classified(conn, 'Test pound sugar'), classified(conn, 'Test pound eggs', 'egg', 'animal_derived')
    icing = classified(conn, 'Test icing sugar')
    hazelnuts = classified(conn, 'Test layer hazelnuts', 'tree_nut')
    pound = create(conn, 'Pound cake', [grams(flour), grams(butter), grams(sugar), grams(eggs)])
    cream = create(conn, 'Buttercream', [grams(butter), grams(icing)])
    create(conn, 'Layer cake', [batches(pound, 2), batches(cream)])
    create(conn, 'Blank card')  # no lines
    bare = create(conn, 'Bare base', [grams(sugar)])
    create_variant(conn, bare, 'Nothing left', [RemoveLine(op='remove_line', line_id=bare.lines[0].id)])
    sugar_line = grams(sugar, 50)
    biscuit = create(conn, 'Biscuit', [sugar_line, grams(flour)])
    create_variant(conn, biscuit, 'Half sugar', [RescaleLine(op='rescale_line', line_id=sugar_line.id, factor=0.5)])
    update(conn, biscuit, lines=(biscuit.lines[1],))  # the rescale is stale: the variant needs review
    chain = [create(conn, 'Level 17', [grams(sugar, 10)])]
    for level in range(16, -1, -1):  # 18 deep: the top is beyond the depth limit, so unresolvable
        chain.append(create(conn, f'Level {level}', [batches(chain[-1])]))

    stored = contents_complete(conn)
    assert {name: stored[name] for name in stored if not name[0].startswith('Level')} == {
        ('Pound cake', None): 1,
        ('Buttercream', None): 1,
        ('Layer cake', None): 1,
        ('Blank card', None): 0,
        ('Bare base', None): 1,
        ('Bare base', 'Nothing left'): 0,  # every line removed
        ('Biscuit', None): 1,
        ('Biscuit', 'Half sugar'): 1,  # its lines are complete; only its derived tags are hidden
    }
    assert stored[('Level 0', None)] == 0  # unresolvable
    hidden = conn.execute(
        "SELECT derived_tags_hidden FROM resolved_recipe WHERE variant_name = 'Half sugar'"
    ).fetchone()[0]
    assert hidden == 1

    passing = filtered(conn, exclude_ingredients=(hazelnuts.id,))
    for name in (('Pound cake', None), ('Buttercream', None), ('Layer cake', None), ('Biscuit', None)):
        assert name in passing, name
    for name in (('Blank card', None), ('Bare base', 'Nothing left'), ('Biscuit', 'Half sugar'), ('Level 0', None)):
        assert name not in passing, name

    # A complete row always holds an ingredient: the leaves of a finite tree with lines are ingredient lines.
    assert (
        conn.execute(
            'SELECT count(*) FROM resolved_recipe r WHERE contents_complete = 1 '
            'AND NOT EXISTS (SELECT 1 FROM resolved_ingredient WHERE resolved_id = r.id)'
        ).fetchone()[0]
        == 0
    )
