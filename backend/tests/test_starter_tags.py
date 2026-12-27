"""The starter taxonomy (#272, #497): the list itself, its migrations, and the import's catch-up.

A pre-starter database is one migrated up to the migration before a batch's, with the cook's own tags made the way
the app made them then (through the repository). Expected values come from the reviewed list in
`recipeasy/starter_tags.py` and the rules stated on #272 and #497: the cook's tags come first, a starter tag whose
name the cook uses is skipped, no link touches a tag of the cook's, and a link to an earlier batch's tag is made only
while that tag is as seeded and the hierarchy's caps allow it.
"""

import io
import json
import shutil
import uuid
import zipfile

from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.names import name_key
from recipeasy.domain.tag_hierarchy import graph_problem
from recipeasy.main import create_app
from recipeasy.repositories import tags as tags_repo
from recipeasy.starter_tags import BATCHES, STARTER_LINKS, STARTER_TAGS

BY_KEY = {tag.key: tag for tag in STARTER_TAGS}
BY_NAME = {tag.name: tag for tag in STARTER_TAGS}
FIRST, SECOND = BATCHES


def as_links(pairs) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    for child, parent in pairs:
        found.setdefault(BY_KEY[child].id, []).append(BY_KEY[parent].id)
    return {child: tuple(parents) for child, parents in found.items()}


# ---- the list ----


def test_the_list_keeps_the_hierarchys_caps_and_has_no_two_names_alike():
    tags = {tag.id: Tag(tag.id, tag.name, 'type') for tag in STARTER_TAGS}
    assert graph_problem(as_links(STARTER_LINKS), tags) is None
    assert len({name_key(tag.name) for tag in STARTER_TAGS}) == len(STARTER_TAGS)
    assert len({tag.id for tag in STARTER_TAGS}) == len({tag.key for tag in STARTER_TAGS}) == len(STARTER_TAGS)
    for index, tag in enumerate(STARTER_TAGS):
        uuid.UUID(tag.id)
        assert tag.id == tag.id.lower()
        # Parents come first, so the list reads top down.
        assert all(p in {earlier.key for earlier in STARTER_TAGS[:index]} for p in tag.parents), tag.key
    # A batch's links put a tag of an earlier batch under one of its own.
    for index, batch in enumerate(BATCHES):
        earlier = {tag.key for before in BATCHES[:index] for tag in before.tags}
        assert all(child in earlier and parent in {t.key for t in batch.tags} for child, parent in batch.links)
    assert [batch.migration for batch in BATCHES] == [29, 33]


# The second batch (#497), as the plan the author approved lays it out: each tag with the names of its parents.
SECOND_TREE = {
    'Small cakes': {'Cakes'},
    'Fried doughs': {'Pastries'},
    'Confections': set(),
    'Fudge & milk sweets': {'Confections'},
    'Chocolates & truffles': {'Confections'},
    'Candies & brittles': {'Confections'},
    'Marshmallows': {'Confections'},
    'Fruit desserts': set(),
    'Crumbles & cobblers': {'Fruit desserts'},
    'Baked & poached fruit': {'Fruit desserts'},
    'Puddings & spoon desserts': set(),
    'Puddings': {'Puddings & spoon desserts'},
    'Panna cotta & jellies': {'Puddings & spoon desserts'},
    'Soufflés': {'Puddings & spoon desserts'},
    'Frozen desserts': set(),
    'Ice cream': {'Frozen desserts'},
    'Sorbets': {'Frozen desserts'},
    'Semifreddo': {'Frozen desserts'},
    'Plated desserts': set(),
    'Savory bakes': set(),
    'Savory pies & quiches': {'Savory bakes'},
    'Savory pastries': {'Savory bakes', 'Pastries'},
    'Pizza & flatbreads': {'Savory bakes', 'Yeast breads'},
    'Crackers & savory biscuits': {'Savory bakes'},
    'Mains': set(),
    'Pasta & noodles': {'Mains'},
    'Rice & grains': {'Mains'},
    'Stews & curries': {'Mains'},
    'Roasts': {'Mains'},
    'Soups': set(),
    'Salads': set(),
    'Starters & snacks': set(),
    'Sides': set(),
    'Condiments & preserves': set(),
    'Jams': {'Condiments & preserves', 'Fruit fillings'},
    'Breakfast': set(),
    'Crêpes & pancakes': set(),  # its own top shelf; not under Breakfast
}


