"""Dependencies shared by the routers."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request

from recipeasy import db


def get_connection(request: Request) -> Iterator[sqlite3.Connection]:
    """Open a database connection for one request and close it afterwards."""
    # FastAPI may run this dependency's setup, the endpoint and the teardown on different
    # threadpool threads; the connection is still used by one request at a time, so sqlite3's
    # same-thread check is turned off rather than letting it fail spuriously.
    conn = db.connect(request.app.state.db_path, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


Connection = Annotated[sqlite3.Connection, Depends(get_connection)]


def get_data_dir(request: Request) -> Path:
    """The app's data dir, which holds the database and the photos."""
    return request.app.state.data_dir


DataDir = Annotated[Path, Depends(get_data_dir)]
