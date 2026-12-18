"""Import (#49): restore an export zip, of this version or an older one, into a library with no recipes yet.

A restore, not a merge: the target must hold no recipe, variant, tag or import job (a fresh install's seeded
catalogue is fine), and the export's catalogue and settings replace the target's. Ids and timestamps are kept.

The file is untrusted (CLAUDE.md rule 8), so nothing in it is taken on trust:

- **Read safely.** Only `recipeasy.json` and the photos its `files` lists are read; any other entry is ignored.
  Entry names are never used as paths: a photo is stored under a new name the server picks. Each entry is read
  with a byte cap (its declared size, at most the format's limit), so a zip bomb stops at the cap, and a photo's
  size and sha256 must match what `files` declares. A photo must pass the upload's signature and pixel checks;
  its bytes are then stored as exported, not re-encoded.
- **Checked whole before anything is written.** The document's format and version, then the version upgrades,
  then `domain.export_format.validate` (shapes, ids, references, names, cycles), then each recipe and patch as a
  save checks it. Derived values (normalised quantities, a variant's status, the resolved rows) are worked out
  again, never taken from the file. An error is an InvalidFieldError naming its path in the document.
- **All or nothing.** The rows go in in one transaction, after every check has passed; photos are written first
  and deleted again if anything fails, and the start-up sweep deletes any a crash leaves.
"""

import hashlib
import json
import sqlite3
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, BinaryIO

from recipeasy import db, photos
from recipeasy.domain import export_format
from recipeasy.domain.catalogue import Ingredient, IngredientCategory, ItemWeight, MeasuredAs, Tag
from recipeasy.domain.errors import ConflictError, InvalidFieldError
from recipeasy.domain.export_format import ExportDocument, LineDoc, RecipeDoc, VariantDoc, invalid
from recipeasy.domain.patch import FORMAT_VERSION as PATCH_FORMAT_VERSION
from recipeasy.domain.patch import AddLine, ReplaceLine, parse_operations, prepare_line_body
from recipeasy.domain.recipe import (
    IngredientLine,
    Portion,
    Recipe,
    Step,
    StepPhoto,
    normalise_multiple,
    validate_recipe,
)
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, recipes, resolved, settings, variant_review, variants

# An upload larger than this is refused before it is read (413).
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
# Far past any library (one entry per photo), but it bounds the zip's central directory, which is read whole.
MAX_ENTRIES = 200_000
# What ZipFile reads whole into memory before any entry can be counted: bounded too, since it parses the directory
# by its size, whatever count the end record gives. 200 000 entries of an export's names take under 30 MiB.
MAX_DIRECTORY_BYTES = 32 * 1024 * 1024

SeedCatchUp = Callable[[sqlite3.Connection], None]

# The seeded pourable liquids 0017 measures as 'pour', by (id, name key), as listed there.
POURED_BY_0017: tuple[tuple[str, str], ...] = (
    ('68240a52-bc2b-42e9-83c8-fc5e202c614a', 'water'),
    ('738b5f52-cffe-457c-8516-976dec433eac', 'whole milk'),
    ('8ec30b54-e786-4adb-bbdd-de98ec41b826', 'buttermilk'),
    ('e8e075d9-b207-4a01-82bf-67bdd0edde4e', 'heavy cream'),
    ('82e92aad-5d03-4282-938e-8d913626d743', 'canola oil'),
    ('8fd7c384-8f5c-4aef-939c-f0816e0c8739', 'sunflower oil'),
    ('9eb7e969-5f59-48f6-a2cb-204a37176f39', 'olive oil'),
    ('e7c582ff-bdd2-4e28-b76b-f4d0416701b6', 'vanilla extract'),
    ('0839446a-967a-4056-aa32-272f17716630', 'evaporated milk'),
    ('d374dee9-3a28-4a8c-832c-1dacc616521e', 'coconut milk'),
    ('7720a34c-6e11-4a3f-8b4e-c21d387ac7aa', 'vegetable oil'),
    ('287dc08e-c0e5-42c6-959b-03d2092b38b9', 'lemon juice'),
    ('2a842a73-fb41-420a-b40a-e77ee575c6d6', 'orange juice'),
    ('70f99781-f451-4a05-9707-337cdc8a4b13', 'almond extract'),
    ('75faf705-8690-4b0a-80db-f9e63ece518f', 'mint extract'),
)