def parent_names(name: str) -> set[str]:
    return {BY_KEY[parent].name for child, parent in STARTER_LINKS if BY_KEY[child].name == name}


def test_the_second_batch_is_the_approved_tree():
    assert {tag.name: parent_names(tag.name) for tag in SECOND.tags} == SECOND_TREE
    # Custards & pastry creams, of the first batch, is under Puddings & spoon desserts too; Sauces stays a top tag.
    assert parent_names('Custards & pastry creams') == {'Fillings', 'Puddings & spoon desserts'}
    assert parent_names('Sauces') == set()
    assert len(STARTER_TAGS) == 53 + 37


def test_the_lists_deepest_paths_are_four_levels_and_ganache_has_three_parents():
    # Worked out from the tree: Frostings › Buttercreams › Meringue buttercreams › Swiss meringue buttercream, and
    # Breads › Yeast breads › Enriched doughs › Brioche.
    def path(*names):
        for child, parent in zip(names[1:], names, strict=False):
            assert parent in parent_names(child), (child, parent)

    path('Frostings', 'Buttercreams', 'Meringue buttercreams', 'Swiss meringue buttercream')
    path('Breads', 'Yeast breads', 'Enriched doughs', 'Brioche')
    path('Breads', 'Yeast breads', 'Pizza & flatbreads')
    path('Fillings', 'Fruit fillings', 'Jams')
    assert {BY_KEY[p].name for p in BY_NAME['Ganache'].parents} == {'Frostings', 'Fillings', 'Glazes & syrups'}


# ---- a fresh install ----


def stored_tags(conn) -> dict[str, tuple[str, str, str]]:
    return {row['id']: (row['name'], row['name_key'], row['kind']) for row in conn.execute('SELECT * FROM tag')}


def stored_links(conn) -> set[tuple[str, str]]:
    return {(row['tag_id'], row['parent_id']) for row in conn.execute('SELECT * FROM tag_parent')}


def listed_links(skipped=frozenset()) -> set[tuple[str, str]]:
    """The listed links, as ids, but for those that touch a skipped starter tag (by id)."""
    pairs = {(BY_KEY[child].id, BY_KEY[parent].id) for child, parent in STARTER_LINKS}
    return {(child, parent) for child, parent in pairs if child not in skipped and parent not in skipped}


def test_a_fresh_install_has_every_starter_tag_and_link_as_listed(conn):
    assert stored_tags(conn) == {tag.id: (tag.name, name_key(tag.name), 'type') for tag in STARTER_TAGS}
    assert stored_links(conn) == listed_links()


def test_seeding_again_changes_nothing(conn):
    before = (stored_tags(conn), stored_links(conn))
    for batch in BATCHES:
        tags_repo.seed_starter_tags(conn, batch)
    assert (stored_tags(conn), stored_links(conn)) == before


# ---- a database from before the starter taxonomy ----


def pre_starter(path, batch=FIRST):
    """A database at the version before the batch's migration."""
    shipped = path / 'migrations-before-starter'
    shipped.mkdir(parents=True)
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < batch.migration:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    return conn


def the_cooks_tags(conn) -> dict[str, str]:
    """The cook's own tags: one same-named as a starter top tag (another kind), one same-named as a leaf."""
    made = {}
    for name, kind in (('frostings', 'occasion'), ('Brioche', 'type'), ('Weeknight', 'occasion')):
        made[name] = tags_repo.ensure_tag(conn, name, kind).id
    return made


