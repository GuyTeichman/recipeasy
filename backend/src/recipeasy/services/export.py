"""Export (#49): the cook's whole library as one zip, `recipeasy.json` plus the photos it refers to, and Markdown.

The document is `domain.export_format`'s, and `docs/export-format.md` describes it. Everything is read inside one
read snapshot, so a save made meanwhile cannot tear it. Its key order is fixed and every list is sorted (top-level
lists by id; lines, steps and step photos in their order), so two exports of one library differ only in
`exported_at`. Zip entries carry a fixed date for the same reason.

Left out: import jobs, drafts and originals (an original is a copy of someone else's page or book, which a shared
export would pass on), the resolved rows (derived; an import rebuilds them), name keys (recomputed), and the
reference tables (regions, flags, tag kinds, schema versions), which every install has.

A zip is written to a temp file beside its destination and renamed into place, so the destination never holds a
partial export. A photo a recipe refers to whose file is gone fails the export: an export that cannot be restored is
worse than none. The refusal has a line for each recipe and variant whose photos are gone, every one of them, and says
how to fix them (#358); `missing_photos` gives the same lines for the Settings page to check before it downloads.
"""

import hashlib
import importlib.metadata
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
import uuid
import zipfile
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

from recipeasy import db, photos
from recipeasy.domain import export_format
from recipeasy.repositories import settings
from recipeasy.repositories import tags as tags_repo
from recipeasy.services.export_markdown import markdown_files

EXPORTS_DIR = 'exports'
# What `write_export` names a temp file while it writes, and what `export_to_data_dir` names the result.
_TEMP_NAME = re.compile(r'\.tmp-[a-z0-9_]+\.part')
_EXPORT_NAME = re.compile(r'recipeasy-export-\d{4}-\d{2}-\d{2}-[0-9a-f]{32}\.zip')
# An export in the data dir is only there to be downloaded once; one older than this was abandoned.
SWEEP_GRACE_S = 60 * 60
# Zip timestamps are local times with no zone; one fixed date keeps two exports of one library alike.
_ENTRY_DATE = (1980, 1, 1, 0, 0, 0)
_CHUNK = 1024 * 1024

README = """\
This is an export of a Recipeasy recipe library.

recipeasy.json   every recipe, variant, ingredient, category, tag and setting, as stored.
                 Its format is documented in docs/export-format.md in the Recipeasy repository.
photos/          the photos recipeasy.json refers to, as stored.
markdown/        every recipe and variant as a page to read; start at markdown/index.md.

Import it into a Recipeasy whose library is still empty (Settings, or `recipeasy-import`).
It holds your own recipes: keep it private.
"""

log = logging.getLogger(__name__)


class MissingPhotoError(Exception):
    """A photo the library refers to has no file in the data dir, so the export could not be restored."""


@dataclass(frozen=True)
class MissingPhotos:
    """One recipe or variant whose photo files are gone: its own photo, and how many of its step photos."""

    recipe_id: str
    variant_id: str | None
    title: str
    variant_name: str | None
    photo: bool
    step_photos: int

    @property
    def files(self) -> int:
        return int(self.photo) + self.step_photos

    def __str__(self) -> str:
        whose = f'"{self.title}"' if self.variant_name is None else f'"{self.title}", variant "{self.variant_name}"'
        steps = 'a step photo' if self.step_photos == 1 else f'{self.step_photos} step photos'
        what = ['the photo'] * self.photo + [steps] * (self.step_photos > 0)
        return f'{whose}: {" and ".join(what)}'