def _pour_seeded_liquids(conn: sqlite3.Connection) -> None:
    """0017's seed: a seeded pourable liquid, still under its seeded name and weighed, is poured."""
    conn.executemany(
        "UPDATE ingredient SET measured_as = 'pour' WHERE id = ? AND name_key = ? AND measured_as = 'weigh'",
        POURED_BY_0017,
    )


SEED_CATCH_UP: Sequence[tuple[int, SeedCatchUp]] = ((17, _pour_seeded_liquids),)
"""Migrations after the export's schema that seeded catalogue data, as (migration number, its seed step).

The export's catalogue replaces the target's, so what a later migration seeded would be lost on import. Each step
re-applies its migration's seed by that migration's own rule (only where missing, matching id and name key), and
runs when the export's `schema_version` is below its number. 0017's counted eggs need no step: an older export's
`display_as_count` says so (`IngredientDoc.measured`).
"""


class LibraryNotEmptyError(ConflictError):
    """The target library already holds recipes, variants, tags or import jobs: an import restores into empty only."""


class ImportTooLargeError(Exception):
    """The export, or its `recipeasy.json`, is larger than an import reads."""


@dataclass(frozen=True)
class ImportCounts:
    """What an import stored."""

    recipes: int
    variants: int
    ingredients: int
    tags: int
    photos: int


def import_library(conn: sqlite3.Connection, data_dir: Path, file: BinaryIO) -> ImportCounts:
    """Restore the export zip `file` (seekable) into the empty library of `data_dir`; see the module docstring.

    InvalidFieldError for an unreadable or invalid export, LibraryNotEmptyError (a ConflictError) for a library
    with recipes, ImportTooLargeError past the size limits.
    """
    require_empty(conn)  # cheap, before the file is read at all; checked again inside the write
    archive = _open(file)
    try:
        with archive:
            entries = _index(archive)
            document = export_format.validate(_read_json(archive, entries))
            plan = _Plan.of(document)
            saved: dict[str, str] = {}
            try:
                for name, declared in sorted(document.files.items()):
                    saved[name] = _store_photo(archive, entries, data_dir, name, declared)
                with db.transaction(conn):
                    require_empty(conn)
                    plan.write(conn, saved)
            except BaseException:
                for stored in saved.values():
                    photos.remove(data_dir, stored)  # rolled back, or never written: nothing refers to them
                raise
    except RecursionError:
        # JSON nested deeper than Python recurses (the parser reads deeper): no export is, wherever it sits.
        raise InvalidFieldError(
            ('file',), f'{export_format.JSON_NAME} nests deeper than any Recipeasy export'
        ) from None
    return ImportCounts(
        recipes=len(document.recipes),
        variants=len(document.variants),
        ingredients=len(document.ingredients),
        tags=len(document.tags),
        photos=len(saved),
    )


def require_empty(conn: sqlite3.Connection) -> None:
    """Refuse with LibraryNotEmptyError unless the library holds no recipe, variant, tag or import job."""
    counts = conn.execute(
        'SELECT (SELECT count(*) FROM recipe), (SELECT count(*) FROM variant), (SELECT count(*) FROM tag), '
        '(SELECT count(*) FROM import_job)'
    ).fetchone()
    if any(counts):
        held = ', '.join(
            f'{count} {what}'
            for count, what in zip(counts, ('recipe(s)', 'variant(s)', 'tag(s)', 'import job(s)'), strict=True)
            if count
        )
        raise LibraryNotEmptyError(
            f'the library already holds {held}; an export is imported only into an empty library (a fresh install)'
        )


# ---- reading the file ----


