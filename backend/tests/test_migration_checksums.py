"""A checksum per applied migration (#371): an edit to a migration that has already run is noticed and logged.

The expected checksums are worked out here from the file bytes (SHA-256 of the text with LF line endings and no BOM),
not taken from the runner.
"""

import hashlib
import logging
import sqlite3
from pathlib import Path

import pytest
from helpers import migrated_to

from recipeasy import db

CHECKSUM_MIGRATION = 35  # the migration that adds the column
LATEST = len(db.load_migrations())


def expected_checksum(path: Path) -> str:
    """SHA-256 of a migration file as the plan defines it: LF line endings, no BOM."""
    data = path.read_bytes().removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()


def bundled() -> dict[int, Path]:
    return {int(path.name[:4]): path for path in db.MIGRATIONS_DIR.glob('*.sql')}


def stored(conn: sqlite3.Connection) -> dict[int, str | None]:
    return {row['version']: row['checksum'] for row in conn.execute('SELECT version, checksum FROM schema_version')}


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == 'recipeasy.db' and r.levelno == logging.WARNING]


# ---- the checksum itself ----


def test_the_checksum_is_sha256_of_the_text_with_lf_line_endings_and_no_bom():
    lf = 'CREATE TABLE pantry (id INTEGER);\n-- invented\n'
    assert db.migration_checksum(lf) == hashlib.sha256(lf.encode('utf-8')).hexdigest()
    assert db.migration_checksum(lf.replace('\n', '\r\n')) == db.migration_checksum(lf)
    assert db.migration_checksum('\ufeff' + lf) == db.migration_checksum(lf)
    assert db.migration_checksum(lf + '-- one more comment\n') != db.migration_checksum(lf)


def test_a_crlf_file_and_an_lf_file_with_the_same_text_have_the_same_checksum(tmp_path):
    # A Windows checkout with core.autocrlf, or an editor that saves CRLF, against a Linux checkout.
    sql = b'-- Invented pantry.\nCREATE TABLE pantry (\n    id INTEGER PRIMARY KEY\n);\n'
    (tmp_path / 'lf').mkdir()
    (tmp_path / 'crlf').mkdir()
    (tmp_path / 'lf' / '0001_pantry.sql').write_bytes(sql)
    (tmp_path / 'crlf' / '0001_pantry.sql').write_bytes(b'\xef\xbb\xbf' + sql.replace(b'\n', b'\r\n'))

    [lf] = db.load_migrations(tmp_path / 'lf')
    [crlf] = db.load_migrations(tmp_path / 'crlf')

    assert lf.checksum == crlf.checksum == hashlib.sha256(sql).hexdigest()


# ---- recording it ----


def test_a_new_database_records_the_checksum_of_every_migration(tmp_path, caplog):
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(conn)
    assert stored(conn) == {version: expected_checksum(path) for version, path in bundled().items()}
    assert warnings(caplog) == []
    conn.close()


@pytest.mark.parametrize('version', range(1, CHECKSUM_MIGRATION))
def test_a_database_at_each_past_version_loads_and_gets_the_checksums_of_the_files_as_they_are_now(
    tmp_path, version, caplog
):
    conn = migrated_to(tmp_path, version)
    applied_before = {row['version']: row['applied_at'] for row in conn.execute('SELECT * FROM schema_version')}
    conn.close()

    conn = db.open_database(tmp_path)  # the app's way in, as at start-up

    assert db.schema_version(conn) == LATEST
    assert stored(conn) == {v: expected_checksum(path) for v, path in bundled().items()}
    rows = {row['version']: row['applied_at'] for row in conn.execute('SELECT * FROM schema_version')}
    assert {v: rows[v] for v in applied_before} == applied_before  # when each ran is kept
    assert warnings(caplog) == []
    conn.close()


def test_a_migration_added_later_records_its_checksum_when_it_runs(tmp_path, caplog):
    conn = migrated_to(tmp_path, LATEST)
    folder = tmp_path / f'migrations-v{LATEST}'
    added = folder / f'{LATEST + 1:04d}_invented_pantry.sql'
    sql = '-- An invented later migration.\nCREATE TABLE pantry (id INTEGER PRIMARY KEY);\n'
    added.write_text(sql, encoding='utf-8')

    assert db.migrate(conn, folder) == [LATEST + 1]

    assert stored(conn)[LATEST + 1] == expected_checksum(added)
    assert warnings(caplog) == []
    conn.close()


def test_the_checksum_check_needs_the_column_only_from_its_migration_on(tmp_path, caplog):
    # A database stopped before the column: migrating it only that far works as it always did.
    conn = migrated_to(tmp_path, CHECKSUM_MIGRATION - 1)
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(schema_version)')}
    assert 'checksum' not in columns
    assert warnings(caplog) == []
    conn.close()


