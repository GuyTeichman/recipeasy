"""Where the log goes: stderr and a size-rotated file in the data dir, never with a recipe's text in it."""

import logging
import sqlite3
import sys
import threading
import time

import httpx
import pytest
import uvicorn

from recipeasy import db, logs, main
from recipeasy.backup import backup_main

LOG = logging.getLogger('recipeasy.somewhere')


def test_info_lines_reach_stderr_and_the_log_file(tmp_path, capsys):
    with logs.logging_to(tmp_path):
        LOG.info('backup 2026-12-18T030000Z: 3 files')
        LOG.debug('not worth keeping')
    text = (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert 'INFO recipeasy.somewhere: backup 2026-12-18T030000Z: 3 files' in text
    assert 'not worth keeping' not in text
    assert 'backup 2026-12-18T030000Z: 3 files' in capsys.readouterr().err


def test_uvicorns_own_lines_are_kept_too(tmp_path, capsys):
    with logs.logging_to(tmp_path):
        logging.getLogger('uvicorn.error').info('Application startup complete.')
        logging.getLogger('uvicorn.access').info('%s - "%s"', '127.0.0.1', 'GET /api/health HTTP/1.1')
    text = (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert 'Application startup complete.' in text
    assert '127.0.0.1 - "GET /api/health HTTP/1.1"' in text
    assert 'GET /api/health' in capsys.readouterr().err


def test_a_traceback_keeps_its_frames_but_not_a_message_that_may_quote_a_recipe(tmp_path, capsys):
    with logs.logging_to(tmp_path):
        try:
            try:
                raise ValueError('invented secret sauce: 3 cups')
            except ValueError as exc:
                raise RuntimeError('invented secret sauce again') from exc
        except RuntimeError:
            LOG.exception('import j1: reading the text failed')
    text = (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert 'import j1: reading the text failed' in text
    assert 'test_logs.py' in text
    assert 'ValueError' in text and 'RuntimeError' in text
    # The source line quoted in a frame is this file's own code; the message itself is not added after the type.
    assert 'ValueError: ' not in text and 'RuntimeError: ' not in text


def test_a_file_or_database_errors_message_is_kept(tmp_path):
    # They name a path or a table, never a recipe's text, and are what the log is most needed for.
    with logs.logging_to(tmp_path):
        for error in (PermissionError(13, 'Permission denied', 'photos/a.jpg'), sqlite3.OperationalError('disk full')):
            try:
                raise error
            except (OSError, sqlite3.Error):
                LOG.exception('failed')
    text = (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert "PermissionError: [Errno 13] Permission denied: 'photos/a.jpg'" in text
    assert 'sqlite3.OperationalError: disk full' in text


def test_the_file_is_rotated_and_only_a_few_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(logs, 'MAX_BYTES', 1000)
    with logs.logging_to(tmp_path):
        for n in range(200):
            LOG.info('line %d of a long night', n)
    files = sorted(path.name for path in (tmp_path / 'logs').iterdir())
    assert files == ['recipeasy.log', 'recipeasy.log.1', 'recipeasy.log.2', 'recipeasy.log.3']
    assert all((tmp_path / 'logs' / name).stat().st_size <= 1000 for name in files)
    assert 'line 199 of' in (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')


def test_a_line_is_not_lost_when_the_file_cannot_be_rotated(tmp_path, monkeypatch):
    # On Windows, another program reading the log can keep it from being renamed.
    monkeypatch.setattr(logs, 'MAX_BYTES', 200)

    def held_open(source, target):
        raise PermissionError(13, 'in use')

    with logs.logging_to(tmp_path):
        monkeypatch.setattr(logs.os, 'replace', held_open)
        for n in range(20):
            LOG.info('line %d of a long night', n)
    text = (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert all(f'line {n} of' in text for n in range(20))


@pytest.mark.parametrize('held', ['recipeasy.log', 'recipeasy.log.1', 'recipeasy.log.2', 'recipeasy.log.3'])
def test_a_log_file_held_open_costs_no_line_and_no_older_file(tmp_path, monkeypatch, held):
    # On Windows a file another program reads cannot be renamed; elsewhere it can, and rotation goes ahead.
    monkeypatch.setattr(logs, 'MAX_BYTES', 1000)
    folder = tmp_path / 'logs'
    folder.mkdir()
    for name, text in [('', 'CURRENT ' * 150), ('.1', 'ONE'), ('.2', 'TWO'), ('.3', 'THREE')]:
        (folder / f'recipeasy.log{name}').write_text(text, encoding='utf-8')

    def kept() -> str:
        return ' '.join(path.read_text(encoding='utf-8') for path in folder.iterdir())

    with logs.logging_to(tmp_path):
        with (folder / held).open(encoding='utf-8'):
            for n in range(5):
                LOG.info('LINE%d', n)
        text = kept()
        assert [n for n in range(5) if f'LINE{n}' in text] == [0, 1, 2, 3, 4]
        older = ['CURRENT', 'ONE', 'TWO'] + (['THREE'] if sys.platform == 'win32' else [])
        assert [word for word in older if word not in text] == []
        # Once it is let go, rotation goes on: the file over its size is the newest of the three kept.
        LOG.info('LINE5')
    assert sorted(path.name for path in folder.iterdir()) == [
        'recipeasy.log', 'recipeasy.log.1', 'recipeasy.log.2', 'recipeasy.log.3'
    ]  # fmt: skip
    assert 'CURRENT' in (folder / 'recipeasy.log.1').read_text(encoding='utf-8')
    assert (folder / 'recipeasy.log.2').read_text(encoding='utf-8') == 'ONE'
    assert (folder / 'recipeasy.log.3').read_text(encoding='utf-8') == 'TWO'
    assert 'LINE5' in (folder / 'recipeasy.log').read_text(encoding='utf-8')


def test_a_log_folder_that_cannot_be_made_does_not_stop_the_server(tmp_path, capsys):
    (tmp_path / 'logs').write_text('a file in the way', encoding='utf-8')
    with logs.logging_to(tmp_path):
        LOG.info('still running')
    err = capsys.readouterr().err
    assert 'still running' in err
    assert 'The log file cannot be written' in err


def test_nothing_is_left_attached_afterwards(tmp_path):
    before = list(logging.getLogger('recipeasy').handlers), logging.getLogger('recipeasy').level
    with logs.logging_to(tmp_path):
        pass
    assert (list(logging.getLogger('recipeasy').handlers), logging.getLogger('recipeasy').level) == before


def test_the_server_logs_its_start_and_leaves_uvicorn_no_config_of_its_own(tmp_path, monkeypatch):
    given = {}
    monkeypatch.setattr(uvicorn, 'run', lambda app, **options: given.update(options))
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', '0')
    main.run()
    text = (tmp_path / 'data' / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert 'No accounts: anyone who can reach this server can use it' in text
    # uvicorn's default config would send its lines to the console only.
    assert given['log_config'] is None


def test_a_server_that_cannot_start_says_why_in_the_log_file(tmp_path):
    # Under the Windows task there is no console: the file is the only place to look.
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'recipeasy.db').write_bytes(b'not a database, ' * 100)
    with pytest.raises(sqlite3.DatabaseError):
        main.run()
    text = (tmp_path / 'data' / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert 'ERROR recipeasy.main: Recipeasy could not start' in text
    assert 'sqlite3.DatabaseError: file is not a database' in text


def test_a_database_from_a_newer_recipeasy_is_named_in_the_log_file(tmp_path):
    conn = db.open_database(tmp_path / 'data')
    conn.execute("INSERT INTO schema_version (version, name, applied_at) VALUES (9999, 'future', '2030-01-01')")
    conn.close()
    with pytest.raises(db.SchemaTooNewError) as refused:
        main.run()
    text = (tmp_path / 'data' / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert f'SchemaTooNewError: {refused.value}' in text


def test_an_unexpected_error_is_logged_once(tmp_path):
    # A real uvicorn: it logs the exception too, after the app's own handler has.
    app = main.create_app()

    @app.get('/api/broken')
    def broken():
        raise RuntimeError('invented secret sauce')

    with logs.logging_to(tmp_path):
        server = uvicorn.Server(uvicorn.Config(app, port=0, log_config=None))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        assert httpx.get(f'http://127.0.0.1:{port}/api/broken').status_code == 500
        server.should_exit = True
        thread.join(timeout=10)
    text = (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert text.count('Traceback (most recent call last)') == 1
    assert 'GET /api/broken failed' in text
    assert 'secret sauce' not in text.replace("raise RuntimeError('invented secret sauce')", '')
    assert '"GET /api/broken HTTP/1.1" 500' in text


def test_an_error_nobody_logged_is_kept_from_uvicorn(tmp_path):
    with logs.logging_to(tmp_path):
        try:
            raise RuntimeError('x')
        except RuntimeError as exc:
            logging.getLogger('uvicorn.error').error('Exception in ASGI application\n', exc_info=exc)
    assert 'RuntimeError' in (tmp_path / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')


@pytest.mark.parametrize('argument', [[], ['--data-dir']])
def test_the_backup_command_logs_to_its_own_file_and_the_backup_holds_no_log(tmp_path, monkeypatch, argument):
    data_dir, backup_dir = tmp_path / 'data', tmp_path / 'backups'
    main.create_app(data_dir=data_dir)
    backup_dir.mkdir()
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', str(backup_dir))
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')
    assert backup_main([*argument, str(data_dir)] if argument else []) == 0
    # Its own file: on Windows, two processes cannot rotate one.
    text = (data_dir / 'logs' / 'recipeasy-cli.log').read_text(encoding='utf-8')
    assert '0 files, ' in text
    assert not (data_dir / 'logs' / 'recipeasy.log').exists()
    snapshot = backup_dir / (backup_dir / 'latest.txt').read_text(encoding='utf-8').strip()
    assert sorted(path.name for path in snapshot.iterdir()) == ['MANIFEST.json', 'recipeasy.db']