def _open(file: BinaryIO) -> zipfile.ZipFile:
    """The zip, refused if it is none or lists more entries than any export holds (before its directory is read)."""
    try:
        end = zipfile._EndRecData(file)  # the end record only; ZipFile reads the whole central directory
        if end is not None and end[zipfile._ECD_ENTRIES_TOTAL] > MAX_ENTRIES:
            raise ImportTooLargeError(f'the file lists more than {MAX_ENTRIES:,} entries; no export holds that many')
        if end is not None and end[zipfile._ECD_SIZE] > MAX_DIRECTORY_BYTES:
            raise ImportTooLargeError(f'the zip directory is larger than {MAX_DIRECTORY_BYTES:,} bytes')
        file.seek(0)
        archive = zipfile.ZipFile(file)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, ValueError) as exc:
        raise InvalidFieldError(('file',), 'the file is not a zip archive, so not a Recipeasy export') from exc
    if len(archive.filelist) > MAX_ENTRIES:  # the end record's count is not what ZipFile reads by
        archive.close()
        raise ImportTooLargeError(f'the file lists more than {MAX_ENTRIES:,} entries; no export holds that many')
    return archive


def _index(archive: zipfile.ZipFile) -> dict[str, list[zipfile.ZipInfo]]:
    """The archive's entries by name, built once: looking each photo up in the whole list would be quadratic."""
    entries: dict[str, list[zipfile.ZipInfo]] = {}
    for info in archive.infolist():
        entries.setdefault(info.filename, []).append(info)
    return entries


def _entry(entries: dict[str, list[zipfile.ZipInfo]], name: str) -> zipfile.ZipInfo:
    """The one entry named `name`; refused when it is missing, or listed twice (which one is meant is unclear)."""
    found = entries.get(name, [])
    if not found:
        raise InvalidFieldError(('file',), f'the archive has no {name}, so it is not a Recipeasy export')
    if len(found) > 1:
        raise InvalidFieldError(('file',), f'the archive holds {name} {len(found)} times')
    return found[0]


def _read(archive: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    """At most `cap` + 1 bytes of the entry, decompressed: one past the cap is how a larger one is seen."""
    try:
        with archive.open(info) as entry:
            return entry.read(cap + 1)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, ValueError) as exc:
        # A bad CRC, an encrypted or unsupported entry, a truncated archive: the file is damaged.
        raise InvalidFieldError(('file',), f'{info.filename} cannot be read from the archive: {exc}') from exc


