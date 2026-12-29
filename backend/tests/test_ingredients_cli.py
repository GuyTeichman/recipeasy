"""`recipeasy-ingredients fill-flags` (#233): fill the cook's own ingredients' unknown flags from the curated list.

The data dir is made as a cook's would be: their own ingredients saved before the curated catalogue (version 24),
then the server started once, which migrates it (0026 skips the curated entries their names collide with).
"""

import shutil
import uuid

import pytest

from recipeasy import db, ingredients_cli
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.repositories import catalogue as repo
from recipeasy.services import curated_seed


@pytest.fixture
def data_dir(tmp_path):
    shipped = tmp_path / 'migrations-before-curated'
    shipped.mkdir()
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.MIGRATION:
            shutil.copy(found, shipped / found.name)
    path = tmp_path / 'data'
    conn = db.connect(path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    for name, aliases, flags in (
        ('Raw tahini', ('tahina',), {'sesame': True}),
        ('Sesame mix', ('tahini', 'halva'), {}),
        ('Pink peppercorns', (), {}),
    ):
        repo.create_ingredient(conn, Ingredient(str(uuid.uuid4()), name, aliases=aliases, flags=flags))
    conn.close()
    db.open_database(path).close()  # the server's start: migrated to the latest version
    return path


def flags_of(data_dir, name) -> dict[str, bool]:
    conn = db.open_database(data_dir)
    try:
        return dict(repo.find_ingredient(conn, name).flags)
    finally:
        conn.close()


def test_by_default_it_previews_and_writes_nothing(data_dir, capsys):
    assert ingredients_cli.main(['fill-flags', '--data-dir', str(data_dir)]) == 0
    out = capsys.readouterr().out
    assert 'dry run' in out
    assert str((data_dir / db.DATABASE_FILENAME).resolve()) in out
    no = ', '.join(key for key in FLAG_KEYS if key not in ('sesame', 'kitniyot'))
    assert f'  Raw tahini (as Tahini): yes: kitniyot; no: {no}' in out
    assert 'Pink peppercorns' not in out
    # Matching two curated entries, it is left alone and said so.
    assert 'Sesame mix: matches Halva, Tahini; left alone' in out
    assert '1 ingredient, 16 flags to fill. Run again with --apply to write them.' in out
    assert flags_of(data_dir, 'Raw tahini') == {'sesame': True}


def test_apply_fills_only_the_unknown_flags(data_dir, capsys):
    assert ingredients_cli.main(['fill-flags', '--apply', '--data-dir', str(data_dir)]) == 0
    assert 'Filled 16 flags on 1 ingredient.' in capsys.readouterr().out
    assert flags_of(data_dir, 'Raw tahini') == {**dict.fromkeys(FLAG_KEYS, False), 'sesame': True, 'kitniyot': True}
    assert flags_of(data_dir, 'Sesame mix') == {}
    # Nothing left to fill: a second run says so.
    assert ingredients_cli.main(['fill-flags', '--data-dir', str(data_dir)]) == 0
    assert 'Nothing to fill.' in capsys.readouterr().out


def test_it_refuses_a_data_dir_with_no_database(tmp_path, capsys):
    assert ingredients_cli.main(['fill-flags', '--data-dir', str(tmp_path / 'nowhere')]) == 1
    assert 'no Recipeasy database' in capsys.readouterr().err
    assert not (tmp_path / 'nowhere').exists()


def test_a_curated_depends_value_is_listed_and_written_as_depends(data_dir, capsys):
    # #234: the cook's own chips, under a curated alias, get the curated values, depends among them.
    conn = db.open_database(data_dir)
    try:
        repo.delete_ingredient(conn, repo.find_ingredient(conn, 'Chocolate chips').id)
        repo.create_ingredient(conn, Ingredient(str(uuid.uuid4()), 'Chocolate chunks'))
    finally:
        conn.close()
    assert ingredients_cli.main(['fill-flags', '--data-dir', str(data_dir)]) == 0
    depends = ('animal_derived', 'dairy', 'soy', 'kitniyot')
    no = ', '.join(key for key in FLAG_KEYS if key not in depends)
    assert (
        f'  Chocolate chunks (as Chocolate chips): no: {no}; depends: {", ".join(depends)}' in capsys.readouterr().out
    )
    assert ingredients_cli.main(['fill-flags', '--apply', '--data-dir', str(data_dir)]) == 0
    conn = db.open_database(data_dir)
    try:
        assert repo.find_ingredient(conn, 'Chocolate chunks').depends == set(depends)
    finally:
        conn.close()
