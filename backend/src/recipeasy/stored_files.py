"""Writing a file the server names, for the photos and the import originals under the data dir."""

import os
import re
import tempfile
import uuid
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

TEMP_NAME = re.compile(r'\.tmp-[a-z0-9_]+\.part')
"""What `write` names a file while it is written: one left behind is an interrupted write's, for a sweep to delete."""


def write(data_dir: Path, folder_name: str, extension: str, write_to: Callable[[BinaryIO], object]) -> str:
    """Write a new file under data_dir/`folder_name` with `write_to`, atomically, with a random name.

    Returns its stored path: the folder's name and the file's, relative to the data dir.
    """
    folder = Path(data_dir) / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    name = f'{uuid.uuid4().hex}.{extension}'
    # Write a temp file in the same folder, then rename: the final name never holds a partial file.
    descriptor, temp = tempfile.mkstemp(dir=folder, prefix='.tmp-', suffix='.part')
    try:
        with os.fdopen(descriptor, 'wb') as file:
            write_to(file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, folder / name)
    except BaseException:
        with suppress(OSError):
            os.unlink(temp)
        raise
    return f'{folder_name}/{name}'