def missing_photos(conn: sqlite3.Connection, data_dir: Path) -> list[MissingPhotos]:
    """Each recipe and variant with a photo whose file is gone, by title: what stops an export."""
    gone: dict[tuple[str, str | None], MissingPhotos] = {}

    def lost(path: str, recipe_id: str, title: str, variant_id: str | None, name: str | None, *, step: bool) -> None:
        if photos.locate(data_dir, path) is not None:
            return
        old = gone.get((recipe_id, variant_id)) or MissingPhotos(recipe_id, variant_id, title, name, False, 0)
        gone[recipe_id, variant_id] = replace(old, photo=old.photo or not step, step_photos=old.step_photos + int(step))

    for recipe_id, title, path in conn.execute('SELECT id, title, photo FROM recipe WHERE photo IS NOT NULL'):
        lost(path, recipe_id, title, None, None, step=False)
    for recipe_id, title, path in conn.execute(
        'SELECT recipe.id, recipe.title, step_photo.path FROM step_photo '
        'JOIN step ON step.id = step_photo.step_id JOIN recipe ON recipe.id = step.recipe_id'
    ):
        lost(path, recipe_id, title, None, None, step=True)
    for variant_id, recipe_id, title, name, path in conn.execute(
        'SELECT variant.id, recipe.id, recipe.title, variant.name, variant.photo FROM variant '
        'JOIN recipe ON recipe.id = variant.base_recipe_id WHERE variant.photo IS NOT NULL'
    ):
        lost(path, recipe_id, title, variant_id, name, step=False)
    # By title, a variant after its base recipe; the id parts two recipes of one title.
    return sorted(
        gone.values(),
        key=lambda m: (m.title.casefold(), m.recipe_id, m.variant_name is not None, (m.variant_name or '').casefold()),
    )


def refusal(missing: list[MissingPhotos]) -> str:
    """The export's refusal: a line for each recipe and variant whose photos are gone, then how to fix it."""
    files = sum(owner.files for owner in missing)
    one = files == 1
    lead = 'A photo is' if one else f'{files} photos are'
    them = 'it' if one else 'them'
    fix = 'upload the photo again, or remove it' if one else 'upload each photo again or remove it'
    lines = ''.join(f'- {owner}\n' for owner in missing)
    return (
        f'{lead} missing from the data folder, and an export without {them} could not be imported:\n{lines}'
        f'Copy {them} back from a backup, {fix}, then export again.'
    )


class ExportTooLargeError(Exception):
    """The library's document is larger than an import reads, so the export could not be restored."""


@dataclass(frozen=True)
class ExportSummary:
    """What an export holds."""

    recipes: int
    variants: int
    photos: int


def export_filename(now: datetime | None = None) -> str:
    """The name an export is offered under: `recipeasy-export-<UTC date>.zip`."""
    return f'recipeasy-export-{(now or datetime.now(UTC)).strftime("%Y-%m-%d")}.zip'