def test_the_migration_keeps_the_cooks_tags_and_links_nothing_to_them(tmp_path):
    conn = pre_starter(tmp_path)
    theirs = the_cooks_tags(conn)
    db.migrate(conn)

    tags = stored_tags(conn)
    # The cook's tags, untouched: same id, name and kind.
    assert tags[theirs['frostings']] == ('frostings', 'frostings', 'occasion')
    assert tags[theirs['Brioche']] == ('Brioche', 'brioche', 'type')
    assert tags[theirs['Weeknight']] == ('Weeknight', 'weeknight', 'occasion')
    # The starter tags of those names are skipped; every other one is added, the second batch's too.
    skipped = {BY_NAME['Frostings'].id, BY_NAME['Brioche'].id}
    assert set(tags) == set(theirs.values()) | ({tag.id for tag in STARTER_TAGS} - skipped)
    # No link touches the cook's tags: Buttercreams, Cream cheese frostings and Whipped creams lose Frostings and
    # are top tags now; Ganache keeps Fillings and Glazes & syrups; Brioche's link to Enriched doughs is not made.
    links = stored_links(conn)
    assert all(theirs['frostings'] not in link and theirs['Brioche'] not in link for link in links)
    assert links == listed_links(skipped)
    assert {p for c, p in links if c == BY_NAME['Ganache'].id} == {
        BY_NAME['Fillings'].id,
        BY_NAME['Glazes & syrups'].id,
    }
    assert not any(c == BY_NAME['Buttercreams'].id for c, _ in links)
    conn.close()


def snapshot(conn):
    return sorted(tuple(row) for row in conn.execute('SELECT id, name, name_key, kind FROM tag')), sorted(
        stored_links(conn)
    )


def test_the_import_catch_up_does_exactly_what_the_migration_does(tmp_path):
    conn = pre_starter(tmp_path / 'a')
    the_cooks_tags(conn)
    conn.close()
    (tmp_path / 'b').mkdir()
    shutil.copy(tmp_path / 'a' / db.DATABASE_FILENAME, tmp_path / 'b' / db.DATABASE_FILENAME)
    migrated = db.connect(tmp_path / 'a' / db.DATABASE_FILENAME)
    caught_up = db.connect(tmp_path / 'b' / db.DATABASE_FILENAME)

    db.migrate(migrated)
    # The catch-up runs on the current schema: bring b there by every migration but the seed's own rows.
    db.migrate(caught_up)
    caught_up.execute('DELETE FROM tag_parent')
    caught_up.execute(
        'DELETE FROM tag WHERE id IN (SELECT value FROM json_each(?))', (json.dumps([t.id for t in STARTER_TAGS]),)
    )
    for batch in BATCHES:
        tags_repo.seed_starter_tags(caught_up, batch)

    assert snapshot(migrated) == snapshot(caught_up)
    migrated.close()
    caught_up.close()


# ---- a database from before the second batch (#497) ----


def the_cooks_changes(conn) -> dict[str, str]:
    """At schema 32, the cook's tags and changes the second batch must yield to; their own tags' ids by name.

    - SOUPS (an occasion) and "fruit desserts" (a type) are named as second-batch tags.
    - Cakes is renamed Gateaux, and Pastries deleted: neither is a starter tag as seeded any more.
    - Custards & pastry creams already has three parents, the most a tag may have.
    - Fruit fillings is also under Bakery › Oven › Kitchen, so it is four levels down: nothing fits under it.
    """
    made = {}
    for name, kind in (('SOUPS', 'occasion'), ('fruit desserts', 'type'), ('Kitchen', 'type')):
        made[name] = tags_repo.ensure_tag(conn, name, kind).id
    made['Oven'] = tags_repo.store_tag(conn, Tag(str(uuid.uuid4()), 'Oven', 'type'))
    made['Bakery'] = tags_repo.store_tag(conn, Tag(str(uuid.uuid4()), 'Bakery', 'type'))
    tags_repo.update_tag(conn, Tag(made['Oven'], 'Oven', 'type'), [made['Kitchen']])
    tags_repo.update_tag(conn, Tag(made['Bakery'], 'Bakery', 'type'), [made['Oven']])
    fruit = BY_NAME['Fruit fillings']
    tags_repo.update_tag(conn, Tag(fruit.id, fruit.name, 'type'), [BY_NAME['Fillings'].id, made['Bakery']])
    tags_repo.update_tag(conn, Tag(BY_NAME['Cakes'].id, 'Gateaux', 'type'))
    tags_repo.delete_tag(conn, BY_NAME['Pastries'].id)
    custards = BY_NAME['Custards & pastry creams']
    full = [BY_NAME[name].id for name in ('Fillings', 'Frostings', 'Glazes & syrups')]
    tags_repo.update_tag(conn, Tag(custards.id, custards.name, 'type'), full)
    return made