# ---- noticing an edit ----


def edit(path: Path, text: str) -> None:
    path.write_bytes(path.read_bytes() + text.encode('utf-8'))


def test_an_edited_migration_that_has_already_run_is_named_in_a_warning_and_the_start_goes_on(tmp_path, caplog):
    conn = migrated_to(tmp_path, LATEST)
    folder = tmp_path / f'migrations-v{LATEST}'
    [edited] = folder.glob('0010_*.sql')
    recorded = stored(conn)[10]
    edit(edited, '-- an invented afterthought\n')

    assert db.migrate(conn, folder) == []  # nothing runs again, nothing is refused

    [message] = warnings(caplog)
    assert edited.stem in message
    assert 'changed since it was applied' in message
    assert 'new migration' in message  # what the maintainer does
    assert 'reinstall' in message  # and what the cook does, who never edited it
    assert stored(conn)[10] == recorded  # the record of what ran is not overwritten
    assert db.schema_version(conn) == LATEST
    conn.close()


def test_each_edited_migration_gets_its_own_warning_every_time_the_database_is_opened(tmp_path, caplog):
    conn = migrated_to(tmp_path, LATEST)
    folder = tmp_path / f'migrations-v{LATEST}'
    [second] = folder.glob('0002_*.sql')
    [twentieth] = folder.glob('0020_*.sql')
    edit(second, '-- invented\n')
    edit(twentieth, '-- invented\n')

    db.migrate(conn, folder)
    db.migrate(conn, folder)

    named = [stem for message in warnings(caplog) for stem in (second.stem, twentieth.stem) if stem in message]
    assert named == [second.stem, twentieth.stem] * 2
    conn.close()


def test_an_unchanged_set_of_migrations_is_silent(tmp_path, caplog):
    conn = migrated_to(tmp_path, LATEST)
    assert db.migrate(conn, tmp_path / f'migrations-v{LATEST}') == []
    assert warnings(caplog) == []
    conn.close()


def test_crlf_line_endings_on_an_applied_migration_are_not_an_edit(tmp_path, caplog):
    conn = migrated_to(tmp_path, LATEST)
    folder = tmp_path / f'migrations-v{LATEST}'
    for path in folder.glob('*.sql'):
        path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))  # what a CRLF checkout holds

    assert db.migrate(conn, folder) == []

    assert warnings(caplog) == []
    conn.close()


def test_a_checksum_recorded_by_a_crlf_checkout_matches_an_lf_checkout(tmp_path, caplog):
    crlf = tmp_path / 'crlf'
    crlf.mkdir()
    for path in db.MIGRATIONS_DIR.glob('*.sql'):
        (crlf / path.name).write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(conn, crlf)

    assert db.migrate(conn) == []  # the same database, now opened from an LF checkout

    assert warnings(caplog) == []
    conn.close()


def test_a_checksum_that_is_not_hex_sha256_is_refused_by_the_table(tmp_path):
    conn = migrated_to(tmp_path, LATEST)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE schema_version SET checksum = 'not-a-checksum' WHERE version = 1")
    conn.close()


# ---- a backfill that cannot write ----


def test_a_locked_database_still_opens_and_its_checksums_are_recorded_at_a_later_open(tmp_path, monkeypatch, caplog):
    conn = migrated_to(tmp_path, LATEST)
    conn.execute('UPDATE schema_version SET checksum = NULL')  # as a database is on its first start with 0035
    conn.close()
    monkeypatch.setattr(db, 'BUSY_TIMEOUT_MS', 50)  # not wait the app's 5 s for the lock
    holder = sqlite3.connect(tmp_path / db.DATABASE_FILENAME, autocommit=True)
    holder.execute('BEGIN IMMEDIATE')  # another process mid-write

    opened = db.open_database(tmp_path)  # the start goes on

    assert set(stored(opened).values()) == {None}
    [message] = warnings(caplog)
    assert 'could not record' in message.lower()
    assert 'changed since' not in message  # an unrecorded checksum is not an edit
    holder.execute('ROLLBACK')
    holder.close()
    opened.close()
    caplog.clear()

    later = db.open_database(tmp_path)

    assert stored(later) == {v: expected_checksum(path) for v, path in bundled().items()}
    assert warnings(caplog) == []
    later.close()


def test_the_warning_about_an_edit_reads_right_outside_the_server_too(tmp_path, caplog):
    conn = migrated_to(tmp_path, LATEST)
    folder = tmp_path / f'migrations-v{LATEST}'
    [edited] = folder.glob('0003_*.sql')
    edit(edited, '-- invented\n')
    db.migrate(conn, folder)
    [message] = warnings(caplog)
    assert 'starts' not in message  # also logged by a restore or a command-line tool
    conn.close()
