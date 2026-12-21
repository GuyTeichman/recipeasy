"""The starter taxonomy (#272): the list itself, its migration, and the import's catch-up.

A pre-starter database is one migrated up to the migration before the starter one, with the cook's own tags made
the way the app made them then (through the repository). Expected values come from the reviewed list in
`recipeasy/starter_tags.py` and the rules stated on #272: the cook's tags come first, a starter tag whose name the
cook uses is skipped, and no link touches a tag of the cook's.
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
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.starter_tags import MIGRATION, STARTER_TAGS

BY_KEY = {tag.key: tag for tag in STARTER_TAGS}
BY_NAME = {tag.name: tag for tag in STARTER_TAGS}


def as_links(entries) -> dict[str, tuple[str, ...]]:
    return {tag.id: tuple(BY_KEY[p].id for p in tag.parents) for tag in entries if tag.parents}


# ---- the list ----


def test_the_list_keeps_the_hierarchys_caps_and_has_no_two_names_alike():
    tags = {tag.id: Tag(tag.id, tag.name, 'type') for tag in STARTER_TAGS}
    assert graph_problem(as_links(STARTER_TAGS), tags) is None
    assert len({name_key(tag.name) for tag in STARTER_TAGS}) == len(STARTER_TAGS)
    assert len({tag.id for tag in STARTER_TAGS}) == len({tag.key for tag in STARTER_TAGS}) == len(STARTER_TAGS)
    for index, tag in enumerate(STARTER_TAGS):
        uuid.UUID(tag.id)
        assert tag.id == tag.id.lower()
        # Parents come first, so the list reads top down.
        assert all(p in {earlier.key for earlier in STARTER_TAGS[:index]} for p in tag.parents), tag.key


def test_the_lists_deepest_paths_are_four_levels_and_ganache_has_three_parents():
    # Worked out from the tree: Frostings › Buttercreams › Meringue buttercreams › Swiss meringue buttercream, and
    # Breads › Yeast breads › Enriched doughs › Brioche.
    def path(*names):
        for child, parent in zip(names[1:], names, strict=False):
            assert parent in {BY_KEY[p].name for p in BY_NAME[child].parents}, (child, parent)

    path('Frostings', 'Buttercreams', 'Meringue buttercreams', 'Swiss meringue buttercream')
    path('Breads', 'Yeast breads', 'Enriched doughs', 'Brioche')
    assert {BY_KEY[p].name for p in BY_NAME['Ganache'].parents} == {'Frostings', 'Fillings', 'Glazes & syrups'}


# ---- a fresh install ----


def stored_tags(conn) -> dict[str, tuple[str, str, str]]:
    return {row['id']: (row['name'], row['name_key'], row['kind']) for row in conn.execute('SELECT * FROM tag')}


def stored_links(conn) -> set[tuple[str, str]]:
    return {(row['tag_id'], row['parent_id']) for row in conn.execute('SELECT * FROM tag_parent')}


def listed_links(entries) -> set[tuple[str, str]]:
    return {(tag.id, BY_KEY[p].id) for tag in entries for p in tag.parents}


def test_a_fresh_install_has_every_starter_tag_and_link_as_listed(conn):
    assert stored_tags(conn) == {tag.id: (tag.name, name_key(tag.name), 'type') for tag in STARTER_TAGS}
    assert stored_links(conn) == listed_links(STARTER_TAGS)


def test_seeding_again_changes_nothing(conn):
    before = (stored_tags(conn), stored_links(conn))
    tags_repo.seed_starter_tags(conn)
    assert (stored_tags(conn), stored_links(conn)) == before


# ---- a database from before the starter taxonomy ----


def pre_starter(path):
    """A database at the version before the starter migration."""
    shipped = path / 'migrations-before-starter'
    shipped.mkdir(parents=True)
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < MIGRATION:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    return conn


def the_cooks_tags(conn) -> dict[str, str]:
    """The cook's own tags: one same-named as a starter top tag (another kind), one same-named as a leaf."""
    made = {}
    for name, kind in (('frostings', 'occasion'), ('Brioche', 'type'), ('Weeknight', 'occasion')):
        made[name] = recipes_repo.ensure_tag(conn, name, kind).id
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
    # The starter tags of those names are skipped; every other one is added.
    skipped = {BY_NAME['Frostings'].id, BY_NAME['Brioche'].id}
    assert set(tags) == set(theirs.values()) | ({tag.id for tag in STARTER_TAGS} - skipped)
    # No link touches the cook's tags: Buttercreams, Cream cheese frostings and Whipped creams lose Frostings and
    # are top tags now; Ganache keeps Fillings and Glazes & syrups; Brioche's link to Enriched doughs is not made.
    links = stored_links(conn)
    assert all(theirs['frostings'] not in link and theirs['Brioche'] not in link for link in links)
    kept = [tag for tag in STARTER_TAGS if tag.id not in skipped]
    assert links == {(child, parent) for child, parent in listed_links(kept) if parent not in skipped}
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
    tags_repo.seed_starter_tags(caught_up)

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
    doc['schema_version'] = MIGRATION - 1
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