def by_names(*pairs: tuple[str, str]) -> set[tuple[str, str]]:
    return {(BY_NAME[child].id, BY_NAME[parent].id) for child, parent in pairs}


def test_the_second_migration_yields_to_the_cooks_tags_and_changes(tmp_path):
    conn = pre_starter(tmp_path, SECOND)
    theirs = the_cooks_changes(conn)
    before_tags, before_links = stored_tags(conn), stored_links(conn)
    db.migrate(conn)

    tags = stored_tags(conn)
    # Everything the cook had is as it was: their own tags, Gateaux, and every link.
    assert {tag_id: tags[tag_id] for tag_id in before_tags} == before_tags
    assert tags[BY_NAME['Cakes'].id] == ('Gateaux', 'gateaux', 'type')
    assert tags[theirs['SOUPS']] == ('SOUPS', 'soups', 'occasion')
    assert before_links <= stored_links(conn)
    # The second batch, but for the two names the cook uses.
    skipped = {BY_NAME['Soups'].id, BY_NAME['Fruit desserts'].id}
    assert set(tags) - set(before_tags) == {tag.id for tag in SECOND.tags} - skipped
    assert all(tags[tag.id] == (tag.name, name_key(tag.name), 'type') for tag in SECOND.tags if tag.id not in skipped)
    # The approved tree, less each link that would touch a tag the cook named, a starter tag that is no longer as
    # seeded (Gateaux, the deleted Pastries), a tag with no room for a parent (Custards & pastry creams) or one
    # with no room below (Fruit fillings). Savory pastries keeps Savory bakes; Pizza & flatbreads, Yeast breads.
    planned = {(child, parent) for child, parents in SECOND_TREE.items() for parent in parents}
    refused = {
        ('Crumbles & cobblers', 'Fruit desserts'),
        ('Baked & poached fruit', 'Fruit desserts'),
        ('Small cakes', 'Cakes'),
        ('Fried doughs', 'Pastries'),
        ('Savory pastries', 'Pastries'),
        ('Jams', 'Fruit fillings'),
    }
    assert stored_links(conn) - before_links == by_names(*(planned - refused))
    assert not any(child == BY_NAME['Custards & pastry creams'].id for child, _ in stored_links(conn) - before_links)
    # So Crumbles & cobblers, Baked & poached fruit, Small cakes and Fried doughs are top tags; Jams sits under
    # Condiments & preserves only.
    links = tags_repo.links(conn)
    for name in ('Crumbles & cobblers', 'Baked & poached fruit', 'Small cakes', 'Fried doughs'):
        assert BY_NAME[name].id not in links, name
    assert links[BY_NAME['Jams'].id] == (BY_NAME['Condiments & preserves'].id,)
    conn.close()


def test_the_second_migration_on_an_untouched_first_batch_makes_every_link(tmp_path):
    conn = pre_starter(tmp_path, SECOND)
    db.migrate(conn)
    assert stored_tags(conn) == {tag.id: (tag.name, name_key(tag.name), 'type') for tag in STARTER_TAGS}
    assert stored_links(conn) == listed_links()
    custards = BY_NAME['Custards & pastry creams'].id
    assert tags_repo.links(conn)[custards] == (BY_NAME['Fillings'].id, BY_NAME['Puddings & spoon desserts'].id)
    conn.close()