def _read_json(archive: zipfile.ZipFile, entries: dict[str, list[zipfile.ZipInfo]]) -> Any:
    data = _read(archive, _entry(entries, export_format.JSON_NAME), export_format.MAX_JSON_BYTES)
    if len(data) > export_format.MAX_JSON_BYTES:
        raise ImportTooLargeError(f'{export_format.JSON_NAME} is larger than {export_format.MAX_JSON_BYTES:,} bytes')
    try:
        # NaN and Infinity are no JSON, though Python's parser reads them.
        return json.loads(data.decode('utf-8'), parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise InvalidFieldError(('file',), f'{export_format.JSON_NAME} is not valid JSON: {exc}') from exc


def _no_constant(name: str) -> None:
    raise ValueError(f'{name} is not a JSON number')


def _store_photo(
    archive: zipfile.ZipFile,
    entries: dict[str, list[zipfile.ZipInfo]],
    data_dir: Path,
    name: str,
    declared: export_format.FileDoc,
) -> str:
    """Read one listed photo, check it is what `files` declares and a real image, and store it; return its new path."""
    loc = ('files', name)
    data = _read(archive, _entry(entries, name), declared.size)
    if len(data) != declared.size:
        raise invalid(loc, f'the entry holds {"more" if len(data) > declared.size else "fewer"} bytes than declared')
    if hashlib.sha256(data).hexdigest() != declared.sha256:
        raise invalid(loc, "the entry's sha256 does not match the one declared")
    try:
        photo = photos.check(data, max_bytes=export_format.MAX_PHOTO_BYTES)
    except photos.PhotoError as error:
        raise invalid(loc, str(error)) from None
    if not name.endswith(f'.{photo.extension}'):
        raise invalid(loc, f'the entry is a {photo.extension.upper()} image, not what its name says')
    return photos.save(data_dir, photo)


# ---- the document as domain values ----


@dataclass(frozen=True)
class _Plan:
    """The checked export as domain values, ready to write."""

    document: ExportDocument
    recipes: tuple[Recipe, ...]
    variants: tuple[tuple[Variant, int, list | None], ...]  # (variant, format version stored, operations kept as is)

    @classmethod
    def of(cls, document: ExportDocument) -> '_Plan':
        """Build the domain values, checking each recipe and patch as a save checks it; InvalidFieldError if not."""
        yield_units = {recipe.id: recipe.yield_unit for recipe in document.recipes}
        tags = {tag.id: Tag(tag.id, tag.name, tag.kind) for tag in document.tags}
        built = tuple(_recipe(recipe, ('recipes', r), yield_units, tags) for r, recipe in enumerate(document.recipes))
        variant_values = tuple(_variant(v, ('variants', i), yield_units) for i, v in enumerate(document.variants))
        return cls(document, built, variant_values)

    def write(self, conn: sqlite3.Connection, photo_names: dict[str, str]) -> None:
        """Write everything in the caller's transaction, photos under their new names, then rebuild what is derived."""
        doc = self.document
        catalogue.replace_catalogue(
            conn,
            [IngredientCategory(c.id, c.name, c.parent_id) for c in doc.categories],
            [(_ingredient(i), i.created_at, i.updated_at) for i in doc.ingredients],
        )
        for version, catch_up in SEED_CATCH_UP:
            if doc.schema_version < version:
                catch_up(conn)
        settings.restore_settings(
            conn, kitniyot=doc.settings.kitniyot == 'on', kitchen_region=doc.settings.kitchen_region
        )
        recipes.restore_tags(conn, (Tag(t.id, t.name, t.kind) for t in doc.tags))
        renamed = tuple(_renamed(recipe, photo_names) for recipe in self.recipes)
        photo_times = {
            photo.id: photo.created_at
            for recipe in doc.recipes
            for step in recipe.steps
            for photo in step.photos
            if photo.created_at is not None
        }
        recipes.restore_recipes(conn, renamed, step_photo_created=photo_times)
        for variant, format_version, kept in self.variants:
            variants.restore_variant(conn, variant, format_version=format_version, operations=kept)
        recipes.restore_line_variants(conn, renamed)
        # The status is worked out from each patch against its base, as every save does, never read from the file.
        variant_review.recheck_variant_ids(conn, [variant.id for variant, _, _ in self.variants])
        resolved.rebuild_all(conn)


def _with_prefix(loc: tuple[str | int, ...], error: InvalidFieldError) -> InvalidFieldError:
    return invalid((*loc, *error.loc), error.message)


def _recipe(
    doc: RecipeDoc, loc: tuple[str | int, ...], yield_units: dict[str, str | None], tags: dict[str, Tag]
) -> Recipe:
    """The recipe a document entry describes, checked by `validate_recipe` as a save is."""
    try:
        recipe = Recipe(
            id=doc.id,
            title=doc.title,
            description=doc.description,
            yield_quantity=doc.yield_quantity,
            yield_unit=doc.yield_unit,
            yield_label=doc.yield_label,
            servings_low=doc.servings_low,
            servings_high=doc.servings_high,
            measured_weight_g=doc.measured_weight_g,
            work_time_s=doc.work_time_s,
            total_time_s=doc.total_time_s,
            complexity=doc.complexity,
            tin_size=doc.tin_size,
            region=doc.region,
            region_inferred=doc.region_inferred,
            photo=doc.photo,
            source=doc.source,
            notes=doc.notes,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
            revision=doc.revision,
            tags=tuple(sorted((tags[tag_id] for tag_id in doc.tag_ids), key=lambda tag: tag.name_key)),
            lines=tuple(_line(line, yield_units) for line in doc.lines),
            steps=tuple(
                Step(
                    id=step.id,
                    position=step.position,
                    text=step.text,
                    duration_s=step.duration_s,
                    temperature=step.temperature,
                    temperature_unit=step.temperature_unit,
                    input_line_ids=tuple(i.line_id for i in step.inputs if i.line_id is not None),
                    input_step_ids=tuple(i.from_step_id for i in step.inputs if i.from_step_id is not None),
                    portions=tuple(
                        (i.line_id or i.from_step_id, Portion(i.portion_kind, i.portion_value))
                        for i in step.inputs
                        if i.portion_kind is not None
                    ),
                    photos=tuple(StepPhoto(p.id, p.path, p.caption) for p in step.photos),
                )
                for step in doc.steps
            ),
        )
        validate_recipe(recipe)
    except InvalidFieldError as error:
        raise _with_prefix(loc, error) from None
    return recipe


def _line(doc: LineDoc, yield_units: dict[str, str | None]) -> IngredientLine:
    """A line as a save stores it: a sub-recipe multiple's unit as 'x' (the normalised quantity is worked out later)."""
    line = IngredientLine(
        id=doc.id,
        position=doc.position,
        group_label=doc.group_label,
        quantity_text=doc.quantity_text,
        quantity=doc.quantity,
        unit=doc.unit,
        item_size=doc.item_size,
        ingredient_id=doc.ingredient_id,
        sub_recipe_id=doc.sub_recipe_id,
        sub_recipe_variant_id=doc.sub_recipe_variant_id,
        sub_recipe_yield_unit=yield_units.get(doc.sub_recipe_id) if doc.sub_recipe_id is not None else None,
        optional=doc.optional,
        prep_note=doc.prep_note,
    )
    return normalise_multiple(line)


def _variant(
    doc: VariantDoc, loc: tuple[str | int, ...], yield_units: dict[str, str | None]
) -> tuple[Variant, int, list | None]:
    """The variant, its patch read and upgraded, and each line body checked and normalised, as a save does.

    A patch this Recipeasy cannot read (written by a newer one, or damaged) is kept as stored, with its format
    version, and its variant marked as needing review: the cook's data is kept, never dropped or guessed at.
    """
    variant = Variant(
        id=doc.id,
        base_recipe_id=doc.base_recipe_id,
        name=doc.name,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )
    try:
        operations = parse_operations(doc.operations, doc.format_version)
    except InvalidFieldError:
        return variant, doc.format_version, list(doc.operations)
    prepared = []
    for index, op in enumerate(operations):
        if isinstance(op, AddLine | ReplaceLine):
            body = op.line
            unit = yield_units.get(body.sub_recipe_id) if body.sub_recipe_id is not None else None
            try:
                body = prepare_line_body(body, sub_recipe_yield_unit=unit, loc=('operations', index, 'line'))
            except InvalidFieldError as error:
                raise _with_prefix(loc, error) from None
            op = op.model_copy(update={'line': body})
        prepared.append(op)
    # Stored in the current patch format, as a save stores it.
    return replace(variant, operations=tuple(prepared)), PATCH_FORMAT_VERSION, None


def _ingredient(doc: export_format.IngredientDoc) -> Ingredient:
    return Ingredient(
        id=doc.id,
        name=doc.name,
        category_id=doc.category_id,
        density_g_per_ml=doc.density_g_per_ml,
        density_source=doc.density_source,
        default_item_size=doc.default_item_size,
        item_weights={(w.size, w.region): ItemWeight(w.weight_g, w.source) for w in doc.item_weights},
        aliases=tuple(doc.aliases),
        flags={key: value == 'yes' for key, value in doc.flags.items()},
        leavening=doc.leavening,
        measured_as=MeasuredAs(doc.measured),
        plural_name=doc.plural_name,
    )


def _renamed(recipe: Recipe, names: dict[str, str]) -> Recipe:
    """The recipe with its photo and step photos pointing at the files as stored under their new names."""
    return replace(
        recipe,
        photo=names[recipe.photo] if recipe.photo is not None else None,
        steps=tuple(
            replace(step, photos=tuple(replace(photo, path=names[photo.path]) for photo in step.photos))
            for step in recipe.steps
        ),
    )