def write_export(conn: sqlite3.Connection, data_dir: Path, out: Path) -> ExportSummary:
    """Write the whole library as an export zip at `out`, atomically; raise MissingPhotoError if a photo is gone."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(dir=out.parent, prefix='.tmp-', suffix='.part')
    try:
        with os.fdopen(descriptor, 'w+b') as file:
            summary = _write(conn, Path(data_dir), file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, out)
    except BaseException:
        with suppress(OSError):
            os.unlink(temp)
        raise
    return summary


def export_to_data_dir(conn: sqlite3.Connection, data_dir: Path) -> Path:
    """Write an export under the data dir's `exports/` with a fresh name, for a download; return its path.

    The caller deletes it once sent; `sweep` deletes one left behind.
    """
    sweep(data_dir)  # an abandoned download is cleared here too, not only at start-up
    name = f'recipeasy-export-{datetime.now(UTC).strftime("%Y-%m-%d")}-{uuid.uuid4().hex}.zip'
    path = Path(data_dir) / EXPORTS_DIR / name
    write_export(conn, data_dir, path)
    return path


def sweep(data_dir: Path, *, grace_s: float = SWEEP_GRACE_S) -> list[str]:
    """Delete exports and temp files under `exports/` older than `grace_s`; return their names.

    Only names this module writes are considered, so nothing else in the folder is touched.
    """
    folder = Path(data_dir) / EXPORTS_DIR
    if not folder.is_dir():
        return []
    cutoff = time.time() - grace_s
    removed: list[str] = []
    for path in folder.iterdir():
        if not (_EXPORT_NAME.fullmatch(path.name) or _TEMP_NAME.fullmatch(path.name)):
            continue
        try:
            if not path.is_file() or path.stat().st_mtime > cutoff:
                continue
            path.unlink()
        except OSError:
            log.warning('could not sweep %s', path.name, exc_info=True)
            continue
        removed.append(path.name)
    return removed


def _document(conn: sqlite3.Connection) -> dict[str, Any]:
    return {
        'format': export_format.FORMAT,
        'format_version': export_format.FORMAT_VERSION,
        'schema_version': db.schema_version(conn),
        'app_version': _app_version(),
        'exported_at': datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z',
        'settings': _settings(conn),
        'categories': _categories(conn),
        'ingredients': _ingredients(conn),
        'tags': _tags(conn),
        'recipes': _recipes(conn),
        'variants': _variants(conn),
    }


def _settings(conn: sqlite3.Connection) -> dict[str, Any]:
    """The settings, with the shelf layout (#285) only when set and translation (#294) only when off, so an export
    that keeps the defaults reads as one from before them."""
    shelves = settings.shelf_layout(conn)
    return (
        {
            'kitniyot': 'on' if settings.kitniyot(conn) else 'off',
            'kitchen_region': settings.kitchen_region(conn),
        }
        | ({} if shelves.is_empty else {'shelves': {'order': list(shelves.order), 'hidden': list(shelves.hidden)}})
        | ({} if settings.translate_imports(conn) else {'translate_imports': 'off'})
    )


def _tags(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Each tag, with its `parents` only when it has some (#272), so an export without the hierarchy reads the same."""
    parents = tags_repo.links(conn)
    return [
        dict(row) | ({'parents': list(parents[row['id']])} if row['id'] in parents else {})
        for row in conn.execute('SELECT id, name, kind FROM tag ORDER BY id')
    ]


def _write(conn: sqlite3.Connection, data_dir: Path, file: BinaryIO) -> ExportSummary:
    # One snapshot for the data, its Markdown and the photo copy: a photo replaced meanwhile is still the one the
    # rows name, and the Markdown describes the same library as recipeasy.json.
    with db.read_snapshot(conn):
        return _write_snapshot(conn, data_dir, file)


def _write_snapshot(conn: sqlite3.Connection, data_dir: Path, file: BinaryIO) -> ExportSummary:
    document = _document(conn)
    markdown = markdown_files(conn)
    paths = sorted(
        {r['photo'] for r in document['recipes'] if r['photo'] is not None}
        | {p['path'] for r in document['recipes'] for s in r['steps'] for p in s['photos']}
        | {v['photo'] for v in document['variants'] if 'photo' in v}
    )
    if any(photos.locate(data_dir, path) is None for path in paths):
        # Every one named, not the first few (#358): the cook has to fix them all before an export can work.
        raise MissingPhotoError(refusal(missing_photos(conn, data_dir)))
    files: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(file, 'w') as archive:
        _write_entry(archive, 'README.txt', README.encode('utf-8'))
        for name, text in markdown.items():
            _write_entry(archive, name, text.encode('utf-8'))
        for stored in paths:
            files[stored] = _copy_photo(archive, data_dir, stored)
        document['files'] = files
        body = json.dumps(document, ensure_ascii=False, indent=2).encode('utf-8') + b'\n'
        if len(body) > export_format.MAX_JSON_BYTES:
            raise ExportTooLargeError(
                f'the library is {len(body):,} bytes of JSON; an import reads at most {export_format.MAX_JSON_BYTES:,}'
            )
        _write_entry(archive, export_format.JSON_NAME, body)
    return ExportSummary(len(document['recipes']), len(document['variants']), len(files))


def _write_entry(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=_ENTRY_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    archive.writestr(info, data)


def _copy_photo(archive: zipfile.ZipFile, data_dir: Path, stored: str) -> dict[str, Any]:
    """Stream one photo into the archive, uncompressed (it is compressed already); return its `files` entry."""
    source = photos.locate(data_dir, stored)
    if source is None:
        raise MissingPhotoError(f'{stored} was deleted while it was being exported. Export again.')
    info = zipfile.ZipInfo(stored, date_time=_ENTRY_DATE)
    info.compress_type = zipfile.ZIP_STORED
    digest, size = hashlib.sha256(), 0
    with source.open('rb') as src, archive.open(info, 'w', force_zip64=True) as dst:
        while chunk := src.read(_CHUNK):
            digest.update(chunk)
            dst.write(chunk)
            size += len(chunk)
    return {'sha256': digest.hexdigest(), 'size': size}


def _app_version() -> str:
    try:
        return importlib.metadata.version('recipeasy')
    except importlib.metadata.PackageNotFoundError:
        return 'unknown'


def _categories(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute('SELECT id, name, parent_id FROM ingredient_category ORDER BY id')]


_SIZE_ORDER = {'each': 0, 's': 1, 'm': 2, 'l': 3, 'xl': 4}


def _ingredients(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    aliases: dict[str, list[str]] = {}
    for row in conn.execute('SELECT ingredient_id, alias FROM ingredient_alias ORDER BY rowid'):
        aliases.setdefault(row['ingredient_id'], []).append(row['alias'])
    flags: dict[str, dict[str, str]] = {}
    for row in conn.execute('SELECT ingredient_id, flag, value FROM ingredient_flag ORDER BY ingredient_id, flag'):
        flags.setdefault(row['ingredient_id'], {})[row['flag']] = row['value']
    weights: dict[str, list[dict[str, Any]]] = {}
    for row in conn.execute('SELECT ingredient_id, size, region, weight_g, source FROM ingredient_item_weight'):
        weights.setdefault(row['ingredient_id'], []).append(
            {'size': row['size'], 'region': row['region'], 'weight_g': row['weight_g'], 'source': row['source']}
        )
    for rows in weights.values():
        rows.sort(key=lambda w: (_SIZE_ORDER[w['size']], w['region'] or ''))
    return [
        {
            'id': row['id'],
            'name': row['name'],
            'category_id': row['category_id'],
            'density_g_per_ml': row['density_g_per_ml'],
            'density_source': row['density_source'],
            'default_item_size': row['default_item_size'],
            'leavening': bool(row['leavening']),
            'measured_as': row['measured_as'],
            'plural_name': row['plural_name'],
            'aliases': aliases.get(row['id'], []),
            'flags': flags.get(row['id'], {}),
            'item_weights': weights.get(row['id'], []),
            'created_at': row['created_at'],
            'updated_at': row['updated_at'],
        }
        for row in conn.execute('SELECT * FROM ingredient ORDER BY id')
    ]


_RECIPE_FIELDS = (
    'id',
    'title',
    'description',
    'yield_quantity',
    'yield_unit',
    'yield_label',
    'servings_low',
    'servings_high',
    'measured_weight_g',
    'work_time_s',
    'total_time_s',
    'complexity',
    'tin_size',
    'region',
    'region_inferred',
    'photo',
    'source',
    'notes',
    'created_at',
    'updated_at',
    'revision',
)
_LINE_FIELDS = (
    'id',
    'position',
    'group_label',
    'quantity_text',
    'quantity',
    'unit',
    'item_size',
    'normalised_quantity',
    'normalised_unit',
    'ingredient_id',
    'sub_recipe_id',
    'sub_recipe_variant_id',
    'optional',
    'prep_note',
)
_STEP_FIELDS = ('id', 'position', 'text', 'duration_s', 'temperature', 'temperature_unit')
_BOOLEANS = {'region_inferred', 'optional'}


def _fields(row: sqlite3.Row, names: tuple[str, ...]) -> dict[str, Any]:
    return {name: bool(row[name]) if name in _BOOLEANS else row[name] for name in names}


def _recipes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    tags: dict[str, list[str]] = {}
    for row in conn.execute('SELECT recipe_id, tag_id FROM recipe_tag ORDER BY recipe_id, tag_id'):
        tags.setdefault(row['recipe_id'], []).append(row['tag_id'])
    lines: dict[str, list[dict[str, Any]]] = {}
    for row in conn.execute('SELECT * FROM ingredient_line ORDER BY recipe_id, position'):
        lines.setdefault(row['recipe_id'], []).append(_fields(row, _LINE_FIELDS))
    inputs: dict[str, list[dict[str, Any]]] = {}
    # In the order a save wrote them (lines, then steps), which is the order reads return them in.
    for row in conn.execute('SELECT * FROM step_input ORDER BY rowid'):
        source = {'line_id': row['line_id']} if row['line_id'] is not None else {'from_step_id': row['from_step_id']}
        inputs.setdefault(row['step_id'], []).append(
            source | {'portion_kind': row['portion_kind'], 'portion_value': row['portion_value']}
        )
    step_photos: dict[str, list[dict[str, Any]]] = {}
    rows = conn.execute(
        'SELECT id, step_id, position, path, caption, created_at FROM step_photo ORDER BY step_id, position'
    )
    for row in rows:
        step_photos.setdefault(row['step_id'], []).append(
            {
                'id': row['id'],
                'position': row['position'],
                'path': row['path'],
                'caption': row['caption'],
                'created_at': row['created_at'],
            }
        )
    extra_yields: dict[str, list[dict[str, Any]]] = {}
    for row in conn.execute('SELECT * FROM recipe_extra_yield ORDER BY recipe_id, position'):
        extra_yields.setdefault(row['recipe_id'], []).append(
            {'quantity': row['quantity'], 'unit': row['unit'], 'note': row['note'], 'tin': row['tin']}
        )
    aliases: dict[str, list[str]] = {}
    for row in conn.execute('SELECT recipe_id, alias FROM recipe_alias ORDER BY recipe_id, position'):
        aliases.setdefault(row['recipe_id'], []).append(row['alias'])
    steps: dict[str, list[dict[str, Any]]] = {}
    for row in conn.execute('SELECT * FROM step ORDER BY recipe_id, position'):
        steps.setdefault(row['recipe_id'], []).append(
            _fields(row, _STEP_FIELDS) | {'inputs': inputs.get(row['id'], []), 'photos': step_photos.get(row['id'], [])}
        )
    return [
        _fields(row, _RECIPE_FIELDS)
        # Only when it has some (#257): an export with none stays readable by a Recipeasy from before them, whose
        # export model refuses a field it does not know.
        | ({'extra_yields': extra_yields[row['id']]} if row['id'] in extra_yields else {})
        # Likewise only when it has some (#268).
        | ({'aliases': aliases[row['id']]} if row['id'] in aliases else {})
        | {'tag_ids': tags.get(row['id'], []), 'lines': lines.get(row['id'], []), 'steps': steps.get(row['id'], [])}
        for row in conn.execute('SELECT * FROM recipe ORDER BY id')
    ]


def _variants(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        {
            'id': row['id'],
            'base_recipe_id': row['base_recipe_id'],
            'name': row['name'],
            'format_version': row['format_version'],
            # As stored, in its own format version: an import reads (and upgrades) it as a variant save does.
            'operations': json.loads(row['operations']),
            'status': row['status'],
            # Only when it has one (#176): an export with no variant photo stays readable by 0.1.0, whose export
            # model refuses a field it does not know.
            **({'photo': row['photo']} if row['photo'] is not None else {}),
            # Only when it has one (#286), for the same reason.
            **({'source': row['source']} if row['source'] is not None else {}),
            'created_at': row['created_at'],
            'updated_at': row['updated_at'],
        }
        for row in conn.execute('SELECT * FROM variant ORDER BY id')
    ]