def test_the_second_batchs_catch_up_does_exactly_what_its_migration_does(tmp_path):
    conn = pre_starter(tmp_path / 'a', SECOND)
    the_cooks_changes(conn)
    conn.close()
    (tmp_path / 'b').mkdir()
    shutil.copy(tmp_path / 'a' / db.DATABASE_FILENAME, tmp_path / 'b' / db.DATABASE_FILENAME)
    migrated = db.connect(tmp_path / 'a' / db.DATABASE_FILENAME)
    caught_up = db.connect(tmp_path / 'b' / db.DATABASE_FILENAME)

    db.migrate(migrated)
    # b at the current schema without the second batch: its tags go, and with them every link to or from them.
    db.migrate(caught_up)
    caught_up.execute(
        'DELETE FROM tag WHERE id IN (SELECT value FROM json_each(?))', (json.dumps([t.id for t in SECOND.tags]),)
    )
    caught_up.execute(
        'DELETE FROM tag_parent WHERE tag_id = ? AND parent_id = ?',
        (BY_NAME['Custards & pastry creams'].id, BY_NAME['Puddings & spoon desserts'].id),
    )
    tags_repo.seed_starter_tags(caught_up, SECOND)

    assert snapshot(migrated) == snapshot(caught_up)
    migrated.close()
    caught_up.close()


# ---- exports ----


