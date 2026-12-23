"""The log: `recipeasy`'s and uvicorn's lines, to stderr and to a size-rotated file in the data dir.

Set up by the programs (the server, and the commands that log something), never by importing a module. Nothing private
goes in it: log calls name ids and counts, never a recipe's text, a request body, a password, a token or a key. An
exception's message may quote any of those, so a traceback is written with its frames and types only.
"""

import logging
import sqlite3
import sys
import traceback
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGS_DIR = 'logs'
SERVER_LOG = 'recipeasy.log'
# The commands' own file: they may run while the server does, and two processes cannot rotate one file on Windows.
CLI_LOG = 'recipeasy-cli.log'
MAX_BYTES = 5 * 1024 * 1024
KEEP = 3  # rotated files kept besides the current one

_LOGGERS = ('recipeasy', 'uvicorn')
# Errors whose messages name a path, a table or a system fault, never a recipe's text.
_SAFE_MESSAGES = (OSError, sqlite3.Error)

log = logging.getLogger(__name__)


class _Formatter(logging.Formatter):
    def formatException(self, ei) -> str:  # noqa: N802 - logging's name
        return ''.join(_traceback(ei[1], set())).rstrip('\n')


def _traceback(exc: BaseException | None, seen: set[int]) -> Iterator[str]:
    """The frames and type of `exc` and of what caused it, in Python's order, without messages that may be private."""
    if exc is None or id(exc) in seen:
        return
    seen.add(id(exc))
    if exc.__cause__ is not None:
        yield from _traceback(exc.__cause__, seen)
        yield '\nwhich caused:\n\n'
    elif exc.__context__ is not None and not exc.__suppress_context__:
        yield from _traceback(exc.__context__, seen)
        yield '\nwhile handling it:\n\n'
    yield 'Traceback (most recent call last):\n'
    yield from traceback.format_tb(exc.__traceback__)
    kind = type(exc)
    name = kind.__qualname__ if kind.__module__ == 'builtins' else f'{kind.__module__}.{kind.__qualname__}'
    yield f'{name}: {exc}\n' if isinstance(exc, _SAFE_MESSAGES) else f'{name}\n'
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            yield from _traceback(inner, seen)


class _RotatingFile(RotatingFileHandler):
    def rotate(self, source: str, dest: str) -> None:
        # On Windows a program reading the log can keep it from being renamed: go on in the same file, over its size,
        # rather than lose the line.
        try:
            super().rotate(source, dest)
        except OSError:
            pass


def logging_a_command(data_dir: Path) -> AbstractContextManager[None]:
    """Log a command run on the terminal: to its own file, and only warnings beside what it prints."""
    return logging_to(data_dir, CLI_LOG, console=logging.WARNING)


@contextmanager
def logging_to(data_dir: Path, filename: str = SERVER_LOG, *, console: int = logging.INFO) -> Iterator[None]:
    """Log INFO and above to `<data_dir>/logs/<filename>` for the block, and `console` and above to stderr."""
    formatter = _Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s')
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    handlers[0].setLevel(console)
    problem = None
    try:
        folder = Path(data_dir) / LOGS_DIR
        folder.mkdir(exist_ok=True)
        handlers.append(_RotatingFile(folder / filename, maxBytes=MAX_BYTES, backupCount=KEEP, encoding='utf-8'))
    except OSError as exc:
        problem = exc
    loggers = [logging.getLogger(name) for name in _LOGGERS]
    levels = [logger.level for logger in loggers]
    for handler in handlers:
        handler.setFormatter(formatter)
    for logger in loggers:
        logger.setLevel(logging.INFO)
        for handler in handlers:
            logger.addHandler(handler)
    if problem is not None:
        log.warning('The log file cannot be written, so the log goes to the console only: %s', problem)
    try:
        yield
    finally:
        for logger, level in zip(loggers, levels, strict=True):
            logger.setLevel(level)
            for handler in handlers:
                logger.removeHandler(handler)
        for handler in handlers:
            handler.close()
