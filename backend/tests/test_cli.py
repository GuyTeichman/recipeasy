"""The start-up the command-line tools share (#368): which data dir, and opening the database already there."""

from recipeasy import cli, db
from recipeasy.config import Settings


def test_the_data_dir_given_wins(tmp_path):
    assert cli.data_dir_of(tmp_path / 'given') == tmp_path / 'given'


def test_with_none_given_the_data_dir_is_the_configured_one(tmp_path):
    # conftest points RECIPEASY_DATA_DIR at tmp_path / 'data'.
    assert cli.data_dir_of(None) == tmp_path / 'data'
    assert cli.data_dir_of(None, Settings(data_dir=tmp_path / 'set')) == tmp_path / 'set'


def test_a_library_there_is_opened_at_the_latest_schema(tmp_path):
    db.open_database(tmp_path).close()
    conn = cli.open_existing('recipeasy-invented', tmp_path)
    try:
        assert db.schema_version(conn) == len(db.load_migrations())
    finally:
        conn.close()


def test_a_dir_with_no_library_is_refused_and_left_as_it_was(tmp_path, capsys):
    missing = tmp_path / 'typo'
    assert cli.open_existing('recipeasy-invented', missing, hint='; start Recipeasy there once first') is None
    assert capsys.readouterr().err == (
        f'recipeasy-invented: no Recipeasy database in {missing.resolve()}; start Recipeasy there once first\n'
    )
    assert not missing.exists()


def test_a_database_that_cannot_be_opened_is_reported(tmp_path, capsys):
    (tmp_path / db.DATABASE_FILENAME).write_bytes(b'not a database, only invented bytes' * 10)
    assert cli.open_existing('recipeasy-invented', tmp_path) is None
    assert capsys.readouterr().err == 'recipeasy-invented: file is not a database\n'