def exported(client) -> dict[str, bytes]:
    data = client.get('/api/export').content
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def zipped(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def test_an_older_export_imports_with_the_starter_tags_and_its_own_tags_kept(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        files = exported(source)
    doc = json.loads(files['recipeasy.json'])
    # What the version before exported: no starter tags, no parents, and the cook's own tags.
    doc['schema_version'] = FIRST.migration - 1
    meringues, pastry = str(uuid.uuid4()), str(uuid.uuid4())
    doc['tags'] = [
        {'id': meringues, 'name': 'MERINGUES', 'kind': 'type'},
        {'id': pastry, 'name': 'Pastry', 'kind': 'type'},
    ]
    files['recipeasy.json'] = json.dumps(doc).encode()

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        response = target.post('/api/export/import', files={'file': ('e.zip', zipped(files), 'application/zip')})
        assert response.status_code == 201, response.text
        tags = {tag['id']: tag for tag in target.get('/api/tags').json()}

    # The export's tags, as they were; the starter Meringues is skipped for the cook's MERINGUES.
    assert tags[meringues] == {'id': meringues, 'name': 'MERINGUES', 'kind': 'type', 'parents': []}
    assert tags[pastry]['parents'] == []
    assert BY_NAME['Meringues'].id not in tags
    assert set(tags) == {meringues, pastry} | {tag.id for tag in STARTER_TAGS} - {BY_NAME['Meringues'].id}
    # Pavlova was only under Meringues: a top tag now. Macarons keeps Cookies.
    assert tags[BY_NAME['Pavlova'].id]['parents'] == []
    assert tags[BY_NAME['Macarons'].id]['parents'] == [BY_NAME['Cookies'].id]
    assert tags[BY_NAME['Ganache'].id]['parents'] == [
        BY_NAME['Fillings'].id,
        BY_NAME['Frostings'].id,
        BY_NAME['Glazes & syrups'].id,
    ]


def test_an_export_from_before_the_second_batch_gets_it_and_not_the_first_batchs_deleted_tags(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        # The cook deleted Sauces and renamed Cakes to Gateaux, then exported.
        assert source.delete(f'/api/tags/{BY_NAME["Sauces"].id}').status_code == 204
        body = {'name': 'Gateaux', 'kind': 'type', 'parents': []}
        assert source.put(f'/api/tags/{BY_NAME["Cakes"].id}', json=body).status_code == 200
        files = exported(source)
    # As the version before the second batch exported it: without its tags, or Custards' link to one of them.
    doc = json.loads(files['recipeasy.json'])
    doc['schema_version'] = SECOND.migration - 1
    second = {tag.id for tag in SECOND.tags}
    doc['tags'] = [tag for tag in doc['tags'] if tag['id'] not in second]
    for tag in doc['tags']:
        if 'parents' in tag:
            tag['parents'] = [parent for parent in tag['parents'] if parent not in second]
    files['recipeasy.json'] = json.dumps(doc).encode()

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        response = target.post('/api/export/import', files={'file': ('e.zip', zipped(files), 'application/zip')})
        assert response.status_code == 201, response.text
        tags = {tag['id']: tag for tag in target.get('/api/tags').json()}

    # Sauces stays deleted: the first batch's catch-up is not run again. The second batch is all there.
    assert BY_NAME['Sauces'].id not in tags
    assert set(tags) == {tag.id for tag in STARTER_TAGS} - {BY_NAME['Sauces'].id}
    assert tags[BY_NAME['Cakes'].id]['name'] == 'Gateaux'
    # Small cakes is not put under Gateaux, which is no longer the starter Cakes; the rest of the tree is linked.
    assert tags[BY_NAME['Small cakes'].id]['parents'] == []
    assert tags[BY_NAME['Custards & pastry creams'].id]['parents'] == [
        BY_NAME['Fillings'].id,
        BY_NAME['Puddings & spoon desserts'].id,
    ]
    assert tags[BY_NAME['Pizza & flatbreads'].id]['parents'] == [BY_NAME['Savory bakes'].id, BY_NAME['Yeast breads'].id]
    assert tags[BY_NAME['Crumbles & cobblers'].id]['parents'] == [BY_NAME['Fruit desserts'].id]


def test_a_current_export_keeps_its_tags_as_they_are_with_no_catch_up(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        # The cook deleted Sauces, and moved Caramel from Fillings to Glazes & syrups.
        assert source.delete(f'/api/tags/{BY_NAME["Sauces"].id}').status_code == 204
        body = {'name': 'Caramel', 'kind': 'type', 'parents': [BY_NAME['Glazes & syrups'].id]}
        assert source.put(f'/api/tags/{BY_NAME["Caramel"].id}', json=body).status_code == 200
        data = zipped(exported(source))

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        response = target.post('/api/export/import', files={'file': ('e.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        tags = {tag['id']: tag for tag in target.get('/api/tags').json()}

    assert BY_NAME['Sauces'].id not in tags
    assert tags[BY_NAME['Caramel'].id]['parents'] == [BY_NAME['Glazes & syrups'].id]
    assert len(tags) == len(STARTER_TAGS) - 1


def custards_at_the_top_with_three_levels_below(conn) -> None:
    """At schema 32: Custards & pastry creams moved to the top, the cook's Flan › Caramel flan › Tiny flan below."""
    custards = BY_NAME['Custards & pastry creams']
    tags_repo.update_tag(conn, Tag(custards.id, custards.name, 'type'), [])
    above = custards.id
    for name in ('Flan', 'Caramel flan', 'Tiny flan'):
        made = tags_repo.store_tag(conn, Tag(str(uuid.uuid4()), name, 'type'))
        tags_repo.update_tag(conn, Tag(made, name, 'type'), [above])
        above = made


def test_custards_is_not_put_under_puddings_where_a_path_would_be_five_levels(tmp_path):
    # Puddings & spoon desserts › Custards & pastry creams › Flan › Caramel flan › Tiny flan would be 5 levels.
    conn = pre_starter(tmp_path / 'a', SECOND)
    custards_at_the_top_with_three_levels_below(conn)
    conn.close()
    (tmp_path / 'b').mkdir()
    shutil.copy(tmp_path / 'a' / db.DATABASE_FILENAME, tmp_path / 'b' / db.DATABASE_FILENAME)
    migrated = db.connect(tmp_path / 'a' / db.DATABASE_FILENAME)
    caught_up = db.connect(tmp_path / 'b' / db.DATABASE_FILENAME)

    db.migrate(migrated)
    assert BY_NAME['Custards & pastry creams'].id not in tags_repo.links(migrated)
    assert BY_NAME['Puddings & spoon desserts'].id in stored_tags(migrated)

    db.migrate(caught_up)
    caught_up.execute(
        'DELETE FROM tag WHERE id IN (SELECT value FROM json_each(?))', (json.dumps([t.id for t in SECOND.tags]),)
    )
    tags_repo.seed_starter_tags(caught_up, SECOND)
    assert snapshot(migrated) == snapshot(caught_up)
    migrated.close()
    caught_up.close()
